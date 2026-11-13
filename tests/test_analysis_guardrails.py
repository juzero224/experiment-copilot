"""Scenarios S20-S22 (docs/IMPLEMENTATION_PLAN.md §9.5, D-63): a guardrail with an
acceptable worsening, from a results CSV through the decision and report.md."""

import copy

import pytest
from csvdata import ANALYZED_AT, SCENARIO_B, designed_spec, results_csv

from experiment_copilot.analysis import analyze
from experiment_copilot.analysis_report import render_report
from experiment_copilot.data import check_quality, load_csv

YES = {f"U0{i}": "yes" for i in range(1, 5)}
# Signups 10% -> 11.5%, errors 1.0% -> 1.5%: both significant (S22).
SMALL_HARM = {"A": (20000, 2000, 200), "B": (20000, 2300, 300)}


def with_margin(spec_data, margin, kind="absolute", spec_language=None) -> dict:
    data = copy.deepcopy(spec_language or spec_data)
    data["inputs"]["guardrails"] = {
        "had_error": {
            "margin": {"value": margin, "source": "user", "evidence": "the user said so"},
            "margin_type": {"value": kind, "source": "user", "evidence": "the user said so"},
        }
    }
    return data


def run(tmp_path, data, groups=SCENARIO_B):
    spec = designed_spec(data)
    loaded = load_csv(results_csv(tmp_path / "results.csv", groups))
    result = analyze(spec, loaded, check_quality(loaded, spec), YES, ANALYZED_AT)
    report = render_report(result, spec, spec_path="spec.json", command="expcopilot analyze")
    return result, report


def guardrail(result):
    return next(m for m in result.metrics if m.metric == "had_error")


def test_s20_a_guardrail_inside_its_margin_is_a_launch_candidate(tmp_path, spec_data):
    result, report = run(tmp_path, with_margin(spec_data, 0.005))

    had_error = guardrail(result)
    assert (had_error.margin, had_error.margin_type, had_error.non_inferior) == (
        0.005,
        "absolute",
        True,
    )
    assert had_error.outcome == "not_significant"
    assert result.decision.code == "LAUNCH_CANDIDATE"
    assert any("(non-inferiority shown): `had_error`" in r for r in result.decision.reasons)
    assert not any("had_error" in item for item in result.decision.before_launch)
    assert "| Worst case | Acceptable worsening |" in report
    assert "| +0.25 pp | +0.50 pp: non-inferior |" in report
    assert "is non-inferior when its worst case stays inside that limit" in report
    assert "a one-sided test at 0.025" in report


@pytest.mark.parametrize(
    ("margin", "kind", "shown"),
    [(0.002, "absolute", False), (0.20, "relative", False), (0.30, "relative", True)],
)
def test_s21_a_guardrail_not_shown_inside_its_margin_holds(
    tmp_path, spec_data, margin, kind, shown
):
    result, report = run(tmp_path, with_margin(spec_data, margin, kind))

    assert guardrail(result).non_inferior is shown
    if shown:
        assert result.decision.code == "LAUNCH_CANDIDATE"
        assert "+30.0%: non-inferior" in report
        return
    assert result.validity.status == "valid"  # the hold comes from the guardrail alone
    assert result.decision.code == "HOLD"
    assert result.decision.reasons[1].startswith("Guardrail `had_error` was not shown")
    assert "Do not widen the limit after seeing the results" in result.decision.next_actions[0]
    assert result.decision.provisional.direction == "improvement"
    assert ": not shown |" in report


INSIDE = (
    "Guardrail `had_error` got significantly worse, but within its acceptable worsening "
    "(non-inferiority shown)."
)


def test_s22_a_small_significant_harm_inside_the_margin_is_a_launch_candidate(tmp_path, spec_data):
    result, report = run(tmp_path, with_margin(spec_data, 0.01), SMALL_HARM)

    had_error = guardrail(result)
    assert had_error.outcome == "degradation"
    assert had_error.non_inferior is True
    assert result.decision.code == "LAUNCH_CANDIDATE"  # D-67
    assert result.decision.reasons[0] == "The primary metric improved significantly."
    assert result.decision.reasons[2:] == [INSIDE]
    assert result.decision.before_launch[0] == (
        "Guardrail `had_error` got significantly worse within its acceptable worsening; decide "
        "whether you accept this worsening."
    )
    assert INSIDE in report
    assert "| +1.00 pp: non-inferior |" in report


def test_s22_the_same_harm_with_the_primary_unchanged_is_no_clear_benefit(tmp_path, spec_data):
    unchanged = {"A": (20000, 2000, 200), "B": (20000, 2000, 300)}

    result, _ = run(tmp_path, with_margin(spec_data, 0.01), unchanged)

    assert guardrail(result).outcome == "degradation"
    assert result.decision.code == "NO_CLEAR_BENEFIT"
    assert result.decision.reasons[-1] == INSIDE
    assert result.decision.before_launch == []


@pytest.mark.parametrize(("margin", "shown"), [(None, None), (0.005, False)])
def test_s22_the_same_harm_without_a_margin_or_beyond_it_is_not_launched(
    tmp_path, spec_data, margin, shown
):
    data = spec_data if margin is None else with_margin(spec_data, margin)

    result, _ = run(tmp_path, data, SMALL_HARM)

    assert guardrail(result).non_inferior is shown
    assert result.decision.code == "DO_NOT_LAUNCH"
    assert result.decision.reasons == ["Guardrail `had_error` got significantly worse."]


def test_s22_in_korean(tmp_path, spec_data, spec_data_ko):
    result, report = run(
        tmp_path, with_margin(spec_data, 0.01, spec_language=spec_data_ko), SMALL_HARM
    )

    assert result.decision.code == "LAUNCH_CANDIDATE"
    assert "Guardrail `had_error`에서 유의한 악화가 나타났지만 허용 한도 안입니다" in report
    assert "이 악화를 받아들일지 결정하세요." in report


def test_an_untestable_guardrail_with_a_margin_cannot_be_told(tmp_path, spec_data):
    few_errors = {"A": (14800, 1480, 3), "B": (14760, 1640, 4)}

    result, report = run(tmp_path, with_margin(spec_data, 0.005), few_errors)

    assert guardrail(result).outcome == "not_testable"
    assert guardrail(result).non_inferior is None
    assert result.decision.code == "HOLD"
    assert ": cannot tell |" in report


def test_without_a_margin_the_report_has_no_margin_column(tmp_path, spec_data):
    result, report = run(tmp_path, spec_data)

    assert guardrail(result).margin is None
    assert "Acceptable worsening" not in report
    assert "one-sided" not in report


def test_a_korean_report_writes_the_margin_in_korean(tmp_path, spec_data, spec_data_ko):
    result, report = run(tmp_path, with_margin(spec_data, 0.005, spec_language=spec_data_ko))

    assert result.decision.code == "LAUNCH_CANDIDATE"
    assert "| 최대 악화 폭 | 허용 한도 |" in report
    assert "+0.50%p: 비열등" in report
