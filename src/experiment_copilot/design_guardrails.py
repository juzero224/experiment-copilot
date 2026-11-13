"""The guardrail parts of design.md (docs/IMPLEMENTATION_PLAN.md §10.1, D-63): each
analyzed guardrail's acceptable worsening and baseline among the design inputs, and the
sample each test needs when a guardrail is sized for non-inferiority. Split from
design_report.py when these took it past 400 lines (§2.3).
"""

from experiment_copilot import report, stats_noninferiority, text, validation_guardrails
from experiment_copilot.models import ExperimentSpec, GuardrailInputs, Metric


def input_rows(spec: ExperimentSpec, lang: str) -> list[str]:
    """Each analyzed guardrail's acceptable worsening and baseline (D-63)."""
    t = text.translator(lang)
    rows = []
    for name, metric in validation_guardrails.analyzed_guardrails(spec).items():
        entry = spec.inputs.guardrails.get(name, GuardrailInputs())
        kind = t(entry.margin_type.value) if entry.margin_type else t("type not given")
        rows.append(
            report.input_row(
                t("`{name}`: acceptable worsening ({type})", name=report.cell(name), type=kind),
                entry.margin,
                lambda v, m=metric, e=entry: margin_text(v, m, e, lang),
                lang,
            )
        )
        for field, label, fmt in baseline_fields(metric):
            value = getattr(entry, field)
            if value is not None or field != "baseline_skewness":
                rows.append(
                    report.input_row(f"`{report.cell(name)}`: {t(label).lower()}", value, fmt, lang)
                )
    return rows


def baseline_fields(metric: Metric) -> tuple:
    """(field, label, format) of the baseline a guardrail of this type is sized from."""
    if metric.type == "binary":
        return (("baseline_rate", "Baseline rate", report.rate),)
    return (
        ("baseline_mean", "Baseline mean (or ratio)", report.number),
        ("baseline_sd", "Standard deviation per unit", report.number),
        ("baseline_skewness", "Skewness of the values", lambda v: f"{v:.2f}"),
    )


def margin_text(value: float, metric: Metric, entry: GuardrailInputs, lang: str) -> str:
    """The margin signed as a worsening: '+0.50 pp', '−3.0%', '−1,000'."""
    signed = stats_noninferiority.harmful_margin(value, metric.desired_direction)
    if entry.margin_type is not None and entry.margin_type.value == "relative":
        return report.relative(signed)
    return report.metric_change(signed, metric.type, lang)


def needs_table(spec: ExperimentSpec, lang: str) -> list[str]:
    """The sample each test needs when a guardrail is sized for non-inferiority (D-63)."""
    plan = spec.plan
    if not plan.needs:
        return []
    t = text.translator(lang)
    unit = spec.randomization_unit
    lines = [
        "",
        t("Sample each test needs; the plan uses the largest:"),
        "",
        f"| {t('Test')} | {t('Control group')} | {report.treatment_label(spec, lang)} |",
        "|---|---|---|",
    ]
    for need in plan.needs:
        label = (
            t("Primary `{name}`", name=report.cell(need.metric))
            if need.role == "primary"
            else t("Guardrail `{name}` (non-inferiority)", name=report.cell(need.metric))
        )
        lines.append(
            f"| {label} | {report.amount(need.n_control, unit, lang)} "
            f"| {report.amount(need.n_treatment, unit, lang)} |"
        )
    return lines
