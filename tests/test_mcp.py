"""The MCP server for Claude Code and Codex (docs/IMPLEMENTATION_PLAN.md §4.7, D-80).

Most tests run the server in a thread and talk to it over pipes, as a client does; one runs
the real `expcopilot mcp` process.
"""

import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from fakes import unsourced
from test_cli_design import NUMBERS, REQUEST

from experiment_copilot import cli_mcp, conversation_log, mcp_stdio
from experiment_copilot.cli_ui_design import history_events
from experiment_copilot.models import ExperimentSpec

TRIAL = Path(__file__).resolve().parents[1] / "examples" / "trial_ko"
MARK = "AI 도우미가 전한 말: "


class Client:
    """What Claude Code or Codex does: messages out, answers in, forms answered."""

    def __init__(self, write, read) -> None:
        self.write, self.read = write, read
        self.answers: list = []  # to the server's forms, in order: a result, or None
        self.forms: list[dict] = []
        self.ids = 0

    def send(self, **message) -> None:
        line = json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False)
        self.raw(line.encode("utf-8"))

    def raw(self, line: bytes) -> None:
        self.write.write(line + b"\n")
        self.write.flush()

    def receive(self) -> dict:
        line = self.read.readline()
        assert line, "the server ended"
        return json.loads(line.decode("utf-8"))

    def request(self, method: str, **params) -> dict:
        self.ids += 1
        self.send(id=self.ids, method=method, params=params)
        while (message := self.receive()).get("method") == "elicitation/create":
            self.forms.append(message["params"])
            self.send(id=message["id"], result=self.answers.pop(0))
        assert message["id"] == self.ids
        return message

    def start(self, version="2025-11-25", **capabilities) -> dict:
        info = {"name": "test", "version": "1"}
        answer = self.request(
            "initialize", protocolVersion=version, capabilities=capabilities, clientInfo=info
        )
        self.send(method="notifications/initialized")
        return answer["result"]

    def call(self, name: str, **arguments) -> dict:
        """A tool's result; a refusal is {"refused": reason}."""
        result = self.request("tools/call", name=name, arguments=arguments)["result"]
        written = result["content"][0]["text"]
        return {"refused": written} if result["isError"] else json.loads(written)


@pytest.fixture
def client(tmp_path):
    """A server on scratch experiments; its thread ends with the client's input."""
    (from_client, to_server), (from_server, to_client) = os.pipe(), os.pipe()
    server = mcp_stdio.Server(
        "0", "Follow the guide.", os.fdopen(from_client, "rb"), os.fdopen(to_client, "wb")
    )
    server.tools = cli_mcp.Experiments(tmp_path / "experiments", server.ask).tools()
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    found = Client(os.fdopen(to_server, "wb"), os.fdopen(from_server, "rb"))
    yield found
    found.write.close()
    thread.join(timeout=10)
    assert not thread.is_alive()


def designed(client: Client, spec_data: dict) -> str:
    """A complete draft, made with the user's words passed on; returns its name."""
    name = client.call("start_design", request=REQUEST, title="가입 버튼", slug="signup-cta")[
        "experiment"
    ]
    client.call(
        "update_experiment",
        experiment=name,
        context=spec_data["context"],
        hypothesis=spec_data["hypothesis"],
        variants=spec_data["variants"],
    )
    client.call("set_metrics", experiment=name, metrics=unsourced(spec_data["metrics"]))
    items = [
        {"field": "baseline_rate", "value": 0.10, "evidence": "가입 전환율은 10% 정도고"},
        {"field": "daily_eligible_users", "value": 2000, "evidence": "하루 2,000명쯤이야"},
        {"field": "mde", "value": 0.10, "evidence": "상대 10% 개선"},
        {"field": "mde_type", "value": "relative", "evidence": "상대 10% 개선"},
    ]
    result = client.call("record_inputs", experiment=name, user_messages=[NUMBERS], items=items)
    assert result["ok"], result
    return name


def saved(tmp_path, name: str) -> ExperimentSpec:
    path = tmp_path / "experiments" / name / "spec.json"
    return ExperimentSpec.model_validate_json(path.read_text(encoding="utf-8"))


# --- Messages ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("asked", "answered"),
    [("2025-06-18", "2025-06-18"), ("2025-03-26", "2025-11-25"), ("2099-01-01", "2025-11-25")],
)
def test_it_introduces_itself(client, asked, answered):
    result = client.start(version=asked)

    assert result["protocolVersion"] == answered
    assert result["capabilities"] == {"tools": {}}
    assert result["serverInfo"] == {"name": "experiment-copilot", "version": "0"}
    assert result["instructions"] == "Follow the guide."
    assert client.request("ping")["result"] == {}


def test_the_instructions_fit_what_the_clients_read():
    from experiment_copilot.agent.prompts import MCP_INSTRUCTIONS

    start = MCP_INSTRUCTIONS.split("\n\n")[0]
    assert len(start) <= 512 and len(MCP_INSTRUCTIONS) <= 2048  # Codex; older Claude Code
    assert "start_design" in start and "user_messages" in start


def test_the_tools_and_their_arguments(client):
    client.start()
    listed = {tool["name"]: tool for tool in client.request("tools/list")["result"]["tools"]}

    assert list(listed) == [
        "start_design",
        "list_experiments",
        "open_design",
        "update_experiment",
        "set_metrics",
        "record_inputs",
        "mde_tradeoff",
        "feasibility",
        "confirm_design",
        "read_report",
    ]
    read_only = {name for name, tool in listed.items() if tool["annotations"]["readOnlyHint"]}
    assert read_only == {"list_experiments", "open_design", "read_report"}
    record = listed["record_inputs"]["inputSchema"]
    assert record["required"] == ["experiment", "items"]
    assert set(record["properties"]) == {"experiment", "user_messages", "items"}
    assert "slug" not in listed["update_experiment"]["inputSchema"]["properties"]
    # Nothing lets the assistant answer for the user.
    assert set(listed["confirm_design"]["inputSchema"]["properties"]) == {"experiment"}


def test_what_is_not_a_request_it_knows(client):
    client.start()
    for line, code in ((b"{", -32700), ("가".encode("cp949"), -32700), (b"[]", -32600)):
        client.raw(line)
        assert client.receive() == {
            "jsonrpc": "2.0",
            "id": None,
            "error": client_error(code),
        }
    client.raw(b"")
    client.send(method="notifications/unknown")
    client.send(id=99, result={})  # an answer to nothing
    assert client.request("resources/list")["error"]["code"] == -32601
    assert client.request("tools/call", name="finalize_design")["error"]["code"] == -32602
    not_an_object = client.request("tools/call", name="feasibility", arguments=[1])
    assert not_an_object["error"]["code"] == -32602
    assert "experiment" in client.call("feasibility")["refused"]


@pytest.mark.parametrize("name", ["", ".", "..", "../outside", "C:/outside", "missing"])
def test_only_experiments_in_the_folder(client, tmp_path, name):
    for folder in (tmp_path, tmp_path / "experiments", tmp_path / "outside"):
        folder.mkdir(exist_ok=True)
        shutil.copy(TRIAL / "spec.json", folder / "spec.json")
    client.start()

    assert "No experiment named" in client.call("open_design", experiment=name)["refused"]


def client_error(code: int) -> dict:
    messages = {-32700: "Not a JSON message in UTF-8.", -32600: "Send one message per line."}
    return {"code": code, "message": messages[code]}


# --- Designing ---------------------------------------------------------------------------------


def test_a_design_from_the_request_to_the_users_own_confirmation(client, tmp_path, spec_data_ko):
    client.start(elicitation={})
    name = designed(client, spec_data_ko)
    client.answers = [{"action": "accept", "content": {"confirm": True}}]

    result = client.call("confirm_design", experiment=name)

    assert result["confirmed"] is True
    spec = saved(tmp_path, name)
    assert spec.status == "designed" and spec.confirmed_at and spec.plan.n_control == 14749
    assert spec.request == REQUEST
    asked = client.forms[0]["message"]
    for shown in (
        "결정: 회원가입 버튼을 새 디자인으로 바꿀지",
        "14,749",
        f"- 기준 전환율: 10.00% · 사용자 ({MARK}가입 전환율은 10% 정도고)",
        f"- 하루 신규 대상 수: 2,000 · 사용자 ({MARK}하루 2,000명쯤이야)",
    ):
        assert shown in asked, asked
    folder = tmp_path / "experiments" / name
    assert f'"{MARK}가입 전환율은 10% 정도고"' in (folder / "design.md").read_text(encoding="utf-8")
    record = (folder / "conversation.md").read_text(encoding="utf-8")
    for line in (
        f"**나 (AI 도우미가 전함):** {REQUEST}",
        f"**나 (AI 도우미가 전함):** {NUMBERS}",
        "*이 설계를 확정할까요?* 예",
        "*종료: 확정.*",
    ):
        assert record.count(line) == 1, line


def test_a_computed_table_comes_with_the_result_and_is_recorded(client, tmp_path, spec_data_ko):
    client.start()
    name = client.call("start_design", request=REQUEST, title="가입", slug="signup")["experiment"]
    client.call("set_metrics", experiment=name, metrics=unsourced(spec_data_ko["metrics"]))
    items = [{"field": "baseline_rate", "value": 0.1, "evidence": "가입 전환율은 10% 정도고"}]
    client.call("record_inputs", experiment=name, user_messages=[NUMBERS], items=items)

    result = client.call("mde_tradeoff", experiment=name)

    assert result["show_user"].startswith("*코드 계산: MDE별 표본 크기*")
    assert "| 14,749 |" in result["show_user"]
    log = conversation_log.load(tmp_path / "experiments" / name)
    assert [e["type"] for e in log.events][-1] == "table"


def test_only_what_the_user_said_is_recorded(client, tmp_path):
    client.start()
    name = client.call("start_design", request=REQUEST, title="가입", slug="signup")["experiment"]
    item = {"field": "baseline_rate", "value": 0.1, "evidence": "전환율은 10%"}

    unsaid = client.call("record_inputs", experiment=name, items=[item])
    other = client.call(
        "record_inputs", experiment=name, items=[item], user_messages=["전환율은 12%야"]
    )
    window = client.call("update_experiment", experiment=name, measurement_window="7일 이내")
    named = client.call("update_experiment", experiment=name, slug="other-name")

    assert "not a quote" in unsaid["rejected"][0]["reason"]
    assert "not a quote" in other["rejected"][0]["reason"]
    assert "7" in window["rejected"][0]["reason"]
    assert named["rejected"][0]["field"] == "slug"
    assert saved(tmp_path, name).inputs.baseline_rate is None


def test_words_typed_to_the_program_need_no_mark(client, tmp_path):
    client.start()
    name = client.call("start_design", request=REQUEST, title="가입", slug="signup")["experiment"]
    log = tmp_path / "experiments" / name / "conversation.jsonl"
    typed = {"type": "user", "text": "전환율은 10%야"}  # on the local screen, in between
    with log.open("a", encoding="utf-8") as file:
        file.write(json.dumps(typed, ensure_ascii=False) + "\n")

    items = [
        {"field": "baseline_rate", "value": 0.1, "evidence": "전환율은 10%"},
        {"field": "mde", "value": 0.2, "evidence": "상대 20%"},
    ]
    client.call(
        "record_inputs", experiment=name, items=items, user_messages=["상대 20%는 올라야 해"]
    )

    inputs = saved(tmp_path, name).inputs
    assert inputs.baseline_rate.evidence == "전환율은 10%"
    assert inputs.mde.evidence == f"{MARK}상대 20%"


def test_relayed_words_are_not_evidence_on_the_screen_or_in_the_terminal(client, tmp_path):
    client.start()
    name = client.call("start_design", request=REQUEST, title="가입", slug="signup")["experiment"]
    again = {"experiment": name, "user_messages": ["하루 2,000명", "하루 2,000명"]}
    client.call("update_experiment", title="새 버튼", **again)
    client.call("set_metrics", metrics=[], **again)  # the same words with another call

    folder = tmp_path / "experiments" / name
    earlier = conversation_log.load(folder)
    assert earlier.said == [] and earlier.relayed == [REQUEST, "하루 2,000명"]
    assert earlier.messages[0]["content"].endswith(f"as the user's words] {REQUEST}")
    assert "cannot be quoted as evidence" in earlier.messages[-1]["content"]
    shown = [e for e in history_events(folder, "ko") if e["type"] == "user"]
    assert all(e["relayed"] for e in shown) and len(shown) == 2
    (folder / "conversation.jsonl").unlink()  # the Markdown says it too
    assert conversation_log.record_entries(conversation_log.load(folder).record)[1] == {
        "type": "user",
        "relayed": True,
        "text": REQUEST,
    }


# --- Confirming --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("capabilities", "answer"),
    [
        ({}, None),  # no forms
        ({"elicitation": {"url": {}}}, None),  # only web pages
        ({"elicitation": {}}, {"action": "decline"}),  # also what a client without a user does
        ({"elicitation": {"form": {}}}, {"action": "cancel"}),
    ],
)
def test_without_the_users_answer_nothing_is_confirmed(
    client, tmp_path, spec_data_ko, capabilities, answer
):
    client.start(**capabilities)
    name = designed(client, spec_data_ko)
    client.answers = [answer]

    result = client.call("confirm_design", experiment=name)

    assert result["confirmed"] is False
    path = (tmp_path / "experiments" / name / "spec.json").resolve()
    assert result["command"] == f'expcopilot validate "{path}" --confirm'
    assert saved(tmp_path, name).status == "draft"
    assert "이 설계를 확정할까요" not in path.with_name("conversation.md").read_text(
        encoding="utf-8"
    )
    assert len(client.forms) == (answer is not None)


def test_the_form_shows_the_numbers_where_claude_code_does_not_fold_them(client, spec_data_ko):
    """It draws the first three lines, cut at the window's width, and each field's title and
    description (seen in 2.1.289 and 2.1.358)."""
    client.start(elicitation={})
    name = designed(client, spec_data_ko)
    client.answers = [{"action": "cancel"}]
    client.call("confirm_design", experiment=name)

    plan, warnings, whole = client.forms[0]["message"].splitlines()[:3]
    assert plan.startswith("계획: 대조군 14,749명, 처리군 14,749명")
    assert warnings.startswith("경고 (") and " D0" in warnings
    assert whole.startswith("설계 전체: ") and whole.endswith("design.md")
    fields = client.forms[0]["requestedSchema"]["properties"]
    assert list(fields)[-2:] == ["confirm", "change"]
    stated = {f["title"]: f["description"] for key, f in fields.items() if "input" in key}
    assert stated["기준 전환율: 10.00%, 맞나요?"] == f"사용자 ({MARK}가입 전환율은 10% 정도고)"
    assert stated["하루 신규 대상 수: 2,000, 맞나요?"] == f"사용자 ({MARK}하루 2,000명쯤이야)"
    assert not any("유의수준" in title or "목표 전환율" in title for title in stated)
    assert all("\n" not in text for pair in stated.items() for text in pair)


def test_a_number_the_user_says_is_not_right_is_not_confirmed(client, tmp_path, spec_data_ko):
    client.start(elicitation={})
    name = designed(client, spec_data_ko)
    answer = {"input_1": False, "input_2": True, "confirm": True}
    client.answers = [{"action": "accept", "content": answer}]

    result = client.call("confirm_design", experiment=name)

    assert (result["confirmed"], result["not_right"]) == (False, ["기준 전환율"])
    assert result["user_wrote"] == "" and saved(tmp_path, name).status == "draft"
    record = tmp_path / "experiments" / name / "conversation.md"
    asked_and_answered = "*이 설계를 확정할까요?* 아니요. 맞지 않는 값: 기준 전환율."
    assert asked_and_answered in record.read_text(encoding="utf-8")


@pytest.mark.parametrize("confirm", [False, True])
def test_what_the_user_wants_changed_is_their_own_words(client, tmp_path, spec_data_ko, confirm):
    client.start(elicitation={})
    name = designed(client, spec_data_ko)
    wanted = {"confirm": confirm, "change": "상대 20% 개선으로 바꿔 줘"}
    client.answers = [{"action": "accept", "content": wanted}]

    result = client.call("confirm_design", experiment=name)

    assert (result["confirmed"], result["user_wrote"]) == (False, wanted["change"])
    assert saved(tmp_path, name).status == "draft"
    item = {"field": "mde", "value": 0.2, "evidence": "상대 20% 개선"}
    client.call("record_inputs", experiment=name, items=[item])
    assert saved(tmp_path, name).inputs.mde.evidence == "상대 20% 개선"  # typed, not relayed


def test_a_design_with_errors_is_not_offered(client):
    client.start(elicitation={})
    name = client.call("start_design", request=REQUEST, title="가입", slug="signup")["experiment"]

    result = client.call("confirm_design", experiment=name)

    assert result["ok"] is False and "Fix the errors" in result["error"] and result["issues"]
    assert client.forms == []


def test_a_confirmed_design_changes_only_when_the_user_asks(client, tmp_path, spec_data_ko):
    client.start(elicitation={})
    name = designed(client, spec_data_ko)
    client.answers = [{"action": "accept", "content": {"confirm": True}}]
    client.call("confirm_design", experiment=name)
    assert "confirmed it already" in client.call("confirm_design", experiment=name)["note"]

    refused = client.call("update_experiment", experiment=name, title="다른 제목")
    assert "this design is confirmed" in refused["refused"]
    assert saved(tmp_path, name).status == "designed"

    asked = ["제목을 새 버튼으로 바꿔 줘"]
    client.call("update_experiment", experiment=name, title="새 버튼", user_messages=asked)
    spec = saved(tmp_path, name)
    assert (spec.title, spec.status, spec.confirmed_at) == ("새 버튼", "draft", None)


def test_while_the_user_is_asked(client, tmp_path, spec_data_ko):
    """Other messages are answered or wait, a changed design is not confirmed, and a call
    the client gives up confirms nothing."""
    client.start(elicitation={})
    name = designed(client, spec_data_ko)
    path = tmp_path / "experiments" / name / "spec.json"
    yes = {"action": "accept", "content": {"confirm": True}}

    def asking(call_id) -> dict:
        params = {"name": "confirm_design", "arguments": {"experiment": name}}
        client.send(id=call_id, method="tools/call", params=params)
        return client.receive()

    form = asking("one")
    client.send(id="later", method="tools/list")
    client.send(id="now", method="ping")
    assert client.receive()["id"] == "now"
    data = json.loads(path.read_text(encoding="utf-8")) | {"title": "화면에서 바꾼 제목"}
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    client.send(id=form["id"], result=yes)
    answer = client.receive()
    assert answer["id"] == "one" and "changed while" in answer["result"]["content"][0]["text"]
    assert client.receive()["id"] == "later"

    form = asking("two")
    client.send(method="notifications/cancelled", params={"requestId": "two"})
    client.send(id=form["id"], result=yes)  # too late
    assert client.request("ping")["result"] == {}
    assert saved(tmp_path, name).status == "draft"


# --- Continuing and reading --------------------------------------------------------------------


def test_opening_a_design_and_reading_its_report(client, tmp_path):
    client.start()
    folder = tmp_path / "experiments" / "trial"
    shutil.copytree(TRIAL, folder)
    draft = client.call("start_design", request=REQUEST, title="가입", slug="signup")["experiment"]

    listed = client.call("list_experiments")["experiments"]
    assert [(e["id"], e["status"], e["report"]) for e in listed] == [
        (draft, "draft", False),
        ("trial", "designed", False),
    ]
    opened = client.call("open_design", experiment=draft)
    assert opened["design"]["title"] == "가입" and opened["issues"]
    assert opened["conversation"][0]["content"].endswith(REQUEST)
    assert "user_messages" in opened["guide"] and "feasibility" in opened["guide"]
    assert "expcopilot analyze" in client.call("read_report", experiment="trial")["refused"]

    report = next((TRIAL / "output").rglob("report.md"))
    shutil.copy(report, folder / "report.md")
    read = client.call("read_report", experiment="trial")
    assert read["report"] == report.read_text(encoding="utf-8")
    assert "never weaken, strengthen or overrule" in read["rules"]
    first_users = next(TRIAL.joinpath("data").glob("*.csv")).read_text("utf-8").splitlines()[1:50]
    assert not any(row.split(",")[0] in read["report"] for row in first_users)


def test_a_folder_that_cannot_be_written(client, tmp_path):
    client.start()
    (tmp_path / "experiments").write_text("a file", encoding="utf-8")

    refused = client.call("start_design", request=REQUEST, title="가입", slug="signup")

    assert "Cannot save to" in refused["refused"]
    assert "Use 3-40" in client.call("start_design", request="a", title="b", slug="가")["refused"]
    assert "empty" in client.call("start_design", request=" ", title="b", slug="abc")["refused"]


def test_a_failing_tool_does_not_end_the_server(client, monkeypatch, capsys):
    client.start()
    monkeypatch.setattr(cli_mcp.cli_ui_experiments, "listed", lambda out, lang: 1 / 0)

    assert "ZeroDivisionError" in client.call("list_experiments")["refused"]
    assert client.request("ping")["result"] == {}


def test_the_real_process_speaks_utf8_and_ends_with_its_input(tmp_path):
    """Only messages on standard output, whatever the console's encoding is."""
    env = os.environ | {"PYTHONIOENCODING": "cp949", "EXPCOPILOT_LANG": "ko"}
    env.pop("PYTHONUTF8", None)
    process = subprocess.Popen(
        [sys.executable, "-c", "from experiment_copilot.cli import app; app()", "mcp"],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    client = Client(process.stdin, process.stdout)
    assert "start_design" in client.start(elicitation={})["instructions"]
    name = client.call("start_design", request=REQUEST, title="가입 — 버튼", slug="signup-cta")[
        "experiment"
    ]
    assert client.call("list_experiments")["experiments"][0]["title"] == "가입 — 버튼"

    rest, errors = process.communicate(timeout=20)

    assert (process.returncode, rest, errors) == (0, b"", b"")
    assert saved(tmp_path, name).request == REQUEST
