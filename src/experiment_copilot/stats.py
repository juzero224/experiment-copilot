"""Pure statistical functions (docs/IMPLEMENTATION_PLAN.md §6).

Inputs are plain numbers and outputs are result models; no I/O, spec access, or LLM.
Mathematically invalid inputs raise ValueError. Policy ranges such as ALPHA_RANGE are
checked by design validation (§7), not here.
"""

import math
from typing import Literal

from scipy.stats import norm

from experiment_copilot import config
from experiment_copilot.models import Duration, MdeOption, SampleSize

SAMPLE_SIZE_METHOD = "two-sided two-proportion z-test, unpooled variance"
SAMPLE_SIZE_ASSUMPTIONS = (
    "Users are independent and randomly assigned.",
    "The normal approximation to the binomial holds.",
    "Fixed sample: analyze once, after both groups reach the planned size.",
)
DURATION_ASSUMPTION = (
    "Daily eligible users means new unique users per day; "
    "returning users make the real duration longer."
)


def target_rate(
    p_control: float,
    mde: float,
    mde_type: Literal["relative", "absolute"],
    direction: Literal["increase", "decrease"],
) -> float:
    """Treatment rate the experiment is designed to detect (§6.2).

    The MDE is applied in the primary metric's desired direction.
    """
    step = p_control * mde if mde_type == "relative" else mde
    return p_control + step if direction == "increase" else p_control - step


def sample_size(
    p_control: float,
    mde: float,
    mde_type: Literal["relative", "absolute"],
    direction: Literal["increase", "decrease"],
    alpha: float,
    power: float,
    treatment_share: float,
) -> SampleSize:
    """Per-group sample size for a two-sided two-proportion z-test (§6.2).

        n_c* = (z_{1-α/2} + z_{1-β})² · [p_c(1-p_c) + p_t(1-p_t)/k] / Δ²,  k = r / (1 - r)
        n_c = ⌈n_c*⌉,  n_t = ⌈k · n_c*⌉

    Assumes independent users, the normal approximation, a fixed sample, and unpooled
    variance (the same variance the analysis test uses, §6.5).
    """
    _require_open_unit("p_control", p_control)
    if mde <= 0:
        raise ValueError(f"mde must be positive, got {mde}")
    _require_open_unit("alpha", alpha)
    _require_open_unit("power", power)
    _require_open_unit("treatment_share", treatment_share)
    p_treatment = target_rate(p_control, mde, mde_type, direction)
    _require_open_unit("target rate p_treatment", p_treatment)

    k = treatment_share / (1 - treatment_share)
    z = norm.ppf(1 - alpha / 2) + norm.ppf(power)
    delta = p_treatment - p_control
    variance = p_control * (1 - p_control) + p_treatment * (1 - p_treatment) / k
    n_control_exact = z**2 * variance / delta**2
    n_control = math.ceil(n_control_exact)
    n_treatment = math.ceil(k * n_control_exact)
    return SampleSize(
        method=SAMPLE_SIZE_METHOD,
        p_control=p_control,
        p_treatment=p_treatment,
        absolute_effect=delta,
        relative_effect=delta / p_control,
        n_control=n_control,
        n_treatment=n_treatment,
        n_total=n_control + n_treatment,
    )


def duration(n_total: int, daily_eligible_users: int, traffic_fraction: float) -> Duration:
    """Days needed to reach n_total, and the recommended run length (§6.3).

    daily_eligible_users is the number of new unique eligible users per day.
    """
    if daily_eligible_users < 1:
        raise ValueError(f"daily_eligible_users must be at least 1, got {daily_eligible_users}")
    if not 0 < traffic_fraction <= 1:
        raise ValueError(f"traffic_fraction must be in (0, 1], got {traffic_fraction}")

    daily = daily_eligible_users * traffic_fraction
    # Round away float noise so an exact whole number of days is not bumped up by one
    # (e.g. 290 / (100 * 0.29) evaluates to 10.000000000000002).
    required = math.ceil(round(n_total / daily, 9))
    rounding = config.DURATION_ROUNDING_DAYS
    recommended = max(config.MIN_DURATION_DAYS, math.ceil(required / rounding) * rounding)
    return Duration(daily_in_experiment=daily, required_days=required, recommended_days=recommended)


def mde_tradeoff(
    p_control: float,
    direction: Literal["increase", "decrease"],
    alpha: float,
    power: float,
    treatment_share: float,
    daily_eligible_users: int | None = None,
    traffic_fraction: float = 1.0,
) -> list[MdeOption]:
    """Sample size and duration for each relative MDE in MDE_GRID_RELATIVE (§6.4).

    Candidates come from config, never from the LLM. Rows whose target rate falls
    outside (0, 1) are left out.
    """
    # Checked up front so a bad input raises instead of silently filtering every row.
    _require_open_unit("p_control", p_control)
    _require_open_unit("alpha", alpha)
    _require_open_unit("power", power)
    _require_open_unit("treatment_share", treatment_share)

    options = []
    for relative_mde in config.MDE_GRID_RELATIVE:
        if not 0 < target_rate(p_control, relative_mde, "relative", direction) < 1:
            continue
        size = sample_size(
            p_control, relative_mde, "relative", direction, alpha, power, treatment_share
        )
        days = None
        if daily_eligible_users is not None:
            days = duration(size.n_total, daily_eligible_users, traffic_fraction)
        options.append(
            MdeOption(
                relative_mde=relative_mde,
                sample_size=size,
                duration=days,
                exceeds_max_days=days is not None
                and days.recommended_days > config.MAX_RECOMMENDED_DAYS,
            )
        )
    return options


def _require_open_unit(name: str, value: float) -> None:
    if not 0 < value < 1:
        raise ValueError(f"{name} must be in (0, 1), got {value}")
