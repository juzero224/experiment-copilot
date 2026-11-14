"""Heterogeneity between segments (docs/IMPLEMENTATION_PLAN.md §6.10, D-69): reference
values, statsmodels cross-checks, and Monte Carlo checks of the false positive rate and
of the corrected intervals' joint coverage. Every replicate goes through the analysis's
own comparison."""

import math

import numpy as np
import pytest
from statsmodels.stats.meta_analysis import combine_effects

from experiment_copilot.analysis_models import GroupStats, MetricResult
from experiment_copilot.stats import compare_proportions, group_stats
from experiment_copilot.stats_segments import heterogeneity, unit_variance

REPLICATES = 20_000
ALPHA = 0.05


def segment(diff: float, sd: float, users: int = 200, outcome="not_significant") -> MetricResult:
    """A continuous segment result whose SE² is 2·sd²/users."""
    control = GroupStats(variant="A", users=users, conversions=None, rate=0.0, sd=sd)
    treatment = control.model_copy(update={"variant": "B", "rate": diff})
    return MetricResult(
        metric="m",
        role="primary",
        control=control,
        treatment=treatment,
        abs_diff=diff,
        abs_ci=(diff - 1, diff + 1),
        rel_lift=None,
        rel_ci=None,
        z=None,
        p_value=None if outcome == "not_testable" else 0.5,
        alpha=ALPHA,
        outcome=outcome,
        worst_case_degradation=None,
        method="test",
        type="continuous",
    )


def test_two_segments_match_the_reference():
    q, df, p, n = heterogeneity([segment(0.02, 0.1), segment(0.0, 0.1)])

    assert (q, df, n) == (pytest.approx(2.0), 1, 2)
    assert p == pytest.approx(0.1573, abs=5e-5)


def test_three_segments_match_the_reference():
    q, df, p, n = heterogeneity([segment(0.03, 0.1), segment(0.01, 0.2), segment(-0.005, 0.15)])

    assert (q, df, n) == (pytest.approx(3.9508, abs=5e-5), 2, 3)
    assert p == pytest.approx(0.1387, abs=5e-5)


def test_two_segments_are_the_z_test_of_the_difference():
    a, b = segment(0.03, 0.12, 300), segment(-0.01, 0.2, 150)
    se2 = sum(
        unit_variance(m.control, m.type) / m.control.users
        + unit_variance(m.treatment, m.type) / m.treatment.users
        for m in (a, b)
    )
    z = (a.abs_diff - b.abs_diff) / math.sqrt(se2)

    q, _, p, _ = heterogeneity([a, b])

    assert q == pytest.approx(z**2, rel=1e-12)
    assert p == pytest.approx(math.erfc(abs(z) / math.sqrt(2)), rel=1e-9)


@pytest.mark.parametrize("seed", range(5))
def test_q_matches_statsmodels_combine_effects(seed):
    rng = np.random.default_rng(seed)
    m = int(rng.integers(2, 8))
    results = [
        segment(float(d), float(s))
        for d, s in zip(rng.normal(0, 0.03, m), rng.uniform(0.05, 0.3, m), strict=True)
    ]
    variances = [2 * r.control.sd**2 / 200 for r in results]

    q, df, _, _ = heterogeneity(results)
    reference = combine_effects(np.array([r.abs_diff for r in results]), np.array(variances))

    assert q == pytest.approx(reference.q, rel=1e-10)
    assert df == reference.df


def test_binary_segments_use_p_times_one_minus_p():
    groups = [(group_stats("A", 1000, 100), group_stats("B", 1000, 130))] * 2
    results = [compare_proportions("m", "primary", "increase", c, t, ALPHA) for c, t in groups]

    q, df, p, n = heterogeneity(results)

    assert (q, df, p, n) == (pytest.approx(0.0), 1, pytest.approx(1.0), 2)
    assert unit_variance(group_stats("A", 10, 3), "binary") == pytest.approx(0.21)


def test_untestable_segments_are_left_out():
    results = [segment(0.02, 0.1), segment(0.0, 0.1), segment(0.5, 0.1, outcome="not_testable")]

    assert heterogeneity(results)[0] == pytest.approx(2.0)
    assert heterogeneity(results[1:]) is None
    assert heterogeneity([]) is None


def test_a_mean_without_a_standard_deviation_cannot_be_weighed():
    group = GroupStats(variant="A", users=10, conversions=None, rate=1.0)

    with pytest.raises(ValueError):
        unit_variance(group, "continuous")


def simulate(seed, segments, n, p_control, p_treatment):
    """Shares of replicates where Q flagged a difference at ALPHA, and where every segment's
    interval at ALPHA / segments covered the true difference."""
    rng = np.random.default_rng(seed)
    level = ALPHA / segments
    controls = rng.binomial(n, p_control, (segments, REPLICATES)).tolist()
    treatments = rng.binomial(n, p_treatment, (segments, REPLICATES)).tolist()
    truth = p_treatment - p_control
    flagged = covered = 0
    for i in range(REPLICATES):
        results = [
            compare_proportions(
                "m",
                "primary",
                "increase",
                group_stats("A", n, controls[s][i]),
                group_stats("B", n, treatments[s][i]),
                level,
            )
            for s in range(segments)
        ]
        flagged += heterogeneity(results)[2] < ALPHA
        covered += all(r.abs_ci[0] <= truth <= r.abs_ci[1] for r in results)
    return flagged / REPLICATES, covered / REPLICATES


@pytest.mark.parametrize(("segments", "seed"), [(2, 20261117), (4, 20261118)])
def test_the_same_effect_everywhere_is_flagged_at_about_alpha(segments, seed):
    flagged, covered = simulate(seed, segments, 3000, 0.10, 0.12)

    assert flagged == pytest.approx(ALPHA, abs=0.01)
    assert covered >= 1 - ALPHA - 0.01  # Bonferroni: every interval at once
