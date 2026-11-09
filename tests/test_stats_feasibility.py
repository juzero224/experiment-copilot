"""Tests for stats.min_detectable_rate and stats.feasibility (docs/IMPLEMENTATION_PLAN.md
§6.4.1, D-44) and for durations from a daily average below one (D-43)."""

import math

import pytest
from scipy.optimize import brentq
from scipy.stats import norm

from experiment_copilot import config
from experiment_copilot.stats import duration, feasibility, min_detectable_rate, sample_size

DEFAULTS = {"alpha": 0.05, "power": 0.80, "treatment_share": 0.5}


def solved_numerically(p_control, n, direction, alpha, power, treatment_share):
    """The same formula (§6.2) solved with brentq instead of the quadratic."""
    k = treatment_share / (1 - treatment_share)
    z2 = (norm.ppf(1 - alpha / 2) + norm.ppf(power)) ** 2

    def gap(p_treatment):
        variance = p_control * (1 - p_control) + p_treatment * (1 - p_treatment) / k
        return z2 * variance / (p_treatment - p_control) ** 2 - n

    if direction == "increase":
        return brentq(gap, p_control + 1e-9, 1 - 1e-12, xtol=1e-14)
    return brentq(gap, 1e-12, p_control - 1e-9, xtol=1e-14)


def test_reference_value_from_the_quadratic():
    """p_c = 0.3, 160 per group: z² = 7.848879, a = 167.848879, b = 103.848879,
    c = 12.751735, so p_t = (b + √(b² - 4ac)) / 2a = 0.449806 (worked by hand)."""
    rate = min_detectable_rate(0.30, 160, 160, "increase", **DEFAULTS)

    assert rate == pytest.approx(0.449806, abs=1e-6)


@pytest.mark.parametrize("direction", ["increase", "decrease"])
@pytest.mark.parametrize("p_control", [0.05, 0.1, 0.3, 0.5, 0.7, 0.9])
@pytest.mark.parametrize(("n_control", "n_treatment", "share"), [(160, 160, 0.5), (500, 200, 0.3)])
def test_matches_a_numerical_solution(direction, p_control, n_control, n_treatment, share):
    k = share / (1 - share)
    n = min(n_control, n_treatment / k)
    rate = min_detectable_rate(p_control, n_control, n_treatment, direction, 0.05, 0.8, share)

    if rate is None:  # then no rate in (0, 1) gets the needed sample down to n
        edge = 1 - 1e-9 if direction == "increase" else 1e-9
        z2 = (norm.ppf(0.975) + norm.ppf(0.8)) ** 2
        needed_at_edge = z2 * (p_control * (1 - p_control) + edge * (1 - edge) / k)
        assert needed_at_edge / (edge - p_control) ** 2 > n
    else:
        expected = solved_numerically(p_control, n, direction, 0.05, 0.8, share)
        assert rate == pytest.approx(expected, rel=1e-9)


@pytest.mark.parametrize("direction", ["increase", "decrease"])
@pytest.mark.parametrize("p_control", [0.1, 0.3, 0.5])
@pytest.mark.parametrize("n", [100, 160, 1000, 14749])  # all above the boundary
def test_sample_size_at_the_detectable_rate_fits_the_groups(direction, p_control, n):
    rate = min_detectable_rate(p_control, n, n, direction, **DEFAULTS)
    size = sample_size(p_control, abs(rate - p_control), "absolute", direction, **DEFAULTS)

    assert size.n_control <= n + 1  # equal up to float noise in the ceiling
    assert size.n_treatment <= n + 1
    # Any closer rate needs more units than there are.
    closer = p_control + (rate - p_control) * 0.99
    tighter = sample_size(p_control, abs(closer - p_control), "absolute", direction, **DEFAULTS)
    assert tighter.n_control > n


def test_the_signup_plan_round_trips():
    """14,749 per group is what +10% relative on 10% needs (§6.2 reference)."""
    rate = min_detectable_rate(0.10, 14749, 14749, "increase", **DEFAULTS)

    assert rate == pytest.approx(0.11, abs=1e-5)


def test_more_units_detect_smaller_changes():
    rates = [min_detectable_rate(0.3, n, n, "increase", **DEFAULTS) for n in (20, 80, 320, 1280)]

    assert rates == sorted(rates, reverse=True)
    assert all(rate > 0.3 for rate in rates)


@pytest.mark.parametrize(
    ("p_control", "direction"), [(0.5, "increase"), (0.9, "increase"), (0.1, "decrease")]
)
def test_nothing_is_detectable_below_the_boundary(p_control, direction):
    z2 = (norm.ppf(0.975) + norm.ppf(0.8)) ** 2
    ratio = p_control / (1 - p_control) if direction == "increase" else (1 - p_control) / p_control
    boundary = z2 * ratio  # n must exceed this for a root inside (0, 1)

    below = math.floor(boundary)
    above = math.floor(boundary) + 1
    assert min_detectable_rate(p_control, below, below, direction, **DEFAULTS) is None
    assert min_detectable_rate(p_control, above, above, direction, **DEFAULTS) is not None


@pytest.mark.parametrize(
    "changes",
    [{"p_control": 0}, {"p_control": 1}, {"n_control": -1}, {"alpha": 0}, {"treatment_share": 1}],
)
def test_invalid_inputs_raise(changes):
    args = {"p_control": 0.3, "n_control": 100, "n_treatment": 100, "direction": "increase"}
    with pytest.raises(ValueError):
        min_detectable_rate(**(args | DEFAULTS | changes))


@pytest.mark.parametrize(
    ("daily", "days"),
    [
        (2000, (14, 28, 56)),  # 14,000 per group in two weeks
        (5, (56, 91, 182)),  # 140 per group in eight weeks, 70 in four
        (2, (91, 182, 364)),  # 100 per group first reached at six months: the last three
        (13 / 30, (91, 182, 364)),  # 13 a month never reaches 100 per group in a year
    ],
)
def test_horizons_follow_the_volume(daily, days):
    result = feasibility([0.3], daily, 1.0, "increase", **DEFAULTS)

    assert tuple(h.days for h in result.horizons) == days
    assert all(h.days in config.HORIZON_GRID_DAYS for h in result.horizons)


def test_units_per_horizon_are_rounded_down_and_split_by_the_share():
    result = feasibility([0.3], 13 / 30, 1.0, "increase", 0.05, 0.8, 0.5)

    # 13 / 30 a day: 39.43 in 91 days, 78.87 in 182, 157.73 in 364.
    assert [(h.n_control, h.n_treatment) for h in result.horizons] == [
        (20, 19),
        (39, 39),
        (79, 78),
    ]


def test_cells_are_the_detectable_rate_for_each_baseline_and_horizon():
    result = feasibility(list(config.BASELINE_GRID), 13 / 30, 1.0, "increase", **DEFAULTS)

    assert [row.p_control for row in result.rows] == list(config.BASELINE_GRID)
    for row in result.rows:
        for rate, h in zip(row.p_treatment, result.horizons, strict=True):
            expected = min_detectable_rate(
                row.p_control, h.n_control, h.n_treatment, "increase", **DEFAULTS
            )
            assert rate == expected
    thirty = result.rows[config.BASELINE_GRID.index(0.30)]
    assert thirty.p_treatment[-1] == pytest.approx(0.515, abs=1e-3)  # a year: 30% -> 51.5%


def test_rough_marks_cells_with_too_few_expected_successes_or_failures():
    result = feasibility([0.05, 0.5], 13 / 30, 1.0, "increase", **DEFAULTS)

    # 20 control units at 5% expect one success: far below MIN_CELL_COUNT.
    assert result.rows[0].rough[0] is True
    # 79 and 78 units at 50% and about 71% expect 22 failures or more.
    assert result.rows[1].rough[-1] is False


def test_a_cell_with_nothing_detectable_is_none_and_not_rough():
    result = feasibility([0.95], 13 / 30, 1.0, "increase", **DEFAULTS)

    assert result.rows[0].p_treatment[0] is None
    assert result.rows[0].rough[0] is False


@pytest.mark.parametrize(("daily", "fraction"), [(0, 1.0), (-1, 1.0), (2, 0.0), (2, 1.5)])
def test_feasibility_invalid_volume_raises(daily, fraction):
    with pytest.raises(ValueError):
        feasibility([0.3], daily, fraction, "increase", **DEFAULTS)


def test_duration_accepts_a_daily_average_below_one():
    """13 accounts a month (D-43): 320 units take 739 days."""
    result = duration(320, 13 / 30, 1.0)

    assert (result.required_days, result.recommended_days) == (739, 742)


def test_duration_rejects_a_negative_daily_average():
    with pytest.raises(ValueError):
        duration(320, -0.5, 1.0)
