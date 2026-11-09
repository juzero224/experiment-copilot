"""Derived values and validation for ExperimentSpec (docs/IMPLEMENTATION_PLAN.md §3, §7).

Both functions are pure: the same spec always gives the same result, and timestamps
are left alone. validate_design() works from the inputs and never trusts spec.plan,
so a hand-edited spec with a stale plan is still judged correctly. Messages are written
in the request's language (D-41).
"""

from experiment_copilot import __version__, config, report, stats, text
from experiment_copilot.models import (
    VOLUME_FIELDS,
    DesignInputs,
    ExperimentSpec,
    Metric,
    SampleSizePlan,
    ValidationIssue,
)

_ALPHA_LOW, _ALPHA_HIGH = config.ALPHA_RANGE
_POWER_LOW, _POWER_HIGH = config.POWER_RANGE
# Allowed range of each numeric input (D005): (check, rule shown to the user).
_INPUT_RANGES = {
    "baseline_rate": (lambda v: 0 < v < 1, "(0, 1)"),
    "mde": (lambda v: v > 0, "> 0"),
    "alpha": (lambda v: _ALPHA_LOW < v <= _ALPHA_HIGH, f"({_ALPHA_LOW:g}, {_ALPHA_HIGH:g}]"),
    "power": (lambda v: _POWER_LOW <= v <= _POWER_HIGH, f"[{_POWER_LOW:g}, {_POWER_HIGH:g}]"),
    "treatment_share": (lambda v: 0 < v < 1, "(0, 1)"),
    "daily_eligible_users": (lambda v: v >= 1, ">= 1"),
    "weekly_eligible_users": (lambda v: v >= 1, ">= 1"),
    "monthly_eligible_users": (lambda v: v >= 1, ">= 1"),
    "traffic_fraction": (lambda v: 0 < v <= 1, "(0, 1]"),
}


def missing_inputs(inputs: DesignInputs) -> list[str]:
    """Inputs the plan still needs; any one of the volume fields will do (D-43)."""
    missing = [
        name for name in ("baseline_rate", "mde", "mde_type") if getattr(inputs, name) is None
    ]
    if all(getattr(inputs, name) is None for name in VOLUME_FIELDS):
        missing.append("daily_eligible_users")
    return missing


def out_of_range(field: str, value: float) -> str | None:
    """The allowed range of a numeric input if value is outside it (D005), else None."""
    in_range, rule = _INPUT_RANGES[field]
    return None if in_range(value) else rule


def recompute(spec: ExperimentSpec) -> ExperimentSpec:
    """Return a copy of the spec with plan and validation recomputed from its inputs."""
    return spec.model_copy(update={"plan": _plan(spec), "validation": validate_design(spec)})


def validate_design(spec: ExperimentSpec) -> list[ValidationIssue]:
    """Deterministic design checks D001-D019 (§7)."""
    lang = text.language(spec.request)
    t = text.translator(lang)
    issues = [*_variant_issues(spec, t), *_metric_issues(spec, t), *_input_issues(spec, t)]
    issues += _plan_issues(_plan(spec), t)
    return issues + _context_issues(spec, lang)


def _context_issues(spec: ExperimentSpec, lang: str) -> list[ValidationIssue]:
    """Warnings for what the design does not yet say (D-40); they never block confirming."""
    t = text.translator(lang)
    issues = []
    if spec.context is None or not spec.context.decision.strip():
        issues.append(
            _issue(
                "D016",
                "warning",
                t(
                    "The decision this experiment informs is not written: say what you will "
                    "decide from the result."
                ),
                "context.decision",
            )
        )
    if not (spec.measurement_window or "").strip():
        issues.append(
            _issue(
                "D017",
                "warning",
                t(
                    "The measurement window is not written: say how long each {unit}'s "
                    "outcome is counted after assignment.",
                    unit=text.unit_name(spec.randomization_unit, lang),
                ),
                "measurement_window",
            )
        )
    return issues


def _issue(code: str, severity: str, message: str, field: str | None = None) -> ValidationIssue:
    return ValidationIssue(code=code, severity=severity, message=message, field=field)


def primary_metric(spec: ExperimentSpec) -> Metric | None:
    """The single primary metric, or None when there are zero or several (D002)."""
    primaries = [m for m in spec.metrics if m.role == "primary"]
    return primaries[0] if len(primaries) == 1 else None


def _variant_issues(spec: ExperimentSpec, t) -> list[ValidationIssue]:
    issues = []
    roles = sorted(v.role for v in spec.variants)
    if roles != ["control", "treatment"]:
        issues.append(
            _issue(
                "D001",
                "error",
                t("Define exactly two variants: one control and one treatment."),
                "variants",
            )
        )
    keys = [v.key for v in spec.variants]
    if len(set(keys)) != len(keys):
        issues.append(_issue("D006", "error", t("Variant keys must be unique."), "variants"))
    return issues


def _metric_issues(spec: ExperimentSpec, t) -> list[ValidationIssue]:
    issues = []
    primaries = [m for m in spec.metrics if m.role == "primary"]
    if len(primaries) != 1:
        issues.append(
            _issue(
                "D002",
                "error",
                t("Define exactly one primary metric (found {n}).", n=len(primaries)),
                "metrics",
            )
        )
    for metric in primaries:
        if metric.type != "binary":
            issues.append(
                _issue(
                    "D003",
                    "error",
                    t(
                        "Primary metric '{name}' must be binary (0/1 per user) in v0.1.",
                        name=metric.name,
                    ),
                    "metrics",
                )
            )
    names = [m.name for m in spec.metrics]
    if len(set(names)) != len(names):
        issues.append(_issue("D006", "error", t("Metric names must be unique."), "metrics"))

    guardrails = [m for m in spec.metrics if m.role == "guardrail"]
    if not guardrails:
        issues.append(
            _issue(
                "D010",
                "warning",
                t("No guardrail metric. Add a metric that must not get worse."),
                "metrics",
            )
        )
    unsupported = [m.name for m in spec.metrics if m.type == "unsupported"]
    if unsupported:
        issues.append(
            _issue(
                "D012",
                "info",
                t("Not analyzed in v0.1, check by hand: {names}.", names=", ".join(unsupported)),
                "metrics",
            )
        )
    binary_guardrails = [m for m in guardrails if m.type == "binary"]
    if len(binary_guardrails) > config.GUARDRAIL_WARN_COUNT:
        issues.append(
            _issue(
                "D015",
                "warning",
                t(
                    "{n} binary guardrails: with each tested at alpha, the chance of a false "
                    "alarm grows. Keep the few that matter most.",
                    n=len(binary_guardrails),
                ),
                "metrics",
            )
        )

    hypothesis = spec.hypothesis
    missing = (
        ["change", "population", "exposure_trigger"]
        if hypothesis is None
        else [
            f
            for f in ("change", "population", "exposure_trigger")
            if not getattr(hypothesis, f).strip()
        ]
    )
    if missing:
        labels = {
            "change": t("Change"),
            "population": t("Population"),
            "exposure_trigger": t("Exposure trigger"),
        }
        issues.append(
            _issue(
                "D011",
                "warning",
                t(
                    "Describe the hypothesis: {missing} missing.",
                    missing=", ".join(missing),
                    labels=", ".join(labels[field] for field in missing),
                ),
                "hypothesis",
            )
        )
    return issues


def _input_issues(spec: ExperimentSpec, t=None) -> list[ValidationIssue]:
    t = t or text.translator("en")
    inputs = spec.inputs
    issues = [
        _issue("D004", "error", t("Missing input: {name}.", name=name), f"inputs.{name}")
        for name in ("baseline_rate", "mde", "mde_type")
        if getattr(inputs, name) is None
    ]

    for name in _INPUT_RANGES:
        value = getattr(inputs, name)
        rule = None if value is None else out_of_range(name, value.value)
        if rule is not None:
            issues.append(
                _issue(
                    "D005",
                    "error",
                    t(
                        "{name} = {value} is outside {rule}.",
                        name=name,
                        value=f"{value.value:g}",
                        rule=rule,
                    ),
                    f"inputs.{name}",
                )
            )

    primary = primary_metric(spec)
    if not issues and primary is not None:
        p_treatment = stats.target_rate(
            inputs.baseline_rate.value,
            inputs.mde.value,
            inputs.mde_type.value,
            primary.desired_direction,
        )
        if not 0 < p_treatment < 1:
            issues.append(
                _issue(
                    "D005",
                    "error",
                    t(
                        "The target rate would be {rate}, which is impossible. Use a smaller MDE.",
                        rate=report.rate(p_treatment),
                    ),
                    "inputs.mde",
                )
            )

    if inputs.baseline_rate is not None and inputs.baseline_rate.source == "assumed":
        issues.append(
            _issue(
                "D019",
                "warning",
                t(
                    "The baseline rate is an assumption, not a measured rate. If the real rate "
                    "differs, the effect this sample can detect differs too; compare it with "
                    "the control group's observed rate when you analyze."
                ),
                "inputs.baseline_rate",
            )
        )
    given = [name for name in VOLUME_FIELDS if getattr(inputs, name) is not None]
    if not given:
        issues.append(
            _issue(
                "D007",
                "warning",
                t(
                    "The number of new eligible units (per day, week or month) is missing, so "
                    "the duration cannot be estimated."
                ),
                "inputs.daily_eligible_users",
            )
        )
    elif len(given) > 1:
        issues.append(
            _issue(
                "D018",
                "error",
                t(
                    "New eligible units are given more than once ({names}); keep one.",
                    names=", ".join(given),
                ),
                f"inputs.{given[1]}",
            )
        )
    if inputs.alpha.value != config.DEFAULT_ALPHA:
        issues.append(
            _issue(
                "D013",
                "info",
                t(
                    "alpha is {value} (default {default}).",
                    value=f"{inputs.alpha.value:g}",
                    default=f"{config.DEFAULT_ALPHA:g}",
                ),
                "inputs.alpha",
            )
        )
    if inputs.power.value != config.DEFAULT_POWER:
        issues.append(
            _issue(
                "D013",
                "info",
                t(
                    "power is {value} (default {default}).",
                    value=f"{inputs.power.value:g}",
                    default=f"{config.DEFAULT_POWER:g}",
                ),
                "inputs.power",
            )
        )
    if inputs.treatment_share.value != config.DEFAULT_TREATMENT_SHARE:
        issues.append(
            _issue(
                "D014",
                "info",
                t(
                    "treatment_share is {value}: an unequal split needs more users in total "
                    "for the same power.",
                    value=f"{inputs.treatment_share.value:g}",
                ),
                "inputs.treatment_share",
            )
        )
    return issues


def _plan_issues(plan: SampleSizePlan | None, t) -> list[ValidationIssue]:
    if plan is None or plan.required_days is None:
        return []
    issues = []
    if plan.required_days < config.MIN_DURATION_DAYS:
        issues.append(
            _issue(
                "D008",
                "info",
                t(
                    "The sample is reached in {required} days; the recommended duration is "
                    "raised to {recommended} days to cover whole weeks.",
                    required=plan.required_days,
                    recommended=plan.recommended_days,
                ),
                "plan",
            )
        )
    if plan.recommended_days > config.MAX_RECOMMENDED_DAYS:
        issues.append(
            _issue(
                "D009",
                "warning",
                t(
                    "The recommended duration is {days} days (over {max_days}). Consider a "
                    "larger MDE or more traffic.",
                    days=plan.recommended_days,
                    max_days=config.MAX_RECOMMENDED_DAYS,
                ),
                "plan",
            )
        )
    return issues


def _plan(spec: ExperimentSpec) -> SampleSizePlan | None:
    """Sample size plan, or None while inputs are missing or invalid (D002-D005)."""
    primary = primary_metric(spec)
    if primary is None or primary.type != "binary" or _input_issues_block_plan(spec):
        return None

    inputs = spec.inputs
    size = stats.sample_size(
        inputs.baseline_rate.value,
        inputs.mde.value,
        inputs.mde_type.value,
        primary.desired_direction,
        inputs.alpha.value,
        inputs.power.value,
        inputs.treatment_share.value,
    )
    days = None
    daily = inputs.daily_eligible()
    if daily is not None:
        days = stats.duration(size.n_total, daily, inputs.traffic_fraction.value)

    lang = text.language(spec.request)
    t = text.translator(lang)
    groups = report.planned_groups(spec, size.n_control, size.n_treatment, lang)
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
    if days is None:
        stopping_rule = t(
            "Analyze once, after both groups reach the planned sample ({groups}).{wait} "
            "Do not draw conclusions from interim results.",
            groups=groups,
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
    assumptions = [t(a) for a in stats.SAMPLE_SIZE_ASSUMPTIONS]
    if days is not None:
        assumptions.append(t(stats.DURATION_ASSUMPTION))

    return SampleSizePlan(
        method=t(size.method),
        p_control=size.p_control,
        p_treatment=size.p_treatment,
        absolute_effect=size.absolute_effect,
        relative_effect=size.relative_effect,
        n_control=size.n_control,
        n_treatment=size.n_treatment,
        n_total=size.n_total,
        required_days=days.required_days if days else None,
        recommended_days=days.recommended_days if days else None,
        stopping_rule=stopping_rule,
        assumptions=assumptions,
        computed_with=f"experiment-copilot {__version__}",
    )


def _input_issues_block_plan(spec: ExperimentSpec) -> bool:
    return any(issue.code in ("D004", "D005") for issue in _input_issues(spec))
