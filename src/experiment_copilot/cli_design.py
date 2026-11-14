"""The `design` command (docs/IMPLEMENTATION_PLAN.md §4.2, §5.1).

The conversation and its files follow the language of the request (D-41). DesignFiles
saves a conversation's files the same way for the CLI and the local screen (D-51), and
`--spec` gives the model the earlier conversation (D-70).
"""

import io
import json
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
    design_report,
    report,
    storage,
    text,
)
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
        spec = new_spec(first_message)
    t = text.translator(lang)
    files = DesignFiles(out, spec_path, lang)
    you = t("You")
    earlier = conversation_log.load(spec_path.parent) if spec_path else conversation_log.Earlier()

    def ask() -> str:
        message = input(f"{you} > ")
        if message.strip():
            files.user(message.strip())
        return message

    def say(reply: str) -> None:
        console.print(Text(f"Copilot > {reply}"))
        files.copilot(reply)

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
    session = design_agent.Session(ask=ask, say=say, show=show, confirm=confirm, save=files.save)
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
        resume = (
            t(
                " Your draft is saved; continue with: expcopilot design --spec {path}",
                path=files.spec_path,
            )
            if files.spec_path
            else ""
        )
        cli._fail(f"{message}{resume}", lang)
    except OSError as error:  # saving the draft failed; the transcript cannot be written either
        cli._save_failed(files.spec_path.parent if files.spec_path else out, error, lang)

    if result.ended == "paused":  # what is still open, from the spec (D-47)
        so_far = design_agent.summary(result.spec)
        console.print(t("Paused. The design so far:"))
        console.print(Text(so_far))
        files.paused(so_far)
    files.ended(result.ended)
    console.print(ending_message(result.ended, files.spec_path, lang))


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
    if spec_path:
        lines.append(
            t(
                "Draft saved at {path}. Continue with: expcopilot design --spec {path}",
                path=spec_path,
            )
        )
    else:
        lines.append(t("Nothing was saved."))
    return "\n".join(lines)


class DesignFiles:
    """Where one design conversation is saved: the experiment folder with spec.json and
    design.md (§3.5), conversation.md (D-37) and the same conversation as events in
    conversation.jsonl (D-70). The CLI and the local screen (D-51) share it, so both write
    the same files the same way."""

    def __init__(self, out: Path, spec_path: Path | None, lang: str) -> None:
        self.out = out
        self.spec_path = spec_path  # set when the experiment folder exists
        self.lang = lang
        started = datetime.now(UTC)
        self._pending = [f"\n## {started:%Y-%m-%d %H:%M} UTC\n"]
        self._events: list[dict] = [{"type": "start", "at": started.isoformat()}]

    def record(self, entry: str = "", event: dict | None = None) -> None:
        """Add to conversation.md and the event to conversation.jsonl; both wait until the
        experiment folder exists."""
        t = text.translator(self.lang)
        self._pending.append(entry)
        if event is not None:
            self._events.append(event)
        if self.spec_path is None:
            return
        path = self.spec_path.with_name("conversation.md")
        heading = "" if path.exists() else t("# Design conversation: {name}", name=path.parent.name)
        storage.append_text(path, (heading + "\n" if heading else "") + "".join(self._pending))
        self._pending.clear()
        if self._events:
            lines = [json.dumps(e, ensure_ascii=False) + "\n" for e in self._events]
            storage.append_text(self.spec_path.with_name(conversation_log.FILE), "".join(lines))
            self._events.clear()

    def save(self, updated: ExperimentSpec) -> ExperimentSpec:
        """Save the spec and design.md; the first save creates the folder and may change
        the id to the folder's name."""
        if self.spec_path is None:
            folder = _new_folder(self.out, updated.id)
            updated = updated.model_copy(update={"id": folder.name})
            self.spec_path = folder / "spec.json"
        storage.save_spec(updated, self.spec_path)
        storage.save_text(
            self.spec_path.with_name("design.md"), design_report.render_design(updated)
        )
        self.record()  # the folder may be new: write what the conversation held so far
        return updated

    def user(self, message: str) -> None:
        t = text.translator(self.lang)
        self.record(f"\n**{t('You')}:** {message}\n", {"type": "user", "text": message})

    def copilot(self, reply: str) -> None:
        self.record(f"\n**Copilot:** {reply}\n", {"type": "copilot", "text": reply})

    def table(self, computed: tables.Shown) -> None:
        self.record(markdown_table(computed), table_event(computed))

    def confirmation(self, proposed: ExperimentSpec) -> None:
        """What the user is asked to agree to, even when the model wrote no summary."""
        t = text.translator(self.lang)
        shown = t("The design as shown for confirmation:")
        self.record(
            f"\n*{shown}*\n" + fenced(confirmation_screen(proposed)),
            confirm_event(proposed, self.lang),
        )

    def answer(self, confirmed: bool, reason: str = "") -> None:
        t = text.translator(self.lang)
        question = t("Confirm this design?")
        event = {"type": "answer", "confirmed": confirmed, "reason": reason}
        if confirmed:
            self.record(f"\n*{question}* {t('yes')}\n", event)
        else:
            self.record(f"\n*{question}* {t('no')}. {reason}".rstrip() + "\n", event)

    def paused(self, so_far: str) -> None:
        t = text.translator(self.lang)
        self.record(
            f"\n*{t('Paused. The design so far:')}*\n" + fenced(so_far),
            {"type": "paused", "so_far": so_far},
        )

    def error(self, message: str) -> None:
        t = text.translator(self.lang)
        self.record(
            t("\n*Ended: error. {error}*\n", error=message), {"type": "error", "message": message}
        )

    def ended(self, ending: str) -> None:
        t = text.translator(self.lang)
        self.record(
            t("\n*Ended: {ending}.*\n", ending=t(ending)), {"type": "ended", "ending": ending}
        )


def table_event(computed: tables.Shown) -> dict:
    """A table the code computed, as the screen shows it and the log keeps it (D-45, D-70)."""
    return {
        "type": "table",
        "title": computed.title,
        "columns": list(computed.columns),
        "rows": [list(row) for row in computed.rows],
        "notes": list(computed.notes),
    }


def confirm_event(proposed: ExperimentSpec, lang: str) -> dict:
    """The confirmation card, as the screen shows it and the log keeps it (D-70)."""
    warnings = [f"{i.code} {i.message}" for i in proposed.validation if i.severity == "warning"]
    return {
        "type": "confirm",
        "facts": confirm_facts(proposed, lang),
        "warnings": warnings,
        "screen": confirmation_screen(proposed),
    }


def confirm_facts(spec: ExperimentSpec, lang: str) -> list[str]:
    """What the confirmation card states (D-51, D-70), all read from the spec (never the
    model's words): the decision, the unit, the measurement window and the computed plan."""
    t = text.translator(lang)
    facts = []
    if spec.context is not None and spec.context.decision:
        facts.append(t("Decision: {decision}", decision=spec.context.decision))
    facts.append(
        t("Randomization unit: {unit}", unit=text.unit_name(spec.randomization_unit, lang))
    )
    if spec.measurement_window:
        facts.append(t("Measurement window: {window}", window=spec.measurement_window))
    plan = spec.plan
    if plan is not None:
        days = (
            t(", {days} days recommended", days=plan.recommended_days)
            if plan.recommended_days
            else ""
        )
        groups = report.planned_groups(spec, plan.n_control, plan.n_treatment, lang)
        facts.append(t("Plan: {groups}{days}", groups=groups, days=days))
    return facts


def confirmation_screen(spec: ExperimentSpec) -> str:
    """The confirmation screen as plain text, at a fixed width so the record is the same
    on every terminal."""
    capture = Console(file=io.StringIO(), width=config.TRANSCRIPT_WIDTH, record=True)
    cli._print_design(capture, spec)
    capture.print(cli._design_inputs_table(spec))
    return capture.export_text(styles=False)


def fenced(screen: str) -> str:
    """A text block for Markdown; trailing spaces from the tables are dropped."""
    lines = [line.rstrip() for line in screen.splitlines()]
    return "\n```text\n" + "\n".join(lines) + "\n```\n"


def markdown_table(computed: tables.Shown) -> str:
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
