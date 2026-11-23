"""Derived values and validation for ExperimentSpec (docs/IMPLEMENTATION_PLAN.md §3, §7).

Both functions are pure: the same spec always gives the same result, and timestamps
are left alone. validate_design() works from the inputs and never trusts spec.plan,
so a hand-edited spec with a stale plan is still judged correctly. The rules are in
validation.py. Messages are written in the request's language (D-41).
"""

from experiment_copilot import (
    __version__,
    report,
    segments,
    stats,
    stats_means,
    stats_multiple,
    stats_noninferiority,
    text,
    validation,
    validation_guardrails,
)
from experiment_copilot.models import (
    VOLUME_FIELDS,
    DesignInputs,
    ExperimentSpec,
    Metric,
    SampleNeed,
    SampleSizePlan,
    ValidationIssue,
)

# What /show, a paused design and the screen's flow (D-77) list as still missing.
MISSING_LABELS = {
    "baseline_rate": "Baseline rate",
    "baseline_mean": "Baseline mean (or ratio)",
    "baseline_sd": "Standard deviation per unit",
    "mde": "MDE",
    "mde_type": "MDE type (relative or absolute)",
    "daily_eligible_users": "New eligible units (per day, week or month)",
}


def missing_inputs(inputs: DesignInputs, primary: Metric | None = None) -> list[str]:
    """Inputs the plan still needs; any one of the volume fields will do (D-43). A
    continuous or ratio primary needs a baseline mean and standard deviation (D-56)."""
    needed = (*validation.baseline_fields(primary), "mde", "mde_type")
    missing = [name for name in needed if getattr(inputs, name) is None]
    if all(getattr(inputs, name) is None for name in VOLUME_FIELDS):
        missing.append("daily_eligible_users")
    return missing


def recompute(spec: ExperimentSpec) -> ExperimentSpec:
    """Return a copy of the spec with plan and validation recomputed from its inputs."""
    return spec.model_copy(update={"plan": _plan(spec), "validation": validate_design(spec)})


def validate_design(spec: ExperimentSpec) -> list[ValidationIssue]:
    """Deterministic design checks D001-D034 (§7)."""
    lang = text.language(spec.request)
    t = text.translator(lang)
    issues = [
        *validation.variant_issues(spec, t),
        *validation.metric_issues(spec, t),
        *validation.input_issues(spec, primary_metric(spec), t),
        *validation_guardrails.guardrail_issues(spec, t),
        *segments.spec_issues(spec, t),  # D-69
    ]
    plan = _plan(spec)
    issues += validation.plan_issues(plan, t)
    issues += validation_guardrails.plan_issues(plan, spec, lang)
    issues += validation.approximation_issues(spec, plan, t)
    return issues + validation.context_issues(spec, lang)


def primary_metric(spec: ExperimentSpec) -> Metric | None:
    """The single primary metric, or None when there are zero or several (D002)."""
    primaries = [m for m in spec.metrics if m.role == "primary"]
    return primaries[0] if len(primaries) == 1 else None


def primary_alpha(spec: ExperimentSpec) -> float:
    """The primary metric's significance level for each treatment: α, or α / k with k ≥ 2
    treatments (Bonferroni, §6.5.5, D-68). Guardrails and secondary metrics keep α."""
    alpha = spec.inputs.alpha.value
    k = len(spec.treatment_keys())
    return stats_multiple.bonferroni_alpha(alpha, k) if k > 1 else alpha


# What a design with several treatments says instead (D-68); one treatment keeps the rest.
SEVERAL_GROUPS = {
    "Fixed sample: analyze once, after both groups reach the planned size.": (
        "Fixed sample: analyze once, after every group reaches the planned size."
    ),
}


def _plan(spec: ExperimentSpec) -> SampleSizePlan | None:
    """Sample size plan, or None while inputs are missing or invalid (D002-D005)."""
    primary = primary_metric(spec)
    if primary is None or primary.type == "unsupported" or _input_issues_block_plan(spec):
        return None

    inputs = spec.inputs
    k = max(1, len(spec.treatment_keys()))
    common = (
        inputs.mde.value,
        inputs.mde_type.value,
        primary.desired_direction,
        primary_alpha(spec),  # α / k with several treatments (§6.2.3, D-68)
        inputs.power.value,
        inputs.treatment_share.value,
    )
    binary = primary.type == "binary"
    if binary:
        size = stats.sample_size(inputs.baseline_rate.value, *common)
    else:  # continuous or ratio (§6.2.1, D-56)
        size = stats_means.mean_sample_size(
            inputs.baseline_mean.value, inputs.baseline_sd.value, *common
        )
    lang = text.language(spec.request)
    t = text.translator(lang)
    needs = _guardrail_needs(spec, t)
    if needs:  # D-63: the plan is the largest of the primary's and each guardrail's
        needs.insert(
            0,
            SampleNeed(
                metric=primary.name,
                role="primary",
                method=t(size.method),
                n_control=size.n_control,
                n_treatment=size.n_treatment,
            ),
        )
    n_control = max([size.n_control, *(need.n_control for need in needs)])
    n_treatment = max([size.n_treatment, *(need.n_treatment for need in needs)])
    n_total = n_control + k * n_treatment  # every treatment gets n_treatment (D-68)
    days = None
    daily = inputs.daily_eligible()
    if daily is not None:
        days = stats.duration(n_total, daily, inputs.traffic_fraction.value)

    groups = report.planned_groups(spec, n_control, n_treatment, lang)
    # Outcomes keep arriving for the measurement window after the last unit enters (D-40).
    wait = (
        t(
            " Wait until the measurement window ({window}) has passed for the last {unit} "
            "that entered.",
            window=spec.measurement_window,
            unit=text.unit_name(spec.randomization_unit, lang),
        )
        if (spec.measurement_window or "").strip()
        else ""
    )
    if days is None and k > 1:  # D-68
        stopping_rule = t(
            "Analyze once, after every group reaches the planned sample ({groups}).{wait} "
            "Do not draw conclusions from interim results.",
            groups=groups,
            wait=wait,
        )
    elif days is None:
        stopping_rule = t(
            "Analyze once, after both groups reach the planned sample ({groups}).{wait} "
            "Do not draw conclusions from interim results.",
            groups=groups,
            wait=wait,
        )
    elif k > 1:
        stopping_rule = t(
            "Analyze once, after every group reaches the planned sample ({groups}) and "
            "{days} days have passed.{wait} Do not draw conclusions from interim results.",
            groups=groups,
            days=days.recommended_days,
            wait=wait,
        )
    else:
        stopping_rule = t(
            "Analyze once, after both groups reach the planned sample ({groups}) and "
            "{days} days have passed.{wait} Do not draw conclusions from interim results.",
            groups=groups,
            days=days.recommended_days,
            wait=wait,
        )
    assumptions = [
        t(SEVERAL_GROUPS.get(a, a) if k > 1 else a)
        for a in (
            stats.SAMPLE_SIZE_ASSUMPTIONS if binary else stats_means.MEAN_SAMPLE_SIZE_ASSUMPTIONS
        )
    ]
    if k > 1:  # D-68
        assumptions.append(
            t(
                "Each of the {k} treatments is compared with the control at {alpha} / {k} = "
                "{corrected} (Bonferroni), so the chance of a false positive for any treatment "
                "stays at or below {alpha}. Treatments are not compared with each other.",
                k=k,
                alpha=f"{inputs.alpha.value:g}",
                corrected=f"{primary_alpha(spec):.4g}",
            )
        )
    if needs:
        assumptions.append(t(stats_noninferiority.NONINFERIORITY_ASSUMPTION))
    if days is not None:
        assumptions.append(t(stats.DURATION_ASSUMPTION))

    return SampleSizePlan(
        method=t(size.method),
        p_control=size.p_control,
        p_treatment=size.p_treatment,
        absolute_effect=size.absolute_effect,
        relative_effect=size.relative_effect,
        n_control=n_control,
        n_treatment=n_treatment,
        n_total=n_total,
        required_days=days.required_days if days else None,
        recommended_days=days.recommended_days if days else None,
        stopping_rule=stopping_rule,
        assumptions=assumptions,
        computed_with=f"experiment-copilot {__version__}",
        needs=needs,
    )


def _guardrail_needs(spec: ExperimentSpec, t) -> list[SampleNeed]:
    """The sample each sizable guardrail's non-inferiority test needs (§6.2.2, D-63)."""
    inputs = spec.inputs
    needs = []
    for metric, entry in validation_guardrails.sizable(spec):
        binary = metric.type == "binary"
        n_control, n_treatment = stats_noninferiority.noninferiority_sample_size(
            entry.baseline_rate.value if binary else entry.baseline_mean.value,
            None if binary else entry.baseline_sd.value,
            entry.margin.value,
            entry.margin_type.value,
            metric.desired_direction,
            inputs.alpha.value,
            inputs.power.value,
            inputs.treatment_share.value,
        )
        needs.append(
            SampleNeed(
                metric=metric.name,
                role="guardrail",
                method=t(stats_noninferiority.NONINFERIORITY_SAMPLE_SIZE_METHOD),
                n_control=n_control,
                n_treatment=n_treatment,
            )
        )
    return needs


def _input_issues_block_plan(spec: ExperimentSpec) -> bool:
    issues = validation.input_issues(spec, primary_metric(spec))
    return any(issue.code in ("D004", "D005") for issue in issues)
