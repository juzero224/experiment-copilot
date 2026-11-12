"""Tests for design.recompute and design.validate_design (docs/IMPLEMENTATION_PLAN.md §3, §7)."""

import copy

import pytest

from experiment_copilot.design import recompute, validate_design
from experiment_copilot.models import ExperimentSpec


def user_input(value):
    return {"value": value, "source": "user", "evidence": "test"}


def codes(spec_data) -> list[str]:
    return [issue.code for issue in validate_design(ExperimentSpec.model_validate(spec_data))]


def test_valid_spec_has_no_issues_and_the_expected_plan(spec_data):
    spec = recompute(ExperimentSpec.model_validate(spec_data))

    # The fixture's guardrail has no acceptable worsening (D-63).
    assert [issue.code for issue in spec.validation] == ["D028"]
    assert (spec.plan.n_control, spec.plan.n_treatment, spec.plan.n_total) == (14749, 14749, 29498)
    assert (spec.plan.required_days, spec.plan.recommended_days) == (15, 21)
    assert spec.plan.p_treatment == pytest.approx(0.11)
    assert "14,749 control and 14,749 treatment users" in spec.plan.stopping_rule
    assert "21 days have passed" in spec.plan.stopping_rule
    assert spec.plan.computed_with.startswith("experiment-copilot ")


def test_recompute_is_pure_and_deterministic(spec_data):
    spec = ExperimentSpec.model_validate(spec_data)
    before = spec.model_copy(deep=True)

    first, second = recompute(spec), recompute(spec)

    assert spec == before
    assert first == second
    assert first.updated_at == spec.updated_at


def test_recompute_replaces_a_stale_plan(spec_data):
    stale = recompute(ExperimentSpec.model_validate(spec_data)).plan.model_copy(
        update={"n_control": 1, "recommended_days": 999}
    )
    spec = ExperimentSpec.model_validate(spec_data).model_copy(update={"plan": stale})

    assert recompute(spec).plan.n_control == 14749
    assert "D009" not in [issue.code for issue in validate_design(spec)]


def test_decrease_primary_plans_for_a_lower_rate(spec_data):
    spec_data["metrics"][0]["desired_direction"] = "decrease"

    plan = recompute(ExperimentSpec.model_validate(spec_data)).plan

    assert plan.p_treatment == pytest.approx(0.09)
    assert plan.n_control == 13493


def test_without_daily_users_the_plan_has_no_duration(spec_data):
    del spec_data["inputs"]["daily_eligible_users"]

    spec = recompute(ExperimentSpec.model_validate(spec_data))

    assert spec.plan.required_days is None
    assert "Analyze once" in spec.plan.stopping_rule
    assert [issue.code for issue in spec.validation] == ["D007", "D028"]


def edit(spec_data, path, value):
    """Set spec_data[path[0]][path[1]]... = value; a value of DELETE removes the key."""
    target = spec_data
    for key in path[:-1]:
        target = target[key]
    if value is DELETE:
        del target[path[-1]]
    else:
        target[path[-1]] = value


DELETE = object()
GUARDRAIL = {
    "name": "g",
    "role": "guardrail",
    "type": "binary",
    "definition": "d",
    "desired_direction": "decrease",
}


@pytest.mark.parametrize(
    ("path", "value", "code", "severity", "has_plan"),
    [
        (["variants", 1, "role"], "control", "D001", "error", True),
        (["variants"], [], "D001", "error", True),
        (["metrics", 0, "role"], "secondary", "D002", "error", False),
        (["metrics", 1, "role"], "primary", "D002", "error", False),
        (["metrics", 0, "type"], "unsupported", "D003", "error", False),
        (["inputs", "baseline_rate"], DELETE, "D004", "error", False),
        (["inputs", "mde"], DELETE, "D004", "error", False),
        (["inputs", "mde_type"], DELETE, "D004", "error", False),
        (["inputs", "baseline_rate"], user_input(1.2), "D005", "error", False),
        (["inputs", "mde"], user_input(0), "D005", "error", False),
        (["inputs", "alpha"], user_input(0.3), "D005", "error", False),
        (["inputs", "power"], user_input(0.4), "D005", "error", False),
        (["inputs", "treatment_share"], user_input(1.0), "D005", "error", False),
        (["inputs", "daily_eligible_users"], user_input(0), "D005", "error", False),
        (["inputs", "traffic_fraction"], user_input(0), "D005", "error", False),
        (["inputs", "baseline_rate"], user_input(0.95), "D005", "error", False),  # target 1.045
        (["variants", 1, "key"], "A", "D006", "error", True),
        (["metrics", 1, "name"], "signup", "D006", "error", True),
        (["inputs", "daily_eligible_users"], DELETE, "D007", "warning", True),
        (["inputs", "mde"], user_input(0.30), "D008", "info", True),  # 2 days -> 7
        (["inputs", "mde"], user_input(0.05), "D009", "warning", True),  # 63 days
        (["metrics", 1, "role"], "secondary", "D010", "warning", True),
        (["hypothesis"], None, "D011", "warning", True),
        (["hypothesis", "change"], "  ", "D011", "warning", True),
        (["metrics", 1, "type"], "unsupported", "D012", "info", True),
        (["inputs", "alpha"], user_input(0.10), "D013", "info", True),
        (["inputs", "power"], user_input(0.90), "D013", "info", True),
        (["inputs", "treatment_share"], user_input(0.4), "D014", "info", True),
    ],
)
def test_each_rule_fires_with_its_severity(spec_data, path, value, code, severity, has_plan):
    edit(spec_data, path, value if value is DELETE else copy.deepcopy(value))

    spec = recompute(ExperimentSpec.model_validate(spec_data))

    assert code in [issue.code for issue in spec.validation]
    assert {i.severity for i in spec.validation if i.code == code} == {severity}
    assert (spec.plan is not None) == has_plan


def test_more_than_three_binary_guardrails_warn(spec_data):
    spec_data["metrics"] += [GUARDRAIL | {"name": f"g{i}"} for i in range(3)]  # 4 in total

    assert "D015" in codes(spec_data)


def test_three_binary_guardrails_do_not_warn(spec_data):
    spec_data["metrics"] += [GUARDRAIL | {"name": f"g{i}"} for i in range(2)]  # 3 in total

    assert "D015" not in codes(spec_data)


def test_messages_say_what_to_change(spec_data):
    spec_data["inputs"]["baseline_rate"] = user_input(0.95)

    issues = validate_design(ExperimentSpec.model_validate(spec_data))
    [issue] = [i for i in issues if i.code != "D028"]

    assert issue.code == "D005"
    assert "104.50%" in issue.message
    assert "smaller MDE" in issue.message
    assert issue.field == "inputs.mde"


# --- new eligible units per day, week or month (D-43) --------------------------------


def test_a_monthly_figure_gives_the_duration_from_its_daily_average(spec_data):
    del spec_data["inputs"]["daily_eligible_users"]
    spec_data["inputs"]["monthly_eligible_users"] = user_input(60000)  # 2,000 a day

    spec = recompute(ExperimentSpec.model_validate(spec_data))

    assert spec.inputs.daily_eligible() == 2000
    assert (spec.plan.required_days, spec.plan.recommended_days) == (15, 21)
    assert "D007" not in codes(spec_data)


def test_a_weekly_figure_divides_by_seven(spec_data):
    del spec_data["inputs"]["daily_eligible_users"]
    spec_data["inputs"]["weekly_eligible_users"] = user_input(91)

    spec = ExperimentSpec.model_validate(spec_data)

    assert spec.inputs.daily_eligible() == 13


def test_two_volume_figures_block_confirming_and_the_duration(spec_data):
    spec_data["inputs"]["monthly_eligible_users"] = user_input(13)

    spec = recompute(ExperimentSpec.model_validate(spec_data))

    [issue] = [i for i in spec.validation if i.code == "D018"]
    assert issue.severity == "error"
    assert "daily_eligible_users, monthly_eligible_users" in issue.message
    assert spec.inputs.daily_eligible() is None
    assert spec.plan.required_days is None


def test_without_any_volume_the_warning_names_every_period(spec_data):
    del spec_data["inputs"]["daily_eligible_users"]

    spec = recompute(ExperimentSpec.model_validate(spec_data))

    [issue] = [i for i in spec.validation if i.code == "D007"]
    assert "(per day, week or month)" in issue.message


@pytest.mark.parametrize("field", ["weekly_eligible_users", "monthly_eligible_users"])
def test_period_figures_must_be_at_least_one(spec_data, field):
    del spec_data["inputs"]["daily_eligible_users"]
    spec_data["inputs"][field] = user_input(0)

    assert "D005" in codes(spec_data)


def test_an_assumed_baseline_rate_is_flagged(spec_data):
    """D-49: a guess still gives a plan, with a warning to check it at analysis."""
    spec_data["inputs"]["baseline_rate"] = {
        "value": 0.10,
        "source": "assumed",
        "evidence": "10% 정도로 가정",
    }

    spec = recompute(ExperimentSpec.model_validate(spec_data))

    [issue] = [i for i in spec.validation if i.code == "D019"]
    assert issue.severity == "warning"
    assert "control group's observed rate" in issue.message
    assert spec.plan.n_control == 14749  # the same plan as a measured 10%
