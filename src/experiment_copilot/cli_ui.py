"""The `ui` command: the local screen (docs/IMPLEMENTATION_PLAN.md §4.5, D-51).

A standard-library HTTP server on 127.0.0.1 serves web/ and a small JSON API for it.
Each design conversation runs design_agent.run in its own thread: the Session waits on a
queue for the user's messages and confirmations, and cli_design.DesignFiles saves exactly
what the CLI saves. The screen only shows and collects; every number, check and decision
still comes from the same code as the CLI.
"""

import itertools
import json
import queue
import re
import threading
import traceback
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Annotated
from urllib.parse import parse_qs, urlparse

import typer

from experiment_copilot import cli, cli_design, config, design, markdown_html, report, text
from experiment_copilot.agent import design_agent, tables
from experiment_copilot.agent.client import LLMError, MissingApiKeyError
from experiment_copilot.models import ExperimentSpec

HELP = cli.HELP
WEB = Path(__file__).parent / "web"
STATIC = {
    "index.html": "text/html; charset=utf-8",
    "app.js": "text/javascript; charset=utf-8",
    "style.css": "text/css; charset=utf-8",
}
FOLDER = re.compile(r"[A-Za-z0-9][\w.-]*")
STOP = object()  # put in a conversation's inbox to end it
NOT_WAITING = {
    "message": "The screen is not waiting for a message.",
    "confirm": "The screen is not waiting for a confirmation.",
}

# The screen's own wording, in the EXPCOPILOT_LANG language (D-41); app.js asks for it.
STRINGS = (
    "Experiments",
    "New experiment",
    "Open on 127.0.0.1 only",
    "Today",
    "Yesterday",
    "Previous 7 days",
    "Older",
    "No experiments yet.",
    "Could not read this spec.",
    "What would you like to test?",
    "Describe the change and the effect you expect",
    "You can start without knowing the numbers",
    "Will calling studios that have not opened a class ten days after joining the platform raise "
    "openings?",
    "Will a new signup button design raise signups?",
    "Numbers are computed by code. Only the conversation and design text go to OpenAI, "
    "never your result data.",
    "Reply to Copilot",
    "Send",
    "Stop",
    "Thinking...",
    "Conversation",
    "Design document",
    "Conversation record",
    "Continue this design",
    "On this page",
    "Nothing recorded yet.",
    "Confirm this design?",
    "Show the full confirmation screen",
    "Confirm",
    "Suggest changes",
    "What should change? (optional)",
    "yes",
    "no",
)


class ApiError(Exception):
    def __init__(self, status: HTTPStatus, message: str) -> None:
        super().__init__(message)
        self.status = status


@cli.app.command(
    "ui",
    help=HELP(
        "Open the local screen in your browser: experiments, the design conversation and "
        "design documents (127.0.0.1 only)."
    ),
)
def ui_command(
    out: Annotated[Path, typer.Option("--out", help=HELP("Folder for new experiments."))] = Path(
        "experiments"
    ),
    port: Annotated[
        int, typer.Option(help=HELP("Port to listen on (default {port}).", port=config.UI_PORT))
    ] = config.UI_PORT,
    model: Annotated[
        str | None,
        typer.Option(
            help=HELP(
                "LLM model (default: EXPCOPILOT_MODEL or {model}).", model=config.DEFAULT_MODEL
            )
        ),
    ] = None,
    browser: Annotated[
        bool,
        typer.Option(
            "--browser/--no-browser",
            help=HELP("Open the browser (with --no-browser, only print the address)."),
        ),
    ] = True,
) -> None:
    lang = config.env_language()
    try:
        server = LocalServer(port, out, model, lang)
    except OSError as error:
        cli._fail(
            text.tr(lang, "Cannot open port {port}: {error}", port=port, error=cli._reason(error)),
            lang,
        )
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    typer.echo(text.tr(lang, "The local screen is at {url}. Press Ctrl+C to stop.", url=url))
    if browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


class LocalServer(ThreadingHTTPServer):
    """The screen's server: 127.0.0.1 only, one process, one user."""

    daemon_threads = True

    def __init__(self, port: int, out: Path, model: str | None, lang: str) -> None:
        super().__init__(("127.0.0.1", port), _Handler)
        self.out = out
        self.model = model
        self.lang = lang
        self.conversations: dict[str, Conversation] = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()

    def allowed_hosts(self) -> set[str]:
        port = self.server_address[1]
        return {f"127.0.0.1:{port}", f"localhost:{port}"}

    # --- API ---------------------------------------------------------------------------

    def strings(self) -> dict:
        t = text.translator(self.lang)
        return {"lang": self.lang, "strings": {s: t(s) for s in STRINGS}}

    def experiments(self) -> list[dict]:
        t = text.translator(self.lang)
        listed, broken = [], []
        folders = sorted(p for p in self.out.iterdir() if p.is_dir()) if self.out.is_dir() else []
        for folder in folders:
            path = folder / "spec.json"
            if not path.is_file():
                continue
            try:
                spec = ExperimentSpec.model_validate_json(path.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                broken.append({"id": folder.name, "error": t("Could not read this spec.")})
                continue
            listed.append(
                {
                    "id": folder.name,
                    "title": spec.title,
                    "status": spec.status,
                    "status_label": t(spec.status),
                    "updated_at": spec.updated_at.isoformat(),
                }
            )
        listed.sort(key=lambda item: item["updated_at"], reverse=True)
        return listed + broken

    def experiment(self, name: str) -> dict:
        path = self._spec_path(name)
        spec = self._load(path)
        design_md = path.with_name("design.md")
        conversation_md = path.with_name("conversation.md")
        written = (
            design_md.read_text(encoding="utf-8")
            if design_md.is_file()
            else report.render_design(design.recompute(spec))
        )
        record = conversation_md.read_text(encoding="utf-8") if conversation_md.is_file() else ""
        return {
            "id": name,
            "title": spec.title,
            "status": spec.status,
            "status_label": text.tr(self.lang, spec.status),
            "design_html": markdown_html.render(written),
            "conversation_html": markdown_html.render(record) if record else "",
        }

    def start(self, body: dict) -> dict:
        """A new design from {request}, or a saved one continued from {spec_id, message?}."""
        request = str(body.get("request") or "").strip()
        name = body.get("spec_id")
        if name:
            spec_path = self._spec_path(str(name))
            spec = design.recompute(self._load(spec_path))
            first = str(body.get("message") or "").strip() or None
        elif request:
            spec_path, spec, first = None, cli_design.new_spec(request), request
        else:
            raise ApiError(
                HTTPStatus.BAD_REQUEST, text.tr(self.lang, "Describe what you want to test.")
            )
        lang = text.language(first if spec_path is None else spec.request)
        try:
            client = cli._llm_client(self.model)
        except MissingApiKeyError:
            raise ApiError(
                HTTPStatus.BAD_REQUEST, text.tr(lang, cli_design.NO_API_KEY_HELP)
            ) from None
        with self._lock:
            cid = str(next(self._ids))
            conversation = Conversation(self.out, spec_path, spec, first, lang, client)
            self.conversations[cid] = conversation
        conversation.start()
        return {"conversation": cid}

    def active(self) -> list[dict]:
        """Conversations still running, so a reloaded page can pick them up again."""
        with self._lock:
            running = [(cid, c) for cid, c in self.conversations.items() if not c.ended]
        return [{"conversation": cid, "spec_id": c.spec_id()} for cid, c in running]

    def conversation(self, cid: str) -> "Conversation":
        found = self.conversations.get(cid)
        if found is None:
            raise ApiError(HTTPStatus.NOT_FOUND, f"No conversation {cid}.")
        return found

    def _spec_path(self, name: str) -> Path:
        path = self.out / name / "spec.json"
        if not FOLDER.fullmatch(name) or not path.is_file():
            raise ApiError(
                HTTPStatus.NOT_FOUND, text.tr(self.lang, "No experiment named {name}.", name=name)
            )
        return path

    def _load(self, path: Path) -> ExperimentSpec:
        try:
            return ExperimentSpec.model_validate_json(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            raise ApiError(
                HTTPStatus.UNPROCESSABLE_ENTITY, text.tr(self.lang, "Could not read this spec.")
            ) from None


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
                "design_html": markdown_html.render(report.render_design(proposed)),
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


class _Handler(BaseHTTPRequestHandler):
    server: LocalServer

    def log_message(self, format, *args) -> None:  # keep the terminal quiet
        pass

    def handle(self) -> None:
        try:
            super().handle()
        except ConnectionError:  # the page was reloaded or closed while a request waited
            pass

    def do_GET(self) -> None:
        if not self._host_allowed():
            return
        url = urlparse(self.path)
        path = url.path
        try:
            if path == "/":
                self._static("index.html")
            elif path.startswith("/static/"):
                self._static(path.removeprefix("/static/"))
            elif path == "/api/strings":
                self._json(self.server.strings())
            elif path == "/api/experiments":
                self._json(self.server.experiments())
            elif path == "/api/conversations":
                self._json(self.server.active())
            elif match := re.fullmatch(r"/api/experiments/([^/]+)", path):
                self._json(self.server.experiment(match.group(1)))
            elif match := re.fullmatch(r"/api/conversations/(\d+)/events", path):
                after = int(parse_qs(url.query).get("after", ["0"])[0])
                conversation = self.server.conversation(match.group(1))
                self._json(conversation.events_after(after, config.UI_POLL_SECONDS))
            else:
                raise ApiError(HTTPStatus.NOT_FOUND, "Not found.")
        except ApiError as error:
            self._json({"error": str(error)}, error.status)
        except ValueError:
            self._json({"error": "Bad request."}, HTTPStatus.BAD_REQUEST)

    def do_POST(self) -> None:
        if not self._host_allowed():
            return
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            self._json({"error": "Send JSON."}, HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("not an object")
            path = urlparse(self.path).path
            if path == "/api/conversations":
                self._json(self.server.start(body))
            elif match := re.fullmatch(r"/api/conversations/(\d+)/(messages|confirm|stop)", path):
                conversation = self.server.conversation(match.group(1))
                action = match.group(2)
                if action == "messages":
                    conversation.reply("message", str(body.get("text") or ""))
                elif action == "confirm":
                    item = (bool(body.get("confirmed")), str(body.get("reason") or "").strip())
                    conversation.reply("confirm", item)
                else:
                    conversation.stop()
                self._json({"ok": True})
            else:
                raise ApiError(HTTPStatus.NOT_FOUND, "Not found.")
        except ApiError as error:
            self._json({"error": str(error)}, error.status)
        except ValueError:
            self._json({"error": "Bad request."}, HTTPStatus.BAD_REQUEST)

    def _host_allowed(self) -> bool:
        """Only this machine's own addresses: blocks DNS rebinding from other sites."""
        if self.headers.get("Host", "") in self.server.allowed_hosts():
            return True
        self._json({"error": "Forbidden."}, HTTPStatus.FORBIDDEN)
        return False

    def _static(self, name: str) -> None:
        if name not in STATIC:
            raise ApiError(HTTPStatus.NOT_FOUND, "Not found.")
        self._send((WEB / name).read_bytes(), STATIC[name])

    def _json(self, payload, status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(body, "application/json; charset=utf-8", status)

    def _send(self, body: bytes, content_type: str, status: HTTPStatus = HTTPStatus.OK) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)
