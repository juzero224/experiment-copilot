"""The local screen's design conversation (docs/IMPLEMENTATION_PLAN.md §4.5, D-51).

One conversation runs design_agent.run in its own thread: the Session waits on a queue for
the user's messages and confirmations, and cli_design.DesignFiles saves exactly what the
CLI saves. Split from cli_ui.py when it passed 400 lines (§2.3 rule 5).
"""

import queue
import threading
import traceback
from http import HTTPStatus
from pathlib import Path

from experiment_copilot import cli, cli_design, design_report, markdown_html, report, text
from experiment_copilot.agent import design_agent, tables
from experiment_copilot.agent.client import LLMError
from experiment_copilot.models import ExperimentSpec

STOP = object()  # put in a conversation's inbox to end it
NOT_WAITING = {
    "message": "The screen is not waiting for a message.",
    "confirm": "The screen is not waiting for a confirmation.",
}


class ApiError(Exception):
    """An error the server answers as JSON with this status (shared by the screen modules)."""

    def __init__(self, status: HTTPStatus, message: str) -> None:
        super().__init__(message)
        self.status = status


class Conversation:
    """One design conversation, run in its own thread with the CLI's loop and files."""

    def __init__(
        self,
        out: Path,
        spec_path: Path | None,
        spec: ExperimentSpec,
        first_message: str | None,
        lang: str,
        client,
    ) -> None:
        self.files = cli_design.DesignFiles(out, spec_path, lang)
        self.spec = spec
        self.first_message = first_message
        self.lang = lang
        self.client = client
        self.slug_locked = spec_path is not None
        self.events: list[dict] = []
        self.waiting: str | None = None  # "message", "confirm" or None
        self.ended = False
        self.inbox: queue.Queue = queue.Queue()
        self._changed = threading.Condition()

    def spec_id(self) -> str | None:
        return self.files.spec_path.parent.name if self.files.spec_path else None

    def start(self) -> None:
        if self.first_message:
            self.files.user(self.first_message)
            self._emit({"type": "user", "text": self.first_message})
        threading.Thread(target=self._run, daemon=True).start()

    # --- for the HTTP handler -------------------------------------------------------------

    def events_after(self, after: int, timeout: float) -> dict:
        """Events after the first `after`, waiting up to `timeout` while there is nothing new
        and nothing to answer."""
        with self._changed:
            self._changed.wait_for(
                lambda: len(self.events) > after or self.waiting or self.ended, timeout
            )
            return {
                "events": self.events[after:],
                "next": len(self.events),
                "waiting": self.waiting,
                "ended": self.ended,
            }

    def reply(self, expected: str, item) -> None:
        """Hand the user's answer to the waiting thread (409 when it is not waiting for it)."""
        with self._changed:
            if self.waiting != expected:
                raise ApiError(HTTPStatus.CONFLICT, text.tr(self.lang, NOT_WAITING[expected]))
            self.waiting = None  # cleared here so the next poll never sees a stale state
            self.inbox.put(item)
            self._changed.notify_all()

    def stop(self) -> None:
        with self._changed:
            if not self.ended:
                self.waiting = None
                self.inbox.put(STOP)
                self._changed.notify_all()

    # --- the Session the loop calls --------------------------------------------------------

    def _ask(self) -> str:
        self._wait_for("message")
        item = self.inbox.get()
        if item is STOP:
            raise EOFError
        if item.strip():
            self.files.user(item.strip())
            self._emit({"type": "user", "text": item.strip()})
        return item

    def _say(self, reply: str) -> None:
        self.files.copilot(reply)
        # The model writes Markdown (**bold**, lists); the HTML is escaped first.
        self._emit({"type": "copilot", "text": reply, "html": markdown_html.render(reply)})

    def _show(self, computed: tables.Shown) -> None:
        self.files.table(computed)
        self._emit(
            {
                "type": "table",
                "title": computed.title,
                "columns": list(computed.columns),
                "rows": [list(row) for row in computed.rows],
                "notes": list(computed.notes),
            }
        )

    def _confirm(self, proposed: ExperimentSpec) -> str | None:
        self.files.confirmation(proposed)
        self._emit(
            {
                "type": "confirm",
                "facts": confirm_facts(proposed, self.lang),
                "warnings": [
                    f"{i.code} {i.message}" for i in proposed.validation if i.severity == "warning"
                ],
                "screen": cli_design.confirmation_screen(proposed),
                "design_html": markdown_html.render(design_report.render_design(proposed)),
            }
        )
        self._wait_for("confirm")
        item = self.inbox.get()
        if item is STOP:
            raise KeyboardInterrupt
        confirmed, reason = item
        self.files.answer(confirmed, reason)
        self._emit({"type": "answer", "confirmed": confirmed, "reason": reason})
        return None if confirmed else reason

    def _save(self, updated: ExperimentSpec) -> ExperimentSpec:
        saved = self.files.save(updated)
        self._emit({"type": "saved", "spec_id": saved.id})
        return saved

    def _run(self) -> None:
        t = text.translator(self.lang)
        session = design_agent.Session(
            ask=self._ask, say=self._say, show=self._show, confirm=self._confirm, save=self._save
        )
        ending, message = "error", ""
        try:
            result = design_agent.run(
                self.client, self.spec, self.first_message, session, slug_locked=self.slug_locked
            )
            ending = result.ended
            message = cli_design.ending_message(ending, self.files.spec_path, self.lang)
            if ending == "paused":  # what is still open, from the spec (D-47)
                so_far = design_agent.summary(result.spec)
                self.files.paused(so_far)
                message = f"{t('Paused. The design so far:')}\n{so_far}\n{message}"
            self.files.ended(ending)
        except LLMError as error:
            message = text.tr(self.lang, error.template, **error.values)
            self.files.error(message)
            if self.files.spec_path:
                message += t(
                    " Your draft is saved; continue with: expcopilot design --spec {path}",
                    path=self.files.spec_path,
                )
        except OSError as error:  # saving failed
            folder = self.files.spec_path.parent if self.files.spec_path else self.files.out
            message = t("Cannot save to {folder}: {error}", folder=folder, error=cli._reason(error))
        except Exception:  # never let the thread die silently; the CLI would show a traceback
            traceback.print_exc()
            message = t("The conversation stopped because of an unexpected error.")
        self._emit(
            {"type": "ended", "ending": ending, "message": message, "spec_id": self.spec_id()}
        )
        with self._changed:
            self.ended = True
            self.waiting = None
            self._changed.notify_all()

    def _emit(self, event: dict) -> None:
        with self._changed:
            self.events.append(event)
            self._changed.notify_all()

    def _wait_for(self, what: str) -> None:
        with self._changed:
            self.waiting = what
            self._changed.notify_all()


def confirm_facts(spec: ExperimentSpec, lang: str) -> list[str]:
    """What the confirmation card states, all read from the spec (never the model's words):
    the decision, the unit, the measurement window and the computed plan."""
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
