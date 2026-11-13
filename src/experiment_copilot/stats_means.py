"""Statistics for continuous and ratio metrics (docs/IMPLEMENTATION_PLAN.md §6.2.1, §6.4.2,
§6.5.1-§6.5.3, D-56).

A continuous metric compares the mean of one number per unit (Welch t-test). A ratio
metric compares the sum of numerators over the sum of denominators, with its variance from
the delta method on linearized values (z-test). Both lean on the normal approximation, so
each group needs MIN_UNITS_FOR_MEAN units and SKEW_SAMPLE_FACTOR × skewness² (§6.5.3);
short of that the result is not testable and no other test is substituted.

Pure functions like stats.py, kept apart because stats.py was already at 410 lines (§2.3).
"""

import math
from collections.abc import Sequence
from statistics import NormalDist
from typing import Literal

import numpy as np
from scipy.stats import norm
from scipy.stats import t as student_t

from experiment_copilot import config
from experiment_copilot.analysis_models import GroupStats, MetricResult
from experiment_copilot.models import Feasibility, FeasibilityRow, MdeOption, SampleSize
from experiment_copilot.stats import (
    all_groups,
    duration,
    feasibility_horizons,
    outcome,
    require_open_unit,
    worst_case_degradation,
)

MEAN_TEST_METHOD = "two-sided Welch t-test, Welch-Satterthwaite interval"
RATIO_TEST_METHOD = "two-sided z-test, delta-method variance of a ratio of sums"
MEAN_SAMPLE_SIZE_METHOD = "two-sided normal approximation for a difference in means"
MEAN_SAMPLE_SIZE_ASSUMPTIONS = (
    "Units are independent and randomly assigned.",
    "Both groups have the baseline's standard deviation; the change moves the mean.",
    "The group means are close to normal: enough units for how skewed the values are.",
    "Fixed sample: analyze once, after both groups reach the planned size.",
)

Direction = Literal["increase", "decrease"]
Role = Literal["primary", "secondary", "guardrail"]


def moments(values: Sequence[float]) -> tuple[int, float, float, float]:
    """n, mean, standard deviation (n − 1) and skewness m₃ / m₂^{3/2} of the values.

    The skewness is the biased moment estimate Cochran's rule uses; 0 when every value
    is the same. A single value has standard deviation 0.
    """
    array = np.asarray(values, dtype=float)
    n = array.size
    if n < 1:
        raise ValueError("at least one value is needed")
    if not np.isfinite(array).all():
        raise ValueError("values must be finite numbers")
    mean = float(array.mean())
    deviations = array - mean
    m2 = float(np.mean(deviations * deviations))
    m3 = float(np.mean(deviations**3))
    sd = math.sqrt(m2 * n / (n - 1)) if n > 1 else 0.0
    skewness = m3 / m2**1.5 if m2 > 0 else 0.0
    return n, mean, sd, skewness


def mean_stats(variant: str, values: Sequence[float]) -> GroupStats:
    """A continuous metric's group from one value per unit (§6.5.1)."""
    n, mean, sd, skewness = moments(values)
    return GroupStats(
        variant=variant, users=n, conversions=None, rate=mean, sd=sd, skewness=skewness
    )


def mean_stats_from_totals(
    variant: str, n: int, mean: float, sd: float, skewness: float | None = None
) -> GroupStats:
    """A continuous metric's group from an aggregated CSV's columns (D-58)."""
    if n < 1:
        raise ValueError(f"n must be at least 1, got {n}")
    if not (math.isfinite(mean) and math.isfinite(sd) and sd >= 0):
        raise ValueError(f"mean must be finite and sd finite and non-negative, got {mean}, {sd}")
    if skewness is not None and not math.isfinite(skewness):
        raise ValueError(f"skewness must be finite, got {skewness}")
    return GroupStats(
        variant=variant, users=n, conversions=None, rate=mean, sd=sd, skewness=skewness
    )


def ratio_stats(
    variant: str, numerators: Sequence[float], denominators: Sequence[float]
) -> GroupStats:
    """A ratio metric's group from each unit's numerator and denominator (§6.5.2).

        R = Σx / Σy,   l_i = (x_i − R·y_i) / ȳ,   sd and skewness are those of l

    so that Var(R) ≈ sd² / n. The sum of denominators must be positive.
    """
    x = np.asarray(numerators, dtype=float)
    y = np.asarray(denominators, dtype=float)
    if x.shape != y.shape or x.size < 1:
        raise ValueError("numerators and denominators must be non-empty and the same length")
    if not (np.isfinite(x).all() and np.isfinite(y).all()):
        raise ValueError("numerators and denominators must be finite numbers")
    total = float(y.sum())
    if not total > 0:
        raise ValueError(f"the sum of denominators must be positive, got {total}")
    ratio = float(x.sum()) / total
    _, _, sd, skewness = moments((x - ratio * y) / float(y.mean()))
    return GroupStats(
        variant=variant, users=int(x.size), conversions=None, rate=ratio, sd=sd, skewness=skewness
    )


def units_needed(skewness: float | None) -> int:
    """Units a group needs for the normal approximation (§6.5.3): MIN_UNITS_FOR_MEAN, and
    SKEW_SAMPLE_FACTOR × skewness² when the skewness is known."""
    needed = config.MIN_UNITS_FOR_MEAN
    if skewness is not None:
        needed = max(needed, math.ceil(round(config.SKEW_SAMPLE_FACTOR * skewness**2, 9)))
    return needed


def meets_mean_approximation(*groups: GroupStats) -> bool:
    """Every group has the units its skewness asks for (§6.5.3)."""
    return all(group.users >= units_needed(group.skewness) for group in groups)


def compare_means(
    metric: str,
    role: Role,
    desired_direction: Direction,
    control: GroupStats,
    treatment: GroupStats,
    alpha: float,
) -> MetricResult:
    """Two-sided Welch t-test and its interval (§6.5.1).

        SE = √(s_c²/n_c + s_t²/n_t),  ν = Welch–Satterthwaite,  t = Δ / SE
        p  = 2·(1 − F_ν(|t|)),        CI = Δ ± t_{1−α/2, ν} · SE

    The test and the interval share SE and ν, so p < α exactly when the interval excludes
    0. Not testable with fewer than two units in a group, SE = 0, or without the normal
    approximation (§6.5.3).
    """
    return _compare("continuous", metric, role, desired_direction, control, treatment, alpha)


def compare_ratios(
    metric: str,
    role: Role,
    desired_direction: Direction,
    control: GroupStats,
    treatment: GroupStats,
    alpha: float,
) -> MetricResult:
    """Two-sided z-test of a difference in ratios with delta-method variances (§6.5.2).

    SE = √(s_{l,c}²/n_c + s_{l,t}²/n_t),  z = Δ / SE,  CI = Δ ± z_{1−α/2} · SE
    """
    return _compare("ratio", metric, role, desired_direction, control, treatment, alpha)


def mean_sample_size(
    mean: float,
    sd: float,
    mde: float,
    mde_type: Literal["relative", "absolute"],
    direction: Direction,
    alpha: float,
    power: float,
    treatment_share: float,
) -> SampleSize:
    """Per-group sample size for a continuous or ratio primary metric (§6.2.1).

        Δ = μ·mde (relative) or mde (absolute),  k = r / (1 − r)
        n_c* = (z_{1−α/2} + z_{1−β})² · σ² · (1 + 1/k) / Δ²,  n_c = ⌈n_c*⌉,  n_t = ⌈k·n_c*⌉

    `p_control` and `p_treatment` of the result hold the baseline and target values.
    """
    _require_positive("mean", mean)
    _require_positive("sd", sd)
    _require_positive("mde", mde)
    require_open_unit("alpha", alpha)
    require_open_unit("power", power)
    require_open_unit("treatment_share", treatment_share)
    step = mean * mde if mde_type == "relative" else mde
    target = mean + step if direction == "increase" else mean - step
    k = treatment_share / (1 - treatment_share)
    z = norm.ppf(1 - alpha / 2) + norm.ppf(power)
    n_control_exact = z**2 * sd**2 * (1 + 1 / k) / step**2
    n_control = math.ceil(round(n_control_exact, 9))
    n_treatment = math.ceil(round(k * n_control_exact, 9))
    return SampleSize(
        method=MEAN_SAMPLE_SIZE_METHOD,
        p_control=mean,
        p_treatment=target,
        absolute_effect=target - mean,
        relative_effect=(target - mean) / mean,
        n_control=n_control,
        n_treatment=n_treatment,
        n_total=n_control + n_treatment,
    )


def min_detectable_mean(
    mean: float,
    sd: float,
    n_control: int,
    n_treatment: int,
    direction: Direction,
    alpha: float,
    power: float,
    treatment_share: float,
) -> float | None:
    """The closest target value these group sizes can detect (§6.4.2).

        n = min(n_c, n_t / k),  Δ_min = (z_{1−α/2} + z_{1−β}) · σ · √((1 + 1/k) / n)

    None without units, or when a decrease would have to reach 0 or below (the metrics this
    tool takes are positive on average, §6.2.1).
    """
    _require_positive("mean", mean)
    _require_positive("sd", sd)
    require_open_unit("alpha", alpha)
    require_open_unit("power", power)
    require_open_unit("treatment_share", treatment_share)
    k = treatment_share / (1 - treatment_share)
    n = min(n_control, n_treatment / k)
    if n <= 0:
        return None
    step = (norm.ppf(1 - alpha / 2) + norm.ppf(power)) * sd * math.sqrt((1 + 1 / k) / n)
    if direction == "increase":
        return mean + step
    return mean - step if mean - step > 0 else None


def mean_mde_tradeoff(
    mean: float,
    sd: float,
    direction: Direction,
    alpha: float,
    power: float,
    treatment_share: float,
    daily_eligible_users: float | None = None,
    traffic_fraction: float = 1.0,
    groups: int = 2,
) -> list[MdeOption]:
    """Sample size and duration for each relative MDE in MDE_GRID_RELATIVE (§6.4.2). A
    decrease that would take the mean to 0 or below is left out. More than two groups
    count every treatment in the total (A/B/n, §6.2.3)."""
    options = []
    for relative_mde in config.MDE_GRID_RELATIVE:
        if direction == "decrease" and relative_mde >= 1:
            continue
        size = all_groups(
            mean_sample_size(
                mean, sd, relative_mde, "relative", direction, alpha, power, treatment_share
            ),
            groups,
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


def mean_feasibility(
    mean: float,
    sd: float,
    skewness: float | None,
    daily_eligible: float,
    traffic_fraction: float,
    direction: Direction,
    alpha: float,
    power: float,
    treatment_share: float,
    groups: int = 2,
) -> Feasibility:
    """The closest detectable target over the horizons of stats.feasibility_horizons
    (§6.4.2). A cell is rough when a group would have fewer units than the approximation
    needs at this skewness (§6.5.3)."""
    if daily_eligible <= 0:
        raise ValueError(f"daily_eligible must be positive, got {daily_eligible}")
    if not 0 < traffic_fraction <= 1:
        raise ValueError(f"traffic_fraction must be in (0, 1], got {traffic_fraction}")
    horizons = feasibility_horizons(daily_eligible, traffic_fraction, treatment_share, groups)
    targets = [
        min_detectable_mean(
            mean, sd, h.n_control, h.n_treatment, direction, alpha, power, treatment_share
        )
        for h in horizons
    ]
    needed = units_needed(skewness)
    rough = [
        target is not None and min(h.n_control, h.n_treatment) < needed
        for target, h in zip(targets, horizons, strict=True)
    ]
    return Feasibility(
        horizons=horizons, rows=[FeasibilityRow(p_control=mean, p_treatment=targets, rough=rough)]
    )


def _compare(
    kind: Literal["continuous", "ratio"],
    metric: str,
    role: Role,
    desired_direction: Direction,
    control: GroupStats,
    treatment: GroupStats,
    alpha: float,
) -> MetricResult:
    require_open_unit("alpha", alpha)
    for group in (control, treatment):
        if group.sd is None or group.sd < 0 or group.users < 1:
            raise ValueError(f"group {group.variant} needs units and a standard deviation")
    diff = treatment.rate - control.rate
    var_c = control.sd**2 / control.users
    var_t = treatment.sd**2 / treatment.users
    se = math.sqrt(var_c + var_t)
    z_crit = NormalDist().inv_cdf(1 - alpha / 2)
    spread = control.users >= 2 and treatment.users >= 2 and se > 0
    df = None
    if kind == "continuous" and spread:
        df = (var_c + var_t) ** 2 / (
            var_c**2 / (control.users - 1) + var_t**2 / (treatment.users - 1)
        )
    crit = float(student_t.ppf(1 - alpha / 2, df)) if df is not None else z_crit
    ci = (diff - crit * se, diff + crit * se)

    statistic = p_value = None
    if spread and meets_mean_approximation(control, treatment):
        statistic = diff / se
        if df is not None:
            p_value = float(2 * student_t.sf(abs(statistic), df))
        else:
            p_value = math.erfc(abs(statistic) / math.sqrt(2))  # 2·(1 − Φ(|z|))
    return MetricResult(
        metric=metric,
        role=role,
        control=control,
        treatment=treatment,
        abs_diff=diff,
        abs_ci=ci,
        rel_lift=treatment.rate / control.rate - 1 if control.rate > 0 else None,
        rel_ci=_log_ratio_ci(control, treatment, z_crit),
        z=statistic if kind == "ratio" else None,
        p_value=p_value,
        alpha=alpha,
        outcome=outcome(p_value, alpha, diff, desired_direction),
        worst_case_degradation=(
            worst_case_degradation(ci, desired_direction)
            if role == "guardrail" and p_value is not None
            else None
        ),
        method=MEAN_TEST_METHOD if kind == "continuous" else RATIO_TEST_METHOD,
        type=kind,
        t=statistic if kind == "continuous" else None,
        df=df,
        units_needed=max(units_needed(control.skewness), units_needed(treatment.skewness)),
    )


def _log_ratio_ci(
    control: GroupStats, treatment: GroupStats, z_crit: float
) -> tuple[float, float] | None:
    """Interval for treatment / control − 1 on the log scale, with delta-method variances.

        SE_log = √(s_t²/(n_t·m_t²) + s_c²/(n_c·m_c²)),  CI = exp(ln(m_t/m_c) ± z·SE_log) − 1

    None unless both values are positive.
    """
    if not (control.rate > 0 and treatment.rate > 0):
        return None
    se_log = math.sqrt(
        treatment.sd**2 / (treatment.users * treatment.rate**2)
        + control.sd**2 / (control.users * control.rate**2)
    )
    log_ratio = math.log(treatment.rate / control.rate)
    return (math.exp(log_ratio - z_crit * se_log) - 1, math.exp(log_ratio + z_crit * se_log) - 1)


def _require_positive(name: str, value: float) -> None:
    if not (math.isfinite(value) and value > 0):
        raise ValueError(f"{name} must be a positive number, got {value}")
