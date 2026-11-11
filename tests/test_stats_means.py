"""Continuous and ratio metrics (docs/IMPLEMENTATION_PLAN.md §6.2.1, §6.4.2, §6.5.1-§6.5.3).

Reference values worked out by hand, cross-checks against SciPy and statsmodels, and
seeded simulations of the error rate, interval coverage and power (§9.1).
"""

import math

import numpy as np
import pytest
from scipy import stats as scipy_stats
from statsmodels.stats.power import NormalIndPower

from experiment_copilot import config
from experiment_copilot.stats_means import (
    compare_means,
    compare_ratios,
    mean_feasibility,
    mean_mde_tradeoff,
    mean_sample_size,
    mean_stats,
    mean_stats_from_totals,
    min_detectable_mean,
    moments,
    ratio_stats,
    units_needed,
)


def test_moments_by_hand():
    # deviations −3, −2, −1, 0, 6: m₂ = 50/5 = 10, s = √(50/4), m₃ = 180/5 = 36, G₁ = 36/10^1.5
    n, mean, sd, skewness = moments([1, 2, 3, 4, 10])

    assert (n, mean) == (5, 4.0)
    assert sd == pytest.approx(math.sqrt(12.5))
    assert skewness == pytest.approx(36 / 10**1.5)
    assert moments([7, 7, 7])[2:] == (0.0, 0.0)
    assert moments([3])[2] == 0.0


@pytest.mark.parametrize("values", [[], [1.0, math.nan], [math.inf]])
def test_moments_refuse_empty_or_non_finite_values(values):
    with pytest.raises(ValueError):
        moments(values)


def test_welch_reference_values_from_totals():
    """§6.5.1: A n=100, mean 50, sd 20; B n=120, mean 56, sd 25."""
    control = mean_stats_from_totals("A", 100, 50, 20)
    treatment = mean_stats_from_totals("B", 120, 56, 25)

    result = compare_means("revenue", "primary", "increase", control, treatment, 0.05)

    se = math.sqrt(20**2 / 100 + 25**2 / 120)
    assert result.abs_diff == pytest.approx(6.0)
    assert result.t == pytest.approx(6 / se)
    assert result.df == pytest.approx((4 + 625 / 120) ** 2 / (16 / 99 + (625 / 120) ** 2 / 119))
    assert result.p_value == pytest.approx(0.04927591302546096, rel=1e-9)
    assert result.abs_ci == pytest.approx((0.019188013874192, 11.980811986125808), rel=1e-9)
    assert result.rel_lift == pytest.approx(0.12)
    assert result.outcome == "improvement"
    assert (result.type, result.z, result.units_needed) == ("continuous", None, 30)


def test_welch_matches_scipy_on_raw_values():
    rng = np.random.default_rng(7)
    control_values = rng.lognormal(3.0, 0.4, size=400)
    treatment_values = rng.lognormal(3.05, 0.5, size=350)

    result = compare_means(
        "time",
        "secondary",
        "increase",
        mean_stats("A", control_values),
        mean_stats("B", treatment_values),
        0.05,
    )
    reference = scipy_stats.ttest_ind(treatment_values, control_values, equal_var=False)

    assert result.t == pytest.approx(reference.statistic, rel=1e-9)
    assert result.p_value == pytest.approx(reference.pvalue, rel=1e-9)
    assert result.df == pytest.approx(reference.df, rel=1e-9)
    interval = reference.confidence_interval(0.95)
    assert result.abs_ci == pytest.approx((interval.low, interval.high), rel=1e-9)


def test_the_test_and_the_interval_agree():
    for treatment_mean in np.linspace(50, 60, 21):
        result = compare_means(
            "m",
            "primary",
            "increase",
            mean_stats_from_totals("A", 100, 50, 20),
            mean_stats_from_totals("B", 120, float(treatment_mean), 25),
            0.05,
        )
        excludes_zero = result.abs_ci[0] > 0 or result.abs_ci[1] < 0
        assert (result.p_value < 0.05) == excludes_zero


def test_ratio_reference_values_by_hand():
    """§6.5.2: x = 1,2,3,0,4 over y = 1,1,2,1,2 → R = 10/7; the linearized SD equals
    √((s_x² − 2R·s_xy + R²·s_y²)/ȳ²)."""
    x, y = np.array([1, 2, 3, 0, 4.0]), np.array([1, 1, 2, 1, 2.0])

    group = ratio_stats("A", x, y)

    ratio = 10 / 7
    cov = np.cov(x, y, ddof=1)
    expected_sd = math.sqrt((cov[0, 0] - 2 * ratio * cov[0, 1] + ratio**2 * cov[1, 1]) / 1.4**2)
    assert group.rate == pytest.approx(ratio)
    assert group.sd == pytest.approx(expected_sd)
    assert (group.users, group.conversions) == (5, None)


def test_ratio_comparison_is_a_z_test_on_the_delta_method_se():
    control = ratio_stats("A", [3, 1, 4, 1, 5] * 20, [2, 1, 2, 2, 3] * 20)
    treatment = ratio_stats("B", [4, 2, 4, 2, 6] * 20, [2, 1, 2, 2, 3] * 20)

    result = compare_ratios("clicks_per_session", "primary", "increase", control, treatment, 0.05)

    se = math.sqrt(control.sd**2 / 100 + treatment.sd**2 / 100)
    assert result.z == pytest.approx(result.abs_diff / se)
    assert result.p_value == pytest.approx(math.erfc(abs(result.z) / math.sqrt(2)))
    assert result.abs_ci == pytest.approx(
        (result.abs_diff - 1.959963984540054 * se, result.abs_diff + 1.959963984540054 * se)
    )
    assert (result.type, result.t, result.df) == ("ratio", None, None)


def test_the_delta_method_variance_matches_simulation():
    """The variance of R̂ over many experiments is close to the average sd² / n."""
    rng = np.random.default_rng(11)
    sessions = rng.poisson(3.0, size=(3000, 400)) + 1
    clicks = rng.binomial(sessions, 0.3)
    ratios, estimated = [], []
    for x, y in zip(clicks, sessions, strict=True):
        group = ratio_stats("A", x, y)
        ratios.append(group.rate)
        estimated.append(group.sd**2 / group.users)

    assert np.var(ratios, ddof=1) == pytest.approx(np.mean(estimated), rel=0.06)


def test_ratio_needs_a_positive_denominator_sum():
    with pytest.raises(ValueError, match="denominators"):
        ratio_stats("A", [1, 2], [0, 0])
    with pytest.raises(ValueError):
        ratio_stats("A", [1, 2], [1])


def test_units_needed_follows_cochrans_rule():
    assert units_needed(None) == config.MIN_UNITS_FOR_MEAN == 30
    assert units_needed(0.5) == 30  # 25 × 0.25 = 6.25
    assert units_needed(2.0) == 100
    assert units_needed(-3.0) == 225


def test_skewed_small_groups_are_not_testable():
    control = mean_stats_from_totals("A", 200, 50, 20, skewness=4.0)  # needs 400
    treatment = mean_stats_from_totals("B", 200, 70, 20, skewness=0.1)

    result = compare_means("revenue", "guardrail", "increase", control, treatment, 0.05)

    assert result.outcome == "not_testable"
    assert result.p_value is None and result.t is None
    assert result.worst_case_degradation is None
    assert result.units_needed == 400
    assert result.abs_ci[0] < result.abs_diff < result.abs_ci[1]  # still shown for reference


def test_constant_groups_are_not_testable():
    result = compare_means(
        "m", "primary", "increase", mean_stats("A", [5.0] * 40), mean_stats("B", [5.0] * 40), 0.05
    )

    assert result.outcome == "not_testable" and result.df is None


def test_guardrail_worst_case_and_relative_interval():
    result = compare_means(
        "refunds",
        "guardrail",
        "decrease",
        mean_stats_from_totals("A", 1000, 10, 8),
        mean_stats_from_totals("B", 1000, 10.4, 8),
        0.05,
    )

    assert result.outcome == "not_significant"
    assert result.worst_case_degradation == pytest.approx(result.abs_ci[1])
    low, high = result.rel_ci
    assert low < result.rel_lift < high


def test_relative_interval_needs_positive_values():
    result = compare_means(
        "profit",
        "secondary",
        "increase",
        mean_stats_from_totals("A", 100, -5, 20),
        mean_stats_from_totals("B", 100, 5, 20),
        0.05,
    )

    assert result.rel_lift is None and result.rel_ci is None


def test_sample_size_reference_and_statsmodels():
    """§6.2.1: μ = 50, σ = 100, relative 10% → Δ = 5, n = 6,280 per group."""
    size = mean_sample_size(50, 100, 0.10, "relative", "increase", 0.05, 0.80, 0.5)

    assert (size.n_control, size.n_treatment, size.n_total) == (6280, 6280, 12560)
    assert (size.p_control, size.p_treatment, size.relative_effect) == (50, 55, pytest.approx(0.1))
    exact = NormalIndPower().solve_power(effect_size=5 / 100, alpha=0.05, power=0.8, ratio=1)
    assert size.n_control == math.ceil(exact)


@pytest.mark.parametrize("share", [0.3, 0.5, 0.7])
def test_unequal_split_matches_statsmodels(share):
    k = share / (1 - share)
    size = mean_sample_size(20, 15, 2, "absolute", "decrease", 0.05, 0.9, share)

    exact = NormalIndPower().solve_power(effect_size=2 / 15, alpha=0.05, power=0.9, ratio=k)
    assert size.n_control == math.ceil(exact)
    assert size.n_treatment == math.ceil(k * exact)
    assert size.p_treatment == 18


def test_sample_size_grows_with_spread_and_shrinks_with_effect():
    base = mean_sample_size(50, 100, 0.1, "relative", "increase", 0.05, 0.8, 0.5).n_control
    assert mean_sample_size(50, 150, 0.1, "relative", "increase", 0.05, 0.8, 0.5).n_control > base
    assert mean_sample_size(50, 100, 0.2, "relative", "increase", 0.05, 0.8, 0.5).n_control < base
    assert mean_sample_size(50, 100, 0.1, "relative", "increase", 0.05, 0.9, 0.5).n_control > base
    assert mean_sample_size(50, 100, 0.1, "relative", "decrease", 0.05, 0.8, 0.5).n_control == base


@pytest.mark.parametrize(
    "args",
    [
        (0, 100, 0.1, "relative"),
        (50, 0, 0.1, "relative"),
        (50, 100, 0, "relative"),
        (50, -1, 0.1, "absolute"),
        (math.nan, 100, 0.1, "relative"),
    ],
)
def test_sample_size_refuses_impossible_inputs(args):
    with pytest.raises(ValueError):
        mean_sample_size(*args, "increase", 0.05, 0.8, 0.5)


def test_min_detectable_mean_round_trips_the_sample_size():
    size = mean_sample_size(50, 100, 0.1, "relative", "increase", 0.05, 0.8, 0.5)

    target = min_detectable_mean(
        50, 100, size.n_control, size.n_treatment, "increase", 0.05, 0.8, 0.5
    )

    assert 50 < target <= 55
    assert target == pytest.approx(55, rel=1e-4)
    again = mean_sample_size(50, 100, target - 50, "absolute", "increase", 0.05, 0.8, 0.5)
    assert again.n_control <= size.n_control + 1


def test_min_detectable_mean_has_no_decrease_below_zero_or_without_units():
    assert min_detectable_mean(5, 100, 50, 50, "decrease", 0.05, 0.8, 0.5) is None
    assert min_detectable_mean(5, 100, 0, 0, "increase", 0.05, 0.8, 0.5) is None
    assert min_detectable_mean(5, 100, 50, 50, "increase", 0.05, 0.8, 0.5) > 5


def test_mde_tradeoff_rows_follow_the_grid():
    options = mean_mde_tradeoff(50, 100, "increase", 0.05, 0.8, 0.5, daily_eligible_users=500)

    assert [o.relative_mde for o in options] == list(config.MDE_GRID_RELATIVE)
    assert options[2].sample_size.n_control == 6280
    assert options[2].duration.required_days == math.ceil(12560 / 500)
    assert [o.sample_size.n_control for o in options] == sorted(
        (o.sample_size.n_control for o in options), reverse=True
    )


def test_feasibility_marks_cells_short_of_the_approximation():
    table = mean_feasibility(50, 100, 3.0, 20, 1.0, "increase", 0.05, 0.8, 0.5)

    [row] = table.rows
    assert row.p_control == 50
    assert all(target > 50 for target in row.p_treatment)
    needed = units_needed(3.0)  # 225 per group
    assert row.rough == [min(h.n_control, h.n_treatment) < needed for h in table.horizons]
    assert row.rough[0] and not row.rough[-1]


# --- simulations (seeded, vectorized where it matters) ---------------------------------


def _welch_results(control_draws, treatment_draws, alpha=0.05):
    for c, t in zip(control_draws, treatment_draws, strict=True):
        yield compare_means(
            "m", "primary", "increase", mean_stats("A", c), mean_stats("B", t), alpha
        )


def test_welch_type_one_error_on_skewed_values_with_enough_units():
    """Lognormal(σ=0.5) has skewness about 1.75 (77 units). A sample's skewness varies a
    lot (up to about 5 here), so 1,000 per group keep every sample within the rule."""
    rng = np.random.default_rng(2026)
    draws = rng.lognormal(0, 0.5, size=(2, 2000, 1000))

    results = list(_welch_results(draws[0], draws[1]))

    assert all(r.p_value is not None for r in results)
    rate = np.mean([r.p_value < 0.05 for r in results])
    assert 0.035 <= rate <= 0.065


def test_welch_interval_coverage_with_unequal_spread():
    rng = np.random.default_rng(31)
    control = rng.normal(10, 2, size=(2000, 60))
    treatment = rng.normal(11, 5, size=(2000, 80))

    covered = [r.abs_ci[0] <= 1 <= r.abs_ci[1] for r in _welch_results(control, treatment)]

    assert 0.935 <= np.mean(covered) <= 0.965


def test_power_at_the_planned_sample_size():
    size = mean_sample_size(50, 100, 0.2, "relative", "increase", 0.05, 0.8, 0.5)  # n = 1,570
    rng = np.random.default_rng(5)
    control = rng.normal(50, 100, size=(1500, size.n_control))
    treatment = rng.normal(60, 100, size=(1500, size.n_treatment))

    detected = [r.outcome == "improvement" for r in _welch_results(control, treatment)]

    assert 0.77 <= np.mean(detected) <= 0.83


def test_ratio_interval_coverage():
    rng = np.random.default_rng(13)
    covered = []
    for _ in range(1500):
        sessions_c = rng.poisson(3.0, 500) + 1
        sessions_t = rng.poisson(3.0, 500) + 1
        control = ratio_stats("A", rng.binomial(sessions_c, 0.30), sessions_c)
        treatment = ratio_stats("B", rng.binomial(sessions_t, 0.33), sessions_t)
        result = compare_ratios("ctr", "primary", "increase", control, treatment, 0.05)
        covered.append(result.abs_ci[0] <= 0.03 <= result.abs_ci[1])

    assert 0.935 <= np.mean(covered) <= 0.965
