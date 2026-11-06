"""Tests for stats.compare_proportions (docs/IMPLEMENTATION_PLAN.md §6.5, §6.7.1, §9).

Reference values are the rounded figures in §6.5. The cross-check uses statsmodels
test_proportions_2indep and confint_proportions_2indep with method="wald": the Wald test
with separate (unpooled) variance estimates for the two groups and the matching Wald
interval for the difference, which is the same method as ours. Comparisons with it use
the 1e-6 tolerance for a different library (§9.2).
"""

import math

import pytest
from statsmodels.stats import proportion  # imported as a module so pytest skips test_* names

from experiment_copilot import config
from experiment_copilot.stats import (
    TEST_METHOD,
    compare_proportions,
    group_stats,
    meets_normal_approximation,
)

PP = 1e-2  # one percentage point as a fraction


def compare(x_c, n_c, x_t, n_t, *, role="primary", direction="increase", alpha=0.05):
    return compare_proportions(
        "signup",
        role,
        direction,
        group_stats("A", n_c, x_c),
        group_stats("B", n_t, x_t),
        alpha,
    )


def test_scenario_b_primary_matches_the_reference():
    result = compare(1480, 14800, 1640, 14760)

    assert result.abs_diff == pytest.approx(1.111 * PP, abs=5e-6)
    assert result.abs_ci[0] == pytest.approx(0.411 * PP, abs=5e-6)
    assert result.abs_ci[1] == pytest.approx(1.812 * PP, abs=5e-6)
    assert result.z == pytest.approx(3.109, abs=5e-4)
    assert result.p_value == pytest.approx(0.00188, abs=5e-6)
    assert result.rel_lift == pytest.approx(0.111, abs=5e-4)
    assert result.rel_ci == pytest.approx((0.040, 0.187), abs=5e-4)
    assert result.outcome == "improvement"
    assert result.worst_case_degradation is None  # not a guardrail
    assert result.method == TEST_METHOD


def test_scenario_b_guardrail_matches_the_reference():
    result = compare(148, 14800, 151, 14760, role="guardrail", direction="decrease")

    assert result.abs_diff == pytest.approx(0.023 * PP, abs=5e-6)
    assert result.abs_ci[0] == pytest.approx(-0.205 * PP, abs=5e-6)
    assert result.abs_ci[1] == pytest.approx(0.251 * PP, abs=5e-6)
    assert result.p_value == pytest.approx(0.843, abs=5e-4)
    assert result.outcome == "not_significant"
    assert result.worst_case_degradation == pytest.approx(0.251 * PP, abs=5e-6)


def test_interim_observation_matches_the_reference():
    result = compare(900, 9000, 1000, 9000)

    assert result.abs_diff == pytest.approx(1.111 * PP, abs=5e-6)
    assert result.abs_ci[0] == pytest.approx(0.214 * PP, abs=5e-6)
    assert result.abs_ci[1] == pytest.approx(2.009 * PP, abs=5e-6)
    assert result.p_value == pytest.approx(0.0153, abs=5e-5)


CROSS_CHECK = [
    (1480, 14800, 1640, 14760),
    (148, 14800, 151, 14760),
    (900, 9000, 1000, 9000),
    (5000, 10000, 4800, 10000),
    (300, 24994, 290, 10712),
    (55, 1000, 30, 400),
    (12, 500, 30, 520),
]


@pytest.mark.parametrize(("x_c", "n_c", "x_t", "n_t"), CROSS_CHECK)
@pytest.mark.parametrize("alpha", [0.05, 0.01, 0.10])
def test_matches_statsmodels_wald_test_and_interval(x_c, n_c, x_t, n_t, alpha):
    result = compare(x_c, n_c, x_t, n_t, alpha=alpha)
    test = proportion.test_proportions_2indep(x_t, n_t, x_c, n_c, method="wald", compare="diff")
    low, high = proportion.confint_proportions_2indep(
        x_t, n_t, x_c, n_c, method="wald", compare="diff", alpha=alpha
    )

    assert result.z == pytest.approx(test.statistic, abs=1e-6)
    assert result.p_value == pytest.approx(test.pvalue, abs=1e-6)
    assert result.abs_ci == pytest.approx((low, high), abs=1e-6)


@pytest.mark.parametrize(("x_c", "n_c", "x_t", "n_t"), CROSS_CHECK)
@pytest.mark.parametrize("alpha", [0.05, 0.01])
def test_relative_interval_matches_statsmodels_log_ratio_interval(x_c, n_c, x_t, n_t, alpha):
    """statsmodels method="log" for compare="ratio" is the same delta-method interval on
    the log of the ratio, so subtracting 1 gives our relative-lift interval."""
    result = compare(x_c, n_c, x_t, n_t, alpha=alpha)
    low, high = proportion.confint_proportions_2indep(
        x_t, n_t, x_c, n_c, method="log", compare="ratio", alpha=alpha
    )

    assert result.rel_ci == pytest.approx((low - 1, high - 1), abs=1e-6)
    assert result.rel_ci[0] < result.rel_lift < result.rel_ci[1]


@pytest.mark.parametrize(("x_c", "n_c", "x_t", "n_t"), CROSS_CHECK)
def test_test_and_interval_always_agree(x_c, n_c, x_t, n_t):
    for alpha in (0.20, 0.10, 0.05, 0.01, 0.001):
        result = compare(x_c, n_c, x_t, n_t, alpha=alpha)
        excludes_zero = result.abs_ci[0] > 0 or result.abs_ci[1] < 0

        assert (result.p_value < alpha) == excludes_zero


def test_swapping_the_groups_flips_the_sign_and_keeps_the_p_value():
    forward = compare(1480, 14800, 1640, 14760)
    backward = compare(1640, 14760, 1480, 14800)

    assert backward.abs_diff == pytest.approx(-forward.abs_diff, abs=1e-15)
    assert backward.abs_ci == pytest.approx((-forward.abs_ci[1], -forward.abs_ci[0]), abs=1e-15)
    assert backward.p_value == pytest.approx(forward.p_value, rel=1e-12)


def test_a_smaller_alpha_widens_the_interval():
    width = {
        a: (r := compare(1480, 14800, 1640, 14760, alpha=a)).abs_ci[1] - r.abs_ci[0]
        for a in (0.10, 0.05, 0.01)
    }

    assert width[0.10] < width[0.05] < width[0.01]


@pytest.mark.parametrize(
    ("x_t", "direction", "outcome"),
    [
        (1640, "increase", "improvement"),
        (1640, "decrease", "degradation"),
        (1320, "increase", "degradation"),
        (1320, "decrease", "improvement"),
        (1500, "increase", "not_significant"),
        (1500, "decrease", "not_significant"),
    ],
)
def test_outcome_follows_significance_and_the_desired_direction(x_t, direction, outcome):
    assert compare(1480, 14800, x_t, 14760, direction=direction).outcome == outcome


@pytest.mark.parametrize(
    ("x_t", "direction", "expected"),
    [
        (1500, "increase", "low"),  # interval reaches below 0: a drop is possible
        (1500, "decrease", "high"),  # interval reaches above 0: a rise is possible
        (1640, "increase", None),  # interval entirely on the improving side
        (1320, "decrease", None),
    ],
)
def test_worst_case_degradation_is_the_harmful_end_of_the_interval(x_t, direction, expected):
    result = compare(1480, 14800, x_t, 14760, role="guardrail", direction=direction)

    if expected is None:
        assert result.worst_case_degradation is None
    else:
        end = result.abs_ci[0] if expected == "low" else result.abs_ci[1]
        assert result.worst_case_degradation == end


def test_worst_case_degradation_is_only_for_guardrails():
    for role in ("primary", "secondary"):
        assert compare(1480, 14800, 1500, 14760, role=role).worst_case_degradation is None


@pytest.mark.parametrize(("x_c", "x_t"), [(0, 0), (100, 100)])
def test_zero_standard_error_is_not_testable(x_c, x_t):
    result = compare(x_c, 100, x_t, 100, role="guardrail")

    assert result.outcome == "not_testable"
    assert (result.z, result.p_value, result.worst_case_degradation) == (None, None, None)


@pytest.mark.parametrize(
    ("x_c", "n_c", "x_t", "n_t"),
    [
        (9, 1000, 30, 1000),  # 9 control conversions
        (30, 1000, 9, 1000),
        (995, 1000, 980, 1000),  # 5 control non-conversions
        (0, 1000, 20, 1000),
    ],
)
def test_below_the_normal_approximation_condition_is_not_testable(x_c, n_c, x_t, n_t):
    result = compare(x_c, n_c, x_t, n_t)

    assert result.outcome == "not_testable"
    assert result.p_value is None


def test_the_approximation_condition_includes_its_boundary():
    edge = config.MIN_CELL_COUNT

    assert meets_normal_approximation(group_stats("A", 1000, edge), group_stats("B", 1000, 990))
    assert not meets_normal_approximation(group_stats("A", 1000, edge - 1))
    assert compare(edge, 1000, 30, 1000).p_value is not None


def test_relative_lift_needs_a_nonzero_control_rate():
    assert compare(0, 1000, 20, 1000).rel_lift is None
    assert compare(100, 1000, 120, 1000).rel_lift == pytest.approx(0.2)


@pytest.mark.parametrize(("x_c", "x_t"), [(0, 20), (20, 0), (0, 0)])
def test_relative_interval_needs_conversions_in_both_groups(x_c, x_t):
    assert compare(x_c, 1000, x_t, 1000).rel_ci is None


def test_relative_interval_is_computed_even_below_the_approximation_condition():
    result = compare(5, 1000, 9, 1000)

    assert result.outcome == "not_testable"
    assert result.rel_ci is not None


def test_group_stats_computes_the_rate():
    group = group_stats("A", 14800, 1480)

    assert (group.variant, group.users, group.conversions) == ("A", 14800, 1480)
    assert math.isclose(group.rate, 0.1)


@pytest.mark.parametrize(("users", "conversions"), [(0, 0), (10, 11), (10, -1)])
def test_impossible_counts_raise(users, conversions):
    with pytest.raises(ValueError):
        group_stats("A", users, conversions)


@pytest.mark.parametrize("alpha", [0.0, 1.0, -0.1])
def test_alpha_outside_zero_one_raises(alpha):
    with pytest.raises(ValueError, match="alpha"):
        compare(1480, 14800, 1640, 14760, alpha=alpha)


def test_hand_built_groups_are_checked_too():
    bad = group_stats("A", 100, 10).model_copy(update={"conversions": 200})

    with pytest.raises(ValueError, match="conversions"):
        compare_proportions("m", "primary", "increase", bad, group_stats("B", 100, 20), 0.05)
