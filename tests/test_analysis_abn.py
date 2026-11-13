"""A/B/n tests (docs/IMPLEMENTATION_PLAN.md §6.7.7, §9.5, D-68): the design with several
treatments, the exhaustive per-treatment decision table, and scenarios S23-S27 from a
results CSV."""

import copy
import itertools

import pytest
from csvdata import ANALYZED_AT, designed_spec, results_csv
from test_analysis import GUARDRAILS, OUTCOMES, VALIDITY, expected_code, metrics_for

from experiment_copilot import data
from experiment_copilot.analysis import analyze
from experiment_copilot.analysis_models import GroupStats, Validity
from experiment_copilot.data import check_quality, load_csv
from experiment_copilot.decision import by_treatment, candidates_note, decide, decide_all

YES = {f"U0{i}": "yes" for i in range(1, 5)}
BASE = (18000, 1800, 180)  # 10% signups, 1% errors
LIFT = (18000, 2070, 180)  # 11.5% signups: significant at 0.025
HARM = (18000, 2070, 270)  # 11.5% signups and 1.5% errors
BORDER = (18000, 1921, 180)  # p ≈ 0.036: significant at 0.05, not at 0.025


def with_c(spec_data, **inputs) -> dict:
    data_ = copy.deepcopy(spec_data)
    data_["variants"].append({"key": "C", "role": "treatment", "description": "Bigger button"})
    for name, value in inputs.items():
        data_["inputs"][name] = {"value": value, "source": "user", "evidence": "the user said so"}
    return data_


def run(tmp_path, spec, groups):
    loaded = load_csv(results_csv(tmp_path / "results.csv", groups))
    return analyze(spec, loaded, check_quality(loaded, spec), YES, ANALYZED_AT)


def decisions(result) -> dict:
    return {key: d.code for key, d in by_treatment(result)}


# --- design --------------------------------------------------------------------------------


def test_a_design_with_two_treatments_is_sized_at_the_bonferroni_level(spec_data):
    spec = designed_spec(with_c(spec_data))

    assert (spec.plan.n_control, spec.plan.n_treatment, spec.plan.n_total) == (
        17_860,
        17_860,
        53_580,
    )
    assert spec.plan.recommended_days == 28  # 53,580 at 2,000 a day: 27 days, whole weeks
    assert "at 0.05 / 2 = 0.025 (Bonferroni)" in " ".join(spec.plan.assumptions)
    assert "after every group reaches the planned size" in " ".join(spec.plan.assumptions)
    assert "after every group reaches the planned sample (17,860 control users and 17,860 " in (
        spec.plan.stopping_rule
    )
    assert "in each of the 2 treatments (53,580 in total)" in spec.plan.stopping_rule
    codes = {issue.code: issue.severity for issue in spec.validation}
    assert codes.get("D032") == "info" and "D031" not in codes and "D001" not in codes


@pytest.mark.parametrize(
    ("variants", "share", "code"),
    [
        (["control", "treatment", "treatment"], 0.6, "D031"),
        (["control", *["treatment"] * 5], 0.5, "D001"),
        (["treatment", "treatment"], 0.5, "D001"),
        (["control", "control", "treatment"], 0.5, "D001"),
    ],
)
def test_several_treatments_need_an_equal_split_and_at_most_four(spec_data, variants, share, code):
    spec_data["variants"] = [
        {"key": f"V{i}", "role": role, "description": role} for i, role in enumerate(variants)
    ]
    spec_data["inputs"]["treatment_share"] = {"value": share, "source": "user", "evidence": "x"}

    spec = designed_spec(spec_data)

    assert any(i.code == code and i.severity == "error" for i in spec.validation)


def test_one_treatment_keeps_its_plan_and_issues(spec_data):
    spec = designed_spec(spec_data)

    assert (spec.plan.n_control, spec.plan.n_total) == (14_749, 29_498)
    assert not any(i.code in ("D031", "D032") for i in spec.validation)


# --- the exhaustive per-treatment decision table (§9.5) --------------------------------------


def for_treatment(metrics, key):
    return [
        m.model_copy(update={"treatment": m.treatment.model_copy(update={"variant": key})})
        for m in metrics
    ]


def test_each_treatment_is_decided_from_its_own_results_alone(spec_data):
    """3 validity states × (4 primary outcomes × 8 guardrail states)² = 3,072 combinations."""
    spec = designed_spec(with_c(spec_data))
    states = list(itertools.product(OUTCOMES, GUARDRAILS))
    rows = 0
    for validity, (b, c) in itertools.product(VALIDITY, itertools.product(states, states)):
        status = Validity(status=validity, checks=[VALIDITY[validity]])
        b_metrics = for_treatment(metrics_for(*b), "B")
        c_metrics = for_treatment(metrics_for(*c), "C")

        single, each = decide_all(spec, status, b_metrics + c_metrics)

        assert single is None
        assert [d.treatment for d in each] == ["B", "C"]
        assert each[0].decision == decide(spec, status, b_metrics)
        assert each[1].decision == decide(spec, status, c_metrics)
        assert each[0].decision.code == expected_code(validity, *b)
        assert each[1].decision.code == expected_code(validity, *c)
        rows += 1
    assert rows == 3_072


# --- scenarios S23-S27 (§9.5) ------------------------------------------------------------------


def test_s23_only_the_treatment_that_improved_is_a_candidate(tmp_path, spec_data):
    spec = designed_spec(with_c(spec_data))

    result = run(tmp_path, spec, {"A": BASE, "B": LIFT, "C": (18000, 1810, 181)})

    assert result.decision is None
    assert decisions(result) == {"B": "LAUNCH_CANDIDATE", "C": "NO_CLEAR_BENEFIT"}
    assert [(m.metric, m.treatment.variant) for m in result.metrics] == [
        ("signup", "B"),
        ("signup", "C"),
        ("had_error", "B"),
        ("had_error", "C"),
    ]
    assert [m.alpha for m in result.metrics] == [0.025, 0.025, 0.05, 0.05]
    assert result.srm.observed == {"A": 18000, "B": 18000, "C": 18000}
    assert result.srm.expected_share == pytest.approx({"A": 1 / 3, "B": 1 / 3, "C": 1 / 3})
    assert candidates_note(result, "en") is None


def test_s24_two_candidates_are_left_for_the_user_to_choose(tmp_path, spec_data):
    spec = designed_spec(with_c(spec_data))

    result = run(tmp_path, spec, {"A": BASE, "B": LIFT, "C": LIFT})

    assert decisions(result) == {"B": "LAUNCH_CANDIDATE", "C": "LAUNCH_CANDIDATE"}
    assert candidates_note(result, "en") == (
        "Several treatments are candidates for launch review (`B`, `C`). They were not "
        "compared with each other, so this result cannot say which is better; choosing one "
        "is your decision."
    )


def test_s25_a_guardrail_worse_for_one_treatment_does_not_touch_the_other(tmp_path, spec_data):
    spec = designed_spec(with_c(spec_data))

    result = run(tmp_path, spec, {"A": BASE, "B": HARM, "C": LIFT})

    assert decisions(result) == {"B": "DO_NOT_LAUNCH", "C": "LAUNCH_CANDIDATE"}
    b = dict(by_treatment(result))["B"]
    assert b.reasons == ["Guardrail `had_error` got significantly worse."]


def test_s26_the_correction_keeps_a_borderline_result_from_counting(tmp_path, spec_data):
    groups = {"A": BASE, "B": BORDER, "C": BASE}
    spec = designed_spec(with_c(spec_data))

    result = run(tmp_path, spec, groups)

    signup_b = result.metrics[0]
    assert 0.025 < signup_b.p_value < 0.05
    assert signup_b.outcome == "not_significant"
    assert signup_b.abs_ci[0] < 0 < signup_b.abs_ci[1]  # the 97.5% interval reaches 0
    assert decisions(result)["B"] == "NO_CLEAR_BENEFIT"
    # The same comparison alone, at 0.05, would have counted.
    two = run(tmp_path, designed_spec(spec_data), {"A": BASE, "B": BORDER})
    assert two.metrics[0].outcome == "improvement"


def test_s27_a_sample_ratio_mismatch_holds_every_treatment(tmp_path, spec_data):
    spec = designed_spec(with_c(spec_data))

    result = run(tmp_path, spec, {"A": BASE, "B": LIFT, "C": (16000, 1600, 160)})

    assert result.srm.detected
    assert set(decisions(result).values()) == {"HOLD"}
    for _, guidance in by_treatment(result):
        assert guidance.reasons[0].startswith("Sample ratio mismatch (V01)")
        assert guidance.provisional is not None


def test_every_group_must_reach_the_plan(tmp_path, spec_data):
    spec = designed_spec(with_c(spec_data))
    short = (17_859, 1990, 179)

    result = run(tmp_path, spec, {"A": BASE, "B": LIFT, "C": short})

    v02 = next(c for c in result.validity.checks if c.code == "V02")
    assert v02.status == "fail"
    assert v02.message.startswith("Every group reached the planned sample size.")
    assert set(decisions(result).values()) == {"HOLD"}
    for _, guidance in by_treatment(result):
        assert "until every group reaches the planned sample size" in guidance.next_actions[0]
    assert result.decisions[0].decision.provisional.direction == "improvement"


def test_an_id_in_two_of_three_groups_is_cross_assigned(tmp_path, spec_data):
    spec = designed_spec(with_c(spec_data))
    path = results_csv(
        tmp_path / "results.csv",
        {"A": (40, 4, 1), "B": (40, 5, 1), "C": (40, 4, 1)},
        extra_rows=["A000001,C,0,0"],
    )

    quality = check_quality(load_csv(path), spec)

    assert quality.failures["Q06"].startswith("1 id appears in more than one group.")


def test_group_values_cover_every_variant(tmp_path, spec_data):
    spec = designed_spec(with_c(spec_data))
    loaded = load_csv(results_csv(tmp_path / "r.csv", {"A": BASE, "B": LIFT, "C": BASE}))

    users, groups = data.metric_groups(loaded, spec, check_quality(loaded, spec))

    assert users == {"A": 18000, "B": 18000, "C": 18000}
    assert groups["signup"]["B"] == GroupStats(
        variant="B", users=18000, conversions=2070, rate=0.115
    )
