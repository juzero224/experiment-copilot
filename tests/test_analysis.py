"""Tests for the judgment rules in analysis.py (docs/IMPLEMENTATION_PLAN.md §6.7, §9.5)."""

import itertools

import pytest
from csvdata import ANALYZED_AT, SCENARIO_B, designed_spec, results_csv

from experiment_copilot.analysis import analyze
from experiment_copilot.analysis_models import Check, GroupStats, MetricResult, Validity
from experiment_copilot.data import check_quality, load_csv
from experiment_copilot.decision import DECISION_LABELS, NEXT_ACTIONS, decide

VALIDITY = {
    "valid": Check(code="V02", kind="data", status="pass", effect="none", message="ok"),
    "incomplete": Check(
        code="V02", kind="data", status="fail", effect="incomplete", message="short"
    ),
    "invalid": Check(code="V01", kind="data", status="fail", effect="invalid", message="srm"),
}
OUTCOMES = ("improvement", "degradation", "not_significant", "not_testable")
# D-63 adds a guardrail with an acceptable worsening: shown inside it, or not shown.
# D-67 adds the same guardrail significantly worse: shown inside it, or not shown.
GUARDRAILS = (
    "none",
    "no_degradation",
    "degradation",
    "not_testable",
    "margin_shown",
    "margin_unshown",
    "margin_worse",
    "margin_worse_unshown",
)
ACCEPTED = (
    "Guardrail `guardrail_metric` got significantly worse, but within its acceptable worsening "
    "(non-inferiority shown)."
)
ACCEPT_ITEM = (
    "Guardrail `guardrail_metric` got significantly worse within its acceptable worsening; "
    "decide whether you accept this worsening."
)


def metric(role, outcome, worst=None, ci=(-0.002, 0.004)):
    group = GroupStats(variant="A", users=100, conversions=10, rate=0.1)
    return MetricResult(
        metric=f"{role}_metric",
        role=role,
        control=group,
        treatment=group.model_copy(update={"variant": "B"}),
        abs_diff=0.001,
        abs_ci=ci,
        rel_lift=0.01,
        rel_ci=(-0.02, 0.04),
        z=None if outcome == "not_testable" else 1.0,
        p_value=None if outcome == "not_testable" else 0.3,
        alpha=0.05,
        outcome=outcome,
        worst_case_degradation=worst,
        method="test",
    )


def metrics_for(primary, guardrail):
    results = [metric("primary", primary)]
    if guardrail.startswith("margin"):
        shown = guardrail in ("margin_shown", "margin_worse")
        outcome = "degradation" if guardrail.startswith("margin_worse") else "not_significant"
        result = metric("guardrail", outcome, worst=0.002)
        update = {"margin": 0.005, "margin_type": "absolute", "non_inferior": shown}
        results.append(result.model_copy(update=update))
    elif guardrail != "none":
        outcome = "not_significant" if guardrail == "no_degradation" else guardrail
        worst = 0.002 if guardrail == "no_degradation" else None
        results.append(metric("guardrail", outcome, worst=worst))
    return results


def expected_code(validity, primary, guardrail):
    """§6.7.3, read top to bottom."""
    if validity != "valid" or primary == "not_testable":
        return "HOLD"
    # Rule 2: a significant worsening not shown inside an acceptable worsening (D-67).
    if primary == "degradation" or guardrail in ("degradation", "margin_worse_unshown"):
        return "DO_NOT_LAUNCH"
    if primary == "improvement" and guardrail == "margin_unshown":
        return "HOLD"  # rule 3 (D-63)
    return "LAUNCH_CANDIDATE" if primary == "improvement" else "NO_CLEAR_BENEFIT"


@pytest.mark.parametrize(
    ("validity", "primary", "guardrail"), list(itertools.product(VALIDITY, OUTCOMES, GUARDRAILS))
)
def test_every_combination_follows_the_decision_table(spec_data, validity, primary, guardrail):
    spec = designed_spec(spec_data)
    status = Validity(status=validity, checks=[VALIDITY[validity]])

    decision = decide(spec, status, metrics_for(primary, guardrail))

    assert decision.code == expected_code(validity, primary, guardrail)
    assert decision.reasons and decision.next_actions
    if decision.code == "LAUNCH_CANDIDATE":
        assert validity == "valid" and primary == "improvement"
        assert guardrail not in ("degradation", "margin_unshown", "margin_worse_unshown")
        assert decision.before_launch
        assert (ACCEPT_ITEM in decision.before_launch) is (guardrail == "margin_worse")
    else:
        assert decision.before_launch == []
    # D-67: a worsening without a margin, or not shown inside it, is never a candidate or
    # "no evidence of improvement"; one shown inside it is always named outside a hold.
    if guardrail in ("degradation", "margin_worse_unshown") and decision.code != "HOLD":
        assert decision.code == "DO_NOT_LAUNCH"
    if decision.code != "HOLD":
        assert (ACCEPTED in decision.reasons) is (guardrail == "margin_worse")
    # D-42: a direction only for a result on hold with a testable primary; never a new code.
    if decision.code == "HOLD" and primary != "not_testable":
        expected = "unclear" if primary == "not_significant" else primary
        assert decision.provisional.direction == expected
        assert decision.provisional.sample_progress == pytest.approx(100 / 14749)
    else:
        assert decision.provisional is None


def test_the_combination_table_has_96_rows():
    assert len(list(itertools.product(VALIDITY, OUTCOMES, GUARDRAILS))) == 96


def test_a_worsening_inside_its_margin_is_named_beside_the_other_guardrails(spec_data):
    spec = designed_spec(spec_data)
    valid = Validity(status="valid", checks=[VALIDITY["valid"]])
    other = metric("guardrail", "not_significant", worst=0.002).model_copy(
        update={"metric": "other_guardrail"}
    )

    decision = decide(spec, valid, [*metrics_for("improvement", "margin_worse"), other])

    assert decision.code == "LAUNCH_CANDIDATE"
    assert decision.reasons[2:] == [
        ACCEPTED,
        "No other guardrail got significantly worse. That is not evidence that the guardrails "
        "are unaffected; review their worst-case changes.",
    ]
    assert decision.before_launch[:2] == [
        ACCEPT_ITEM,
        "Guardrail `other_guardrail`: a worsening up to its worst-case change cannot be ruled "
        "out; decide whether you can accept it.",
    ]


def test_a_guardrail_not_shown_inside_its_margin_holds_an_improvement(spec_data):
    spec = designed_spec(spec_data)
    valid = Validity(status="valid", checks=[VALIDITY["valid"]])

    decision = decide(spec, valid, metrics_for("improvement", "margin_unshown"))

    assert decision.code == "HOLD"
    assert decision.reasons == [
        "The primary metric improved significantly.",
        "Guardrail `guardrail_metric` was not shown to stay within its acceptable worsening "
        "(non-inferiority).",
    ]
    assert decision.next_actions == [NEXT_ACTIONS["not_non_inferior"]]
    assert decision.provisional.direction == "improvement"


def test_a_guardrail_shown_inside_its_margin_leaves_no_worst_case_to_review(spec_data):
    spec = designed_spec(spec_data)
    valid = Validity(status="valid", checks=[VALIDITY["valid"]])

    decision = decide(spec, valid, metrics_for("improvement", "margin_shown"))

    assert decision.code == "LAUNCH_CANDIDATE"
    assert any("non-inferiority shown): `guardrail_metric`" in r for r in decision.reasons)
    assert not any("No guardrail got significantly worse" in r for r in decision.reasons)
    assert not any("guardrail_metric" in item for item in decision.before_launch)


def test_before_launch_lists_untestable_and_unanalyzed_guardrails(spec_data):
    spec_data["metrics"].append(
        {
            "name": "complaints",
            "role": "guardrail",
            "type": "unsupported",
            "definition": "Support tickets per user",
            "desired_direction": "decrease",
        }
    )
    spec = designed_spec(spec_data)
    valid = Validity(status="valid", checks=[VALIDITY["valid"]])

    decision = decide(spec, valid, metrics_for("improvement", "not_testable"))

    items = "\n".join(decision.before_launch)
    assert "`guardrail_metric` could not be tested" in items
    assert "`complaints` is not analyzed by this tool" in items
    assert "N01–N06" in items
    assert "lower end of the primary metric's confidence interval" in items


@pytest.mark.parametrize(
    ("ci", "phrase"),
    [
        ((-0.005, 0.008), "an effect as large as the MDE is unlikely"),
        ((-0.005, 0.012), "not evidence that there is no effect"),
    ],
)
def test_no_clear_benefit_says_what_the_interval_rules_out(spec_data, ci, phrase):
    spec = designed_spec(spec_data)  # planned absolute effect: 1 percentage point
    valid = Validity(status="valid", checks=[VALIDITY["valid"]])

    decision = decide(spec, valid, [metric("primary", "not_significant", ci=ci)])

    assert decision.code == "NO_CLEAR_BENEFIT"
    assert phrase in decision.reasons[-1]


def test_secondary_metrics_never_change_the_decision(spec_data):
    spec = designed_spec(spec_data)
    valid = Validity(status="valid", checks=[VALIDITY["valid"]])
    results = [metric("primary", "improvement"), metric("secondary", "degradation")]

    assert decide(spec, valid, results).code == "LAUNCH_CANDIDATE"


def test_decision_labels_and_actions_cover_every_code():
    assert set(DECISION_LABELS) == {"HOLD", "DO_NOT_LAUNCH", "LAUNCH_CANDIDATE", "NO_CLEAR_BENEFIT"}
    assert set(DECISION_LABELS) - {"HOLD"} <= set(NEXT_ACTIONS)


def test_analysis_needs_a_confirmed_design(tmp_path, spec_data):
    path = results_csv(tmp_path / "results.csv", SCENARIO_B)
    spec = designed_spec(spec_data).model_copy(update={"status": "draft"})
    loaded = load_csv(path)

    with pytest.raises(ValueError, match="confirmed design"):
        analyze(spec, loaded, check_quality(loaded, spec), {}, ANALYZED_AT)


@pytest.mark.parametrize("answers", [{"U09": "yes"}, {"U01": "maybe"}])
def test_unexpected_answers_are_rejected(tmp_path, spec_data, answers):
    path = results_csv(tmp_path / "results.csv", SCENARIO_B)
    spec = designed_spec(spec_data)
    loaded = load_csv(path)

    with pytest.raises(ValueError, match="unexpected answers"):
        analyze(spec, loaded, check_quality(loaded, spec), answers, ANALYZED_AT)
