"""Tests for analysis_report.render_report (docs/IMPLEMENTATION_PLAN.md §10.2, §10.4, §9.5).

The golden file is the reviewed reference output. After an intended change, regenerate
it with UPDATE_GOLDEN=1, review the diff, and commit it together with the change.
"""

import os
import re
from pathlib import Path

import pytest
from csvdata import ANALYZED_AT, SCENARIO_B, designed_spec, results_csv

from experiment_copilot.analysis import analyze
from experiment_copilot.analysis_models import Interpretation
from experiment_copilot.analysis_report import render_report
from experiment_copilot.checks import UNVERIFIABLE
from experiment_copilot.data import check_quality, load_csv
from experiment_copilot.decision import DECISION_LABELS
from experiment_copilot.report import p_value, rate
from experiment_copilot.stats import min_detectable_rate
from experiment_copilot.text import tr
from experiment_copilot.text_ko import KO

GOLDEN = Path(__file__).parent / "golden" / "report_scenario_b.md"
GOLDEN_KO = Path(__file__).parent / "golden" / "report_scenario_b_ko.md"
YES = {f"U0{i}": "yes" for i in range(1, 5)}
SPEC_PATH = "experiments/20261024-signup-button/spec.json"
COMMAND = f"expcopilot analyze results.csv --spec {SPEC_PATH}"
# The conclusion first, then what it rests on (D-73).
SECTIONS = [
    "# Analysis report: ",
    "## Conclusion",
    "### Next steps",
    "## Experiment",
    "## ",  # results; its heading depends on validity
    "## Experiment validity",
    "### Checked from the data",
    "### Your statements (not verified by the data)",
    "### Not checked by this analysis",
    "## Method and assumptions",
    "## Reproducibility",
]
# Words that would claim more than the analysis shows (§10.4, CLAUDE.md rule 5).
OVERCLAIMS = re.compile(
    r"\bsuccess|\blaunch it\b|\bproven\b|\bproves that\b|\bguarantee|\bis safe\b|"
    r"\bhas no effect\b|\bno effect\.|\bconfirmed\b|\bverified\b(?! by the data)",
    re.IGNORECASE,
)

SCENARIOS = {
    "launch_candidate": (SCENARIO_B, YES, ()),
    "interim": ({"A": (9000, 900, 90), "B": (9000, 1000, 160)}, YES, ()),
    "srm": ({"A": (15371, 1537, 154), "B": (14189, 1576, 145)}, YES, ()),
    "quality_fail": (SCENARIO_B, YES, ("A000001,B,0,0",)),
    "no_input": (SCENARIO_B, {}, ()),
    "do_not_launch": ({"A": (14800, 1480, 148), "B": (14760, 1640, 220)}, YES, ()),
    "no_clear_benefit": ({"A": (14800, 1480, 148), "B": (14760, 1500, 151)}, YES, ()),
    "not_testable": ({"A": (14800, 5, 148), "B": (14760, 8, 151)}, YES, ()),
    "interim_unclear": ({"A": (9000, 900, 90), "B": (9000, 920, 90)}, YES, ()),
}


def report_for(tmp_path, spec_data, name):
    groups, answers, extra = SCENARIOS[name]
    spec = designed_spec(spec_data)
    loaded = load_csv(results_csv(tmp_path / "results.csv", groups, extra))
    result = analyze(spec, loaded, check_quality(loaded, spec), answers, ANALYZED_AT)
    # A stable input path and tool version keep the golden file the same everywhere.
    result = result.model_copy(
        update={
            "input": result.input.model_copy(update={"path": "results.csv"}),
            "tool_version": "TEST",
        }
    )
    return result, render_report(result, spec, spec_path=SPEC_PATH, command=COMMAND)


def test_matches_the_reviewed_golden_file(tmp_path, spec_data):
    _, rendered = report_for(tmp_path, spec_data, "launch_candidate")

    if os.environ.get("UPDATE_GOLDEN") == "1":
        GOLDEN.write_text(rendered, encoding="utf-8", newline="\n")
        pytest.skip("golden file updated; review the diff before committing")
    assert rendered == GOLDEN.read_text(encoding="utf-8")


@pytest.mark.parametrize("name", SCENARIOS)
def test_every_report_has_its_sections_in_order(tmp_path, spec_data, name):
    _, rendered = report_for(tmp_path, spec_data, name)

    position = 0
    for section in SECTIONS:
        position = rendered.index(section, position) + len(section)


@pytest.mark.parametrize("name", SCENARIOS)
def test_reports_never_overclaim(tmp_path, spec_data, name):
    _, rendered = report_for(tmp_path, spec_data, name)

    assert OVERCLAIMS.findall(rendered) == []


@pytest.mark.parametrize("name", SCENARIOS)
def test_unverifiable_items_are_always_listed_as_not_checked(tmp_path, spec_data, name):
    _, rendered = report_for(tmp_path, spec_data, name)

    for code, text in UNVERIFIABLE:
        assert f"- **{code}** {text} Not checked." in rendered


@pytest.mark.parametrize("name", SCENARIOS)
def test_user_statements_are_never_shown_as_checked(tmp_path, spec_data, name):
    _, rendered = report_for(tmp_path, spec_data, name)

    rows = [line for line in rendered.splitlines() if re.match(r"\| U0\d ", line)]
    assert len(rows) == 4
    for row in rows:
        assert row.rsplit("|", 2)[1].strip() in {"yes", "no", "don't know", "not asked"}
        assert not re.search(r"passed|verified|confirmed|checked", row, re.IGNORECASE)


@pytest.mark.parametrize("name", SCENARIOS)
def test_tiny_p_values_read_p_below_not_p_equals_below(tmp_path, spec_data, name):
    _, rendered = report_for(tmp_path, spec_data, name)

    assert "p = <" not in rendered


def test_a_sample_ratio_mismatch_shows_p_below_the_floor(tmp_path, spec_data):
    _, rendered = report_for(tmp_path, spec_data, "srm")

    assert "p < 0.0001 (mismatch)" in rendered


def test_a_named_unit_is_used_in_the_report(tmp_path, spec_data):
    """D-38: an account-level experiment reports accounts and asks about them."""
    spec_data["randomization_unit"] = "고객사"

    _, rendered = report_for(tmp_path, spec_data, "launch_candidate")

    assert "14,749 control and 14,749 treatment 고객사" in rendered
    assert "Group sizes (고객사): `A` 14,800" in rendered
    assert "one value per 고객사)? | yes |" in rendered
    assert "- **Randomization unit:** 고객사" in rendered


@pytest.mark.parametrize(
    ("name", "heading"),
    [
        ("launch_candidate", "## Results\n"),
        ("interim", "## Interim observations (for reference only, not a basis for decisions)"),
        ("srm", "## Unreliable results (for reference only)"),
    ],
)
def test_the_results_heading_follows_validity(tmp_path, spec_data, name, heading):
    _, rendered = report_for(tmp_path, spec_data, name)

    assert heading in rendered


def test_s01_shows_the_guardrail_worst_case_and_what_it_does_not_show(tmp_path, spec_data):
    _, rendered = report_for(tmp_path, spec_data, "launch_candidate")

    assert DECISION_LABELS["LAUNCH_CANDIDATE"] in rendered
    assert "Not significant does not mean safe" in rendered
    assert "| +0.25 pp |" in rendered  # worst case for had_error
    assert "### Check before launch" in rendered


def test_interim_reports_mention_no_launch_and_flag_the_worsening(tmp_path, spec_data):
    result, rendered = report_for(tmp_path, spec_data, "interim")

    assert result.decision.code == "HOLD"
    assert "launch" not in rendered.lower()
    assert "- **Warning: `had_error` got significantly worse in this result.**" in rendered


def test_a_quality_failure_reports_no_numbers(tmp_path, spec_data):
    _, rendered = report_for(tmp_path, spec_data, "quality_fail")

    assert "Not computed: a data quality check failed." in rendered
    assert "| Q06 | No id appears in both groups. 1 id appears in both" in rendered
    assert "A000001" not in rendered
    assert "not computed (a data quality check failed)" in rendered


def test_no_clear_benefit_says_what_the_result_does_not_show(tmp_path, spec_data):
    _, rendered = report_for(tmp_path, spec_data, "no_clear_benefit")

    assert DECISION_LABELS["NO_CLEAR_BENEFIT"] in rendered
    assert "an effect as large as the MDE is unlikely" in rendered


def test_an_untestable_metric_has_no_p_value(tmp_path, spec_data):
    _, rendered = report_for(tmp_path, spec_data, "not_testable")

    row = next(line for line in rendered.splitlines() if line.startswith("| `signup`"))
    assert "not tested (too few conversions or non-conversions)" in row
    assert "| - |" in row


def test_an_interpretation_is_shown_as_needing_review(tmp_path, spec_data):
    result, _ = report_for(tmp_path, spec_data, "launch_candidate")
    note = Interpretation(
        summary="Summary text.",
        interpretation="Interpretation text.",
        limitations=["A limitation."],
        next_actions=["A suggestion."],
        model="fake-model",
    )

    rendered = render_report(
        result.model_copy(update={"interpretation": note}),
        designed_spec(spec_data),
        spec_path=SPEC_PATH,
        command=COMMAND,
    )

    assert "## AI interpretation (review needed)" in rendered
    assert "It cannot change the decision guidance above." in rendered
    assert rendered.index("- A suggestion.") > rendered.index("## Next steps")


def test_reports_without_an_interpretation_leave_the_section_out(tmp_path, spec_data):
    _, rendered = report_for(tmp_path, spec_data, "launch_candidate")

    assert "AI interpretation" not in rendered


@pytest.mark.parametrize(
    ("value", "text"),
    [(0.0018772, "0.0019"), (0.843, "0.84"), (0.0153, "0.015"), (0.00009, "< 0.0001"), (1.0, "1")],
)
def test_p_values_have_two_significant_digits(value, text):
    assert p_value(value) == text


# Korean (D-41): the same rules hold for a report written in Korean.
SECTIONS_KO = [
    "# 분석 리포트: ",
    "## 결론",
    "### 다음 행동",
    "## 실험",
    "## ",
    "## 실험 타당성",
    "### 데이터로 확인하는 항목",
    "### 사용자 진술 (데이터로 검증하지 않음)",
    "### 이 분석이 확인하지 못한 것",
    "## 방법과 가정",
    "## 재현 정보",
]
# Korean wording that would claim more than the analysis shows (§10.4, CLAUDE.md rule 5).
OVERCLAIMS_KO = re.compile(
    r"성공|출시하세요|출시하라|입증|증명됐|증명되었|효과가 없습니다|효과 없음|안전합니다|안전함|"
    r"검증됨|검증했|확인됨"
)


def test_korean_report_matches_the_reviewed_korean_golden_file(tmp_path, spec_data_ko):
    _, rendered = report_for(tmp_path, spec_data_ko, "launch_candidate")

    if os.environ.get("UPDATE_GOLDEN") == "1":
        GOLDEN_KO.write_text(rendered, encoding="utf-8", newline="\n")
        pytest.skip("golden file updated; review the diff before committing")
    assert rendered == GOLDEN_KO.read_text(encoding="utf-8")


@pytest.mark.parametrize("name", SCENARIOS)
def test_korean_reports_keep_the_expression_rules(tmp_path, spec_data_ko, name):
    _, rendered = report_for(tmp_path, spec_data_ko, name)

    position = 0
    for section in SECTIONS_KO:
        position = rendered.index(section, position) + len(section)
    assert OVERCLAIMS_KO.findall(rendered) == []
    assert [k for k in KO if len(k.split()) >= 3 and k in rendered] == []
    for code, item in UNVERIFIABLE:
        assert f"- **{code}** {tr('ko', item)} 확인하지 못함." in rendered
    rows = [line for line in rendered.splitlines() if re.match(r"\| U0\d ", line)]
    assert len(rows) == 4
    for row in rows:
        assert row.rsplit("|", 2)[1].strip() in {"예", "아니요", "모름", "묻지 않음"}
        assert not re.search(r"통과|확인됨|검증됨", row)


def test_korean_interim_report_flags_the_worsening_without_a_launch_word(tmp_path, spec_data_ko):
    result, rendered = report_for(tmp_path, spec_data_ko, "interim")

    assert result.decision.code == "HOLD"
    assert "## 중간 관측 결과 (참고용, 의사결정 근거 아님)" in rendered
    assert "- **경고: 이번 결과에서 `had_error`에 유의한 악화가 나타났습니다.**" in rendered
    assert "출시" not in rendered.split("## 결론")[1].split("## 실험")[0]


def test_korean_numbers_use_percentage_points_and_named_units(tmp_path, spec_data_ko):
    spec_data_ko["randomization_unit"] = "고객사"

    _, rendered = report_for(tmp_path, spec_data_ko, "launch_candidate")

    assert "| +0.25%p |" in rendered  # worst case for had_error
    assert " pp" not in rendered
    assert "대조군 고객사 14,749, 처리군 고객사 14,749; 권장 기간 21일" in rendered
    assert "그룹 크기(고객사): `A` 14,800" in rendered
    assert "고객사 하나당 값 하나)? | 예 |" in rendered


# D-42: where a result on hold points so far, never a decision or a conclusion.
DIRECTION = "### Direction so far (not a conclusion)"
PEEKING = "look significant by chance more often than the significance level"


def direction_section(rendered: str) -> str:
    return rendered.split(DIRECTION)[1].split("\n## ")[0]


@pytest.mark.parametrize("name", ["launch_candidate", "quality_fail", "not_testable"])
def test_no_direction_without_a_testable_primary_on_hold(tmp_path, spec_data, name):
    _, rendered = report_for(tmp_path, spec_data, name)

    assert "Direction so far" not in rendered


def test_an_interim_result_says_where_it_points_and_what_would_settle_it(tmp_path, spec_data):
    result, rendered = report_for(tmp_path, spec_data, "interim")

    assert result.decision.code == "HOLD"
    section = direction_section(rendered)
    assert "points toward improvement (95% CI " in section
    assert "with 61% of the planned sample." in section
    assert PEEKING in section
    assert "keep running to the planned sample; if you cannot, plan a re-run" in section
    conclusion = rendered.split("## Experiment\n")[0]  # the conclusion comes first (D-73)
    assert "### Direction so far (not a conclusion)" in conclusion
    assert "- The primary metric points toward improvement" in conclusion
    assert "conclusion:" not in rendered.lower().replace("(not a conclusion)", "")


def test_an_unclear_interim_result_does_not_read_as_no_effect(tmp_path, spec_data):
    _, rendered = report_for(tmp_path, spec_data, "interim_unclear")

    section = direction_section(rendered)
    assert "cannot tell improvement from harm" in section
    assert "This does not show that the change makes no difference." in section
    assert PEEKING not in section


def test_an_invalid_result_warns_before_its_direction(tmp_path, spec_data):
    _, rendered = report_for(tmp_path, spec_data, "srm")

    items = [line for line in direction_section(rendered).splitlines() if line.startswith("- ")]
    assert items[0].startswith("- This result is invalid (see Experiment validity)")
    assert "points toward improvement" in items[1]
    assert items[2] == "- To decide, fix the cause and run the experiment again."


def test_a_result_with_the_full_sample_but_unknown_answers_skips_the_peeking_note(
    tmp_path, spec_data
):
    _, rendered = report_for(tmp_path, spec_data, "no_input")

    section = direction_section(rendered)
    assert "of the planned sample" in section
    assert PEEKING not in section
    assert "keep running" not in section


def test_korean_direction_so_far(tmp_path, spec_data_ko):
    _, rendered = report_for(tmp_path, spec_data_ko, "interim")

    assert "### 현재까지의 방향 (결론 아님)" in rendered
    assert "Primary 지표는 개선 쪽을 가리킵니다 (95% 신뢰구간 " in rendered
    assert "계획 표본의 61%)." in rendered
    assert "잠정 결론" not in rendered


# D-50: an assumed baseline rate next to what the control group showed.


def assume_baseline(spec_data, rate=0.10, words="10% 정도로 가정"):
    spec_data["inputs"]["baseline_rate"] = {"value": rate, "source": "assumed", "evidence": words}
    return spec_data


def test_an_assumed_baseline_is_compared_with_the_control_rate(tmp_path, spec_data):
    result, rendered = report_for(tmp_path, assume_baseline(spec_data), "launch_candidate")

    compared = result.assumed_baseline
    assert compared.assumed_rate == 0.10
    assert compared.observed_rate == result.metrics[0].control.rate
    primary = rendered.split("### Primary metric")[1].split("### Guardrail metrics")[0]
    assert "**Baseline rate assumed in the design:** 10.00% (the user's assumption)." in primary
    assert f"The control group's observed rate is {rate(compared.observed_rate)}." in primary
    assert "the design was planned for 11.00% (+1.00 pp)." in primary
    assert "differs from the plan." in primary
    assert not OVERCLAIMS.search(primary)
    assert result.decision.code == "LAUNCH_CANDIDATE"  # the comparison never changes it


def test_a_measured_baseline_gets_no_comparison(tmp_path, spec_data):
    result, rendered = report_for(tmp_path, spec_data, "launch_candidate")

    assert result.assumed_baseline is None
    assert "Baseline rate assumed in the design" not in rendered


def test_korean_assumed_baseline_comparison(tmp_path, spec_data_ko):
    _, rendered = report_for(tmp_path, assume_baseline(spec_data_ko), "launch_candidate")

    assert "**설계 때 가정한 기준 비율:** 10.00% (사용자 가정). 대조군의 관측 비율은 " in rendered
    assert "설계는 11.00% (+1.00%p)를 목표로 했습니다." in rendered
    assert not OVERCLAIMS_KO.search(rendered)


def test_the_detectable_rate_is_worked_out_at_the_observed_rate(tmp_path, spec_data):
    """Not post-hoc power: the observed control rate, the real group sizes, the planned
    alpha, power and split; the observed effect is not used."""
    result, _ = report_for(tmp_path, assume_baseline(spec_data, 0.30, "30% 정도로 가정"), "interim")

    primary = result.metrics[0]
    expected = min_detectable_rate(
        primary.control.rate,
        primary.control.users,
        primary.treatment.users,
        "increase",
        0.05,
        0.80,
        0.5,
    )
    assert result.assumed_baseline.detectable_rate == expected
    assert result.assumed_baseline.planned_rate == pytest.approx(0.33)


def test_no_comparison_when_the_data_failed_a_quality_check(tmp_path, spec_data):
    result, rendered = report_for(tmp_path, assume_baseline(spec_data), "quality_fail")

    assert result.assumed_baseline is None
    assert "Baseline rate assumed in the design" not in rendered
