"""The false positive rate of looking more than once (docs/IMPLEMENTATION_PLAN.md §6.7.6,
§9.2, D-64).

Reference values for equally spaced looks are from Armitage, McPherson and Rowe (1969).
Unequal looks are checked against scipy's multivariate normal probability (the Z
statistics have correlation √(t_i / t_j)) and against a Monte Carlo of Brownian paths.
"""

import math

import numpy as np
import pytest
from scipy.stats import multivariate_normal, norm

from experiment_copilot.stats_peeking import looks, repeated_false_positive


@pytest.mark.parametrize(
    ("k", "expected"),
    [
        (1, 0.050),
        (2, 0.083),
        (3, 0.107),
        (4, 0.126),
        (5, 0.142),
        (10, 0.193),
        (20, 0.248),
        (50, 0.320),
    ],
)
def test_equally_spaced_looks_match_armitage_mcpherson_rowe(k, expected):
    fractions = [i / k for i in range(1, k + 1)]

    assert repeated_false_positive(fractions, 0.05) == pytest.approx(expected, abs=0.001)


@pytest.mark.parametrize(
    ("fractions", "alpha"),
    [
        ((0.25, 0.61, 1.0), 0.05),
        ((0.1, 0.5, 0.52, 1.0), 0.05),
        ((0.61, 1.0), 0.1),
        ((0.3, 0.45, 0.8, 0.9, 1.2), 0.01),
    ],
)
def test_unequal_looks_match_the_multivariate_normal(fractions, alpha):
    t = np.array(fractions)
    cov = np.sqrt(np.minimum.outer(t, t) / np.maximum.outer(t, t))
    c = norm.ppf(1 - alpha / 2)
    normal = multivariate_normal(mean=np.zeros(t.size), cov=cov, abseps=1e-7)
    kept = normal.cdf(np.full(t.size, c), lower_limit=np.full(t.size, -c), rng=20261112)

    assert repeated_false_positive(fractions, alpha) == pytest.approx(1 - kept, abs=0.001)


def test_a_monte_carlo_of_brownian_paths_agrees():
    fractions = np.array([0.2, 0.52, 1.0])
    rng = np.random.default_rng(20261113)
    steps = np.diff(np.concatenate([[0.0], fractions]))
    paths = np.cumsum(rng.normal(0, np.sqrt(steps), size=(20_000, steps.size)), axis=1)
    z = paths / np.sqrt(fractions)
    simulated = float(np.mean(np.any(np.abs(z) >= norm.ppf(0.975), axis=1)))

    assert simulated == pytest.approx(repeated_false_positive(fractions, 0.05), abs=0.01)


def test_one_look_is_the_significance_level_and_only_ratios_matter():
    assert repeated_false_positive([0.4], 0.05) == pytest.approx(0.05, abs=1e-6)
    assert repeated_false_positive([0.5, 1.0], 0.05) == pytest.approx(
        repeated_false_positive([7, 14], 0.05), abs=1e-9
    )


def test_looks_are_sorted_merged_and_only_with_data():
    assert looks([1.0, 0.3, 0.0, 0.61]) == [0.3, 0.61, 1.0]
    # Within 0.1% of the last look's data it is the same look; the later amount is kept.
    assert looks([0.5, 0.5004, 1.0]) == [0.5004, 1.0]
    assert looks([0.5, 0.502, 1.0]) == [0.5, 0.502, 1.0]
    assert looks([]) == []


def test_more_looks_never_lower_the_rate():
    rates = [repeated_false_positive([i / k for i in range(1, k + 1)], 0.05) for k in range(1, 8)]

    assert rates == sorted(rates)
    assert all(math.isfinite(rate) and 0 < rate < 1 for rate in rates)


@pytest.mark.parametrize(("fractions", "alpha"), [([0.5, 1], 0), ([0.5, 1], 1), ([0, -1], 0.05)])
def test_impossible_inputs_raise(fractions, alpha):
    with pytest.raises(ValueError):
        repeated_false_positive(fractions, alpha)
