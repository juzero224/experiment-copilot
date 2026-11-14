"""Continuing a design with its earlier conversation (docs/IMPLEMENTATION_PLAN.md §5.1,
§5.3, §4.5, D-70), with a fake LLM."""

import json
import threading

import pytest
from fakes import call, text
from test_cli_design import NUMBERS, REQUEST, run, signup_replies, use_fake
from test_cli_ui import request, start, wait

from experiment_copilot import config, conversation_log
from experiment_copilot.agent import design_agent
from experiment_copilot.cli_ui import LocalServer
from experiment_copilot.models import ExperimentSpec

START = {"type": "start", "at": "2026-11-14T08:46:00.123456+00:00"}
RECORD = (
    "# 설계 대화: my-experiment\n\n## 2026-11-07 08:16 UTC\n\n**나:** 하루 3,000명쯤이야\n\n"
    "*종료: 그만둠.*\n"
)


@pytest.fixture
def screen(tmp_path, monkeypatch):
    """A running Korean screen over tmp_path/experiments: (base url, out folder)."""
    monkeypatch.setattr(config, "UI_POLL_SECONDS", 5)
    out = tmp_path / "experiments"
    server = LocalServer(0, out, None, "ko")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", out
    server.shutdown()
    server.server_close()


def logged(folder):
    lines = (folder / "conversation.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def write_log(folder, *events):
    folder.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(e, ensure_ascii=False) + "\n" for e in events]
    (folder / "conversation.jsonl").write_text("".join(lines), encoding="utf-8")


def saved_spec(folder, data):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "spec.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def test_the_log_keeps_the_conversation_the_record_shows(tmp_path, monkeypatch, spec_data):
    use_fake(monkeypatch, signup_replies(spec_data))

    result, out = run(REQUEST, "--out", str(tmp_path), input=f"{NUMBERS}\ny\n")

    assert result.exit_code == 0, out
    events = logged(next(tmp_path.glob("*-signup-cta")))
    assert [e["type"] for e in events] == [
        "start",
        "user",
        "copilot",
        "user",
        "table",
        "confirm",
        "answer",
        "ended",
    ]
    assert [events[1]["text"], events[3]["text"]] == [REQUEST, NUMBERS]
    assert events[2]["text"] == "현재 전환율, 하루 신규 방문자 수, 개선 폭을 알려 주세요."
    assert events[4]["title"] == "코드 계산: 표본 크기와 기간"
    assert events[5]["facts"][-1] == "계획: 대조군 14,749명, 처리군 14,749명, 권장 기간 21일"
    assert (events[6]["confirmed"], events[7]["ending"]) == (True, "confirmed")


def test_earlier_messages_go_to_the_model_in_order_and_the_design_wins(tmp_path):
    folder = tmp_path / "x"
    write_log(
        folder,
        START,
        {"type": "user", "text": "요청"},
        {"type": "copilot", "text": "기준값은요?"},
        {"type": "table", "title": "t", "columns": [], "rows": [], "notes": []},
        {"type": "confirm", "facts": [], "warnings": [], "screen": ""},
        {"type": "answer", "confirmed": False, "reason": "기간을 줄여줘"},
        {"type": "ended", "ending": "quit"},
    )

    earlier = conversation_log.load(folder)

    assert earlier.messages == [
        {"role": "user", "content": "요청"},
        {"role": "assistant", "content": "기준값은요?"},
        {"role": "user", "content": "I am not confirming the design yet. 기간을 줄여줘"},
        {"role": "system", "content": conversation_log.EARLIER_NOTE},
    ]
    assert earlier.said == ["요청", "기간을 줄여줘"]
    assert (earlier.record, earlier.message_count()) == ("", 3)


def test_only_the_most_recent_whole_messages_fit(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RESUME_MAX_CHARS", 10)
    folder = tmp_path / "x"
    write_log(
        folder,
        START,
        {"type": "user", "text": "12345"},
        {"type": "copilot", "text": "abcdef"},
        {"type": "user", "text": "xyz"},
    )

    earlier = conversation_log.load(folder)

    assert [m["content"] for m in earlier.messages] == [
        "abcdef",
        "xyz",
        conversation_log.EARLIER_NOTE,
    ]
    assert earlier.said == ["12345", "xyz"]  # every logged word of the user stays quotable


def test_without_a_log_the_record_is_sent_for_reference_only(tmp_path, monkeypatch):
    folder = tmp_path / "x"
    folder.mkdir()
    (folder / "conversation.md").write_text(RECORD, encoding="utf-8")

    earlier = conversation_log.load(folder)
    monkeypatch.setattr(config, "RESUME_MAX_CHARS", 12)
    short = conversation_log.load(folder)

    assert earlier.record == RECORD and earlier.events == [] and earlier.said == []
    note = conversation_log.RECORD_NOTE.format(record=RECORD)
    assert earlier.messages == [{"role": "system", "content": note}]
    assert earlier.message_count() == 0
    assert short.messages[0]["content"].endswith("\n\n" + RECORD[-12:])


def test_a_log_that_cannot_be_read_leaves_the_record_for_all_of_it(tmp_path):
    folder = tmp_path / "x"
    folder.mkdir()
    (folder / "conversation.md").write_text(RECORD, encoding="utf-8")
    (folder / "conversation.jsonl").write_text('{"type": "user", "text": "a"}\nnot json\n')

    earlier = conversation_log.load(folder)

    assert (earlier.events, earlier.said, earlier.record) == ([], [], RECORD)


def test_runs_from_before_the_log_come_from_the_record(tmp_path):
    """An experiment designed before D-70 and continued since: its first run is only in
    conversation.md, the later one in both."""
    folder = tmp_path / "x"
    later = "\n## 2026-11-14 08:46 UTC\n\n**나:** 이어서\n"
    (folder).mkdir()
    (folder / "conversation.md").write_text(RECORD + later, encoding="utf-8")
    write_log(folder, START, {"type": "user", "text": "이어서"})

    earlier = conversation_log.load(folder)

    before = (RECORD + later)[: (RECORD + later).index("## 2026-11-14")]
    assert earlier.record == before
    assert earlier.messages == [
        {"role": "system", "content": conversation_log.RECORD_NOTE.format(record=before)},
        {"role": "user", "content": "이어서"},
        {"role": "system", "content": conversation_log.EARLIER_NOTE},
    ]
    assert earlier.said == ["이어서"]


def test_nothing_earlier(tmp_path):
    assert conversation_log.load(tmp_path) == conversation_log.Earlier()


def test_design_spec_continues_with_the_earlier_conversation(tmp_path, monkeypatch, spec_data):
    """The model gets the earlier messages, and a number the user said then can be recorded
    quoting it (§5.3)."""
    path = saved_spec(tmp_path / "my-experiment", spec_data)
    write_log(
        path.parent,
        START,
        {"type": "user", "text": REQUEST},
        {"type": "copilot", "text": "하루에 몇 명이 오나요?"},
        {"type": "user", "text": "하루 3,000명쯤이야"},
        {"type": "ended", "ending": "quit"},
    )
    said = {"field": "daily_eligible_users", "value": 3000, "evidence": "하루 3,000명쯤이야"}
    fake = use_fake(monkeypatch, [call("record_inputs", items=[said]), text("기록했어요.")])

    result, out = run("--spec", str(path), input="/quit\n")

    assert result.exit_code == 0, out
    assert "Continuing with the earlier conversation (3 messages)." in out
    assert [m["content"] for m in fake.requests[0]["messages"][2:]] == [
        REQUEST,
        "하루에 몇 명이 오나요?",
        "하루 3,000명쯤이야",
        conversation_log.EARLIER_NOTE,
        design_agent.RESUME_NOTE,
    ]
    spec = ExperimentSpec.model_validate_json(path.read_text(encoding="utf-8"))
    assert spec.inputs.daily_eligible_users.value == 3000
    # This run is added to the log; /quit is kept there but never goes to the model.
    kinds = ["start", "table", "copilot", "user", "ended"]
    assert [e["type"] for e in logged(path.parent)][-5:] == kinds
    again = conversation_log.load(path.parent)
    assert "/quit" not in [m["content"] for m in again.messages] + again.said


def test_words_only_in_the_record_are_not_evidence(tmp_path, monkeypatch, spec_data):
    path = saved_spec(tmp_path / "my-experiment", spec_data)
    (path.parent / "conversation.md").write_text(RECORD, encoding="utf-8")
    said = {"field": "daily_eligible_users", "value": 3000, "evidence": "하루 3,000명쯤이야"}
    fake = use_fake(monkeypatch, [call("record_inputs", items=[said]), text("Say it again?")])

    result, out = run("--spec", str(path), input="/quit\n")

    assert result.exit_code == 0, out
    assert "The record of the earlier conversation is sent for reference." in out
    assert fake.requests[0]["messages"][2]["content"].startswith("The end of the record")
    spec = ExperimentSpec.model_validate_json(path.read_text(encoding="utf-8"))
    assert spec.inputs.daily_eligible_users.value == 2000  # as before


def test_the_screen_draws_the_earlier_conversation_before_the_new_one(
    screen, monkeypatch, spec_data_ko
):
    base, out = screen
    folder = out / "my-experiment"
    saved_spec(folder, spec_data_ko)
    write_log(
        folder,
        START,
        {"type": "user", "text": "요청"},
        {"type": "copilot", "text": "**기준값**은요?"},
        {"type": "confirm", "facts": ["배정 단위: 사용자"], "warnings": [], "screen": "화면"},
        {"type": "answer", "confirmed": True, "reason": ""},
        {"type": "ended", "ending": "confirmed"},
    )
    fake = use_fake(monkeypatch, [text("이어서 무엇을 바꿀까요?")])

    cid = start(base, spec_id="my-experiment")
    events, waiting, after = wait(base, cid)

    assert waiting == "message"
    kinds = ["divider", "user", "copilot", "confirm", "answer", "note", "divider", "copilot"]
    assert [e["type"] for e in events] == kinds
    assert events[0]["text"] == "이전 대화 · 2026-11-14 08:46 UTC"
    assert all(e.get("earlier") for e in events[1:6])
    assert events[2]["html"] == "<p><strong>기준값</strong>은요?</p>"
    assert events[5]["text"] == "종료: 확정."
    assert events[6]["text"] == "여기서 이어서"
    assert "earlier" not in events[7]
    assert fake.requests[0]["messages"][2:4] == [
        {"role": "user", "content": "요청"},
        {"role": "assistant", "content": "**기준값**은요?"},
    ]
    request(f"{base}/api/conversations/{cid}/stop", {})
    wait(base, cid, after)


def test_the_screen_shows_the_record_when_there_is_no_log(screen, monkeypatch, spec_data_ko):
    base, out = screen
    folder = out / "my-experiment"
    saved_spec(folder, spec_data_ko)
    (folder / "conversation.md").write_text(RECORD, encoding="utf-8")
    use_fake(monkeypatch, [text("이어서 무엇을 바꿀까요?")])

    cid = start(base, spec_id="my-experiment")
    events, _, after = wait(base, cid)

    assert [e["type"] for e in events] == ["record", "divider", "copilot"]
    assert "<strong>나:</strong> 하루 3,000명쯤이야" in events[0]["html"]
    request(f"{base}/api/conversations/{cid}/stop", {})
    wait(base, cid, after)
