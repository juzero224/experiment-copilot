"""Pure statistical functions (docs/IMPLEMENTATION_PLAN.md §6).

Inputs are plain numbers and outputs are result models; no I/O, spec access, or LLM.
Mathematically invalid inputs raise ValueError. Policy ranges such as ALPHA_RANGE are
checked by design validation (§7), not here.
"""

import math
from collections.abc import Sequence
from statistics import NormalDist
from typing import Literal

from scipy.stats import chisquare, norm

from experiment_copilot import config
from experiment_copilot.analysis_models import GroupStats, MetricResult, SRMResult
from experiment_copilot.models import (
    Duration,
    Feasibility,
    FeasibilityHorizon,
    FeasibilityRow,
    MdeOption,
    SampleSize,
)

SAMPLE_SIZE_METHOD = "two-sided two-proportion z-test, unpooled variance"
TEST_METHOD = "two-sided two-proportion z-test, unpooled variance, Wald interval"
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
    require_open_unit("p_control", p_control)
    if mde <= 0:
        raise ValueError(f"mde must be positive, got {mde}")
    require_open_unit("alpha", alpha)
    require_open_unit("power", power)
    require_open_unit("treatment_share", treatment_share)
    p_treatment = target_rate(p_control, mde, mde_type, direction)
    require_open_unit("target rate p_treatment", p_treatment)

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


def duration(n_total: int, daily_eligible_users: float, traffic_fraction: float) -> Duration:
    """Days needed to reach n_total, and the recommended run length (§6.3).

    daily_eligible_users is the number of new unique eligible units per day; an average
    from a weekly or monthly figure can be below one (D-43).
    """
    if daily_eligible_users <= 0:
        raise ValueError(f"daily_eligible_users must be positive, got {daily_eligible_users}")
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
    groups: int = 2,
) -> list[MdeOption]:
    """Sample size and duration for each relative MDE in MDE_GRID_RELATIVE (§6.4).

    Candidates come from config, never from the LLM. Rows whose target rate falls
    outside (0, 1) are left out. With more than two groups (A/B/n, §6.2.3) every
    treatment gets n_treatment, so the total is n_control + (groups − 1)·n_treatment.
    """
    # Checked up front so a bad input raises instead of silently filtering every row.
    require_open_unit("p_control", p_control)
    require_open_unit("alpha", alpha)
    require_open_unit("power", power)
    require_open_unit("treatment_share", treatment_share)

    options = []
    for relative_mde in config.MDE_GRID_RELATIVE:
        if not 0 < target_rate(p_control, relative_mde, "relative", direction) < 1:
            continue
        size = all_groups(
            sample_size(
                p_control, relative_mde, "relative", direction, alpha, power, treatment_share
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


def all_groups(size: SampleSize, groups: int) -> SampleSize:
    """The size with n_total over every group: one control and groups − 1 treatments of
    n_treatment each (A/B/n, §6.2.3). Two groups leave it as it is."""
    if groups < 2:
        raise ValueError(f"groups must be at least 2, got {groups}")
    return size.model_copy(update={"n_total": size.n_control + (groups - 1) * size.n_treatment})


def min_detectable_rate(
    p_control: float,
    n_control: int,
    n_treatment: int,
    direction: Literal["increase", "decrease"],
    alpha: float,
    power: float,
    treatment_share: float,
) -> float | None:
    """The closest treatment rate these group sizes can detect (§6.4.1, D-44).

    The sample-size formula of §6.2 with n fixed, solved for p_t:

        (n + z²/k)·p_t² - (2n·p_c + z²/k)·p_t + (n·p_c² - z²·p_c(1-p_c)) = 0,
        n = min(n_c, n_t / k)

    p_c always lies between the two roots: the larger is the increase, the smaller the
    decrease. None when that root is outside (0, 1): no effect is detectable.
    """
    require_open_unit("p_control", p_control)
    require_open_unit("alpha", alpha)
    require_open_unit("power", power)
    require_open_unit("treatment_share", treatment_share)
    if n_control < 0 or n_treatment < 0:
        raise ValueError(f"group sizes must not be negative, got {n_control}, {n_treatment}")

    k = treatment_share / (1 - treatment_share)
    z2 = (norm.ppf(1 - alpha / 2) + norm.ppf(power)) ** 2
    n = min(n_control, n_treatment / k)
    a = n + z2 / k
    b = 2 * n * p_control + z2 / k
    c = n * p_control**2 - z2 * p_control * (1 - p_control)
    root = math.sqrt(b * b - 4 * a * c)  # positive: the quadratic is negative at p_c
    p_treatment = (b + root) / (2 * a) if direction == "increase" else (b - root) / (2 * a)
    return p_treatment if 0 < p_treatment < 1 else None


def feasibility(
    p_controls: Sequence[float],
    daily_eligible: float,
    traffic_fraction: float,
    direction: Literal["increase", "decrease"],
    alpha: float,
    power: float,
    treatment_share: float,
    groups: int = 2,
) -> Feasibility:
    """Smallest detectable rate for each baseline over horizons chosen by volume (§6.4.1).

    Horizons come from HORIZON_GRID_DAYS (D-44): the shortest one that gives each group
    FEASIBILITY_MIN_UNITS_PER_GROUP units and the next two, or the last three when fewer
    remain or none gets there. With more than two groups each gets an equal part (D-68).
    """
    if daily_eligible <= 0:
        raise ValueError(f"daily_eligible must be positive, got {daily_eligible}")
    if not 0 < traffic_fraction <= 1:
        raise ValueError(f"traffic_fraction must be in (0, 1], got {traffic_fraction}")

    horizons = feasibility_horizons(daily_eligible, traffic_fraction, treatment_share, groups)
    rows = []
    for p_control in p_controls:
        rates = [
            min_detectable_rate(
                p_control, h.n_control, h.n_treatment, direction, alpha, power, treatment_share
            )
            for h in horizons
        ]
        rough = [
            rate is not None and _below_cell_count(p_control, rate, h)
            for rate, h in zip(rates, horizons, strict=True)
        ]
        rows.append(FeasibilityRow(p_control=p_control, p_treatment=rates, rough=rough))
    return Feasibility(horizons=horizons, rows=rows)


def feasibility_horizons(
    daily_eligible: float, traffic_fraction: float, treatment_share: float, groups: int = 2
) -> list[FeasibilityHorizon]:
    """The three horizons a feasibility table shows (D-44): the shortest one in
    HORIZON_GRID_DAYS that gives each group FEASIBILITY_MIN_UNITS_PER_GROUP units and the
    next two, or the last three when fewer remain or none gets there. With more than two
    groups (A/B/n, D-68) every group gets ⌊units / groups⌋ and the share is not used."""
    if groups < 2:
        raise ValueError(f"groups must be at least 2, got {groups}")
    horizons = []
    for days in config.HORIZON_GRID_DAYS:
        n_total = math.floor(round(daily_eligible * traffic_fraction * days, 9))
        if groups > 2:
            each = n_total // groups
            horizons.append(FeasibilityHorizon(days=days, n_control=each, n_treatment=each))
            continue
        n_treatment = math.floor(round(n_total * treatment_share, 9))
        horizons.append(
            FeasibilityHorizon(days=days, n_control=n_total - n_treatment, n_treatment=n_treatment)
        )
    minimum = config.FEASIBILITY_MIN_UNITS_PER_GROUP
    start = next(
        (i for i, h in enumerate(horizons) if min(h.n_control, h.n_treatment) >= minimum),
        len(horizons),
    )
    return horizons[min(start, len(horizons) - 3) :][:3]


def _below_cell_count(p_control: float, p_treatment: float, h: FeasibilityHorizon) -> bool:
    """Expected successes or failures below MIN_CELL_COUNT in a group (§6.5 condition)."""
    expected = (
        h.n_control * p_control,
        h.n_control * (1 - p_control),
        h.n_treatment * p_treatment,
        h.n_treatment * (1 - p_treatment),
    )
    return min(expected) < config.MIN_CELL_COUNT


def group_stats(variant: str, users: int, conversions: int) -> GroupStats:
    """Users, conversions and conversion rate of one variant."""
    _require_counts(users, conversions)
    return GroupStats(
        variant=variant, users=users, conversions=conversions, rate=conversions / users
    )


def meets_normal_approximation(*groups: GroupStats) -> bool:
    """Every group has at least MIN_CELL_COUNT conversions and non-conversions (§6.5)."""
    return all(
        min(group.conversions, group.users - group.conversions) >= config.MIN_CELL_COUNT
        for group in groups
    )


def compare_proportions(
    metric: str,
    role: Literal["primary", "secondary", "guardrail"],
    desired_direction: Literal["increase", "decrease"],
    control: GroupStats,
    treatment: GroupStats,
    alpha: float,
) -> MetricResult:
    """Two-sided two-proportion z-test with the matching Wald interval (§6.5, §6.7.1).

        SE = √(p_c(1-p_c)/n_c + p_t(1-p_t)/n_t),  z = Δ / SE,  p = 2·(1 - Φ(|z|))
        CI = Δ ± z_{1-α/2} · SE

    The test and the interval share the SE, so p < α exactly when the interval excludes
    0. Without the normal approximation (MIN_CELL_COUNT) or with SE = 0 the result is
    not_testable; no other test is substituted (D-27). Assumes independent users and a
    fixed sample analyzed once.
    """
    require_open_unit("alpha", alpha)
    for group in (control, treatment):
        _require_counts(group.users, group.conversions)
    p_c = control.conversions / control.users
    p_t = treatment.conversions / treatment.users
    diff = p_t - p_c
    se = math.sqrt(p_c * (1 - p_c) / control.users + p_t * (1 - p_t) / treatment.users)
    z_crit = NormalDist().inv_cdf(1 - alpha / 2)
    ci = (diff - z_crit * se, diff + z_crit * se)

    z = p_value = None
    if se > 0 and meets_normal_approximation(control, treatment):
        z = diff / se
        p_value = math.erfc(abs(z) / math.sqrt(2))  # 2·(1 - Φ(|z|)), exact in the tails
    return MetricResult(
        metric=metric,
        role=role,
        control=control,
        treatment=treatment,
        abs_diff=diff,
        abs_ci=ci,
        rel_lift=p_t / p_c - 1 if p_c > 0 else None,
        rel_ci=_relative_ci(control, treatment, z_crit),
        z=z,
        p_value=p_value,
        alpha=alpha,
        outcome=outcome(p_value, alpha, diff, desired_direction),
        worst_case_degradation=(
            worst_case_degradation(ci, desired_direction)
            if role == "guardrail" and p_value is not None
            else None
        ),
        method=TEST_METHOD,
    )


def srm_check(observed: dict[str, int], expected_share: dict[str, float]) -> SRMResult:
    """Sample ratio mismatch: chi-square goodness of fit, groups − 1 degrees of freedom
    (§6.6). Keys are the variant keys, two or more (D-68). SRM is detected when
    p < SRM_P_THRESHOLD.
    """
    if len(observed) < 2 or observed.keys() != expected_share.keys():
        raise ValueError("observed and expected_share need the same variant keys, at least two")
    if any(users < 0 for users in observed.values()) or sum(observed.values()) == 0:
        raise ValueError(f"user counts must be non-negative and not all 0, got {observed}")
    for key, share in expected_share.items():
        require_open_unit(f"expected share of {key}", share)
    if not math.isclose(sum(expected_share.values()), 1):
        raise ValueError(f"expected shares must add up to 1, got {expected_share}")

    total = sum(observed.values())
    keys = list(observed)
    result = chisquare(
        [observed[key] for key in keys], [total * expected_share[key] for key in keys]
    )
    p_value = float(result.pvalue)
    return SRMResult(
        observed=dict(observed),
        expected_share=dict(expected_share),
        chi2=float(result.statistic),
        p_value=p_value,
        threshold=config.SRM_P_THRESHOLD,
        detected=p_value < config.SRM_P_THRESHOLD,
    )


def outcome(
    p_value: float | None,
    alpha: float,
    diff: float,
    direction: Literal["increase", "decrease"],
) -> Literal["improvement", "degradation", "not_significant", "not_testable"]:
    """§6.7.1: not testable without a p-value, else significance and the desired direction."""
    if p_value is None:
        return "not_testable"
    if p_value >= alpha:
        return "not_significant"
    improved = diff > 0 if direction == "increase" else diff < 0
    return "improvement" if improved else "degradation"


def _relative_ci(
    control: GroupStats, treatment: GroupStats, z_crit: float
) -> tuple[float, float] | None:
    """Interval for p_t / p_c - 1 on the log scale (§6.5); None if a group has 0 conversions.

    SE_log = √((1-p_t)/(n_t·p_t) + (1-p_c)/(n_c·p_c))
    CI     = exp(ln(p_t/p_c) ± z_{1-α/2} · SE_log) - 1
    """
    if control.conversions == 0 or treatment.conversions == 0:
        return None
    p_c = control.conversions / control.users
    p_t = treatment.conversions / treatment.users
    se_log = math.sqrt((1 - p_t) / treatment.conversions + (1 - p_c) / control.conversions)
    log_ratio = math.log(p_t / p_c)
    return (math.exp(log_ratio - z_crit * se_log) - 1, math.exp(log_ratio + z_crit * se_log) - 1)


def worst_case_degradation(
    ci: tuple[float, float], direction: Literal["increase", "decrease"]
) -> float | None:
    """The interval end on the harmful side, if the interval reaches past 0 (§6.5)."""
    low, high = ci
    if direction == "increase":
        return low if low < 0 else None
    return high if high > 0 else None


def require_open_unit(name: str, value: float) -> None:
    """ValueError unless 0 < value < 1 (probabilities, α, power, the treatment share)."""
    if not 0 < value < 1:
        raise ValueError(f"{name} must be in (0, 1), got {value}")


def _require_counts(users: int, conversions: int) -> None:
    if users < 1:
        raise ValueError(f"users must be at least 1, got {users}")
    if not 0 <= conversions <= users:
        raise ValueError(f"conversions must be between 0 and users ({users}), got {conversions}")
