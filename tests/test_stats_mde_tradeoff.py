"""Tests for stats.mde_tradeoff (docs/IMPLEMENTATION_PLAN.md §6.4)."""

import pytest

from experiment_copilot import config
from experiment_copilot.stats import mde_tradeoff, sample_size

DEFAULTS = {"alpha": 0.05, "power": 0.80, "treatment_share": 0.5}


def test_matches_the_example_table_in_the_project_overview():
    """docs/PROJECT_OVERVIEW.md §7.1: baseline 10%, 2,000 new eligible users per day."""
    options = mde_tradeoff(0.10, "increase", **DEFAULTS, daily_eligible_users=2000)

    rows = [
        (
            o.relative_mde,
            o.sample_size.n_control,
            o.duration.required_days,
            o.duration.recommended_days,
            o.exceeds_max_days,
        )
        for o in options
    ]
    assert rows == [
        (0.02, 356332, 357, 357, True),
        (0.05, 57760, 58, 63, True),
        (0.10, 14749, 15, 21, False),
        (0.15, 6690, 7, 7, False),
        (0.20, 3839, 4, 7, False),
        (0.30, 1772, 2, 7, False),
    ]


def test_candidates_come_from_the_config_grid():
    options = mde_tradeoff(0.10, "increase", **DEFAULTS)

    assert tuple(o.relative_mde for o in options) == config.MDE_GRID_RELATIVE


def test_each_row_equals_a_direct_sample_size_call():
    for option in mde_tradeoff(0.10, "decrease", **DEFAULTS):
        direct = sample_size(0.10, option.relative_mde, "relative", "decrease", **DEFAULTS)
        assert option.sample_size == direct


def test_rows_with_target_rate_of_one_or_more_are_left_out():
    options = mde_tradeoff(0.80, "increase", **DEFAULTS)

    # 0.80 * 1.30 = 1.04 is impossible, so the 30% row is dropped.
    assert [o.relative_mde for o in options] == [0.02, 0.05, 0.10, 0.15, 0.20]


def test_decrease_direction_targets_lower_rates():
    options = mde_tradeoff(0.10, "decrease", **DEFAULTS)

    assert all(o.sample_size.p_treatment < 0.10 for o in options)


def test_without_daily_users_there_is_no_duration():
    options = mde_tradeoff(0.10, "increase", **DEFAULTS)

    assert all(o.duration is None and not o.exceeds_max_days for o in options)


def test_traffic_fraction_is_applied_to_durations():
    full = mde_tradeoff(0.10, "increase", **DEFAULTS, daily_eligible_users=2000)
    half = mde_tradeoff(
        0.10, "increase", **DEFAULTS, daily_eligible_users=2000, traffic_fraction=0.5
    )

    assert [h.duration.required_days for h in half] == [
        pytest.approx(f.duration.required_days * 2, abs=1) for f in full
    ]


@pytest.mark.parametrize("p_control", [0.0, 1.0, -0.1])
def test_invalid_baseline_raises_instead_of_returning_no_rows(p_control):
    with pytest.raises(ValueError):
        mde_tradeoff(p_control, "increase", **DEFAULTS)
