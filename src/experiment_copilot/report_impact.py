"""The impact estimate in the documents (docs/IMPLEMENTATION_PLAN.md §6.12, §10.2, D-76):
a section of design.md after the sample size, a section of report.md after the results
(never in the conclusion), and a tile for the dashboard's saved view.

Every number comes from impact.py; the wording says it rests on assumptions and is not
used for decisions (§10.4).
"""

from experiment_copilot import impact, text
from experiment_copilot.analysis_models import AnalysisResult
from experiment_copilot.decision import DECISION_LABELS
from experiment_copilot.impact import Impact
from experiment_copilot.models import ExperimentSpec
from experiment_copilot.report import cell, level, metric_change, metric_value, number, signed

DESIGN_HEADING = "Impact preview (assumptions, not used for decisions)"
REPORT_HEADING = "Impact estimate (assumptions, not used for decisions)"
ASSUMPTIONS = (
    "Assumptions: everyone eligible gets the change after a launch, the effect lasts, and the "
    "number of new eligible units is the user's statement."
)
SMALLER = (
    "If the true effect is smaller than the MDE, this experiment may not detect it, and the "
    "impact is smaller."
)
RANGE = "The impact can be anywhere in this range; do not read the middle as a promise."
WORTH = {
    "binary": "Worth {amount}. One conversion is worth {value} ({source}).",
    "continuous": "Worth {amount}. One unit of `{metric}` is worth {value} ({source}).",
}


def design_section(spec: ExperimentSpec, lang: str) -> list[str]:
    t = text.translator(lang)
    lines = ["", f"## {t(DESIGN_HEADING)}", ""]
    found = impact.planned(spec)
    if isinstance(found, str):
        return [*lines, t(found)]
    plan = spec.plan
    kind = found.kind
    difference = (
        f"{metric_value(plan.p_control, kind)} → {metric_value(plan.p_treatment, kind)} "
        f"({metric_change(plan.absolute_effect, kind, lang)})"
    )
    return [
        *lines,
        t(
            "If the effect equals the MDE, over {days} days after a launch: **{change}**.",
            days=found.days,
            change=_change(found, found.middle, t),
        ),
        *_worth(found, found.middle, None, spec, t),
        "",
        "| | |",
        "|---|---|",
        _units_row(found, spec, t),
        f"| {t('Difference at the MDE')} | {difference} |",
        f"| {t('Change over {days} days', days=found.days)} | {_amount(found, found.middle)} |",
        "",
        f"- {t(SMALLER)}",
        f"- {t(ASSUMPTIONS)}",
    ]


def section(spec: ExperimentSpec, result: AnalysisResult, lang: str) -> list[str]:
    """After the results; nothing when a data quality check stopped the analysis."""
    if not result.metrics:
        return []
    t = text.translator(lang)
    lines = [f"## {t(REPORT_HEADING)}", ""]
    found = impact.estimated(spec, result)
    if isinstance(found, str):
        label = t(DECISION_LABELS[result.decision.code]) if result.decision else ""
        return [*lines, t(found, label=label), ""]
    for one in found:
        m = next(
            m
            for m in result.metrics
            if m.role == "primary"
            and (one.treatment is None or m.treatment.variant == one.treatment)
        )
        if one.treatment is not None:  # A/B/n: each candidate on its own (D-68)
            lines += [f"### {t('Variant')} `{cell(one.treatment)}`", ""]
        low, high = (metric_change(end, m.type, lang) for end in m.abs_ci)
        interval = t("{low} to {high}", low=low, high=high)
        lines += [
            t(
                "From the {level} confidence interval of the difference, over {days} days after "
                "a launch: **{change}** ({middle}).",
                level=level(one.alpha),
                days=one.days,
                change=_change(one, None, t),
                middle=t("middle {n}", n=_amount(one, one.middle)),
            ),
            *_worth(one, None, one.middle, spec, t),
            "",
            "| | |",
            "|---|---|",
            f"| {t('Difference ({level} CI)', level=level(one.alpha))} | "
            f"{metric_change(m.abs_diff, m.type, lang)} ({interval}) |",
            _units_row(one, spec, t),
            f"| {t('Change over {days} days', days=one.days)} | {_range(one, t)} "
            f"({t('middle {n}', n=_amount(one, one.middle))}) |",
            "",
            f"- {t(RANGE)}",
            f"- {t(ASSUMPTIONS)}",
            "",
        ]
    return lines


def tiles(spec: ExperimentSpec, result: AnalysisResult, lang: str) -> list[tuple[str, str, str]]:
    """(key, value, detail) per launch candidate for the dashboard's saved view; none when
    nothing is computed."""
    found = impact.estimated(spec, result)
    if isinstance(found, str):
        return []
    t = text.translator(lang)
    out = []
    for one in found:
        key = t("Impact over {days} days (assumption)", days=one.days)
        if one.treatment is not None:
            key += f" · {one.treatment}"
        detail = [t("middle {n}", n=_amount(one, one.middle))]
        if one.unit_value is not None:
            low, high = one.worth(one.low), one.worth(one.high)
            detail.append(
                t("worth {amount}", amount=t("{low} to {high}", low=_whole(low), high=_whole(high)))
            )
        detail.append(t("Not used for decisions"))
        out.append((key, _range(one, t), " · ".join(detail)))
    return out


# --- wording ------------------------------------------------------------------------------


def _change(one: Impact, at: float | None, t) -> str:
    """`metric` and its change: one value, or the range when `at` is None."""
    amount = _amount(one, at) if at is not None else _range(one, t)
    if one.kind == "binary":
        return t("`{metric}`: {n} conversions", metric=cell(one.metric), n=amount)
    return t("`{metric}` total: {n}", metric=cell(one.metric), n=amount)


def _range(one: Impact, t) -> str:
    return t("{low} to {high}", low=_amount(one, one.low), high=_amount(one, one.high))


def _amount(one: Impact, value: float) -> str:
    """Conversions as whole numbers; a continuous metric's total in its own format."""
    return _whole(value) if one.kind == "binary" else signed(value)


def _worth(
    one: Impact, at: float | None, middle: float | None, spec: ExperimentSpec, t
) -> list[str]:
    """The money line when the user said what one conversion (one unit) is worth."""
    if one.unit_value is None:
        return []
    if at is not None:
        amount = _whole(one.worth(at))
    else:
        amount = t(
            "{low} to {high}", low=_whole(one.worth(one.low)), high=_whole(one.worth(one.high))
        )
        amount += f" ({t('middle {n}', n=_whole(one.worth(middle)))})"
    given = spec.inputs.unit_value
    source = t(str(given.source)) + (f': "{cell(given.evidence)}"' if given.evidence else "")
    return [
        "",
        t(
            WORTH[one.kind],
            amount=amount,
            value=plain(one.unit_value),
            source=source,
            metric=cell(one.metric),
        ),
    ]


def _units_row(one: Impact, spec: ExperimentSpec, t) -> str:
    daily = spec.inputs.daily_eligible()
    figure = t(
        "{units} ({daily} a day × {days} days)",
        units=plain(round(one.units)),
        daily=plain(daily),
        days=one.days,
    )
    return f"| {t('Eligible units over {days} days', days=one.days)} | {figure} |"


def _whole(value: float) -> str:
    """+1,234 (a count or an amount)."""
    return f"{value:+,.0f}"


def plain(value: float) -> str:
    """1,500 for a whole number, else the metric value format (1,234.50, 0.43)."""
    return f"{value:,.0f}" if float(value).is_integer() else number(value)
