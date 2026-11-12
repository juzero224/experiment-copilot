"""Guardrail non-inferiority (docs/IMPLEMENTATION_PLAN.md §6.2.2, §6.5.4, D-63).

A guardrail with a margin (the largest worsening the user accepts, set before the
experiment) is non-inferior when the harmful end of its two-sided (1 − α) interval stays
inside the margin: the same as a one-sided test at α/2, so no new level or p-value is
added. An absolute margin is compared with the interval of the difference, a relative one
with the interval of the relative change (log scale). The sample a guardrail needs for
that test, assuming the change leaves it as it is, is sized like the primary's.

Pure functions like stats.py, kept apart because stats.py was already at 420 lines (§2.3).
"""

import math
from typing import Literal

from scipy.stats import norm

from experiment_copilot.analysis_models import MetricResult
from experiment_copilot.stats import require_open_unit

NONINFERIORITY_SAMPLE_SIZE_METHOD = (
    "non-inferiority: the harmful end of the two-sided interval inside the margin "
    "(one-sided at alpha/2), no true difference assumed"
)
NONINFERIORITY_ASSUMPTION = (
    "Each guardrail's non-inferiority test assumes the change leaves it as it is, and is "
    "sized for the design's power on its own; the chance that all pass together is lower."
)

Direction = Literal["increase", "decrease"]
MarginType = Literal["relative", "absolute"]


def non_inferior(
    result: MetricResult, margin: float, margin_type: MarginType, direction: Direction
) -> bool | None:
    """Whether the harmful end of the interval is inside the margin (§6.5.4); None when it
    cannot be told (not testable, or a relative margin without a relative interval).

    increase metrics worsen downward: low end > −margin; decrease metrics upward: high
    end < margin. A bound exactly on the margin is not non-inferior (H0: worsening ≥ δ).
    """
    _require_margin(margin, margin_type, direction)
    ci = result.abs_ci if margin_type == "absolute" else result.rel_ci
    if result.outcome == "not_testable" or ci is None:
        return None
    low, high = ci
    return low > -margin if direction == "increase" else high < margin


def harmful_margin(margin: float, direction: Direction) -> float:
    """The margin with the sign of a worsening: negative for an increase metric."""
    return -margin if direction == "increase" else margin


def noninferiority_sample_size(
    baseline: float,
    sd: float | None,
    margin: float,
    margin_type: MarginType,
    direction: Direction,
    alpha: float,
    power: float,
    treatment_share: float,
) -> tuple[int, int]:
    """Units per group (control, treatment) for the non-inferiority test (§6.2.2).

        absolute: v = σ²,        m = δ
        relative: v = (σ / μ)²,  m = −ln(1 − δ) (increase metric) or ln(1 + δ) (decrease)
        n_c* = (z_{1−α/2} + z_{1−β})² · v · (1 + 1/k) / m²,  k = r / (1 − r)

    `sd` is None for a binary guardrail: σ² = p(1 − p) at the baseline rate p. Assumes no
    true difference, equal variances in both groups and the normal approximation.
    """
    _require_margin(margin, margin_type, direction)
    require_open_unit("alpha", alpha)
    require_open_unit("power", power)
    require_open_unit("treatment_share", treatment_share)
    if sd is None:
        require_open_unit("baseline rate", baseline)
        variance = baseline * (1 - baseline)
    else:
        if not (math.isfinite(sd) and sd > 0):
            raise ValueError(f"sd must be a positive number, got {sd}")
        if not (math.isfinite(baseline) and baseline > 0):
            raise ValueError(f"baseline must be a positive number, got {baseline}")
        variance = sd**2
    if margin_type == "absolute":
        v, m = variance, margin
    else:
        v = variance / baseline**2
        m = -math.log(1 - margin) if direction == "increase" else math.log(1 + margin)
    k = treatment_share / (1 - treatment_share)
    z = norm.ppf(1 - alpha / 2) + norm.ppf(power)
    n_control = z**2 * v * (1 + 1 / k) / m**2
    return math.ceil(n_control), math.ceil(k * n_control)


def _require_margin(margin: float, margin_type: MarginType, direction: Direction) -> None:
    if not (math.isfinite(margin) and margin > 0):
        raise ValueError(f"margin must be a positive number, got {margin}")
    if margin_type == "relative" and direction == "increase" and margin >= 1:
        raise ValueError(f"a relative margin on an increase metric must be below 1, got {margin}")
