"""The `ui` command: the local screen (docs/IMPLEMENTATION_PLAN.md §4.5, D-51).

A standard-library HTTP server on 127.0.0.1 serves web/ and a small JSON API for it.
Design conversations live in cli_ui_design.py. The screen only shows and collects; every
number, check and decision still comes from the same code as the CLI.
"""

import itertools
import json
import re
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Annotated
from urllib.parse import parse_qs, urlparse

import typer

from experiment_copilot import (
    cli,
    cli_design,
    cli_ui_analysis,
    cli_ui_dashboard,
    config,
    design,
    design_report,
    markdown_html,
    text,
)
from experiment_copilot.agent.client import MissingApiKeyError
from experiment_copilot.cli_ui_design import ApiError, Conversation, history_events
from experiment_copilot.cli_ui_strings import STRINGS
from experiment_copilot.models import ExperimentSpec

HELP = cli.HELP
WEB = Path(__file__).parent / "web"
STATIC = {
    "index.html": "text/html; charset=utf-8",
    "app.js": "text/javascript; charset=utf-8",
    "analysis.js": "text/javascript; charset=utf-8",
    "dashboard.js": "text/javascript; charset=utf-8",
    "report.js": "text/javascript; charset=utf-8",
    "style.css": "text/css; charset=utf-8",
}
FOLDER = re.compile(r"[A-Za-z0-9][\w.-]*")


@cli.app.command(
    "ui",
    help=HELP(
        "Open the local screen in your browser: experiments, the design conversation, design "
        "documents and result analysis (127.0.0.1 only)."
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
            else design_report.render_design(design.recompute(spec))
        )
        record = conversation_md.read_text(encoding="utf-8") if conversation_md.is_file() else ""
        return {
            "id": name,
            "title": spec.title,
            "status": spec.status,
            "status_label": text.tr(self.lang, spec.status),
            "analyzable": spec.status == "designed" and spec.plan is not None,
            # A draft can take its baseline from past data (D-57).
            "baseline": spec.status == "draft"
            and any(m.role == "primary" and m.type != "unsupported" for m in spec.metrics),
            "query": cli_ui_analysis.query_view(path, spec),  # D-61
            "design_html": markdown_html.render(written),
            "conversation_html": markdown_html.render(record) if record else "",
            "report_html": cli_ui_analysis.saved_report(path, spec),  # with charts (D-65)
            "dashboard": cli_ui_dashboard.stamp(path),  # D-75
            "conversation_events": history_events(path.parent, text.language(spec.request)),
        }

    def receive(self, name: str, options: dict, body: "cli_ui_analysis.Body") -> dict:
        """The analysis screen's results CSV, streamed to disk and checked (D-52, D-54)."""
        path = self._spec_path(name)
        return cli_ui_analysis.receive(path, self._load(path), options, body)

    def baseline(self, name: str, options: dict, body: "cli_ui_analysis.Body") -> dict:
        """A draft's baseline from past data (D-57); not while its conversation runs."""
        path = self._spec_path(name)
        self._no_conversation(name)
        return cli_ui_analysis.baseline(path, self._load(path), options, body)

    def fetch(self, name: str) -> dict:
        """Results, or a draft's past data, by the experiment's own SQL file (D-61)."""
        path = self._spec_path(name)
        spec = self._load(path)
        if spec.status != "designed":
            self._no_conversation(name)
        return cli_ui_analysis.fetched(path, spec)

    def analyze(self, name: str, body: dict) -> dict:
        """Analyze a saved copy with the user's answers (D-52)."""
        path = self._spec_path(name)
        return cli_ui_analysis.run(path, self._load(path), body, self.model)

    def dashboard(self, name: str, body: dict | None = None) -> dict:
        """The results dashboard, saved or on the picked conditions (D-75)."""
        path = self._spec_path(name)
        return cli_ui_dashboard.view(path, self._load(path), body)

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
        return [dict(conversation=cid, spec_id=c.spec_id(), title=c.title) for cid, c in running]

    def conversation(self, cid: str) -> "Conversation":
        found = self.conversations.get(cid)
        if found is None:
            raise ApiError(HTTPStatus.NOT_FOUND, f"No conversation {cid}.")
        return found

    def _no_conversation(self, name: str) -> None:
        """A draft's inputs are not changed while its design conversation runs."""
        if any(item["spec_id"] == name for item in self.active()):
            raise ApiError(
                HTTPStatus.CONFLICT,
                text.tr(
                    self.lang,
                    "A design conversation is running for this experiment; stop it first.",
                ),
            )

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
            elif match := re.fullmatch(r"/api/experiments/([^/]+)/dashboard", path):
                self._json(self.server.dashboard(match.group(1)))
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
        url = urlparse(self.path)
        if match := re.fullmatch(r"/api/experiments/([^/]+)/(data|baseline)", url.path):
            self._receive(match.group(1), match.group(2), url.query)
            return
        # Read the body before any answer: closing with unread data can reset the connection
        # before the browser reads the reply (seen as a rare failure of the 415 test).
        length = self.headers.get("Content-Length") or "0"
        raw = self.rfile.read(int(length)) if length.isdigit() else None
        if not self._host_allowed():
            return
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            self._json({"error": "Send JSON."}, HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            return
        try:
            if raw is None:
                raise ValueError("bad Content-Length")
            body = json.loads(raw or b"{}")
            if not isinstance(body, dict):
                raise ValueError("not an object")
            path = url.path
            if path == "/api/conversations":
                self._json(self.server.start(body))
            elif match := re.fullmatch(r"/api/experiments/([^/]+)/analyze", path):
                self._json(self.server.analyze(match.group(1), body))
            elif match := re.fullmatch(r"/api/experiments/([^/]+)/fetch", path):
                self._json(self.server.fetch(match.group(1)))
            elif match := re.fullmatch(r"/api/experiments/([^/]+)/dashboard", path):
                self._json(self.server.dashboard(match.group(1), body))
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

    def _receive(self, name: str, step: str, query: str) -> None:
        """A results CSV as raw bytes (D-54), written to disk as it arrives. Whatever is not
        read is drained before the answer, refusals included."""
        length = self.headers.get("Content-Length") or ""
        body = cli_ui_analysis.Body(self.rfile, int(length) if length.isdigit() else 0)
        status = HTTPStatus.OK
        try:
            if self.headers.get("Host", "") not in self.server.allowed_hosts():
                raise ApiError(HTTPStatus.FORBIDDEN, "Forbidden.")
            content_type = self.headers.get("Content-Type", "")
            if not content_type.startswith("application/octet-stream"):
                raise ApiError(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Send the file's bytes.")
            if not length.isdigit():
                raise ApiError(HTTPStatus.BAD_REQUEST, "Bad request.")
            options = {key: values[-1] for key, values in parse_qs(query).items()}
            if step == "data":
                payload = self.server.receive(name, options, body)
            else:
                payload = self.server.baseline(name, options, body)
        except ApiError as error:
            status, payload = error.status, {"error": str(error)}
        body.drain()
        self._json(payload, status)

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
