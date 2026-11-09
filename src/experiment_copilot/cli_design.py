"""The `design` command (docs/IMPLEMENTATION_PLAN.md §4.2, §5.1).

The conversation and its files follow the language of the request (D-41).
"""

import io
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table
from rich.text import Text

from experiment_copilot import cli, config, design, report, storage, text
from experiment_copilot.agent import design_agent, tables
from experiment_copilot.agent.client import LLMError, MissingApiKeyError
from experiment_copilot.models import ExperimentSpec

NO_API_KEY_HELP = (
    "OPENAI_API_KEY is not set, so the design conversation cannot start. Without a key "
    "you can still use `expcopilot sample-size`, `expcopilot validate` on a spec.json "
    "you write yourself, and `expcopilot analyze --no-llm`."
)
HELP = cli.HELP


@cli.app.command(
    "design",
    help=HELP(
        "Design an experiment in conversation; saves spec.json, design.md and the "
        "conversation as it goes."
    ),
)
def design_command(
    request: Annotated[
        str | None, typer.Argument(help=HELP("What you want to test, in your own words."))
    ] = None,
    spec_path: Annotated[
        Path | None, typer.Option("--spec", help=HELP("Continue a saved draft spec.json."))
    ] = None,
    out: Annotated[Path, typer.Option("--out", help=HELP("Folder for new experiments."))] = Path(
        "experiments"
    ),
    model: Annotated[
        str | None,
        typer.Option(
            help=HELP(
                "LLM model (default: EXPCOPILOT_MODEL or {model}).", model=config.DEFAULT_MODEL
            )
        ),
    ] = None,
) -> None:
    saved = design.recompute(cli._load_spec(spec_path)) if spec_path is not None else None
    if saved is not None:
        lang = text.language(saved.request)
    else:
        lang = text.language(request) if request else config.env_language()
    try:
        client = cli._llm_client(model)
    except MissingApiKeyError:
        cli._fail(text.tr(lang, NO_API_KEY_HELP), lang)

    console = Console()
    if saved is not None:
        spec = saved
        first_message = request
    else:
        prompt = text.tr(lang, "What would you like to test? > ")
        first_message = request or input(prompt).strip()
        if not first_message:
            cli._fail(
                text.tr(
                    lang, 'Describe what you want to test, for example: expcopilot design "..."'
                ),
                lang,
            )
        lang = text.language(first_message)
        now = datetime.now(UTC)
        spec = design.recompute(
            ExperimentSpec(
                id=f"{now:%Y%m%d}-experiment",  # the model proposes the slug (D-35)
                title="Untitled experiment",
                created_at=now,
                updated_at=now,
                request=first_message,
            )
        )
    t = text.translator(lang)
    saved_to: list[Path] = [spec_path] if spec_path is not None else []
    transcript = [f"\n## {datetime.now(UTC):%Y-%m-%d %H:%M} UTC\n"]

    def record(entry: str = "") -> None:
        """Add to conversation.md (D-37); entries wait until the experiment folder exists."""
        transcript.append(entry)
        if saved_to:
            path = saved_to[0].with_name("conversation.md")
            heading = (
                "" if path.exists() else t("# Design conversation: {name}", name=path.parent.name)
            )
            storage.append_text(path, (heading + "\n" if heading else "") + "".join(transcript))
            transcript.clear()

    def save(updated: ExperimentSpec) -> ExperimentSpec:
        if not saved_to:
            folder = _new_folder(out, updated.id)
            updated = updated.model_copy(update={"id": folder.name})
            saved_to.append(folder / "spec.json")
        storage.save_spec(updated, saved_to[0])
        storage.save_text(saved_to[0].with_name("design.md"), report.render_design(updated))
        record()  # the folder may be new: write what the conversation held so far
        return updated

    you = t("You")
    question = t("Confirm this design?")
    shown = t("The design as shown for confirmation:")

    def ask() -> str:
        message = input(f"{you} > ")
        if message.strip():
            record(f"\n**{you}:** {message.strip()}\n")
        return message

    def say(reply: str) -> None:
        console.print(Text(f"Copilot > {reply}"))
        record(f"\n**Copilot:** {reply}\n")

    def show(computed: tables.Shown) -> None:
        """A table the code computed, shown and recorded as it is (D-45)."""
        table = Table(title=computed.title, title_justify="left")
        for column in computed.columns:
            table.add_column(column, overflow="fold")
        for row in computed.rows:
            table.add_row(*row)
        console.print(table)
        for note in computed.notes:
            console.print(Text(note))
        record(_markdown(computed))

    def confirm(proposed: ExperimentSpec) -> str | None:
        cli._print_design(console, proposed)
        console.print(cli._design_inputs_table(proposed))
        # What the user is asked to agree to, even when the model wrote no summary (D-37).
        record(f"\n*{shown}*\n" + _fenced(_screen(proposed)))
        try:
            confirmed = typer.confirm(question, default=False)
        except typer.Abort:  # Ctrl+C or end of input; the draft is already saved
            raise KeyboardInterrupt from None
        if confirmed:
            record(f"\n*{question}* {t('yes')}\n")
            return None
        reason = input(t("What should change? (optional) > ")).strip()
        record(f"\n*{question}* {t('no')}. {reason}".rstrip() + "\n")
        return reason

    if first_message:
        record(f"\n**{you}:** {first_message}\n")
    session = design_agent.Session(ask=ask, say=say, show=show, confirm=confirm, save=save)
    console.print(t("Type /show to see the design so far, or /quit to save and stop."))
    try:
        result = design_agent.run(
            client, spec, first_message, session, slug_locked=spec_path is not None
        )
    except LLMError as error:
        message = text.tr(lang, error.template, **error.values)
        record(t("\n*Ended: error. {error}*\n", error=message))
        resume = (
            t(
                " Your draft is saved; continue with: expcopilot design --spec {path}",
                path=saved_to[0],
            )
            if saved_to
            else ""
        )
        cli._fail(f"{message}{resume}", lang)
    except OSError as error:  # saving the draft failed; the transcript cannot be written either
        cli._save_failed(saved_to[0].parent if saved_to else out, error, lang)

    if result.ended == "paused":  # what is still open, from the spec (D-47)
        so_far = design_agent.summary(result.spec)
        console.print(t("Paused. The design so far:"))
        console.print(Text(so_far))
        record(f"\n*{t('Paused. The design so far:')}*\n" + _fenced(so_far))
    record(t("\n*Ended: {ending}.*\n", ending=t(result.ended)))
    if result.ended == "confirmed":
        console.print(
            t(
                "Confirmed. Saved {spec} and {design}.",
                spec=saved_to[0],
                design=saved_to[0].with_name("design.md"),
            )
        )
        return
    reasons = {
        "interrupted": t("Stopped."),
        "turn_limit": t("The conversation reached {turns} turns.", turns=config.AGENT_MAX_TURNS),
        "tool_limit": t("The assistant made too many tool calls in one turn."),
    }
    if result.ended in reasons:
        console.print(reasons[result.ended])
    if saved_to:
        console.print(
            t(
                "Draft saved at {path}. Continue with: expcopilot design --spec {path}",
                path=saved_to[0],
            )
        )
    else:
        console.print(t("Nothing was saved."))


def _screen(spec: ExperimentSpec) -> str:
    """The confirmation screen as plain text, at a fixed width so the record is the same
    on every terminal."""
    capture = Console(file=io.StringIO(), width=config.TRANSCRIPT_WIDTH, record=True)
    cli._print_design(capture, spec)
    capture.print(cli._design_inputs_table(spec))
    return capture.export_text(styles=False)


def _fenced(screen: str) -> str:
    """A text block for Markdown; trailing spaces from the tables are dropped."""
    lines = [line.rstrip() for line in screen.splitlines()]
    return "\n```text\n" + "\n".join(lines) + "\n```\n"


def _markdown(computed: tables.Shown) -> str:
    """A computed table for conversation.md."""
    lines = [
        "",
        f"*{computed.title}*",
        "",
        "| " + " | ".join(report.cell(column) for column in computed.columns) + " |",
        "|" + "---|" * len(computed.columns),
        *("| " + " | ".join(report.cell(c) for c in row) + " |" for row in computed.rows),
    ]
    for note in computed.notes:
        lines += ["", note]
    return "\n".join(lines) + "\n"


def _new_folder(out: Path, experiment_id: str) -> Path:
    """out/<id>, or out/<id>-2, -3 ... if that folder already exists (§3.5)."""
    folder, suffix = out / experiment_id, 2
    while folder.exists():
        folder, suffix = out / f"{experiment_id}-{suffix}", suffix + 1
    return folder
