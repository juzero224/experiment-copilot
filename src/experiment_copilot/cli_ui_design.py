"""The local screen's design conversation (docs/IMPLEMENTATION_PLAN.md §4.5, D-51).

One conversation runs design_agent.run in its own thread: the Session waits on a queue for
the user's messages and confirmations, and cli_design_files.DesignFiles saves exactly what
the CLI saves. A continued design first shows the earlier conversation, and the model gets it
as the CLI's `--spec` does (D-70). Split from cli_ui.py when it passed 400 lines (§2.3
rule 5).
"""

import queue
import threading
import traceback
from http import HTTPStatus
from pathlib import Path

from experiment_copilot import (
    cli,
    cli_design,
    cli_design_files,
    conversation_log,
    design_report,
    markdown_html,
    text,
)
from experiment_copilot.agent import choices, design_agent, tables
from experiment_copilot.agent.client import LLMError
from experiment_copilot.agent.tool_types import OfferChoicesArgs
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
        follows: dict | None = None,
    ) -> None:
        self.files = cli_design_files.DesignFiles(out, spec_path, lang)
        self.spec = spec
        self.first_message = first_message
        self.follows = follows  # a follow-up's earlier experiment (D-77)
        self.lang = lang
        self.client = client
        self.slug_locked = spec_path is not None
        self.title = spec.title if spec_path else (first_message or "")  # for the list
        self.earlier = (
            conversation_log.load(spec_path.parent) if spec_path else conversation_log.Earlier()
        )
        self.events: list[dict] = []
        self.waiting: str | None = None  # "message", "confirm" or None
        self.ended = False
        self.inbox: queue.Queue = queue.Queue()
        self._changed = threading.Condition()

    def spec_id(self) -> str | None:
        return self.files.spec_path.parent.name if self.files.spec_path else None

    def start(self) -> None:
        for event in earlier_events(self.earlier, self.lang):
            self._emit(event)
        if self.follows:
            self.files.follows(self.follows)
            self._emit(
                {"type": "note", "text": cli_design_files.followed_note(self.follows, self.lang)}
            )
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
        self._emit(cli_design_files.table_event(computed))

    def _offer(self, asked: OfferChoicesArgs) -> None:
        self.files.choices(asked)
        self._emit(choices_event(choices.event(asked, self.lang)))

    def _confirm(self, proposed: ExperimentSpec) -> str | None:
        self.files.confirmation(proposed)
        self._emit(
            cli_design_files.confirm_event(proposed, self.lang)
            | {"design_html": markdown_html.render(design_report.render_design(proposed))}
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
            ask=self._ask,
            say=self._say,
            show=self._show,
            offer=self._offer,
            confirm=self._confirm,
            save=self._save,
        )
        ending, message = "error", ""
        earlier = list(self.earlier.messages)
        if self.follows:  # before the first message, as a resumed run gets it from the log
            earlier.append({"role": "system", "content": self.follows["content"]})
        try:
            result = design_agent.run(
                self.client,
                self.spec,
                self.first_message,
                session,
                slug_locked=self.slug_locked,
                earlier=earlier,
                earlier_said=self.earlier.said,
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
            message += cli_design.resume_hint(self.files.spec_path, self.lang)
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


def choices_event(event: dict) -> dict:
    """A question with options as the screen gets it: the model's message as HTML (D-81)."""
    return event | {"html": markdown_html.render(str(event.get("message", "")))}


def history_events(folder: Path, lang: str) -> list[dict]:
    """An experiment's conversation as the screen draws it to be read (§4.5, D-70)."""
    return earlier_events(conversation_log.load(folder), lang, continued=False)


def earlier_events(
    earlier: conversation_log.Earlier, lang: str, continued: bool = True
) -> list[dict]:
    """The earlier conversation as the screen draws it before the new one (D-70): the
    record of runs before the log as a document, then each logged run after a divider,
    marked `earlier` so the screen dims it and adds no buttons. `continued` ends it with
    the divider before the new conversation."""
    t = text.translator(lang)
    shown: list[dict] = []
    entries = conversation_log.record_entries(earlier.record)
    if earlier.record.strip() and not any(e["type"] == "start" for e in entries):
        shown.append({"type": "record", "html": markdown_html.render(earlier.record)})
    for entry in entries:  # runs before the log, read back from conversation.md
        if entry["type"] == "start":
            at = entry["at"]
            shown.append({"type": "divider", "text": t("Earlier conversation · {at} UTC", at=at)})
        elif entry["type"] == "user":
            shown.append(dict(entry, earlier=True))
        elif entry["type"] == "copilot":
            html = markdown_html.render(entry["text"])
            shown.append({"type": "copilot", "text": entry["text"], "html": html, "earlier": True})
        elif entry["type"] == "line":
            shown.append({"type": "note", "text": entry["text"], "earlier": True})
        else:
            shown.append({"type": "record", "html": markdown_html.render(entry["markdown"])})
    for event in earlier.events:
        kind = event["type"]
        if kind == "start":
            at = str(event.get("at", ""))[:16].replace("T", " ")
            shown.append({"type": "divider", "text": t("Earlier conversation · {at} UTC", at=at)})
        elif kind in ("user", "copilot", "choices", "table", "confirm", "answer"):
            item = dict(event, earlier=True)
            if kind == "choices":
                item = choices_event(item)
            if kind == "copilot":
                item["html"] = markdown_html.render(str(event.get("text", "")))
            shown.append(item)
        elif kind == "paused":
            note = f"{t('Paused. The design so far:')}\n{event.get('so_far', '')}"
            shown.append({"type": "note", "text": note, "earlier": True})
        elif kind == "error":
            note = t("Ended: error. {error}", error=event.get("message", ""))
            shown.append({"type": "note", "text": note, "earlier": True})
        elif kind == "ended":
            note = t("Ended: {ending}.", ending=t(str(event.get("ending", ""))))
            shown.append({"type": "note", "text": note, "earlier": True})
        elif kind == "follows":  # D-77
            note = cli_design_files.followed_note(event, lang)
            shown.append({"type": "note", "text": note, "earlier": True})
        elif kind == "copied":  # D-77
            note = t("Copied the design from `{id}`.", id=event.get("spec_id", ""))
            shown.append({"type": "note", "text": note, "earlier": True})
    if shown and continued:
        shown.append({"type": "divider", "text": t("Continued here")})
    return shown
