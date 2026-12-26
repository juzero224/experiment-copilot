"""The `design` command (docs/IMPLEMENTATION_PLAN.md §4.2, §5.1).

The conversation and its files follow the language of the request (D-41);
cli_design_files.DesignFiles saves them the same way for the CLI and the local screen
(D-51), and `--spec` gives the model the earlier conversation (D-70).
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table
from rich.text import Text

from experiment_copilot import (
    cli,
    config,
    conversation_log,
    design,
    design_html,
    storage,
    text,
)
from experiment_copilot.agent import choices, design_agent, tables
from experiment_copilot.agent.client import LLMError, MissingApiKeyError
from experiment_copilot.agent.tool_types import OfferChoicesArgs
from experiment_copilot.cli_design_files import DesignFiles
from experiment_copilot.models import ExperimentSpec

NO_API_KEY_HELP = (
    "OPENAI_API_KEY is not set, so the design conversation cannot start. You can sign in with "
    "your ChatGPT plan instead: `expcopilot login`, or the button on the local screen. Without "
    "either you can still use `expcopilot sample-size`, `expcopilot validate` on a spec.json "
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
    except LLMError as error:  # the connected ChatGPT account cannot be used
        cli._fail(text.tr(lang, error.template, **error.values), lang)

    console = Console()
    if using_plan := cli._plan_notice(client, lang):
        console.print(Text(using_plan))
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
        spec = new_spec(first_message)
    t = text.translator(lang)
    files = DesignFiles(out, spec_path, lang)
    you = t("You")
    earlier = conversation_log.load(spec_path.parent) if spec_path else conversation_log.Earlier()

    offered: list[OfferChoicesArgs] = []  # the options a typed number picks from (D-81)

    def ask() -> str:
        message = input(f"{you} > ")
        if offered and (pick := choices.picked(offered[-1], message)):
            message = pick
            console.print(Text(f"{t('Picked')}: {pick.replace(chr(10), ' / ')}"))
        if message.strip() and message.strip() != design_agent.SHOW:
            offered.clear()
        if message.strip():
            files.user(message.strip())
        return message

    def say(reply: str) -> None:
        console.print(Text(f"Copilot > {reply}"))
        files.copilot(reply)

    def offer(asked: OfferChoicesArgs) -> None:
        console.print(Text(f"Copilot > {choices.written(asked, lang)}"))
        second = f" {len(asked.questions[0].options) + 1}" if len(asked.questions) > 1 else ""
        hint = t(
            "Type the number you pick (e.g. {example}), or your own words.", example=f"1{second}"
        )
        console.print(Text(hint))
        files.choices(asked)
        offered.append(asked)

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
        files.table(computed)

    def confirm(proposed: ExperimentSpec) -> str | None:
        cli._print_design(console, proposed)
        console.print(cli._design_inputs_table(proposed))
        files.confirmation(proposed)
        try:
            confirmed = typer.confirm(t("Confirm this design?"), default=False)
        except typer.Abort:  # Ctrl+C or end of input; the draft is already saved
            raise KeyboardInterrupt from None
        if confirmed:
            files.answer(True)
            return None
        reason = input(t("What should change? (optional) > ")).strip()
        files.answer(False, reason)
        return reason

    if first_message:
        files.user(first_message)
    session = design_agent.Session(
        ask=ask, say=say, show=show, offer=offer, confirm=confirm, save=files.save
    )
    if earlier.message_count():
        console.print(
            t(
                "Continuing with the earlier conversation ({count} messages).",
                count=earlier.message_count(),
            )
        )
    elif earlier.messages:
        console.print(t("The record of the earlier conversation is sent for reference."))
    console.print(t("Type /show to see the design so far, or /quit to save and stop."))
    try:
        result = design_agent.run(
            client,
            spec,
            first_message,
            session,
            slug_locked=spec_path is not None,
            earlier=earlier.messages,
            earlier_said=earlier.said,
        )
    except LLMError as error:
        message = text.tr(lang, error.template, **error.values)
        files.error(message)
        cli._fail(f"{message}{resume_hint(files.spec_path, lang)}", lang)
    except OSError as error:  # saving the draft failed; the transcript cannot be written either
        cli._save_failed(files.spec_path.parent if files.spec_path else out, error, lang)

    if result.ended == "paused":  # what is still open, from the spec (D-47)
        so_far = design_agent.summary(result.spec)
        console.print(t("Paused. The design so far:"))
        console.print(Text(so_far))
        files.paused(so_far)
    files.ended(result.ended)
    console.print(ending_message(result.ended, files.spec_path, lang))
    if result.ended == "confirmed":
        console.print(t(design_html.HINT, spec=files.spec_path))


def new_spec(request: str) -> ExperimentSpec:
    """A new draft for a request; the model proposes the slug later (D-35)."""
    now = datetime.now(UTC)
    return design.recompute(
        ExperimentSpec(
            id=f"{now:%Y%m%d}-experiment",
            title="Untitled experiment",
            created_at=now,
            updated_at=now,
            request=request,
        )
    )


def ending_message(ended: str, spec_path: Path | None, lang: str) -> str:
    """What the user is told when a design conversation ends (§4.2)."""
    t = text.translator(lang)
    if ended == "confirmed":
        return t(
            "Confirmed. Saved {spec} and {design}.",
            spec=spec_path,
            design=spec_path.with_name("design.md"),
        )
    reasons = {
        "interrupted": t("Stopped."),
        "turn_limit": t("The conversation reached {turns} turns.", turns=config.AGENT_MAX_TURNS),
        "tool_limit": t("The assistant made too many tool calls in one turn."),
    }
    lines = [reasons[ended]] if ended in reasons else []
    if spec_path and still_confirmed(spec_path):
        lines.append(
            t(
                "The design is still confirmed: {path}. Continue with: "
                "expcopilot design --spec {path}",
                path=spec_path,
            )
        )
    elif spec_path:
        lines.append(
            t(
                "Draft saved at {path}. Continue with: expcopilot design --spec {path}",
                path=spec_path,
            )
        )
    else:
        lines.append(t("Nothing was saved."))
    return "\n".join(lines)


def resume_hint(spec_path: Path | None, lang: str) -> str:
    """Added to an LLM error: where the design is and how to continue."""
    t = text.translator(lang)
    if spec_path is None:
        return ""
    if still_confirmed(spec_path):
        return t(
            " The design is still confirmed; continue with: expcopilot design --spec {path}",
            path=spec_path,
        )
    return t(" Your draft is saved; continue with: expcopilot design --spec {path}", path=spec_path)


def still_confirmed(spec_path: Path) -> bool:
    """Whether the saved design is still confirmed: one continued without a change is
    (D-71), and the user is not told it was saved as a draft."""
    try:
        return storage.load_spec(spec_path).status == "designed"
    except Exception:  # an unreadable file is reported elsewhere; here it is just not confirmed
        return False
