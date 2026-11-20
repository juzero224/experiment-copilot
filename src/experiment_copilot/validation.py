"""Design validation rules D001-D024 (docs/IMPLEMENTATION_PLAN.md §7).

design.validate_design() runs these on a spec and the plan it computes from the inputs.
Each rule group is a pure function of what it is given, with messages in the request's
language (D-41). Split from design.py when it passed 400 lines (§2.3).
"""

import re

from experiment_copilot import config, report, stats, stats_means, stats_multiple, text
from experiment_copilot.models import (
    VOLUME_FIELDS,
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
    "baseline_mean": (lambda v: v > 0, "> 0"),  # D-56
    "baseline_sd": (lambda v: v > 0, "> 0"),
    "mde": (lambda v: v > 0, "> 0"),
    "alpha": (lambda v: _ALPHA_LOW < v <= _ALPHA_HIGH, f"({_ALPHA_LOW:g}, {_ALPHA_HIGH:g}]"),
    "power": (lambda v: _POWER_LOW <= v <= _POWER_HIGH, f"[{_POWER_LOW:g}, {_POWER_HIGH:g}]"),
    "treatment_share": (lambda v: 0 < v < 1, "(0, 1)"),
    "daily_eligible_users": (lambda v: v >= 1, ">= 1"),
    "weekly_eligible_users": (lambda v: v >= 1, ">= 1"),
    "monthly_eligible_users": (lambda v: v >= 1, ">= 1"),
    "traffic_fraction": (lambda v: 0 < v <= 1, "(0, 1]"),
    "unit_value": (lambda v: v > 0, "> 0"),  # D-76
}


def out_of_range(field: str, value: float) -> str | None:
    """The allowed range of a numeric input if value is outside it (D005), else None."""
    in_range, rule = _INPUT_RANGES[field]
    return None if in_range(value) else rule


def context_issues(spec: ExperimentSpec, lang: str) -> list[ValidationIssue]:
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
    # Where the results data comes from (D-55): found out before the experiment, not after.
    if not (spec.assignment_source or "").strip():
        issues.append(
            _issue(
                "D020",
                "warning",
                t(
                    "Where the assignment is recorded is not written: say where it is kept "
                    "which {unit} got which variant, so the results can be matched to groups.",
                    unit=text.unit_name(spec.randomization_unit, lang),
                ),
                "assignment_source",
            )
        )
    unsourced = [m.name for m in spec.metrics if m.type == "binary" and not (m.data_source or "")]
    if unsourced:
        issues.append(
            _issue(
                "D021",
                "warning",
                t(
                    "Where these metrics are recorded is not written: {names}. Say where each "
                    "value comes from, so it can be collected.",
                    names=", ".join(unsourced),
                ),
                "metrics",
            )
        )
    return issues


def _issue(code: str, severity: str, message: str, field: str | None = None) -> ValidationIssue:
    return ValidationIssue(code=code, severity=severity, message=message, field=field)


def variant_issues(spec: ExperimentSpec, t) -> list[ValidationIssue]:
    """One control and one to MAX_TREATMENTS treatments (D001); with several, an equal
    split (D031) and the corrected level of the primary (D032, D-68)."""
    issues = []
    roles = [v.role for v in spec.variants]
    treatments = roles.count("treatment")
    if roles.count("control") != 1 or not 1 <= treatments <= config.MAX_TREATMENTS:
        issues.append(
            _issue(
                "D001",
                "error",
                t(
                    "Define one control and one to {max} treatments (found {control} control "
                    "and {treatments} treatment variants).",
                    max=config.MAX_TREATMENTS,
                    control=roles.count("control"),
                    treatments=treatments,
                ),
                "variants",
            )
        )
    keys = [v.key for v in spec.variants]
    if len(set(keys)) != len(keys):
        issues.append(_issue("D006", "error", t("Variant keys must be unique."), "variants"))
    if treatments > 1:
        share = spec.inputs.treatment_share.value
        if share != config.DEFAULT_TREATMENT_SHARE:
            issues.append(
                _issue(
                    "D031",
                    "error",
                    t(
                        "With more than one treatment every group gets the same share, so the "
                        "treatment share must stay {default} (it is {value}).",
                        default=f"{config.DEFAULT_TREATMENT_SHARE:g}",
                        value=f"{share:g}",
                    ),
                    "inputs.treatment_share",
                )
            )
        alpha = spec.inputs.alpha.value
        if treatments <= config.MAX_TREATMENTS and 0 < alpha < 1:  # else D001 or D005
            issues.append(
                _issue(
                    "D032",
                    "info",
                    t(
                        "{k} treatments: each is compared with the control alone, and the "
                        "primary metric is tested at {alpha} / {k} = {corrected} (Bonferroni), "
                        "so the chance of a false positive for any treatment stays at or "
                        "below {alpha}. The sample size uses the same level. Treatments are "
                        "not compared with each other.",
                        k=treatments,
                        alpha=f"{alpha:g}",
                        corrected=f"{stats_multiple.bonferroni_alpha(alpha, treatments):.4g}",
                    ),
                    "variants",
                )
            )
    return issues


def metric_issues(spec: ExperimentSpec, t) -> list[ValidationIssue]:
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
        if metric.type == "unsupported":
            issues.append(
                _issue(
                    "D003",
                    "error",
                    t(
                        "Primary metric '{name}' must be binary, continuous or ratio; a metric "
                        "checked by hand cannot be the primary.",
                        name=metric.name,
                    ),
                    "metrics",
                )
            )
    no_denominator = [
        m.name for m in spec.metrics if m.type == "ratio" and not m.denominator_column
    ]
    if no_denominator:
        issues.append(
            _issue(
                "D022",
                "error",
                t(
                    "Ratio metrics need a denominator column: {names}.",
                    names=", ".join(no_denominator),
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
    # D-59: a name or column with spaces or symbols makes an awkward CSV header.
    odd = [
        value
        for m in spec.metrics
        for value in (m.name, m.column, m.denominator_column)
        if value and not re.fullmatch(r"\w+", value)
    ]
    if odd:
        issues.append(
            _issue(
                "D024",
                "warning",
                t(
                    "Names with spaces or symbols are hard to use as CSV columns: {names}. Use "
                    "letters, digits and _.",
                    names=", ".join(dict.fromkeys(odd)),
                ),
                "metrics",
            )
        )
    unsupported = [m.name for m in spec.metrics if m.type == "unsupported"]
    if unsupported:
        issues.append(
            _issue(
                "D012",
                "info",
                t(
                    "Not analyzed by this tool, check by hand: {names}.",
                    names=", ".join(unsupported),
                ),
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


def input_issues(spec: ExperimentSpec, primary: Metric | None, t=None) -> list[ValidationIssue]:
    """Input rules; primary is design.primary_metric(spec), for the target rate (D005)."""
    t = t or text.translator("en")
    inputs = spec.inputs
    issues = [
        _issue("D004", "error", t("Missing input: {name}.", name=name), f"inputs.{name}")
        for name in (*baseline_fields(primary), "mde", "mde_type")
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

    if not issues and primary is not None and primary.type in ("continuous", "ratio"):
        mean, mde = inputs.baseline_mean.value, inputs.mde.value
        step = mean * mde if inputs.mde_type.value == "relative" else mde
        if primary.desired_direction == "decrease" and mean - step <= 0:
            issues.append(
                _issue(
                    "D005",
                    "error",
                    t(
                        "The target value would be {value}, at or below 0. Use a smaller MDE.",
                        value=report.number(mean - step),
                    ),
                    "inputs.mde",
                )
            )
    elif not issues and primary is not None:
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


def baseline_fields(primary: Metric | None) -> tuple[str, ...]:
    """The baseline inputs the primary metric's type needs (D-56)."""
    if primary is not None and primary.type in ("continuous", "ratio"):
        return ("baseline_mean", "baseline_sd")
    return ("baseline_rate",)


def approximation_issues(
    spec: ExperimentSpec, plan: SampleSizePlan | None, t
) -> list[ValidationIssue]:
    """D023: past data shows values so skewed that the planned groups could not be tested
    (§6.5.3, D-57)."""
    skewness = spec.inputs.baseline_skewness
    if plan is None or skewness is None:
        return []
    needed = stats_means.units_needed(skewness.value)
    if min(plan.n_control, plan.n_treatment) >= needed:
        return []
    return [
        _issue(
            "D023",
            "warning",
            t(
                "The past data is skewed (skewness {skewness}): each group needs at least {n} "
                "units for the test, more than planned. Plan for more units, or expect the "
                "primary metric to be not testable.",
                skewness=f"{skewness.value:.2f}",
                n=f"{needed:,}",
            ),
            "inputs.baseline_skewness",
        )
    ]


def plan_issues(plan: SampleSizePlan | None, t) -> list[ValidationIssue]:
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
