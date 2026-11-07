"""Scenario tests S01–S13 (docs/IMPLEMENTATION_PLAN.md §9.5): CSV + answers -> decision."""

import pytest
from csvdata import ANALYZED_AT, SCENARIO_B, designed_spec, results_csv

from experiment_copilot.analysis import analyze
from experiment_copilot.data import check_quality, load_csv

YES = {f"U0{i}": "yes" for i in range(1, 5)}


def run(tmp_path, spec_data, groups, answers=YES, extra_rows=()):
    spec = designed_spec(spec_data)
    loaded = load_csv(results_csv(tmp_path / "results.csv", groups, extra_rows))
    return analyze(spec, loaded, check_quality(loaded, spec), answers, ANALYZED_AT)


def status(result, code):
    return next(check.status for check in result.validity.checks if check.code == code)


def outcome(result, name):
    return next(m.outcome for m in result.metrics if m.metric == name)


def test_s01_launch_candidate(tmp_path, spec_data):
    result = run(tmp_path, spec_data, SCENARIO_B)

    assert result.decision.code == "LAUNCH_CANDIDATE"
    assert result.decision.provisional is None
    assert result.validity.status == "valid"
    assert outcome(result, "signup") == "improvement"
    assert outcome(result, "had_error") == "not_significant"
    assert "not evidence that the guardrails are unaffected" in result.decision.reasons[-1]
    assert result.srm.detected is False
    assert result.planned == {"n_control": 14749, "n_treatment": 14749}


def test_s02_interim_significant_result_is_on_hold(tmp_path, spec_data):
    result = run(tmp_path, spec_data, {"A": (9000, 900, 90), "B": (9000, 1000, 90)})

    assert outcome(result, "signup") == "improvement"
    assert status(result, "V02") == "fail"
    assert result.validity.status == "incomplete"
    assert result.decision.code == "HOLD"
    assert "planned sample size was not reached" in " ".join(result.decision.reasons)
    assert result.decision.provisional.direction == "improvement"  # D-42
    assert result.decision.provisional.sample_progress == pytest.approx(9000 / 14749)


def test_s03_interim_not_significant_is_on_hold_not_no_clear_benefit(tmp_path, spec_data):
    result = run(tmp_path, spec_data, {"A": (9000, 900, 90), "B": (9000, 920, 90)})

    assert outcome(result, "signup") == "not_significant"
    assert result.decision.code == "HOLD"
    assert result.decision.provisional.direction == "unclear"


@pytest.mark.parametrize(
    ("treatment_users", "v02", "code"),
    [(14749, "pass", "LAUNCH_CANDIDATE"), (14748, "fail", "HOLD")],
)
def test_s04_planned_sample_boundary(tmp_path, spec_data, treatment_users, v02, code):
    groups = {"A": (14749, 1475, 147), "B": (treatment_users, 1660, 150)}
    result = run(tmp_path, spec_data, groups)

    assert status(result, "V02") == v02
    assert result.decision.code == code


def test_s05_one_cross_assigned_user_invalidates_the_data(tmp_path, spec_data):
    result = run(tmp_path, spec_data, SCENARIO_B, extra_rows=["A000001,B,0,0"])

    assert status(result, "Q06") == "fail"
    assert result.validity.status == "invalid"
    assert (result.metrics, result.srm) == ([], None)
    assert status(result, "U01") == "skipped"
    assert result.decision.code == "HOLD"
    assert result.decision.provisional is None  # nothing computed, so no direction
    assert "A000001" not in result.model_dump_json()


def test_s06_sample_ratio_mismatch_is_invalid(tmp_path, spec_data):
    result = run(tmp_path, spec_data, {"A": (15371, 1537, 154), "B": (14189, 1576, 145)})

    assert result.srm.detected is True
    assert status(result, "V01") == "fail"
    assert result.validity.status == "invalid"
    assert result.decision.code == "HOLD"
    assert result.decision.provisional.direction == "improvement"  # shown with a warning


def test_s07_no_answers_put_a_significant_result_on_hold(tmp_path, spec_data):
    result = run(tmp_path, spec_data, SCENARIO_B, answers={})

    assert outcome(result, "signup") == "improvement"
    assert {status(result, f"U0{i}") for i in range(1, 5)} == {"unknown"}
    assert result.validity.status == "incomplete"
    assert result.decision.code == "HOLD"
    assert result.decision.provisional.sample_progress >= 1


def test_s08_a_no_answer_makes_the_result_invalid(tmp_path, spec_data):
    result = run(tmp_path, spec_data, SCENARIO_B, answers=YES | {"U03": "no"})

    assert result.validity.status == "invalid"
    assert result.decision.code == "HOLD"
    assert 'You answered "no" to: U03.' in result.decision.reasons


def test_s09_guardrail_degradation_blocks_launch(tmp_path, spec_data):
    result = run(tmp_path, spec_data, {"A": (14800, 1480, 148), "B": (14760, 1640, 220)})

    assert outcome(result, "signup") == "improvement"
    assert outcome(result, "had_error") == "degradation"
    assert result.decision.code == "DO_NOT_LAUNCH"


def test_s10_primary_degradation_blocks_launch(tmp_path, spec_data):
    result = run(tmp_path, spec_data, {"A": (14800, 1480, 148), "B": (14760, 1320, 151)})

    assert outcome(result, "signup") == "degradation"
    assert result.decision.code == "DO_NOT_LAUNCH"


def test_s11_not_significant_is_no_clear_benefit(tmp_path, spec_data):
    result = run(tmp_path, spec_data, {"A": (14800, 1480, 148), "B": (14760, 1500, 151)})

    assert result.decision.code == "NO_CLEAR_BENEFIT"
    assert "an effect as large as the MDE is unlikely" in result.decision.reasons[-1]


def test_s12_untestable_primary_is_on_hold(tmp_path, spec_data):
    result = run(tmp_path, spec_data, {"A": (14800, 5, 148), "B": (14760, 8, 151)})

    assert outcome(result, "signup") == "not_testable"
    assert result.validity.status == "valid"
    assert result.decision.code == "HOLD"
    assert result.decision.provisional is None


def test_s13_interim_guardrail_degradation_is_flagged(tmp_path, spec_data):
    result = run(tmp_path, spec_data, {"A": (9000, 900, 90), "B": (9000, 1000, 160)})

    assert outcome(result, "had_error") == "degradation"
    assert result.decision.code == "HOLD"
    assert any(reason.startswith("Warning:") for reason in result.decision.reasons)
    assert "deciding whether to stop the experiment is up to you" in " ".join(
        result.decision.next_actions
    )


def test_the_same_input_gives_the_same_result(tmp_path, spec_data):
    first = run(tmp_path, spec_data, SCENARIO_B)
    second = run(tmp_path, spec_data, SCENARIO_B)

    assert first == second
