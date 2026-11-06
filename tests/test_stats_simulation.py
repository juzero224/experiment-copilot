"""Monte Carlo checks of stats.compare_proportions (docs/IMPLEMENTATION_PLAN.md §9.1, §9.2).

Group counts are drawn with NumPy (fixed seeds); every replicate goes through
compare_proportions itself. Tolerances are the §9.2 limits for 20,000 replicates.
"""

import numpy as np
import pytest

from experiment_copilot.stats import compare_proportions, group_stats, sample_size

REPLICATES = 20_000
ALPHA = 0.05


def simulate(seed, p_control, p_treatment, n_control, n_treatment):
    """Shares of replicates that reject at ALPHA, whose difference interval covers the true
    difference, and whose relative-lift interval covers the true relative lift."""
    rng = np.random.default_rng(seed)
    controls = rng.binomial(n_control, p_control, REPLICATES)
    treatments = rng.binomial(n_treatment, p_treatment, REPLICATES)
    truth = p_treatment - p_control
    relative_truth = p_treatment / p_control - 1
    rejected = covered = covered_relative = 0
    for x_c, x_t in zip(controls.tolist(), treatments.tolist(), strict=True):
        result = compare_proportions(
            "m",
            "primary",
            "increase",
            group_stats("A", n_control, x_c),
            group_stats("B", n_treatment, x_t),
            ALPHA,
        )
        assert result.p_value is not None  # these sizes always meet the approximation
        rejected += result.p_value < ALPHA
        covered += result.abs_ci[0] <= truth <= result.abs_ci[1]
        covered_relative += result.rel_ci[0] <= relative_truth <= result.rel_ci[1]
    return rejected / REPLICATES, covered / REPLICATES, covered_relative / REPLICATES


def test_type_one_error_rate_in_an_a_a_test():
    rejected, covered, covered_relative = simulate(20261106, 0.10, 0.10, 5000, 5000)

    assert rejected == pytest.approx(ALPHA, abs=0.01)
    assert covered == pytest.approx(1 - ALPHA, abs=0.01)
    assert covered_relative == pytest.approx(1 - ALPHA, abs=0.01)


def test_power_at_the_planned_sample_size():
    plan = sample_size(0.10, 0.10, "relative", "increase", ALPHA, 0.80, 0.5)
    rejected, covered, covered_relative = simulate(
        20261107, plan.p_control, plan.p_treatment, plan.n_control, plan.n_treatment
    )

    assert rejected == pytest.approx(0.80, abs=0.015)
    assert covered == pytest.approx(1 - ALPHA, abs=0.01)
    assert covered_relative == pytest.approx(1 - ALPHA, abs=0.01)


def test_interval_coverage_with_unequal_groups_and_a_low_rate():
    _, covered, covered_relative = simulate(20261108, 0.03, 0.036, 6000, 14000)

    assert covered == pytest.approx(1 - ALPHA, abs=0.01)
    assert covered_relative == pytest.approx(1 - ALPHA, abs=0.01)
