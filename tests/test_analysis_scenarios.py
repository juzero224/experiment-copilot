"""Scenario tests S01–S14 and S19 (docs/IMPLEMENTATION_PLAN.md §9.5): CSV + answers -> decision."""

from datetime import timedelta

import pytest
from csvdata import ANALYZED_AT, SCENARIO_B, designed_spec, results_csv, totals_csv

from experiment_copilot.analysis import analyze
from experiment_copilot.analysis_models import QueryRecord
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


def run_totals(tmp_path, spec_data, groups, answers):
    spec = designed_spec(spec_data)
    loaded = load_csv(totals_csv(tmp_path / "totals.csv", groups))
    return analyze(spec, loaded, check_quality(loaded, spec), answers, ANALYZED_AT)


def test_s14_totals_skip_what_they_cannot_show_and_ask_u05(tmp_path, spec_data):
    per_user = run(tmp_path, spec_data, SCENARIO_B)

    result = run_totals(tmp_path, spec_data, SCENARIO_B, YES | {"U05": "yes"})

    assert [status(result, code) for code in ("Q02", "Q05", "Q06")] == ["skipped"] * 3
    assert "question U05 asks instead" in next(
        c.message for c in result.validity.checks if c.code == "Q05"
    )
    assert status(result, "U05") == "pass"
    assert result.input.format == "aggregated"
    # The same numbers give the same statistics and the same decision.
    assert result.metrics == per_user.metrics and result.srm == per_user.srm
    assert result.decision.code == per_user.decision.code == "LAUNCH_CANDIDATE"
    assert result.decision.before_launch == per_user.decision.before_launch
    assert result.validity.status == "valid"
    # Checks totals cannot show are never called passed (CLAUDE.md rule 6).
    assert "Every data check passed" not in " ".join(result.decision.reasons)
    assert "Every data check that totals allow passed" in result.decision.reasons[1]


@pytest.mark.parametrize(("answer", "validity"), [("no", "invalid"), (None, "incomplete")])
def test_s14_u05_counts_like_the_other_questions(tmp_path, spec_data, answer, validity):
    answers = YES | ({"U05": answer} if answer else {})

    result = run_totals(tmp_path, spec_data, SCENARIO_B, answers)

    assert result.validity.status == validity
    assert result.decision.code == "HOLD"


def test_u05_is_only_asked_for_totals(tmp_path, spec_data):
    with pytest.raises(ValueError, match="unexpected answers"):
        run(tmp_path, spec_data, SCENARIO_B, YES | {"U05": "yes"})


def run_fetched(tmp_path, spec, fetched_at, extra_rows=()):
    """SCENARIO_B as a copy fetched from a database at fetched_at, every question "yes"."""
    path = results_csv(tmp_path / "results-0a1b2c3d.csv", SCENARIO_B, extra_rows)
    record = QueryRecord(
        query="SELECT 1", query_sha256="0" * 64, fetched_at=fetched_at, database="db", rows=0
    )
    path.with_suffix(".fetch.json").write_text(record.model_dump_json(), encoding="utf-8")
    loaded = load_csv(path)
    return analyze(spec, loaded, check_quality(loaded, spec), YES, ANALYZED_AT)


@pytest.mark.parametrize(
    ("moment", "v03", "code"),
    [
        ("due", "pass", "LAUNCH_CANDIDATE"),
        ("a second early", "fail", "HOLD"),
        ("before confirmation", "fail", "HOLD"),
    ],
)
def test_s19_results_fetched_before_the_recommended_duration_are_on_hold(
    tmp_path, spec_data, moment, v03, code
):
    spec = designed_spec(spec_data)  # confirmed at ANALYZED_AT
    due = spec.confirmed_at + timedelta(days=spec.plan.recommended_days)
    fetched_at = {
        "due": due,
        "a second early": due - timedelta(seconds=1),
        "before confirmation": spec.confirmed_at - timedelta(days=1),
    }[moment]

    result = run_fetched(tmp_path, spec, fetched_at)

    assert status(result, "V03") == v03
    assert result.decision.code == code
    assert status(result, "U01") == "pass"  # the "yes" is kept as the user's statement


def test_s19_an_early_fetch_says_why_and_what_to_do(tmp_path, spec_data):
    spec = designed_spec(spec_data)

    result = run_fetched(tmp_path, spec, ANALYZED_AT + timedelta(days=5))

    v03 = next(c for c in result.validity.checks if c.code == "V03")
    assert (v03.kind, v03.effect) == ("data", "incomplete")
    assert "at least 21 days" in v03.message
    assert "Confirmed 2026-11-20 09:00 UTC, fetched 2026-11-25 09:00 UTC" in v03.message
    assert result.validity.status == "incomplete"
    assert result.decision.reasons[0].endswith("since the design was confirmed (V03).")
    assert "fetch the results again" in result.decision.next_actions[0]
    assert result.decision.provisional.direction == "improvement"  # D-42, not a decision
    assert result.decision.provisional.sample_progress >= 1


def test_s19_only_a_fetched_copy_has_v03(tmp_path, spec_data):
    result = run(tmp_path, spec_data, SCENARIO_B)

    assert "V03" not in [c.code for c in result.validity.checks]
    assert result.decision.code == "LAUNCH_CANDIDATE"


def test_s19_v03_is_checked_even_when_the_data_checks_fail(tmp_path, spec_data):
    spec = designed_spec(spec_data)

    result = run_fetched(tmp_path, spec, ANALYZED_AT, extra_rows=["A000001,B,0,0"])

    assert status(result, "Q06") == "fail"
    assert (status(result, "V02"), status(result, "V03")) == ("skipped", "fail")
    assert result.validity.status == "invalid"
    assert any("(V03)" in reason for reason in result.decision.reasons)


def test_s19_a_design_without_a_confirmation_time_is_not_checked(tmp_path, spec_data):
    spec = designed_spec(spec_data).model_copy(update={"confirmed_at": None})

    result = run_fetched(tmp_path, spec, ANALYZED_AT)

    assert status(result, "V03") == "skipped"
    assert "no confirmation time" in next(
        c.message for c in result.validity.checks if c.code == "V03"
    )
    assert result.decision.code == "LAUNCH_CANDIDATE"
