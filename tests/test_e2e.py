"""The whole path with a fake LLM: design -> validate -> analyze (§9.1 E2E, W4-1).

The signup scenario from PROJECT_OVERVIEW.md: a conversation produces a confirmed design,
`validate` reads it back, and `analyze` turns a results CSV and the four answers into
analysis.json and report.md, with a checked AI interpretation. The conversation is in
Korean, so every file and the terminal output are in Korean (D-41).
"""

import json
import re

from csvdata import SCENARIO_B, results_csv
from fakes import FakeLLMClient, call, calls, text, unsourced
from typer.testing import CliRunner

from experiment_copilot import cli
from experiment_copilot.cli import app
from experiment_copilot.decision import DECISION_LABELS
from experiment_copilot.text import tr

runner = CliRunner()
ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")
REQUEST = "회원가입 버튼 디자인을 바꾸면 가입 전환율이 오를까?"
NUMBERS = (
    "지금 가입 전환율은 10% 정도고, 하루 2,000명쯤이야. 상대 10% 개선을 보고 싶어. "
    "배정은 제품 DB의 실험 배정 테이블에 남고, 가입은 signup_completed 이벤트, 오류는 "
    "signup_error 이벤트로 기록돼."
)


def invoke(*args, input=None):
    result = runner.invoke(app, [str(a) for a in args], input=input, env={"COLUMNS": "200"})
    return result, ANSI_ESCAPE.sub("", result.output)


def design_replies(spec_data):
    return [
        calls(
            (
                "update_experiment",
                {
                    "title": spec_data["title"],
                    "slug": "signup-cta",
                    "context": spec_data["context"],
                    "hypothesis": spec_data["hypothesis"],
                    "variants": spec_data["variants"],
                    "measurement_window": spec_data["measurement_window"],
                },
            ),
            ("set_metrics", {"metrics": unsourced(spec_data["metrics"])}),
        ),
        text("현재 전환율, 하루 신규 방문자 수, 개선 폭과 데이터가 기록되는 곳을 알려 주세요."),
        calls(
            (
                "record_inputs",
                {
                    "items": [
                        {
                            "field": "baseline_rate",
                            "value": 0.10,
                            "evidence": "가입 전환율은 10% 정도고",
                        },
                        {
                            "field": "daily_eligible_users",
                            "value": 2000,
                            "evidence": "하루 2,000명쯤이야",
                        },
                        {"field": "mde", "value": 0.10, "evidence": "상대 10% 개선"},
                        {"field": "mde_type", "value": "relative", "evidence": "상대 10% 개선"},
                    ]
                },
            ),
            ("update_experiment", {"assignment_source": spec_data["assignment_source"]}),
            ("set_metrics", {"metrics": spec_data["metrics"]}),
        ),
        call("finalize_design"),
    ]


INTERPRETATION = call(
    "write_interpretation",
    decision_echo="LAUNCH_CANDIDATE",
    validity_echo="valid",
    summary="새 버튼에서 가입이 늘었다는 근거가 있습니다. 출시 여부는 직접 결정하세요.",
    interpretation="주 지표는 개선되었고, 오류 지표는 뚜렷하게 나빠지지 않았지만 "
    "안전하다는 뜻은 아닙니다.",
    limitations=["새 디자인에 대한 일시적 반응일 수 있습니다."],
    next_actions=["출시한다면 오류 지표를 계속 지켜보세요."],
)


def test_signup_scenario_from_conversation_to_report(tmp_path, monkeypatch, spec_data_ko):
    replies = design_replies(spec_data_ko)
    clients = iter([FakeLLMClient(replies), FakeLLMClient([INTERPRETATION])])
    monkeypatch.setattr(cli, "_llm_client", lambda model: next(clients))
    out = tmp_path / "experiments"

    designed, design_out = invoke("design", REQUEST, "--out", out, input=f"{NUMBERS}\ny\n")
    assert designed.exit_code == 0, design_out
    folder = next(out.glob("*-signup-cta"))
    spec_path = folder / "spec.json"
    assert json.loads(spec_path.read_text(encoding="utf-8"))["status"] == "designed"
    written = {p.name for p in folder.iterdir()}
    assert written == {"spec.json", "design.md", "conversation.md", "conversation.jsonl"}  # D-70

    validated, validate_out = invoke("validate", spec_path)
    assert validated.exit_code == 0, validate_out
    # The fixture's guardrail has no acceptable worsening (D-63).
    assert re.findall(r"\bD\d{3}\b", validate_out) == ["D028"]

    data = results_csv(tmp_path / "results.csv", SCENARIO_B)
    analyzed, analyze_out = invoke("analyze", data, "--spec", spec_path, input="y\ny\ny\ny\n")
    assert analyzed.exit_code == 0, analyze_out
    assert f"의사결정 가이드: {tr('ko', DECISION_LABELS['LAUNCH_CANDIDATE'])}" in analyze_out

    analysis = json.loads((folder / "analysis.json").read_text(encoding="utf-8"))
    report_md = (folder / "report.md").read_text(encoding="utf-8")
    assert analysis["spec_id"] == folder.name
    assert analysis["planned"] == {"n_control": 14749, "n_treatment": 14749}
    assert analysis["decision"]["code"] == "LAUNCH_CANDIDATE"
    assert analysis["interpretation"]["model"] == "fake-model"
    assert report_md.startswith("# 분석 리포트: 회원가입 버튼 개편\n")
    assert "## AI 해석 (검토 필요)" in report_md
    assert analysis["decision"]["reasons"][0] == "Primary 지표가 유의하게 개선됐습니다."
    design_md = (folder / "design.md").read_text(encoding="utf-8")
    assert design_md.startswith("# 실험 설계서: 회원가입 버튼 개편\n")
    assert '"가입 전환율은 10% 정도고"' in design_md


def test_without_any_llm_the_hand_written_path_still_works(tmp_path, spec_data):
    """No API key at all: a hand-written spec, validate --confirm, analyze --no-llm."""
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(spec_data, ensure_ascii=False), encoding="utf-8")
    data = results_csv(tmp_path / "results.csv", SCENARIO_B)

    confirmed, confirm_out = invoke("validate", spec_path, "--confirm", "--yes")
    analyzed, analyze_out = invoke(
        "analyze", data, "--spec", spec_path, "--no-llm", input="y\ny\ny\ny\n"
    )

    assert (confirmed.exit_code, analyzed.exit_code) == (0, 0), confirm_out + analyze_out
    analysis = json.loads((tmp_path / "analysis.json").read_text(encoding="utf-8"))
    assert analysis["decision"]["code"] == "LAUNCH_CANDIDATE"
    assert analysis["interpretation"] is None
    assert {p.name for p in tmp_path.iterdir()} >= {"design.md", "analysis.json", "report.md"}
