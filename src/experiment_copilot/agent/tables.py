"""Tables computed by code and shown to the user as they are (docs/IMPLEMENTATION_PLAN.md D-45).

The design tools return one next to the result for the LLM, so the user sees the numbers
the code computed rather than a model's copy of them. Text follows the request's
language (D-41).
"""

from dataclasses import dataclass

from experiment_copilot import config, design, report, text
from experiment_copilot.models import ExperimentSpec, Feasibility, MdeOption


@dataclass(frozen=True)
class Shown:
    title: str
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    notes: tuple[str, ...] = ()


def plan_numbers(spec: ExperimentSpec) -> tuple | None:
    """What a plan table shows, to tell whether a tool changed it."""
    plan = spec.plan
    if plan is None:
        return None
    return (
        plan.p_treatment,
        plan.n_control,
        plan.n_treatment,
        plan.required_days,
        plan.recommended_days,
    )


def kind(spec: ExperimentSpec) -> str:
    """The primary metric's type, which decides how values are written (D-56)."""
    primary = next((m for m in spec.metrics if m.role == "primary"), None)
    return primary.type if primary is not None and primary.type != "unsupported" else "binary"


def plan_table(spec: ExperimentSpec) -> Shown:
    lang = text.language(spec.request)
    t = text.translator(lang)
    plan, unit, metric = spec.plan, spec.randomization_unit, kind(spec)
    missing = t("not estimated (new eligible units missing)")
    target = (
        f"{report.metric_value(plan.p_treatment, metric)} "
        f"({report.metric_change(plan.absolute_effect, metric, lang)}, "
        f"{report.relative(plan.relative_effect)})"
    )
    rows = (
        (t("Target rate") if metric == "binary" else t("Target value"), target),
        (t("Control group"), report.amount(plan.n_control, unit, lang)),
        (report.treatment_label(spec, lang), report.amount(plan.n_treatment, unit, lang)),
        (t("Total"), report.amount(plan.n_total, unit, lang)),
        (
            t("Required duration"),
            missing if plan.required_days is None else t("{days} days", days=plan.required_days),
        ),
        (
            t("Recommended duration"),
            missing
            if plan.recommended_days is None
            else t(
                "{days} days (whole weeks, at least {min_days} days)",
                days=plan.recommended_days,
                min_days=config.MIN_DURATION_DAYS,
            ),
        ),
    )
    title = t("Computed by code: sample size and duration")
    notes = []
    if plan.needs:  # D-63: a guardrail's non-inferiority test is sized too
        notes.append(t("The plan uses the largest sample any test needs:"))
        for need in plan.needs:
            label = (
                t("Primary `{name}`", name=need.metric)
                if need.role == "primary"
                else t("Guardrail `{name}` (non-inferiority)", name=need.metric)
            )
            notes.append(
                f"{label}: {report.amount(need.n_control, unit, lang)} / "
                f"{report.amount(need.n_treatment, unit, lang)}"
            )
    return Shown(title, (t("Item"), t("Value")), rows, tuple(notes))


def tradeoff_table(spec: ExperimentSpec, options: list[MdeOption]) -> Shown:
    lang = text.language(spec.request)
    t = text.translator(lang)
    metric = kind(spec)
    columns = (
        t("Relative MDE"),
        t("Target rate") if metric == "binary" else t("Target value"),
        t("Control"),
        t("Each treatment") if spec.several_treatments() else t("Treatment"),
        t("Required days"),
        t("Recommended days"),
        t("Note"),
    )
    rows = tuple(
        (
            report.relative(o.sample_size.relative_effect),
            report.metric_value(o.sample_size.p_treatment, metric),
            report.count(o.sample_size.n_control),
            report.count(o.sample_size.n_treatment),
            report.count(o.duration.required_days) if o.duration else "-",
            report.count(o.duration.recommended_days) if o.duration else "-",
            t("over {max_days} days", max_days=config.MAX_RECOMMENDED_DAYS)
            if o.exceeds_max_days
            else "",
        )
        for o in options
    )
    return Shown(t("Computed by code: sample size by MDE"), columns, rows, several_note(spec))


def several_note(spec: ExperimentSpec) -> tuple[str, ...]:
    """With several treatments (D-68): every group the same size, the primary at α / k."""
    if not spec.several_treatments():
        return ()
    k = len(spec.treatment_keys())
    return (
        text.tr(
            text.language(spec.request),
            "{k} treatments: every group gets the same share, and each treatment is compared "
            "with the control at {alpha} / {k} = {corrected} (Bonferroni).",
            k=k,
            alpha=f"{spec.inputs.alpha.value:g}",
            corrected=f"{design.primary_alpha(spec):.4g}",
        ),
    )


def feasibility_table(spec: ExperimentSpec, result: Feasibility) -> Shown:
    lang = text.language(spec.request)
    t = text.translator(lang)
    inputs, metric = spec.inputs, kind(spec)
    first = t("Baseline rate") if metric == "binary" else t("Baseline mean (or ratio)")
    columns = (first, *(period_name(h.days, lang) for h in result.horizons))
    sizes = (
        t("Control / each treatment") if spec.several_treatments() else t("Control / treatment"),
        *(f"{report.count(h.n_control)} / {report.count(h.n_treatment)}" for h in result.horizons),
    )
    rows = [sizes]
    for row in result.rows:
        cells = []
        for rate, rough in zip(row.p_treatment, row.rough, strict=True):
            if rate is None:
                cells.append(t("not detectable"))
            else:
                change = report.metric_change(rate - row.p_control, metric, lang)
                value = report.metric_value(rate, metric)
                cells.append(f"{value} ({change}){' *' if rough else ''}")
        rows.append((report.metric_value(row.p_control, metric), *cells))
    notes = [
        t(
            "Each cell is the closest rate the groups gathered in that period could tell apart "
            "from the baseline (alpha {alpha} two-sided, power {power}); a smaller change would "
            "likely be missed.",
            alpha=f"{design.primary_alpha(spec):.4g}",
            power=report.rate(inputs.power.value),
        ),
        *several_note(spec),
    ]
    if metric == "binary" and inputs.baseline_rate is None:
        notes.append(t("The baseline rate is not known yet, so several are shown."))
    if any(rough for row in result.rows for rough in row.rough):
        notes.append(t("* So few units that the normal approximation may not hold: rough."))
    title = t("Computed by code: the smallest change each period can detect")
    return Shown(title, columns, tuple(rows), tuple(notes))


def period_name(days: int, lang: str) -> str:
    """2 weeks ... 8 weeks, then months: the horizons of HORIZON_GRID_DAYS."""
    if days % 7 == 0 and days < 91:
        return text.tr(lang, "{weeks} weeks", weeks=days // 7)
    return text.tr(lang, "{months} months ({days} days)", months=round(days * 12 / 364), days=days)
