"""A/B/n statistics (docs/IMPLEMENTATION_PLAN.md §6.2.3, §6.5.5, §6.6, D-68): the
Bonferroni level, the sample per group, the SRM check over more than two groups, and
Monte Carlo checks of the familywise false positive rate and the power per treatment.

Group counts are drawn with NumPy (fixed seeds); every replicate goes through
compare_proportions itself. Tolerances are the §9.2 limits for 20,000 replicates.
"""

import numpy as np
import pytest
from scipy.stats import chi2
from statsmodels.stats.multitest import multipletests
from statsmodels.stats.power import NormalIndPower

from experiment_copilot import stats
from experiment_copilot.stats import compare_proportions, group_stats, sample_size, srm_check
from experiment_copilot.stats_multiple import bonferroni_alpha

REPLICATES = 20_000
ALPHA = 0.05


@pytest.mark.parametrize(("k", "expected"), [(1, 0.05), (2, 0.025), (3, 0.05 / 3), (4, 0.0125)])
def test_bonferroni_alpha_divides_alpha_by_the_comparisons(k, expected):
    assert bonferroni_alpha(ALPHA, k) == pytest.approx(expected, rel=1e-12)


@pytest.mark.parametrize(("alpha", "k"), [(0.0, 2), (1.0, 2), (0.05, 0), (0.05, -1)])
def test_bonferroni_alpha_rejects_impossible_inputs(alpha, k):
    with pytest.raises(ValueError):
        bonferroni_alpha(alpha, k)


@pytest.mark.parametrize(
    "p_values", [(0.03, 0.02), (0.001, 0.2, 0.0124), (0.011, 0.013, 0.04, 0.0001)]
)
def test_rejections_match_statsmodels_bonferroni(p_values):
    level = bonferroni_alpha(ALPHA, len(p_values))
    reject, _, _, bonferroni = multipletests(p_values, alpha=ALPHA, method="bonferroni")

    assert level == pytest.approx(bonferroni, rel=1e-12)
    assert [p < level for p in p_values] == list(reject)


@pytest.mark.parametrize(("k", "expected"), [(1, 14_749), (2, 17_860), (3, 19_672), (4, 20_953)])
def test_sample_per_group_at_the_bonferroni_level(k, expected):
    """§6.2.3 reference: p_c 10%, relative MDE 10%, α 0.05, power 0.80."""
    size = sample_size(0.10, 0.10, "relative", "increase", bonferroni_alpha(ALPHA, k), 0.80, 0.5)

    assert size.n_control == size.n_treatment == expected
    assert stats.all_groups(size, k + 1).n_total == (k + 1) * expected


@pytest.mark.parametrize("k", [2, 3, 4])
def test_sample_per_group_is_close_to_statsmodels(k):
    """Cohen's h with arcsine variance differs slightly from the unpooled formula (§9.2)."""
    level = bonferroni_alpha(ALPHA, k)
    size = sample_size(0.10, 0.10, "relative", "increase", level, 0.80, 0.5)
    h = 2 * np.arcsin(np.sqrt(0.11)) - 2 * np.arcsin(np.sqrt(0.10))
    reference = NormalIndPower().solve_power(effect_size=h, alpha=level, power=0.80, ratio=1)

    assert size.n_control == pytest.approx(reference, rel=0.02)


def test_duration_counts_every_group():
    size = stats.all_groups(sample_size(0.10, 0.10, "relative", "increase", 0.025, 0.80, 0.5), 3)
    days = stats.duration(size.n_total, 2000, 1.0)

    assert (size.n_total, days.required_days, days.recommended_days) == (53_580, 27, 28)


def test_the_mde_table_counts_every_group():
    two = stats.mde_tradeoff(0.10, "increase", 0.025, 0.80, 0.5, 2000)
    three = stats.mde_tradeoff(0.10, "increase", 0.025, 0.80, 0.5, 2000, groups=3)

    for pair, all_three in zip(two, three, strict=True):
        assert all_three.sample_size.n_control == pair.sample_size.n_control
        assert all_three.sample_size.n_total == 3 * pair.sample_size.n_control
        expected = stats.duration(all_three.sample_size.n_total, 2000, 1.0)
        assert all_three.duration == expected


def test_feasibility_gives_each_of_several_groups_an_equal_part():
    horizons = stats.feasibility_horizons(100, 0.5, 0.5, groups=3)

    assert [(h.days, h.n_control, h.n_treatment) for h in horizons] == [
        (14, 233, 233),
        (28, 466, 466),
        (56, 933, 933),
    ]
    assert stats.feasibility_horizons(100, 0.5, 0.5) == stats.feasibility_horizons(
        100, 0.5, 0.5, groups=2
    )
    with pytest.raises(ValueError):
        stats.feasibility_horizons(100, 0.5, 0.5, groups=1)


@pytest.mark.parametrize(
    ("observed", "chi2_value", "p_value", "detected"),
    [
        ({"A": 10_000, "B": 10_100, "C": 9_800}, 4.682, 0.0962, False),
        ({"A": 10_000, "B": 10_500, "C": 9_500}, 50.0, 1.39e-11, True),
    ],
)
def test_srm_over_three_groups_matches_the_reference(observed, chi2_value, p_value, detected):
    third = {key: 1 / 3 for key in observed}

    result = srm_check(observed, third)

    assert result.chi2 == pytest.approx(chi2_value, abs=5e-4)
    assert result.p_value == pytest.approx(p_value, rel=5e-3)
    assert result.detected is detected


@pytest.mark.parametrize(
    "observed",
    [
        {"A": 5000, "B": 5100, "C": 4900, "D": 5050},
        {"A": 812, "B": 790, "C": 845, "D": 803, "E": 777},
    ],
)
def test_srm_over_several_groups_matches_the_chi_square_formula(observed):
    """χ² = Σ (o − e)² / e with groups − 1 degrees of freedom, worked out by hand."""
    total = sum(observed.values())
    expected = total / len(observed)
    statistic = sum((count - expected) ** 2 / expected for count in observed.values())

    result = srm_check(observed, {key: 1 / len(observed) for key in observed})

    assert result.chi2 == pytest.approx(statistic, rel=1e-9)
    assert result.p_value == pytest.approx(chi2.sf(statistic, len(observed) - 1), rel=1e-9)


def simulate(seed, k, p_control, p_treatment, n, level):
    """Shares of replicates where any treatment's primary was significant at `level`, and
    where each one was, with k treatments sharing one control."""
    rng = np.random.default_rng(seed)
    controls = rng.binomial(n, p_control, REPLICATES).tolist()
    treatments = rng.binomial(n, p_treatment, (k, REPLICATES)).tolist()
    any_rejected = 0
    rejected = [0] * k
    for i, x_c in enumerate(controls):
        control = group_stats("A", n, x_c)
        hits = [
            compare_proportions(
                "m", "primary", "increase", control, group_stats(f"T{j}", n, row[i]), level
            ).p_value
            < level
            for j, row in enumerate(treatments)
        ]
        any_rejected += any(hits)
        for j, hit in enumerate(hits):
            rejected[j] += hit
    return any_rejected / REPLICATES, [r / REPLICATES for r in rejected]


@pytest.mark.parametrize(("k", "seed"), [(2, 20261114), (4, 20261115)])
def test_familywise_false_positives_stay_at_or_below_alpha(k, seed):
    corrected, _ = simulate(seed, k, 0.10, 0.10, 5000, bonferroni_alpha(ALPHA, k))
    uncorrected, _ = simulate(seed, k, 0.10, 0.10, 5000, ALPHA)

    assert corrected <= ALPHA + 0.01
    assert corrected == pytest.approx(ALPHA, abs=0.01)  # conservative, but not by much
    assert uncorrected > ALPHA + 0.02  # what the correction is for


def test_power_per_treatment_at_the_planned_sample():
    level = bonferroni_alpha(ALPHA, 2)
    plan = sample_size(0.10, 0.10, "relative", "increase", level, 0.80, 0.5)

    _, power = simulate(20261116, 2, plan.p_control, plan.p_treatment, plan.n_control, level)

    assert power == [pytest.approx(0.80, abs=0.015)] * 2
