"""End-to-end tests for `expcopilot design` with a fake LLM (docs/IMPLEMENTATION_PLAN.md §4.2).

The request is in Korean, so the terminal output and the files are in Korean (D-41).
"""

import json
import re

from fakes import FakeLLMClient, call, calls, text, unsourced
from typer.testing import CliRunner

from experiment_copilot import cli, cli_design_files, config, design
from experiment_copilot.agent.client import LLMError, MissingApiKeyError
from experiment_copilot.cli import app
from experiment_copilot.models import ExperimentSpec

runner = CliRunner()
# Typer and Rich may color output on CI, so text is compared with ANSI styles removed.
ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")
REQUEST = "회원가입 버튼 디자인을 바꾸면 가입 전환율이 오를까?"
NUMBERS = "지금 가입 전환율은 10% 정도고, 하루 2,000명쯤이야. 상대 10% 개선을 보고 싶어."


def use_fake(monkeypatch, replies):
    fake = FakeLLMClient(replies)
    monkeypatch.setattr(cli, "_llm_client", lambda model: fake)
    return fake


def run(*args, input=None):
    result = runner.invoke(app, ["design", *args], input=input, env={"COLUMNS": "200"})
    return result, ANSI_ESCAPE.sub("", result.output)


def signup_replies(spec_data):
    return [
        calls(
            (
                "update_experiment",
                {
                    "title": "Signup button redesign",
                    "slug": "signup-cta",
                    "hypothesis": spec_data["hypothesis"],
                    "variants": spec_data["variants"],
                },
            ),
            ("set_metrics", {"metrics": unsourced(spec_data["metrics"])}),
        ),
        text("현재 전환율, 하루 신규 방문자 수, 개선 폭을 알려 주세요."),
        call(
            "record_inputs",
            items=[
                {"field": "baseline_rate", "value": 0.10, "evidence": "가입 전환율은 10% 정도고"},
                {"field": "daily_eligible_users", "value": 2000, "evidence": "하루 2,000명쯤이야"},
                {"field": "mde", "value": 0.10, "evidence": "상대 10% 개선"},
                {"field": "mde_type", "value": "relative", "evidence": "상대 10% 개선"},
            ],
        ),
        call("finalize_design"),
    ]


def test_design_from_request_to_confirmed_files(tmp_path, monkeypatch, spec_data):
    use_fake(monkeypatch, signup_replies(spec_data))

    result, out = run(REQUEST, "--out", str(tmp_path), input=f"{NUMBERS}\ny\n")

    assert result.exit_code == 0, out
    folder = next(tmp_path.glob("*-signup-cta"))
    spec = ExperimentSpec.model_validate_json((folder / "spec.json").read_text(encoding="utf-8"))
    assert spec.status == "designed"
    assert spec.plan.n_control == 14749
    assert spec.request == REQUEST
    design_md = (folder / "design.md").read_text(encoding="utf-8")
    assert "| 상태 | 확정 |" in design_md
    assert "Copilot > 현재 전환율" in out
    assert "이 설계를 확정할까요?" in out
    assert "확정했습니다." in out


def test_the_conversation_is_recorded_in_order(tmp_path, monkeypatch, spec_data):
    use_fake(monkeypatch, signup_replies(spec_data))

    result, out = run(REQUEST, "--out", str(tmp_path), input=f"{NUMBERS}\ny\n")

    assert result.exit_code == 0, out
    folder = next(tmp_path.glob("*-signup-cta"))
    record = (folder / "conversation.md").read_text(encoding="utf-8")
    assert record.startswith(f"# 설계 대화: {folder.name}\n\n## ")
    expected = [
        f"**나:** {REQUEST}",
        "**Copilot:** 현재 전환율, 하루 신규 방문자 수, 개선 폭을 알려 주세요.",
        f"**나:** {NUMBERS}",
        "*이 설계를 확정할까요?* 예",
        "*종료: 확정.*",
    ]
    positions = [record.index(entry) for entry in expected]
    assert positions == sorted(positions)


def test_declining_at_the_prompt_keeps_a_draft_with_design_md(tmp_path, monkeypatch, spec_data):
    use_fake(monkeypatch, [*signup_replies(spec_data), text("무엇을 바꿀까요?")])

    result, out = run(
        REQUEST, "--out", str(tmp_path), input=f"{NUMBERS}\nn\n표본이 너무 커\n/quit\n"
    )

    assert result.exit_code == 0, out
    folder = next(tmp_path.glob("*-signup-cta"))
    spec = ExperimentSpec.model_validate_json((folder / "spec.json").read_text(encoding="utf-8"))
    assert spec.status == "draft"
    assert "| 상태 | 초안 |" in (folder / "design.md").read_text(encoding="utf-8")
    assert "이어서 하려면: expcopilot design --spec" in out
    record = (folder / "conversation.md").read_text(encoding="utf-8")
    assert "*이 설계를 확정할까요?* 아니요. 표본이 너무 커\n" in record
    assert record.endswith("*종료: 나감.*\n")


def test_input_ending_at_the_confirm_prompt_keeps_the_draft(tmp_path, monkeypatch, spec_data):
    use_fake(monkeypatch, signup_replies(spec_data))

    result, out = run(REQUEST, "--out", str(tmp_path), input=f"{NUMBERS}\n")

    assert result.exit_code == 0, out
    assert "멈췄습니다." in out
    assert "이어서 하려면: expcopilot design --spec" in out
    spec_json = next(tmp_path.glob("*-signup-cta/spec.json")).read_text(encoding="utf-8")
    assert ExperimentSpec.model_validate_json(spec_json).status == "draft"


def test_a_draft_from_design_is_confirmed_with_validate(tmp_path, monkeypatch, spec_data):
    use_fake(monkeypatch, [*signup_replies(spec_data)[:3], text("확정할 준비가 됐습니다.")])
    result, out = run(REQUEST, "--out", str(tmp_path), input=f"{NUMBERS}\n/quit\n")
    assert result.exit_code == 0, out
    path = next(tmp_path.glob("*-signup-cta/spec.json"))

    result = runner.invoke(app, ["validate", str(path), "--confirm", "--yes"])

    assert result.exit_code == 0, result.output
    spec = ExperimentSpec.model_validate_json(path.read_text(encoding="utf-8"))
    assert spec.status == "designed"
    assert spec.inputs.daily_eligible_users.evidence == "하루 2,000명쯤이야"
    assert "| 상태 | 확정 |" in path.with_name("design.md").read_text(encoding="utf-8")


def test_an_empty_request_is_an_input_error(tmp_path, monkeypatch):
    use_fake(monkeypatch, [])

    result, out = run("--out", str(tmp_path), input="\n")

    assert result.exit_code == 1
    assert "Describe what you want to test" in out
    assert list(tmp_path.iterdir()) == []


def test_missing_api_key_explains_what_still_works_and_writes_nothing(tmp_path, monkeypatch):
    def no_key(model):
        raise MissingApiKeyError("OPENAI_API_KEY is not set.")

    monkeypatch.setattr(cli, "_llm_client", no_key)

    result, out = run(REQUEST, "--out", str(tmp_path))

    assert result.exit_code == 1
    assert "OPENAI_API_KEY가 설정되어 있지 않아" in out
    assert "expcopilot sample-size" in out
    assert list(tmp_path.iterdir()) == []


def test_quitting_before_any_change_saves_nothing(tmp_path, monkeypatch):
    use_fake(monkeypatch, [text("무엇을 실험하고 싶으세요?")])

    result, out = run(REQUEST, "--out", str(tmp_path), input="/quit\n")

    assert result.exit_code == 0, out
    assert "저장한 것은 없습니다." in out
    assert list(tmp_path.iterdir()) == []


def test_an_llm_error_exits_1_and_says_how_to_continue(tmp_path, monkeypatch, spec_data):
    fake = use_fake(monkeypatch, signup_replies(spec_data)[:1])
    original = fake.complete

    def complete(messages, tools=None, tool_choice=None):
        if not fake.replies:
            raise LLMError(
                "Could not reach the OpenAI API. Check your network and OPENAI_BASE_URL."
            )
        return original(messages, tools, tool_choice)

    fake.complete = complete

    result, out = run(REQUEST, "--out", str(tmp_path))

    assert result.exit_code == 1
    assert "OpenAI API에 연결할 수 없습니다." in out
    assert "expcopilot design --spec" in out
    record = next(tmp_path.glob("*-signup-cta/conversation.md")).read_text(encoding="utf-8")
    assert f"**나:** {REQUEST}" in record
    assert record.endswith(
        "*종료: 오류. OpenAI API에 연결할 수 없습니다. 네트워크와 OPENAI_BASE_URL을 확인하세요.*\n"
    )


def test_resuming_with_spec_saves_to_the_same_file(tmp_path, monkeypatch, spec_data):
    path = tmp_path / "my-experiment" / "spec.json"
    path.parent.mkdir()
    path.write_text(json.dumps(spec_data, ensure_ascii=False), encoding="utf-8")
    use_fake(monkeypatch, [call("update_experiment", title="Renamed"), text("바꿨어요.")])

    result, out = run("제목을 바꿔줘", "--spec", str(path), input="/quit\n")

    assert result.exit_code == 0, out
    saved = ExperimentSpec.model_validate_json(path.read_text(encoding="utf-8"))
    assert saved.title == "Renamed"
    assert (path.parent / "design.md").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["my-experiment"]
    record = (path.parent / "conversation.md").read_text(encoding="utf-8")
    assert "**You:** 제목을 바꿔줘\n" in record
    assert "**Copilot:** 바꿨어요.\n" in record


def test_each_continued_run_is_added_to_the_same_record(tmp_path, monkeypatch, spec_data):
    path = tmp_path / "my-experiment" / "spec.json"
    path.parent.mkdir()
    path.write_text(json.dumps(spec_data, ensure_ascii=False), encoding="utf-8")

    for message in ("첫 번째", "두 번째"):
        use_fake(monkeypatch, [text(f"{message} 답")])
        run(message, "--spec", str(path), input="/quit\n")

    record = (path.parent / "conversation.md").read_text(encoding="utf-8")
    assert record.count("# Design conversation: my-experiment\n") == 1
    assert record.count("\n## ") == 2
    assert record.index("**Copilot:** 첫 번째 답") < record.index("**You:** 두 번째")


def test_an_existing_folder_gets_a_suffix(tmp_path, monkeypatch, spec_data):
    for _ in range(2):  # the same slug twice
        use_fake(monkeypatch, [*signup_replies(spec_data)[:1], text("q")])
        result, out = run(REQUEST, "--out", str(tmp_path), input="/quit\n")

    assert result.exit_code == 0, out
    names = sorted(p.name for p in tmp_path.iterdir())
    assert len(names) == 2 and names[1] == f"{names[0]}-2"
    spec = ExperimentSpec.model_validate_json(
        (tmp_path / names[1] / "spec.json").read_text(encoding="utf-8")
    )
    assert spec.id == names[1]


SHOWN = "*확정 전에 보여 준 설계:*"


def shown_designs(record: str) -> list[str]:
    """The text blocks recorded under the confirmation label, in order."""
    parts = record.split(f"{SHOWN}\n\n```text\n")[1:]
    return [part.split("\n```\n")[0] for part in parts]


def test_the_record_keeps_the_design_shown_for_confirmation(tmp_path, monkeypatch, spec_data):
    """D-37: what the user agreed to is in the record even when the model wrote no summary."""
    use_fake(monkeypatch, signup_replies(spec_data))

    result, out = run(REQUEST, "--out", str(tmp_path), input=f"{NUMBERS}\ny\n")

    assert result.exit_code == 0, out
    record = next(tmp_path.glob("*-signup-cta/conversation.md")).read_text(encoding="utf-8")
    [block] = shown_designs(record)
    assert "배정 단위: 사용자" in block, record
    assert "14,749" in block  # the plan
    assert "설계 입력값" in block  # with where each input came from
    assert "종료 기준:" in block
    assert record.index(SHOWN) < record.index("*이 설계를 확정할까요?* 예")


def test_each_confirmation_screen_is_recorded_before_its_answer(tmp_path, monkeypatch, spec_data):
    use_fake(monkeypatch, [*signup_replies(spec_data), text("무엇을 바꿀까요?")])

    result, out = run(
        REQUEST, "--out", str(tmp_path), input=f"{NUMBERS}\nn\n표본이 너무 커\n/quit\n"
    )

    assert result.exit_code == 0, out
    record = next(tmp_path.glob("*-signup-cta/conversation.md")).read_text(encoding="utf-8")
    assert len(shown_designs(record)) == 1
    assert record.index(SHOWN) < record.index("*이 설계를 확정할까요?* 아니요. 표본이 너무 커")


def test_the_recorded_screen_does_not_depend_on_the_terminal_width(monkeypatch, spec_data_ko):
    spec = design.recompute(ExperimentSpec.model_validate(spec_data_ko))
    screens = []
    for columns in ("40", "250"):
        monkeypatch.setenv("COLUMNS", columns)
        screens.append(cli_design_files.confirmation_screen(spec))

    assert screens[0] == screens[1]
    assert max(len(line) for line in screens[0].splitlines()) <= config.TRANSCRIPT_WIDTH


def test_the_plan_computed_by_code_is_shown_and_recorded(tmp_path, monkeypatch, spec_data):
    """D-45: the numbers come from the code, not from the model's message."""
    use_fake(monkeypatch, signup_replies(spec_data))

    result, out = run(REQUEST, "--out", str(tmp_path), input=f"{NUMBERS}\ny\n")

    assert result.exit_code == 0, out
    assert "코드 계산: 표본 크기와 기간" in out
    record = next(tmp_path.glob("*-signup-cta/conversation.md")).read_text(encoding="utf-8")
    assert "*코드 계산: 표본 크기와 기간*\n\n| 항목 | 값 |\n|---|---|\n" in record
    assert "| 대조군 | 14,749명 |" in record
    assert record.index("| 대조군 | 14,749명 |") < record.index(SHOWN)


def test_pausing_shows_what_is_missing_and_how_to_continue(tmp_path, monkeypatch, spec_data):
    """D-47: the model asks, the user agrees, and the code sums up what is still open."""
    replies = [signup_replies(spec_data)[0], text("기준 전환율을 알아 오실 수 있나요?")]
    use_fake(monkeypatch, [*replies, call("pause_design", user_agreed="여기서 멈추자")])

    result, out = run(REQUEST, "--out", str(tmp_path), input="알아보고 다시 올게. 여기서 멈추자\n")

    assert result.exit_code == 0, out
    flat = " ".join(out.split())
    assert "여기서 멈췄습니다. 지금까지의 설계:" in flat
    assert "없는 입력값: 기준 전환율, MDE, MDE 유형(상대·절대), 신규 대상 수(하루·주·월)" in flat
    assert "이어서 하려면: expcopilot design --spec" in flat
    record = next(tmp_path.glob("*-signup-cta/conversation.md")).read_text(encoding="utf-8")
    assert "*여기서 멈췄습니다. 지금까지의 설계:*\n\n```text\n" in record
    assert record.endswith("*종료: 멈춤.*\n")


def test_the_recorded_screen_keeps_every_character_of_long_korean_messages(spec_data_ko):
    """Rich's default overflow put "…" in place of a character in the D019 message."""
    spec_data_ko["inputs"]["baseline_rate"] = {
        "value": 0.5,
        "source": "assumed",
        "evidence": "50%로 가정",
    }
    spec = design.recompute(ExperimentSpec.model_validate(spec_data_ko))

    screen = cli_design_files.confirmation_screen(spec)

    assert "D019" in screen
    assert "…" not in screen
