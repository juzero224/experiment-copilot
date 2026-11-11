"""The local screen's server (docs/IMPLEMENTATION_PLAN.md §4.5, D-51).

The server runs on port 0 in a thread; requests go through urllib like the browser's.
The design conversation uses the fake LLM, so it is the same loop and the same files as
`expcopilot design`.
"""

import json
import re
import socket
import threading
import time
import urllib.error
import urllib.request

import pytest
from fakes import FakeLLMClient, call, text
from test_cli_design import NUMBERS, REQUEST, signup_replies
from typer.testing import CliRunner

from experiment_copilot import cli, cli_design, config
from experiment_copilot.agent.client import LLMError, MissingApiKeyError
from experiment_copilot.cli import app
from experiment_copilot.cli_ui import LocalServer
from experiment_copilot.models import ExperimentSpec


@pytest.fixture
def screen(tmp_path, monkeypatch):
    """A running server over tmp_path/experiments; returns (base url, out folder)."""
    monkeypatch.setattr(config, "UI_POLL_SECONDS", 5)
    out = tmp_path / "experiments"
    server = LocalServer(0, out, None, "ko")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}", out
    server.shutdown()
    server.server_close()


def use_fake(monkeypatch, replies):
    fake = FakeLLMClient(replies)
    monkeypatch.setattr(cli, "_llm_client", lambda model: fake)
    return fake


def request(url, body=None, headers=None, raw=None):
    """(status, decoded JSON or text) for a GET, or a POST when a body is given."""
    data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
    sent = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=sent | (headers or {}))
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            status, payload, kind = response.status, response.read(), response.headers
    except urllib.error.HTTPError as error:
        status, payload, kind = error.code, error.read(), error.headers
    if kind.get("Content-Type", "").startswith("application/json"):
        return status, json.loads(payload)
    return status, payload.decode("utf-8")


def wait(base, cid, after=0):
    """Events until the conversation waits for the user or ends."""
    events = []
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        _, data = request(f"{base}/api/conversations/{cid}/events?after={after}")
        events += data["events"]
        after = data["next"]
        if data["waiting"] or data["ended"]:
            return events, data["waiting"], after
    raise AssertionError("the conversation did not wait or end")


def start(base, **body):
    status, data = request(f"{base}/api/conversations", body)
    assert status == 200, data
    return data["conversation"]


def test_the_page_and_its_wording(screen):
    base, _ = screen

    status, page = request(f"{base}/")
    _, script = request(f"{base}/static/app.js")
    _, wording = request(f"{base}/api/strings")

    assert status == 200 and "<title>Experiment Copilot</title>" in page
    assert "textContent" in script
    assert wording["lang"] == "ko"
    assert wording["strings"]["New experiment"] == "새 실험"
    assert request(f"{base}/static/../cli_ui.py")[0] == 404
    assert request(f"{base}/static/secret.txt")[0] == 404


def test_a_design_from_request_to_confirmed_files(screen, monkeypatch, spec_data):
    base, out = screen
    use_fake(monkeypatch, signup_replies(spec_data))

    cid = start(base, request=REQUEST)
    first, waiting, after = wait(base, cid)
    assert waiting == "message"
    assert [e["type"] for e in first][:1] == ["user"]
    said = next(e for e in first if e["type"] == "copilot")
    assert said["text"] == "현재 전환율, 하루 신규 방문자 수, 개선 폭을 알려 주세요."
    assert said["html"] == "<p>현재 전환율, 하루 신규 방문자 수, 개선 폭을 알려 주세요.</p>"

    assert request(f"{base}/api/conversations/{cid}/messages", {"text": NUMBERS})[0] == 200
    second, waiting, after = wait(base, cid, after)
    assert waiting == "confirm"
    plan = next(e for e in second if e["type"] == "table")
    assert plan["title"] == "코드 계산: 표본 크기와 기간"
    assert ["대조군", "14,749명"] in plan["rows"]
    proposed = next(e for e in second if e["type"] == "confirm")
    assert "배정 단위: 사용자" in proposed["screen"]
    # The card states only what the spec says, never the model's words.
    assert proposed["facts"] == [
        "배정 단위: 사용자",
        "계획: 대조군 14,749명, 처리군 14,749명, 권장 기간 21일",
    ]
    # The scripted model records no data sources, so they are warned about (D-55, D-59).
    assert [w.split()[0] for w in proposed["warnings"]] == ["D016", "D017", "D020", "D021"]
    assert "<h1>실험 설계서: Signup button redesign</h1>" in proposed["design_html"]

    assert request(f"{base}/api/conversations/{cid}/confirm", {"confirmed": True})[0] == 200
    third, waiting, _ = wait(base, cid, after)
    ended = third[-1]
    assert (ended["type"], ended["ending"]) == ("ended", "confirmed")
    folder = out / ended["spec_id"]
    spec = ExperimentSpec.model_validate_json((folder / "spec.json").read_text(encoding="utf-8"))
    assert spec.status == "designed" and spec.plan.n_control == 14749
    record = (folder / "conversation.md").read_text(encoding="utf-8")
    assert record.endswith("*이 설계를 확정할까요?* 예\n\n*종료: 확정.*\n")

    _, listed = request(f"{base}/api/experiments")
    assert listed == [
        {
            "id": folder.name,
            "title": "Signup button redesign",
            "status": "designed",
            "status_label": "확정",
            "updated_at": spec.updated_at.isoformat(),
        }
    ]
    _, shown = request(f"{base}/api/experiments/{folder.name}")
    assert "<h2>이 설계서를 읽는 법</h2>" in shown["design_html"]
    assert "<strong>나:</strong>" in shown["conversation_html"]


def test_the_screen_writes_the_same_record_as_the_cli(screen, monkeypatch, spec_data, tmp_path):
    """D-51: one DesignFiles for both, so conversation.md is the same apart from the time."""
    base, out = screen
    use_fake(monkeypatch, signup_replies(spec_data))
    cid = start(base, request=REQUEST)
    _, _, after = wait(base, cid)
    request(f"{base}/api/conversations/{cid}/messages", {"text": NUMBERS})
    _, _, after = wait(base, cid, after)
    request(f"{base}/api/conversations/{cid}/confirm", {"confirmed": True})
    ended = wait(base, cid, after)[0][-1]

    use_fake(monkeypatch, signup_replies(spec_data))
    cli_out = tmp_path / "cli"
    result = CliRunner().invoke(
        app,
        ["design", REQUEST, "--out", str(cli_out)],
        input=f"{NUMBERS}\ny\n",
        env={"COLUMNS": "200"},
    )
    assert result.exit_code == 0, result.output

    def without_time(path):
        return re.sub(r"\n## .* UTC\n", "\n## (time)\n", path.read_text(encoding="utf-8"))

    screen_record = without_time(out / ended["spec_id"] / "conversation.md")
    cli_record = without_time(next(cli_out.glob("*/conversation.md")))
    assert screen_record == cli_record


def test_answers_out_of_turn_are_refused(screen, monkeypatch, spec_data):
    base, _ = screen
    use_fake(monkeypatch, signup_replies(spec_data))
    cid = start(base, request=REQUEST)
    _, waiting, after = wait(base, cid)

    status, data = request(f"{base}/api/conversations/{cid}/confirm", {"confirmed": True})
    assert (status, data["error"]) == (409, "지금은 확정 여부를 받을 차례가 아닙니다.")

    request(f"{base}/api/conversations/{cid}/messages", {"text": NUMBERS})
    _, waiting, _ = wait(base, cid, after)
    assert waiting == "confirm"
    status, data = request(f"{base}/api/conversations/{cid}/messages", {"text": "또"})
    assert (status, data["error"]) == (409, "지금은 메시지를 받을 차례가 아닙니다.")


def test_stop_ends_like_quit_and_keeps_the_draft(screen, monkeypatch, spec_data):
    base, out = screen
    use_fake(monkeypatch, signup_replies(spec_data))
    cid = start(base, request=REQUEST)
    _, _, after = wait(base, cid)

    request(f"{base}/api/conversations/{cid}/stop", {})
    events, waiting, _ = wait(base, cid, after)

    ended = events[-1]
    assert ended["ending"] == "quit" and waiting is None
    assert "이어서 하려면: expcopilot design --spec" in ended["message"]
    assert (out / ended["spec_id"] / "spec.json").exists()


def test_stop_at_the_confirmation_ends_as_interrupted(screen, monkeypatch, spec_data):
    base, _ = screen
    use_fake(monkeypatch, signup_replies(spec_data))
    cid = start(base, request=REQUEST)
    _, _, after = wait(base, cid)
    request(f"{base}/api/conversations/{cid}/messages", {"text": NUMBERS})
    _, _, after = wait(base, cid, after)

    request(f"{base}/api/conversations/{cid}/stop", {})

    assert wait(base, cid, after)[0][-1]["ending"] == "interrupted"


def test_a_saved_design_can_be_continued(screen, monkeypatch, spec_data):
    base, out = screen
    folder = out / "my-experiment"
    folder.mkdir(parents=True)
    (folder / "spec.json").write_text(json.dumps(spec_data, ensure_ascii=False), encoding="utf-8")
    use_fake(monkeypatch, [call("update_experiment", title="Renamed"), text("바꿨어요.")])

    cid = start(base, spec_id="my-experiment", message="제목을 바꿔줘")
    _, _, after = wait(base, cid)
    request(f"{base}/api/conversations/{cid}/stop", {})
    wait(base, cid, after)

    spec = ExperimentSpec.model_validate_json((folder / "spec.json").read_text(encoding="utf-8"))
    assert spec.title == "Renamed"
    assert "**You:** 제목을 바꿔줘" in (folder / "conversation.md").read_text(encoding="utf-8")
    assert sorted(p.name for p in out.iterdir()) == ["my-experiment"]


def test_a_model_error_ends_the_conversation_with_the_clis_message(screen, monkeypatch):
    base, _ = screen

    class Failing:
        def complete(self, *args, **kwargs):
            raise LLMError(
                "Could not reach the OpenAI API. Check your network and OPENAI_BASE_URL."
            )

    monkeypatch.setattr(cli, "_llm_client", lambda model: Failing())
    cid = start(base, request=REQUEST)

    ended = wait(base, cid)[0][-1]
    assert ended["ending"] == "error"
    assert ended["message"].startswith("OpenAI API에 연결할 수 없습니다.")


def test_without_an_api_key_the_list_works_but_a_conversation_does_not(screen, monkeypatch):
    base, _ = screen

    def missing(model):
        raise MissingApiKeyError("OPENAI_API_KEY is not set.")

    monkeypatch.setattr(cli, "_llm_client", missing)

    assert request(f"{base}/api/experiments") == (200, [])
    status, data = request(f"{base}/api/conversations", {"request": REQUEST})
    assert status == 400
    assert data["error"] == cli_design.text.tr("ko", cli_design.NO_API_KEY_HELP)


def test_other_hosts_and_non_json_posts_are_refused(screen):
    """Another site cannot reach this server through the browser (D-51)."""
    base, _ = screen
    port = base.rsplit(":", 1)[1]

    assert request(f"{base}/api/experiments", headers={"Host": f"evil.example:{port}"})[0] == 403
    assert request(f"{base}/api/experiments", headers={"Host": f"localhost:{port}"})[0] == 200
    evil = {"Host": f"evil.example:{port}"}
    assert request(f"{base}/api/conversations", {"request": "hi"}, headers=evil)[0] == 403
    status, _ = request(
        f"{base}/api/conversations",
        raw=b"request=hi",
        headers={"Content-Type": "text/plain"},
    )
    assert status == 415


def test_unknown_or_unreadable_experiments(screen):
    base, out = screen
    (out / "broken").mkdir(parents=True)
    (out / "broken" / "spec.json").write_text("{not json", encoding="utf-8")

    assert request(f"{base}/api/experiments/nothing-here")[0] == 404
    assert request(f"{base}/api/experiments/..%2F..")[0] == 404
    _, listed = request(f"{base}/api/experiments")
    assert listed == [{"id": "broken", "error": "이 spec을 읽을 수 없습니다."}]
    assert request(f"{base}/api/experiments/broken")[0] == 422


def test_a_busy_port_fails_with_a_message():
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]

        result = CliRunner().invoke(app, ["ui", "--port", str(port), "--no-browser"])

    assert result.exit_code == 1
    assert f"port {port}" in result.output.lower() or f"{port}번 포트" in result.output


def test_a_reloaded_page_finds_the_running_conversation(screen, monkeypatch, spec_data):
    base, _ = screen
    use_fake(monkeypatch, signup_replies(spec_data))
    assert request(f"{base}/api/conversations") == (200, [])

    cid = start(base, request=REQUEST)
    _, _, after = wait(base, cid)
    _, running = request(f"{base}/api/conversations")
    assert [item["conversation"] for item in running] == [cid]
    assert running[0]["spec_id"].endswith("-signup-cta")

    request(f"{base}/api/conversations/{cid}/stop", {})
    wait(base, cid, after)
    assert request(f"{base}/api/conversations") == (200, [])


def test_the_models_markdown_reaches_the_screen_escaped(screen, monkeypatch):
    base, _ = screen
    use_fake(monkeypatch, [text("**처리군**은 <b>무엇</b>을 받나요?")])

    cid = start(base, request=REQUEST)
    events, _, _ = wait(base, cid)

    said = next(e for e in events if e["type"] == "copilot")
    assert said["html"] == "<p><strong>처리군</strong>은 &lt;b&gt;무엇&lt;/b&gt;을 받나요?</p>"


def test_a_page_that_leaves_while_waiting_is_not_an_error(screen, monkeypatch):
    """Reloading the page drops a waiting request; the server must not print a traceback."""
    base, _ = screen
    monkeypatch.setattr(config, "UI_POLL_SECONDS", 1)
    errors = []
    monkeypatch.setattr(LocalServer, "handle_error", lambda self, req, addr: errors.append(addr))
    release = threading.Event()

    class Slow:
        def complete(self, *args, **kwargs):
            release.wait(10)
            return text("다 생각했어요.")

    monkeypatch.setattr(cli, "_llm_client", lambda model: Slow())
    cid = start(base, request=REQUEST)
    host, port = base.removeprefix("http://").split(":")
    with socket.create_connection((host, int(port))) as dropped:
        dropped.sendall(
            f"GET /api/conversations/{cid}/events?after=1 HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n\r\n".encode()
        )
        dropped.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\x01\x00\x00\x00\x00\x00\x00\x00")
    time.sleep(1.5)  # the server answers the dropped request after UI_POLL_SECONDS
    release.set()

    assert wait(base, cid)[1] == "message"
    assert errors == []
