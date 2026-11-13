"""Tests for stats.srm_check (docs/IMPLEMENTATION_PLAN.md §6.6, §9).

The cross-check uses statsmodels proportions_ztest on the treatment count with the null
variance (prop_var = expected share). With two groups its z² equals the chi-square
statistic and its two-sided p-value equals the chi-square p-value.
"""

import pytest
from statsmodels.stats.proportion import proportions_ztest

from experiment_copilot import config
from experiment_copilot.stats import srm_check

HALF = {"A": 0.5, "B": 0.5}


def test_scenario_b_matches_the_reference():
    result = srm_check({"A": 14800, "B": 14760}, HALF)

    assert result.chi2 == pytest.approx(0.0541, abs=5e-5)
    assert result.p_value == pytest.approx(0.816, abs=5e-4)
    assert result.detected is False
    assert result.threshold == config.SRM_P_THRESHOLD
    assert result.observed == {"A": 14800, "B": 14760}
    assert result.expected_share == HALF


@pytest.mark.parametrize(
    ("control", "treatment", "share"),
    [(14800, 14760, 0.5), (15000, 14000, 0.5), (7000, 3000, 0.3), (6800, 3200, 0.3), (50, 61, 0.5)],
)
def test_matches_a_one_sample_proportion_z_test(control, treatment, share):
    result = srm_check({"A": control, "B": treatment}, {"A": 1 - share, "B": share})
    z, p_value = proportions_ztest(treatment, control + treatment, value=share, prop_var=share)

    assert result.chi2 == pytest.approx(z**2, rel=1e-6)
    assert result.p_value == pytest.approx(p_value, abs=1e-6)


def test_a_clear_mismatch_is_detected():
    result = srm_check({"A": 15000, "B": 14000}, HALF)

    assert result.p_value < config.SRM_P_THRESHOLD
    assert result.detected is True


def test_unequal_allocation_uses_the_expected_shares():
    exact = srm_check({"A": 7000, "B": 3000}, {"A": 0.7, "B": 0.3})
    as_if_half = srm_check({"A": 7000, "B": 3000}, HALF)

    assert (exact.chi2, exact.p_value, exact.detected) == (0.0, 1.0, False)
    assert as_if_half.detected is True


@pytest.mark.parametrize(
    ("observed", "shares"),
    [
        ({"A": 100, "B": 100}, {"A": 0.5, "C": 0.5}),
        ({"A": 100}, {"A": 0.5}),  # one group; three or more are A/B/n (D-68)
        ({"A": 100, "B": 100, "C": 100}, {"A": 0.4, "B": 0.3, "D": 0.3}),
        ({"A": 100, "B": 100}, {"A": 0.6, "B": 0.6}),
        ({"A": 100, "B": 100}, {"A": 1.0, "B": 0.0}),
        ({"A": -1, "B": 100}, HALF),
        ({"A": 0, "B": 0}, HALF),
    ],
)
def test_invalid_inputs_raise(observed, shares):
    with pytest.raises(ValueError):
        srm_check(observed, shares)
