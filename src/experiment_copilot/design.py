"""Derived values and validation for ExperimentSpec (docs/IMPLEMENTATION_PLAN.md §3, §7).

Both functions are pure: the same spec always gives the same result, and timestamps
are left alone. validate_design() works from the inputs and never trusts spec.plan,
so a hand-edited spec with a stale plan is still judged correctly.
"""

from experiment_copilot import __version__, config, report, stats
from experiment_copilot.models import ExperimentSpec, Metric, SampleSizePlan, ValidationIssue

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
    "traffic_fraction": (lambda v: 0 < v <= 1, "(0, 1]"),
}


def out_of_range(field: str, value: float) -> str | None:
    """The allowed range of a numeric input if value is outside it (D005), else None."""
    in_range, rule = _INPUT_RANGES[field]
    return None if in_range(value) else rule


def recompute(spec: ExperimentSpec) -> ExperimentSpec:
    """Return a copy of the spec with plan and validation recomputed from its inputs."""
    return spec.model_copy(update={"plan": _plan(spec), "validation": validate_design(spec)})


def validate_design(spec: ExperimentSpec) -> list[ValidationIssue]:
    """Deterministic design checks D001-D017 (§7)."""
    issues = [*_variant_issues(spec), *_metric_issues(spec), *_input_issues(spec)]
    issues += _plan_issues(spec, _plan(spec))
    return issues + _context_issues(spec)


def _context_issues(spec: ExperimentSpec) -> list[ValidationIssue]:
    """Warnings for what the design does not yet say (D-40); they never block confirming."""
    issues = []
    if spec.context is None or not spec.context.decision.strip():
        issues.append(
            _issue(
                "D016",
                "warning",
                "The decision this experiment informs is not written: say what you will decide "
                "from the result.",
                "context.decision",
            )
        )
    if not (spec.measurement_window or "").strip():
        issues.append(
            _issue(
                "D017",
                "warning",
                "The measurement window is not written: say how long each "
                f"{spec.randomization_unit}'s outcome is counted after assignment.",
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


def _variant_issues(spec: ExperimentSpec) -> list[ValidationIssue]:
    issues = []
    roles = sorted(v.role for v in spec.variants)
    if roles != ["control", "treatment"]:
        issues.append(
            _issue(
                "D001",
                "error",
                "Define exactly two variants: one control and one treatment.",
                "variants",
            )
        )
    keys = [v.key for v in spec.variants]
    if len(set(keys)) != len(keys):
        issues.append(_issue("D006", "error", "Variant keys must be unique.", "variants"))
    return issues


def _metric_issues(spec: ExperimentSpec) -> list[ValidationIssue]:
    issues = []
    primaries = [m for m in spec.metrics if m.role == "primary"]
    if len(primaries) != 1:
        issues.append(
            _issue(
                "D002",
                "error",
                f"Define exactly one primary metric (found {len(primaries)}).",
                "metrics",
            )
        )
    for metric in primaries:
        if metric.type != "binary":
            issues.append(
                _issue(
                    "D003",
                    "error",
                    f"Primary metric '{metric.name}' must be binary (0/1 per user) in v0.1.",
                    "metrics",
                )
            )
    names = [m.name for m in spec.metrics]
    if len(set(names)) != len(names):
        issues.append(_issue("D006", "error", "Metric names must be unique.", "metrics"))

    guardrails = [m for m in spec.metrics if m.role == "guardrail"]
    if not guardrails:
        issues.append(
            _issue(
                "D010",
                "warning",
                "No guardrail metric. Add a metric that must not get worse.",
                "metrics",
            )
        )
    unsupported = [m.name for m in spec.metrics if m.type == "unsupported"]
    if unsupported:
        issues.append(
            _issue(
                "D012",
                "info",
                f"Not analyzed in v0.1, check by hand: {', '.join(unsupported)}.",
                "metrics",
            )
        )
    binary_guardrails = [m for m in guardrails if m.type == "binary"]
    if len(binary_guardrails) > config.GUARDRAIL_WARN_COUNT:
        issues.append(
            _issue(
                "D015",
                "warning",
                f"{len(binary_guardrails)} binary guardrails: with each tested at alpha, the "
                "chance of a false alarm grows. Keep the few that matter most.",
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
        issues.append(
            _issue(
                "D011",
                "warning",
                f"Describe the hypothesis: {', '.join(missing)} missing.",
                "hypothesis",
            )
        )
    return issues


def _input_issues(spec: ExperimentSpec) -> list[ValidationIssue]:
    inputs = spec.inputs
    issues = [
        _issue("D004", "error", f"Missing input: {name}.", f"inputs.{name}")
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
                    f"{name} = {value.value:g} is outside {rule}.",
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
                    f"The target rate would be {report.rate(p_treatment)}, which is impossible. "
                    "Use a smaller MDE.",
                    "inputs.mde",
                )
            )

    if inputs.daily_eligible_users is None:
        issues.append(
            _issue(
                "D007",
                "warning",
                "daily_eligible_users is missing, so the duration cannot be estimated.",
                "inputs.daily_eligible_users",
            )
        )
    if inputs.alpha.value != config.DEFAULT_ALPHA:
        issues.append(
            _issue(
                "D013",
                "info",
                f"alpha is {inputs.alpha.value:g} (default {config.DEFAULT_ALPHA:g}).",
                "inputs.alpha",
            )
        )
    if inputs.power.value != config.DEFAULT_POWER:
        issues.append(
            _issue(
                "D013",
                "info",
                f"power is {inputs.power.value:g} (default {config.DEFAULT_POWER:g}).",
                "inputs.power",
            )
        )
    if inputs.treatment_share.value != config.DEFAULT_TREATMENT_SHARE:
        issues.append(
            _issue(
                "D014",
                "info",
                f"treatment_share is {inputs.treatment_share.value:g}: an unequal split needs "
                "more users in total for the same power.",
                "inputs.treatment_share",
            )
        )
    return issues


def _plan_issues(spec: ExperimentSpec, plan: SampleSizePlan | None) -> list[ValidationIssue]:
    if plan is None or plan.required_days is None:
        return []
    issues = []
    if plan.required_days < config.MIN_DURATION_DAYS:
        issues.append(
            _issue(
                "D008",
                "info",
                f"The sample is reached in {plan.required_days} days; the recommended duration "
                f"is raised to {plan.recommended_days} days to cover whole weeks.",
                "plan",
            )
        )
    if plan.recommended_days > config.MAX_RECOMMENDED_DAYS:
        issues.append(
            _issue(
                "D009",
                "warning",
                f"The recommended duration is {plan.recommended_days} days "
                f"(over {config.MAX_RECOMMENDED_DAYS}). Consider a larger MDE or more traffic.",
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
    if inputs.daily_eligible_users is not None:
        days = stats.duration(
            size.n_total, inputs.daily_eligible_users.value, inputs.traffic_fraction.value
        )

    groups = (
        f"{report.count(size.n_control)} control and {report.count(size.n_treatment)} "
        f"treatment {report.units(spec)}"
    )
    # Outcomes keep arriving for the measurement window after the last unit enters (D-40).
    wait = (
        f" Wait until the measurement window ({spec.measurement_window}) has passed for the "
        f"last {spec.randomization_unit} that entered."
        if (spec.measurement_window or "").strip()
        else ""
    )
    if days is None:
        stopping_rule = (
            f"Analyze once, after both groups reach the planned sample ({groups}).{wait} "
            "Do not draw conclusions from interim results."
        )
    else:
        stopping_rule = (
            f"Analyze once, after both groups reach the planned sample ({groups}) and "
            f"{days.recommended_days} days have passed.{wait} "
            "Do not draw conclusions from interim results."
        )
    assumptions = list(stats.SAMPLE_SIZE_ASSUMPTIONS)
    if days is not None:
        assumptions.append(stats.DURATION_ASSUMPTION)

    return SampleSizePlan(
        method=size.method,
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
