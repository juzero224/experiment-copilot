"""Where a design conversation is saved (docs/IMPLEMENTATION_PLAN.md §3.5, §4.2): spec.json
and design.md, conversation.md (D-37) and its events in conversation.jsonl (D-70). The CLI
and the local screen share DesignFiles, so both write the same files the same way. Split
from cli_design.py when it passed 400 lines (§2.3 rule 5).
"""

import io
import json
from datetime import UTC, datetime
from pathlib import Path

from rich.console import Console

from experiment_copilot import cli, config, conversation_log, design_report, report, storage, text
from experiment_copilot.agent import choices, tables
from experiment_copilot.agent.tool_types import OfferChoicesArgs
from experiment_copilot.models import ExperimentSpec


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

    def relayed(self, message: str) -> None:
        """The user's words as an AI assistant passed them on over MCP (D-80)."""
        t = text.translator(self.lang)
        self.record(
            f"\n**{t('You (relayed by an AI assistant)')}:** {message}\n",
            {"type": "user", "relayed": True, "text": message},
        )

    def copilot(self, reply: str) -> None:
        self.record(f"\n**Copilot:** {reply}\n", {"type": "copilot", "text": reply})

    def choices(self, asked: OfferChoicesArgs) -> None:
        """A question with options to pick from (D-81); the pick is recorded by user()."""
        event = choices.event(asked, self.lang)
        self.record(f"\n**Copilot:** {event['text']}\n", event)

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

    def follows(self, event: dict) -> None:
        """A follow-up design (D-77): what its model was told about the earlier experiment."""
        line = followed_note(event, self.lang)
        self.record(f"\n*{line}*\n", event)

    def copied(self, source: str) -> None:
        """A design copied from a confirmed one to run it again (D-77)."""
        line = text.tr(self.lang, "Copied the design from `{id}`.", id=source)
        self.record(f"\n*{line}*\n", {"type": "copied", "spec_id": source})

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


def followed_note(event: dict, lang: str) -> str:
    """The line a follow-up's record and screen show for its `follows` event (D-77)."""
    return text.tr(
        lang,
        "Sent the design and result summary of the earlier experiment `{id}` ({title}) to "
        "the AI with this conversation.",
        id=event.get("spec_id", ""),
        title=event.get("title", ""),
    )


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
