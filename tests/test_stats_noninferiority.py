"""Guardrail non-inferiority (docs/IMPLEMENTATION_PLAN.md §6.2.2, §6.5.4, §9.2, D-63).

Reference values are worked out by hand in §6.2.2 and §6.5.4. The sample sizes are checked
against statsmodels' NormalIndPower, a one-sided test at alpha/2 with the effect m/√v; the
judgment is checked by Monte Carlo through compare_proportions itself.
"""

import math

import numpy as np
import pytest
from statsmodels.stats.power import NormalIndPower

from experiment_copilot.stats import compare_proportions, group_stats
from experiment_copilot.stats_noninferiority import (
    harmful_margin,
    non_inferior,
    noninferiority_sample_size,
)

ALPHA = 0.05
REPLICATES = 20_000


def scenario_b_guardrail():
    """had_error in scenario B (§6.5): 95% CI −0.205 pp to +0.251 pp, relative −18.3% to
    +28.2%, a metric that should decrease."""
    return compare_proportions(
        "had_error",
        "guardrail",
        "decrease",
        group_stats("A", 14800, 148),
        group_stats("B", 14760, 151),
        ALPHA,
    )


@pytest.mark.parametrize(
    ("baseline", "sd", "margin", "kind", "direction", "share", "expected"),
    [
        (0.01, None, 0.005, "absolute", "decrease", 0.5, (6217, 6217)),
        (0.01, None, 0.005, "absolute", "decrease", 0.6, (5181, 7771)),
        (0.01, None, 0.5, "relative", "decrease", 0.5, (9453, 9453)),
        (50, 100, 0.05, "relative", "increase", 0.5, (23866, 23866)),
        (50, 100, 5, "absolute", "increase", 0.5, (6280, 6280)),  # = mean_sample_size's
        (0.01, None, 0.002, "absolute", "decrease", 0.5, (38852, 38852)),
    ],
)
def test_sample_size_reference_values(baseline, sd, margin, kind, direction, share, expected):
    assert (
        noninferiority_sample_size(baseline, sd, margin, kind, direction, ALPHA, 0.80, share)
        == expected
    )


@pytest.mark.parametrize(
    ("baseline", "sd", "margin", "kind", "direction", "power", "share"),
    [
        (0.01, None, 0.005, "absolute", "decrease", 0.8, 0.5),
        (0.2, None, 0.03, "absolute", "increase", 0.9, 0.3),
        (0.05, None, 0.2, "relative", "decrease", 0.8, 0.5),
        (0.3, None, 0.1, "relative", "increase", 0.85, 0.6),
        (120.0, 300.0, 0.04, "relative", "increase", 0.8, 0.5),
        (2.5, 1.7, 0.1, "absolute", "decrease", 0.95, 0.4),
    ],
)
def test_sample_size_matches_statsmodels(baseline, sd, margin, kind, direction, power, share):
    variance = baseline * (1 - baseline) if sd is None else sd**2
    if kind == "absolute":
        v, m = variance, margin
    else:
        v = variance / baseline**2
        m = -math.log(1 - margin) if direction == "increase" else math.log(1 + margin)
    k = share / (1 - share)
    exact = NormalIndPower().solve_power(
        effect_size=m / math.sqrt(v), alpha=ALPHA / 2, power=power, ratio=k, alternative="larger"
    )

    n_control, n_treatment = noninferiority_sample_size(
        baseline, sd, margin, kind, direction, ALPHA, power, share
    )

    assert n_control == math.ceil(exact - 1e-9)
    assert n_treatment == math.ceil(k * exact - 1e-9)


@pytest.mark.parametrize(
    ("margin", "kind", "expected"),
    [
        (0.005, "absolute", True),  # +0.251 pp < +0.5 pp
        (0.002, "absolute", False),  # +0.251 pp reaches past +0.2 pp
        (0.30, "relative", True),  # +28.2% < +30%
        (0.20, "relative", False),
    ],
)
def test_scenario_b_guardrail_reference(margin, kind, expected):
    result = scenario_b_guardrail()

    assert result.abs_ci == pytest.approx((-0.00205, 0.00251), abs=1e-5)
    assert result.rel_ci == pytest.approx((-0.183, 0.282), abs=1e-3)
    assert non_inferior(result, margin, kind, "decrease") is expected


def test_the_margin_itself_is_not_inside():
    result = scenario_b_guardrail()
    high = result.abs_ci[1]

    assert non_inferior(result, high, "absolute", "decrease") is False
    assert non_inferior(result, math.nextafter(high, 1), "absolute", "decrease") is True


def test_an_increase_metric_is_judged_by_its_low_end():
    result = compare_proportions(
        "kept",
        "guardrail",
        "increase",
        group_stats("A", 10000, 3000),
        group_stats("B", 10000, 2950),
        ALPHA,
    )
    low = result.abs_ci[0]  # about −1.77 pp

    assert non_inferior(result, -low + 1e-6, "absolute", "increase") is True
    assert non_inferior(result, -low - 1e-6, "absolute", "increase") is False
    assert harmful_margin(0.02, "increase") == -0.02
    assert harmful_margin(0.02, "decrease") == 0.02


def test_what_cannot_be_told_is_none():
    untestable = compare_proportions(
        "e", "guardrail", "decrease", group_stats("A", 500, 3), group_stats("B", 500, 4), ALPHA
    )
    no_events = compare_proportions(
        "e", "guardrail", "decrease", group_stats("A", 5000, 0), group_stats("B", 5000, 40), ALPHA
    )

    assert untestable.outcome == "not_testable"
    assert non_inferior(untestable, 0.5, "absolute", "decrease") is None
    assert no_events.rel_ci is None
    assert non_inferior(no_events, 0.5, "relative", "decrease") is None


@pytest.mark.parametrize(
    ("baseline", "sd", "margin", "kind", "direction"),
    [
        (0.01, None, 0, "absolute", "decrease"),
        (0.01, None, -0.1, "absolute", "decrease"),
        (0.01, None, 1.0, "relative", "increase"),  # a metric cannot fall by 100% or more
        (0.0, None, 0.01, "absolute", "decrease"),
        (50, 0, 1, "absolute", "increase"),
        (-5, 10, 0.1, "relative", "increase"),
    ],
)
def test_impossible_inputs_raise(baseline, sd, margin, kind, direction):
    with pytest.raises(ValueError):
        noninferiority_sample_size(baseline, sd, margin, kind, direction, ALPHA, 0.8, 0.5)


def test_a_relative_margin_over_100_percent_is_fine_for_a_decrease_metric():
    n_control, _ = noninferiority_sample_size(
        0.01, None, 1.0, "relative", "decrease", ALPHA, 0.8, 0.5
    )

    assert n_control > 0


def simulate(seed, p_control, p_treatment, n, margin, kind):
    """Share of replicates judged non-inferior for an error rate (should decrease)."""
    rng = np.random.default_rng(seed)
    controls = rng.binomial(n, p_control, REPLICATES)
    treatments = rng.binomial(n, p_treatment, REPLICATES)
    shown = 0
    for x_c, x_t in zip(controls.tolist(), treatments.tolist(), strict=True):
        result = compare_proportions(
            "e", "guardrail", "decrease", group_stats("A", n, x_c), group_stats("B", n, x_t), ALPHA
        )
        shown += non_inferior(result, margin, kind, "decrease") is True
    return shown / REPLICATES


@pytest.mark.parametrize(
    ("seed", "margin", "kind", "worse"),
    [
        (20261112, 0.01, "absolute", 0.06),  # 5% -> 6%: exactly the margin
        (20261113, 0.2, "relative", 0.06),  # 5% -> 6%: exactly +20%
    ],
)
def test_a_worsening_of_exactly_the_margin_passes_at_half_alpha(seed, margin, kind, worse):
    n, _ = noninferiority_sample_size(0.05, None, margin, kind, "decrease", ALPHA, 0.8, 0.5)

    assert simulate(seed, 0.05, worse, n, margin, kind) == pytest.approx(ALPHA / 2, abs=0.01)


@pytest.mark.parametrize(
    ("seed", "margin", "kind"),
    [(20261114, 0.01, "absolute"), (20261115, 0.2, "relative")],
)
def test_no_change_passes_with_the_planned_power(seed, margin, kind):
    n, _ = noninferiority_sample_size(0.05, None, margin, kind, "decrease", ALPHA, 0.8, 0.5)

    assert simulate(seed, 0.05, 0.05, n, margin, kind) == pytest.approx(0.80, abs=0.015)
