"""The terminal in Korean (docs/IMPLEMENTATION_PLAN.md D-41).

Output about an experiment follows the language of its request; output with no
experiment (help, sample-size, errors before a spec is read) follows EXPCOPILOT_LANG.
"""

import json
import os
import re
import subprocess
import sys

import pytest
from csvdata import SCENARIO_B, designed_spec, results_csv
from typer.testing import CliRunner

from experiment_copilot.cli import app
from experiment_copilot.design import recompute
from experiment_copilot.models import ExperimentSpec

runner = CliRunner()
ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")


def invoke(*args, input=None, env=None):
    result = runner.invoke(
        app, [str(a) for a in args], input=input, env={"COLUMNS": "200", **(env or {})}
    )
    return result, ANSI_ESCAPE.sub("", result.output)


@pytest.fixture
def korean_spec(tmp_path, spec_data_ko):
    path = tmp_path / "experiment" / "spec.json"
    path.parent.mkdir()
    path.write_text(json.dumps(spec_data_ko, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.fixture
def confirmed_korean_spec(korean_spec, spec_data_ko):
    korean_spec.write_text(designed_spec(spec_data_ko).model_dump_json(indent=2), encoding="utf-8")
    return korean_spec


def test_validate_shows_a_korean_design_in_korean(korean_spec):
    result, out = invoke("validate", korean_spec, "--confirm", "--yes")

    assert result.exit_code == 0, out
    assert "회원가입 버튼 개편 (20261024-signup-button), 상태: 초안" in out
    assert "결정: 회원가입 버튼을 새 디자인으로 바꿀지" in out
    assert "배정 단위: 사용자" in out
    assert "14,749명" in out and "21일" in out
    assert "종료 기준: 두 그룹이 계획 표본" in out
    # The fixture's guardrail has no acceptable worsening (D-63).
    assert re.findall(r"\bD\d{3}\b", out) == ["D028"]
    assert "설계 입력값" in out and "사용자 (전환율은 10% 정도)" in out
    assert "확정했습니다." in out
    design_md = (korean_spec.parent / "design.md").read_text(encoding="utf-8")
    assert design_md.startswith("# 실험 설계서: 회원가입 버튼 개편\n")


def test_validate_lists_korean_issues(korean_spec, spec_data_ko):
    del spec_data_ko["inputs"]["baseline_rate"]
    korean_spec.write_text(json.dumps(spec_data_ko, ensure_ascii=False), encoding="utf-8")

    result, out = invoke("validate", korean_spec, "--confirm")

    assert result.exit_code == 1
    assert "계획: 아래 오류를 고치기 전에는 계산하지 않습니다." in out
    assert "입력값이 없습니다: baseline_rate." in out
    assert "확정할 수 없습니다." in out


def test_analyze_asks_and_reports_in_korean_and_accepts_korean_answers(
    tmp_path, confirmed_korean_spec
):
    data = results_csv(tmp_path / "results.csv", SCENARIO_B)

    result, out = invoke(
        "analyze", data, "--spec", confirmed_korean_spec, "--no-llm", input="예\n네\ny\n예\n"
    )

    assert result.exit_code == 0, out
    assert "질문마다 y(예), n(아니요), ?(모름)로 답하세요." in out
    assert "U01 실험을 21일 이상, 주 단위로 운영했나요? [y/n/?]" in out
    assert "의사결정 가이드: 출시 검토 후보 — 최종 결정은 사용자" in out
    assert "실험 타당성: 충족" in out
    assert "  - Primary 지표가 유의하게 개선됐습니다." in out
    # Rich wraps long lines (here, ones with long temp paths), so compare without breaks.
    assert "저장했습니다 (수치는 리포트에 있습니다)." in " ".join(out.split())
    analysis = json.loads((confirmed_korean_spec.parent / "analysis.json").read_text("utf-8"))
    assert analysis["decision"]["code"] == "LAUNCH_CANDIDATE"
    assert (
        analysis["validity"]["checks"][0]["message"] == "결과 CSV에 id, variant, 지표 컬럼이 있다."
    )


def test_analyze_explains_a_data_problem_in_korean(tmp_path, confirmed_korean_spec):
    data = results_csv(tmp_path / "results.csv", SCENARIO_B, ("A000001,B,0,0",))

    result, out = invoke("analyze", data, "--spec", confirmed_korean_spec, "--no-llm")

    assert result.exit_code == 0, out
    assert "데이터 품질 검사가 실패해서 아무것도 계산하지 않았고 질문도 하지 않았습니다:" in out
    assert "  Q06 두 그룹에 모두 나온 id가 1개 있습니다." in out
    assert "두 그룹에 모두 있는 id 예시 (여기에만 보이고 저장하지 않음): A000001" in out
    assert "의사결정 가이드: 판단 보류 — 이 결과로 의사결정하지 않는다" in out


def test_analyze_refuses_an_unconfirmed_korean_design_in_korean(tmp_path, korean_spec):
    data = results_csv(tmp_path / "results.csv", SCENARIO_B)

    result, out = invoke("analyze", data, "--spec", korean_spec, "--no-llm")

    assert result.exit_code == 1
    assert "오류: 확정되지 않은 설계입니다:" in out
    assert "(상태: 초안)" in out


def test_without_a_spec_the_language_comes_from_expcopilot_lang(tmp_path):
    korean = {"EXPCOPILOT_LANG": "ko"}

    result, out = invoke(
        "sample-size",
        "--baseline",
        "0.10",
        "--mde-rel",
        "0.10",
        "--daily-users",
        "2000",
        env=korean,
    )
    assert result.exit_code == 0, out
    assert "표본 크기: 양측 두 비율 z-검정, 비합동 분산" in out
    assert "14,749명" in out and "21일" in out and "가정:" in out

    result, out = invoke("sample-size", "--baseline", "0.10", "--table", env=korean)
    assert "MDE 비교: 기준 전환율 10.00%" in out

    result, out = invoke("validate", tmp_path / "missing.json", env=korean)
    assert result.exit_code == 1
    assert "오류: 읽을 수 없습니다:" in out

    result, out = invoke("validate", tmp_path / "missing.json", env={"EXPCOPILOT_LANG": "en"})
    assert "Error: Cannot read" in out


def test_a_korean_spec_ignores_expcopilot_lang(korean_spec):
    result, out = invoke("validate", korean_spec, env={"EXPCOPILOT_LANG": "en"})

    assert "상태: 초안" in out


def test_an_english_spec_ignores_expcopilot_lang(tmp_path, spec_data):
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(spec_data), encoding="utf-8")

    result, out = invoke("validate", path, env={"EXPCOPILOT_LANG": "ko"})

    assert "status: draft" in out


def test_help_is_korean_when_expcopilot_lang_is_ko():
    """Help text is read when the program starts, so this runs a new process."""
    env = {**os.environ, "EXPCOPILOT_LANG": "ko", "COLUMNS": "200", "PYTHONIOENCODING": "utf-8"}
    env.pop("GITHUB_ACTIONS", None)  # Typer colors help on CI
    code = "from experiment_copilot.cli import app; app()"

    shown = subprocess.run(
        [sys.executable, "-c", code, "sample-size", "--help"],
        capture_output=True,
        env=env,
        encoding="utf-8",
        check=False,
    )

    assert shown.returncode == 0, shown.stderr
    out = ANSI_ESCAPE.sub("", shown.stdout)
    assert "기간을 계산합니다." in out  # the command description, which may wrap
    assert "하루에 새로 들어오는 중복 없는 대상 수" in out


def test_a_korean_draft_keeps_korean_after_recompute(spec_data_ko):
    spec = recompute(ExperimentSpec.model_validate(spec_data_ko))

    assert spec.plan.method == "양측 두 비율 z-검정, 비합동 분산"
    assert spec.plan.stopping_rule.startswith(
        "두 그룹이 계획 표본(대조군 14,749명, 처리군 14,749명)"
    )
