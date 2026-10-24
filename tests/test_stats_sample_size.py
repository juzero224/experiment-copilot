"""Tests for stats.sample_size and stats.duration (docs/IMPLEMENTATION_PLAN.md §6.2, §6.3, §9).

REFERENCE values were computed independently with the standard library
(statistics.NormalDist) using the same unpooled-variance formula.
"""

import math

import pytest
from scipy.stats import norm
from statsmodels.stats.proportion import samplesize_proportions_2indep_onetail

from experiment_copilot.stats import duration, sample_size, target_rate

# p_control, mde, mde_type, direction, alpha, power, treatment_share, n_control, n_treatment
REFERENCE = [
    (0.10, 0.10, "relative", "increase", 0.05, 0.80, 0.5, 14749, 14749),
    (0.10, 0.10, "relative", "decrease", 0.05, 0.80, 0.5, 13493, 13493),
    (0.10, 0.01, "absolute", "increase", 0.05, 0.80, 0.5, 14749, 14749),
    (0.10, 0.10, "relative", "increase", 0.05, 0.80, 0.3, 24994, 10712),
    (0.03, 0.20, "relative", "increase", 0.01, 0.90, 0.5, 26372, 26372),
    (0.60, 0.05, "absolute", "decrease", 0.10, 0.80, 0.5, 1206, 1206),
]
REFERENCE_FIELDS = "p_c, mde, mde_type, direction, alpha, power, share, n_c, n_t"

BASE = {
    "p_control": 0.10,
    "mde": 0.10,
    "mde_type": "relative",
    "direction": "increase",
    "alpha": 0.05,
    "power": 0.80,
    "treatment_share": 0.5,
}


def total(**changes) -> int:
    return sample_size(**(BASE | changes)).n_total


def power_at(n_c, n_t, p_c, p_t, alpha) -> float:
    """Power of the unpooled two-sided z-test, ignoring the negligible far tail."""
    se = math.sqrt(p_c * (1 - p_c) / n_c + p_t * (1 - p_t) / n_t)
    return norm.cdf(abs(p_t - p_c) / se - norm.ppf(1 - alpha / 2))


@pytest.mark.parametrize(REFERENCE_FIELDS, REFERENCE)
def test_sample_size_matches_independent_reference(
    p_c, mde, mde_type, direction, alpha, power, share, n_c, n_t
):
    result = sample_size(p_c, mde, mde_type, direction, alpha, power, share)

    assert (result.n_control, result.n_treatment) == (n_c, n_t)
    assert result.n_total == n_c + n_t


@pytest.mark.parametrize(REFERENCE_FIELDS, REFERENCE)
def test_sample_size_is_smallest_that_reaches_target_power(
    p_c, mde, mde_type, direction, alpha, power, share, n_c, n_t
):
    result = sample_size(p_c, mde, mde_type, direction, alpha, power, share)
    p_t = result.p_treatment
    k = share / (1 - share)

    assert power_at(result.n_control, result.n_treatment, p_c, p_t, alpha) >= power
    assert power_at(result.n_control - 1, k * (result.n_control - 1), p_c, p_t, alpha) < power


@pytest.mark.parametrize("p_c", [0.02, 0.10, 0.30, 0.60])
@pytest.mark.parametrize("relative_mde", [0.02, 0.05, 0.10])
@pytest.mark.parametrize("direction", ["increase", "decrease"])
@pytest.mark.parametrize("share", [0.4, 0.5, 0.6])
def test_sample_size_is_close_to_statsmodels_pooled_formula(p_c, relative_mde, direction, share):
    """statsmodels uses pooled variance under H0, so results differ slightly (§9.2: ≤ 2%).

    The gap between the two formulas grows with the effect size and with unequal
    allocation (measured worst cases: 1.45% at 40-60% allocation and relative MDE 10%,
    3.1% at relative MDE 20%, 6.2% at 30%), so this check covers 40-60% allocation and
    relative MDE up to 10%. Exactness outside that range is covered by the reference and
    smallest-n tests above, which use the same assumptions as the implementation.
    """
    result = sample_size(p_c, relative_mde, "relative", direction, 0.05, 0.80, share)
    k = share / (1 - share)

    # statsmodels: p1 = prop2 + diff is the treatment, and nobs2 = ratio * nobs1 the control.
    expected_n_treatment = samplesize_proportions_2indep_onetail(
        result.p_treatment - p_c, p_c, 0.80, ratio=1 / k, alpha=0.05
    )

    assert result.n_treatment == pytest.approx(expected_n_treatment, rel=0.02)


def test_smaller_mde_needs_more_users():
    assert total(mde=0.05) > total() > total(mde=0.20)


def test_higher_power_needs_more_users():
    assert total(power=0.90) > total() > total(power=0.70)


def test_lower_alpha_needs_more_users():
    assert total(alpha=0.01) > total() > total(alpha=0.10)


def test_equal_allocation_gives_equal_groups():
    result = sample_size(**BASE)

    assert result.n_control == result.n_treatment


def test_unequal_allocation_needs_more_users_in_total():
    assert total(treatment_share=0.3) > total()
    assert total(treatment_share=0.7) > total()


@pytest.mark.parametrize(
    ("mde", "mde_type", "direction", "expected"),
    [
        (0.10, "relative", "increase", 0.11),
        (0.10, "relative", "decrease", 0.09),
        (0.02, "absolute", "increase", 0.12),
        (0.02, "absolute", "decrease", 0.08),
    ],
)
def test_target_rate_follows_metric_direction(mde, mde_type, direction, expected):
    assert target_rate(0.10, mde, mde_type, direction) == pytest.approx(expected)


def test_decrease_direction_reports_negative_effect():
    result = sample_size(**(BASE | {"direction": "decrease"}))

    assert result.p_treatment == pytest.approx(0.09)
    assert result.absolute_effect == pytest.approx(-0.01)
    assert result.relative_effect == pytest.approx(-0.10)


@pytest.mark.parametrize(
    "changes",
    [
        {"p_control": 0.0},
        {"p_control": 1.0},
        {"mde": 0.0},
        {"mde": -0.1},
        {"alpha": 0.0},
        {"power": 1.0},
        {"treatment_share": 0.0},
        {"treatment_share": 1.0},
        {"p_control": 0.95},  # target rate 1.045
        {"mde_type": "absolute", "direction": "decrease"},  # target rate 0.0
    ],
)
def test_invalid_inputs_raise(changes):
    with pytest.raises(ValueError):
        sample_size(**(BASE | changes))


@pytest.mark.parametrize(
    ("n_total", "daily_users", "fraction", "required", "recommended"),
    [
        (29498, 2000, 1.0, 15, 21),  # signup scenario
        (7678, 2000, 1.0, 4, 7),  # raised to the minimum duration
        (115520, 2000, 1.0, 58, 63),
        (14000, 1000, 1.0, 14, 14),  # exactly two weeks
        (29498, 2000, 0.5, 30, 35),  # half of the eligible users enter the experiment
        (290, 100, 0.29, 10, 14),  # 290 / (100 * 0.29) is 10.000000000000002 in floats
    ],
)
def test_duration(n_total, daily_users, fraction, required, recommended):
    result = duration(n_total, daily_users, fraction)

    assert (result.required_days, result.recommended_days) == (required, recommended)


@pytest.mark.parametrize(("daily_users", "fraction"), [(0, 1.0), (2000, 0.0), (2000, 1.5)])
def test_duration_invalid_inputs_raise(daily_users, fraction):
    with pytest.raises(ValueError):
        duration(29498, daily_users, fraction)
