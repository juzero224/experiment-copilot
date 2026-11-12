"""Guardrail input rules D025-D030 (docs/IMPLEMENTATION_PLAN.md §7, D-63).

A guardrail's margin (the largest worsening the user accepts) and baseline live in
spec.inputs.guardrails. These rules say which entries are unusable, which guardrails have
no margin, and which cannot be sized; `sizable` picks the guardrails design.recompute()
sizes the plan for. Kept apart from validation.py, which was already at 465 lines (§2.3).
"""

from experiment_copilot import report, text
from experiment_copilot.models import (
    ExperimentSpec,
    GuardrailInputs,
    Metric,
    SampleSizePlan,
    ValidationIssue,
)

ANALYZED = ("binary", "continuous", "ratio")
# The baseline each type of guardrail is sized from, and the ones that do not fit it.
BASELINES = {
    "binary": ("baseline_rate",),
    "continuous": ("baseline_mean", "baseline_sd"),
    "ratio": ("baseline_mean", "baseline_sd"),
}
OTHER_BASELINES = {
    "binary": ("baseline_mean", "baseline_sd", "baseline_skewness"),
    "continuous": ("baseline_rate",),
    "ratio": ("baseline_rate",),
}


def analyzed_guardrails(spec: ExperimentSpec) -> dict[str, Metric]:
    """Guardrails this version analyzes, by name: the ones that can have a margin."""
    return {m.name: m for m in spec.metrics if m.role == "guardrail" and m.type in ANALYZED}


def guardrail_issues(spec: ExperimentSpec, t=None) -> list[ValidationIssue]:
    """D025-D029 from the inputs alone."""
    t = t or text.translator("en")
    guardrails = analyzed_guardrails(spec)
    given = spec.inputs.guardrails
    issues = []
    unknown = [name for name in given if name not in guardrails]
    if unknown:
        issues.append(
            _issue(
                "D025",
                "error",
                t(
                    "Guardrail inputs for {names}, which are not guardrails analyzed here "
                    "(binary, continuous or ratio). Remove those inputs or fix the metric.",
                    names=", ".join(f"`{name}`" for name in unknown),
                ),
                "inputs.guardrails",
            )
        )
    no_margin = []
    for name, metric in guardrails.items():
        entry = given.get(name, GuardrailInputs())
        field = f"inputs.guardrails.{name}"
        problems = _problems(metric, entry, t)
        if problems:
            issues.append(
                _issue(
                    "D027",
                    "error",
                    t("Guardrail `{name}`: {problems}.", name=name, problems="; ".join(problems)),
                    field,
                )
            )
        if entry.margin is None and entry.margin_type is None:
            no_margin.append(name)
        elif entry.margin is None or entry.margin_type is None:
            issues.append(
                _issue(
                    "D026",
                    "error",
                    t(
                        "Guardrail `{name}`: record both the acceptable worsening and whether "
                        "it is relative or absolute.",
                        name=name,
                    ),
                    field,
                )
            )
        elif not problems and not _has_baseline(metric, entry):
            issues.append(
                _issue(
                    "D029",
                    "warning",
                    t(
                        "Guardrail `{name}` has an acceptable worsening but no baseline "
                        "({fields}), so the plan is not sized for it: its non-inferiority may "
                        "not be shown, "
                        "which puts the decision on hold.",
                        name=name,
                        fields=", ".join(BASELINES[metric.type]),
                    ),
                    field,
                )
            )
    if no_margin:
        issues.append(
            _issue(
                "D028",
                "info",
                t(
                    "No acceptable worsening for: {names}. A result that is not significant "
                    "will not mean these are safe, and they do not count toward launch. Set "
                    "the largest worsening you could accept to have it checked.",
                    names=", ".join(f"`{name}`" for name in no_margin),
                ),
                "inputs.guardrails",
            )
        )
    return issues


def sizable(spec: ExperimentSpec) -> list[tuple[Metric, GuardrailInputs]]:
    """Guardrails the plan is sized for: a margin, its type and a baseline, all usable."""
    chosen = []
    for name, metric in analyzed_guardrails(spec).items():
        entry = spec.inputs.guardrails.get(name)
        if (
            entry is not None
            and entry.margin is not None
            and entry.margin_type is not None
            and not _problems(metric, entry, text.translator("en"))
            and _has_baseline(metric, entry)
        ):
            chosen.append((metric, entry))
    return chosen


def plan_issues(
    plan: SampleSizePlan | None, spec: ExperimentSpec, lang: str
) -> list[ValidationIssue]:
    """D030: a guardrail's non-inferiority test sets the planned sample."""
    if plan is None or not plan.needs:
        return []
    primary, *guardrails = plan.needs
    driver = max(guardrails, key=lambda need: need.n_control)
    if driver.n_control <= primary.n_control:
        return []
    t = text.translator(lang)
    return [
        _issue(
            "D030",
            "info",
            t(
                "Guardrail `{name}`'s non-inferiority test sets the planned sample ({groups}); "
                "the primary metric alone needs {primary}.",
                name=driver.metric,
                groups=report.planned_groups(spec, driver.n_control, driver.n_treatment, lang),
                primary=report.planned_groups(spec, primary.n_control, primary.n_treatment, lang),
            ),
            "plan",
        )
    ]


def _problems(metric: Metric, entry: GuardrailInputs, t) -> list[str]:
    """Why a guardrail's inputs cannot be used (D027), in the request's language."""
    problems = []
    if entry.margin is not None:
        margin = entry.margin.value
        relative = entry.margin_type is not None and entry.margin_type.value == "relative"
        if margin <= 0:
            problems.append(t("the acceptable worsening must be above 0"))
        elif relative and metric.desired_direction == "increase" and margin >= 1:
            problems.append(
                t("a relative worsening of a metric that should increase must be below 100%")
            )
        elif not relative and metric.type == "binary" and margin >= 1:
            problems.append(t("an absolute worsening of a rate must be below 100 pp"))
    if entry.baseline_rate is not None and not 0 < entry.baseline_rate.value < 1:
        problems.append(t("the baseline rate must be between 0 and 1"))
    for name in ("baseline_mean", "baseline_sd"):
        value = getattr(entry, name)
        if value is not None and not value.value > 0:
            problems.append(t("{name} must be above 0", name=name))
    other = [name for name in OTHER_BASELINES[metric.type] if getattr(entry, name) is not None]
    if other:
        problems.append(
            t(
                "a {kind} guardrail does not take {fields}",
                kind=t(metric.type),
                fields=", ".join(other),
            )
        )
    return problems


def _has_baseline(metric: Metric, entry: GuardrailInputs) -> bool:
    return all(getattr(entry, name) is not None for name in BASELINES[metric.type])


def _issue(code: str, severity: str, message: str, field: str) -> ValidationIssue:
    return ValidationIssue(code=code, severity=severity, message=message, field=field)
