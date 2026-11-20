"""Tests for design_report.render_design (docs/IMPLEMENTATION_PLAN.md §10.1).

The golden file is the reviewed reference output. After an intended change, regenerate
it with UPDATE_GOLDEN=1, review the diff, and commit it together with the change.
"""

import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from experiment_copilot.checks import (
    UNVERIFIABLE,
    assigned_description,
    data_checks,
    user_questions,
)
from experiment_copilot.design import recompute
from experiment_copilot.design_report import render_design
from experiment_copilot.models import ExperimentSpec
from experiment_copilot.text_ko import KO

GOLDEN = Path(__file__).parent / "golden" / "design_signup.md"
GOLDEN_KO = Path(__file__).parent / "golden" / "design_signup_ko.md"
CONFIRMED = datetime(2026, 10, 24, 11, 30, tzinfo=UTC)
SECTIONS = [
    "# Experiment design: ",
    "## Request",
    "## Context",
    "## Hypothesis",
    "## Variants",
    "- **Randomization unit:**",
    "- **Measurement window:**",
    "## Metrics",
    "## Design inputs",
    "## Sample size and duration",
    "## Stopping rule",
    "## Checks at analysis time",
    "### Checked from the data",
    "### Questions you will be asked",
    "### Not checked by this tool",
    "## Validation",
    "## Risks and how they are handled",
    "## Open questions",
    "## Assumptions",
    "## Reproducibility",
]


def designed_spec(spec_data, korean: bool = False) -> ExperimentSpec:
    spec_data["metrics"].append(
        {
            "name": "page_load_time",
            "role": "guardrail",
            "type": "unsupported",
            "definition": "가입 페이지 로딩 시간" if korean else "Signup page load time",
            "desired_direction": "decrease",
            "note": "연속형 지표" if korean else "continuous metric",
        }
    )
    spec_data["open_questions"] = [
        "모바일 앱도 같은 가입 페이지를 쓰나요?"
        if korean
        else "Does the mobile app share the signup page?"
    ]
    spec = recompute(ExperimentSpec.model_validate(spec_data))
    # Pin the tool version so the golden file does not change on every release.
    plan = spec.plan.model_copy(update={"computed_with": "experiment-copilot TEST"})
    return spec.model_copy(update={"plan": plan, "status": "designed", "confirmed_at": CONFIRMED})


def test_matches_the_reviewed_golden_file(spec_data):
    rendered = render_design(designed_spec(spec_data))

    if os.environ.get("UPDATE_GOLDEN") == "1":
        GOLDEN.parent.mkdir(exist_ok=True)
        GOLDEN.write_text(rendered, encoding="utf-8", newline="\n")
        pytest.skip("golden file updated; review the diff before committing")
    assert rendered == GOLDEN.read_text(encoding="utf-8")


def test_has_every_section_in_order(spec_data):
    rendered = render_design(designed_spec(spec_data))

    positions = [rendered.index(section) for section in SECTIONS]
    assert positions == sorted(positions)


def test_lists_every_analysis_check(spec_data):
    rendered = render_design(designed_spec(spec_data))

    checks = [*data_checks(), *user_questions(21)[1:], *UNVERIFIABLE]
    for code, text in checks:
        assert f"**{code}** {text}" in rendered
    # The period from the dates when there are any, U01 only otherwise (D-72).
    u01 = user_questions(21)[0][1]
    assert f"**U01** (Only when V04 cannot check the dates) {u01}" in rendered
    v04 = assigned_description(21)
    assert f"**V04** (Only when every row has a date in assigned_at) {v04}" in rendered


def test_draft_with_errors_explains_what_is_missing(spec_data):
    del spec_data["inputs"]["baseline_rate"]

    rendered = render_design(recompute(ExperimentSpec.model_validate(spec_data)))

    assert "| Status | draft |" in rendered
    assert "| Confirmed at | not confirmed |" in rendered
    assert "Not computed yet: fix the errors under Validation first." in rendered
    assert "| D004 | error | Missing input: baseline_rate. |" in rendered
    assert "| Baseline rate | - | not given |" in rendered
    assert "at least 7 days, in whole weeks" in rendered  # U01 falls back to the minimum


def test_without_daily_users_the_duration_is_marked_not_estimated(spec_data):
    del spec_data["inputs"]["daily_eligible_users"]

    rendered = render_design(recompute(ExperimentSpec.model_validate(spec_data)))

    assert "| Required duration | - |" in rendered
    assert "not estimated (new eligible units missing)" in rendered


def test_user_text_cannot_break_a_table(spec_data):
    spec_data["variants"][0]["description"] = "Old | grey\nbutton"

    rendered = render_design(recompute(ExperimentSpec.model_validate(spec_data)))

    assert "| `A` | control | Old \\| grey button |" in rendered


def test_a_named_unit_is_used_for_counts_and_questions(spec_data):
    """D-38: an experiment on customer accounts counts accounts, not users."""
    spec_data |= {
        "randomization_unit": "고객사",
        "risks": ["입점 담당자가 대조군에도 전화할 수 있음: 대조군 목록을 주지 않는다"],
    }

    rendered = render_design(recompute(ExperimentSpec.model_validate(spec_data)))

    assert "| Control group | 14,749 고객사 |" in rendered
    assert "- **Randomization unit:** 고객사 (" in rendered
    assert "one value per 고객사)?" in rendered
    assert "- 입점 담당자가 대조군에도 전화할 수 있음" in rendered


def test_missing_context_and_window_are_shown_and_warned(spec_data):
    for name in ("context", "measurement_window"):
        spec_data.pop(name)

    rendered = render_design(recompute(ExperimentSpec.model_validate(spec_data)))

    assert "## Context\n\nNot written yet." in rendered
    assert "- **Measurement window:** not written yet" in rendered
    assert "| D016 | warning |" in rendered and "| D017 | warning |" in rendered


def test_the_results_data_section_follows_the_spec(spec_data):
    """D-55: records with where they are kept, the CSV columns, and the totals header."""
    spec_data.pop("assignment_source")
    spec_data["metrics"][0]["column"] = "signed_up"
    spec_data["metrics"][1].pop("data_source")
    spec_data["metrics"].append(
        {
            "name": "revenue",
            "role": "secondary",
            "type": "unsupported",
            "definition": "Revenue per visitor",
            "desired_direction": "increase",
            "data_source": "billing table",
        }
    )

    rendered = render_design(recompute(ExperimentSpec.model_validate(spec_data)))

    section = rendered.split("## Results data to collect")[1].split("## Checks at analysis")[0]
    assert (
        "| Assignment | Each user that enters the experiment (when: First visit to the signup "
        "page): its id and the variant it got (`A`, `B`) | not written yet |"
    ) in section
    assert (
        "| `signup` (primary) | Share of visitors who complete signup | signup_completed" in section
    )
    assert (
        "| `had_error` (guardrail) | Share of visitors who hit an error during signup | not "
        in section
    )
    assert (
        "Revenue per visitor (not analyzed by this tool: check by hand) | billing table |"
        in section
    )
    assert "```csv\nuser_id,variant,signed_up,had_error\n```" in section
    assert "```csv\nvariant,users,signed_up,had_error\n```" in section
    assert "| `signed_up` | 1 if the user counts toward this metric" in section
    assert "revenue" not in section.split("### Results CSV")[1]
    assert "| D020 | warning |" in rendered
    assert (
        "| D021 | warning | Where these metrics are recorded is not written: had_error." in rendered
    )
    assert "- **U05** (Only with an aggregated CSV) Before totaling" in rendered


def test_rendering_is_deterministic(spec_data):
    spec = designed_spec(spec_data)

    assert render_design(spec) == render_design(spec)


# Korean (D-41): a request in Korean gives a Korean design document.
SECTIONS_KO = [
    "# 실험 설계서: ",
    "## 요청",
    "## 상황과 결정",
    "## 가설",
    "## 변형",
    "- **배정 단위:**",
    "- **측정 기간:**",
    "## 지표",
    "## 설계 입력값",
    "## 표본 크기와 기간",
    "## 종료 기준",
    "## 분석 시 확인 항목",
    "### 데이터로 확인하는 항목",
    "### 분석 때 받을 질문",
    "### 이 도구가 확인하지 못하는 항목",
    "## 검증\n",
    "## 위험과 대응",
    "## 미결 질문",
    "## 가정",
    "## 재현 정보",
]


def untranslated(rendered: str) -> list[str]:
    """English template sentences (three words or more) left in a Korean document."""
    return [english for english in KO if len(english.split()) >= 3 and english in rendered]


def test_korean_request_matches_the_reviewed_korean_golden_file(spec_data_ko):
    rendered = render_design(designed_spec(spec_data_ko, korean=True))

    if os.environ.get("UPDATE_GOLDEN") == "1":
        GOLDEN_KO.write_text(rendered, encoding="utf-8", newline="\n")
        pytest.skip("golden file updated; review the diff before committing")
    assert rendered == GOLDEN_KO.read_text(encoding="utf-8")


def test_korean_document_has_every_section_in_order_and_no_english_template(spec_data_ko):
    rendered = render_design(designed_spec(spec_data_ko, korean=True))

    positions = [rendered.index(section) for section in SECTIONS_KO]
    assert positions == sorted(positions)
    assert untranslated(rendered) == []
    assert "| 대조군 | 14,749명 |" in rendered
    assert '| 기준 전환율 | 10.00% | 사용자: "전환율은 10% 정도" |' in rendered


def test_korean_named_unit_is_written_before_the_count(spec_data_ko):
    spec_data_ko["randomization_unit"] = "고객사"

    rendered = render_design(recompute(ExperimentSpec.model_validate(spec_data_ko)))

    assert "| 대조군 | 고객사 14,749 |" in rendered
    assert "- **배정 단위:** 고객사 (" in rendered
    assert "고객사 하나당 값 하나)?" in rendered
    assert "계획 표본(대조군 고객사 14,749, 처리군 고객사 14,749)" in rendered
    assert "마지막으로 들어온 고객사의 측정 기간(같은 방문 안에서 가입 완료)" in rendered


def test_korean_warnings_for_missing_context_and_window(spec_data_ko):
    for name in ("context", "measurement_window"):
        spec_data_ko.pop(name)

    rendered = render_design(recompute(ExperimentSpec.model_validate(spec_data_ko)))

    assert "## 상황과 결정\n\n아직 작성하지 않았습니다." in rendered
    assert "| D016 | 경고 | 이 실험으로 내릴 결정이 적혀 있지 않습니다." in rendered
    assert "배정 후 각 사용자의 결과를 얼마 동안 셀지 적으세요." in rendered


def test_a_monthly_figure_is_shown_with_its_daily_average(spec_data_ko):
    """D-43: what the user said, and the daily average the code worked out."""
    del spec_data_ko["inputs"]["daily_eligible_users"]
    spec_data_ko["inputs"]["monthly_eligible_users"] = {
        "value": 13,
        "source": "user",
        "evidence": "한 달에 13곳",
    }

    rendered = render_design(recompute(ExperimentSpec.model_validate(spec_data_ko)))

    assert '| 한 달 신규 대상 수 | 13 | 사용자: "한 달에 13곳" |' in rendered
    assert "| 하루 평균 신규 대상 수 | 0.43 | 파생값 (13 ÷ 30일) |" in rendered
    assert "하루 신규 대상 수 |" not in rendered.replace("하루 평균 신규 대상 수 |", "")


def test_the_reading_guide_comes_before_the_request(spec_data):
    rendered = render_design(recompute(ExperimentSpec.model_validate(spec_data)))

    assert rendered.index("## How to read this design") < rendered.index("## Request")
    assert "| Design inputs from the user | The user |" in rendered


def test_an_assumed_baseline_is_shown_as_the_users_assumption(spec_data_ko):
    spec_data_ko["inputs"]["baseline_rate"] = {
        "value": 0.30,
        "source": "assumed",
        "evidence": "30% 정도로 가정하자",
    }

    rendered = render_design(recompute(ExperimentSpec.model_validate(spec_data_ko)))

    assert '| 기준 전환율 | 30.00% | 사용자 가정: "30% 정도로 가정하자" |' in rendered
    assert "| D019 | 경고 | 기준 비율은 측정값이 아니라 가정값입니다." in rendered
