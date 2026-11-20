"""The results section of report.md (docs/IMPLEMENTATION_PLAN.md §10.2, §6.7.1): group
sizes and the sample ratio check, a table per metric role, and the assumed baseline next
to the observed one (D-50). Split from analysis_report.py when it passed 400 lines (§2.3).

Wording follows the expression rules (§10.4): not significant is never "no effect" or
"safe". Number formats come from report.py (§10.3).
"""

from experiment_copilot import stats_noninferiority, text
from experiment_copilot.analysis_models import (
    AnalysisResult,
    AssumedBaseline,
    GroupStats,
    MetricResult,
)
from experiment_copilot.models import ExperimentSpec
from experiment_copilot.report import (
    cell,
    count,
    level,
    metric_change,
    metric_value,
    p_phrase,
    p_value,
    points,
    rate,
    relative,
    units,
)

SECTION_ROLES = ("primary", "guardrail", "secondary")
OUTCOME_TEXT = {
    "improvement": "improved (significant)",
    "degradation": "got worse (significant)",
    "not_significant": "no significant difference",
    "not_testable": "not tested (too few conversions or non-conversions)",
}


def results(result: AnalysisResult, spec: ExperimentSpec, lang: str) -> list[str]:
    """The lines under the results heading; report.md picks the heading by validity."""
    t = text.translator(lang)
    if not result.metrics:
        return [t("Not computed: a data quality check failed. Fix the data and analyze again.")]
    lines = []
    srm = result.srm
    if srm is not None:
        observed = ", ".join(f"`{cell(k)}` {count(v)}" for k, v in srm.observed.items())
        lines += [
            t(
                "Group sizes ({units}): {observed}. Sample ratio check: χ² = {chi2}, {p} "
                "({verdict}).",
                units=units(spec),
                unit=text.unit_name(spec.randomization_unit, lang),
                observed=observed,
                chi2=f"{srm.chi2:.3g}",
                p=p_phrase(srm.p_value),
                verdict=t("mismatch") if srm.detected else t("no mismatch"),
            ),
            "",
        ]
    roles = {role: [m for m in result.metrics if m.role == role] for role in SECTION_ROLES}
    several = len(spec.treatment_keys()) > 1  # one row per metric and treatment (D-68)
    lines += [f"### {t('Primary metric')}", ""]
    if several:
        lines += [_corrected(spec, roles["primary"][0].alpha, lang), ""]
    lines += _metric_table(roles["primary"], lang, worst_case=False, several=several)
    if result.assumed_baseline is not None:
        lines += ["", _assumed_baseline(result.assumed_baseline, lang)]

    guardrails = roles["guardrail"]
    alpha = spec.inputs.alpha.value
    lines += ["", f"### {t('Guardrail metrics')}", ""]
    if guardrails:
        k, shown_alpha, total = len(guardrails), f"{alpha:g}", f"{len(guardrails) * alpha:g}"
        tested = (
            t(
                "{n} guardrail comparisons (each guardrail for each of the {k} treatments) "
                "were each tested at {alpha} without correction, so the chance of at least one "
                "false alarm can reach {total}.",
                n=k,
                k=len(spec.treatment_keys()),
                alpha=shown_alpha,
                total=f"{min(1.0, k * alpha):g}",
            )
            if several
            else t(
                "{k} guardrail was tested at {alpha} without correction, so the chance of at "
                "least one false alarm can reach {total}.",
                k=k,
                alpha=shown_alpha,
                total=total,
            )
            if k == 1
            else t(
                "{k} guardrails were each tested at {alpha} without correction, so the "
                "chance of at least one false alarm can reach {total}.",
                k=k,
                alpha=shown_alpha,
                total=total,
            )
        )
        margins = any(m.margin is not None for m in guardrails)
        caution = (
            t(
                "Not significant does not mean safe. The worst case is the end of the "
                "confidence interval on the harmful side. A guardrail with an acceptable "
                "worsening, set in the design before the results, is non-inferior when its "
                "worst case stays inside that limit (a one-sided test at {half}); that does "
                "not mean it is unaffected. For a guardrail without one, whether you can "
                "accept the worst case is your call.",
                half=f"{alpha / 2:g}",
            )
            if margins  # D-63
            else t(
                "Not significant does not mean safe: the sample size was planned for the "
                "primary metric, so guardrails have little power to detect harm. The worst "
                "case is the end of the confidence interval on the harmful side; whether you "
                "can accept it is your call."
            )
        )
        lines += [
            caution,
            "",
            tested,
            "",
            *_metric_table(
                guardrails,
                lang,
                worst_case=True,
                margins=_directions(spec) if margins else None,
                several=several,
            ),
        ]
    else:
        lines.append(t("None."))

    lines += [
        "",
        f"### {t('Secondary metrics (exploratory, no multiple-comparison correction)')}",
        "",
    ]
    lines += (
        _metric_table(roles["secondary"], lang, worst_case=False, several=several)
        if roles["secondary"]
        else [t("None.")]
    )

    unsupported = [m for m in spec.metrics if m.type == "unsupported"]
    lines += ["", f"### {t('Metrics not analyzed')}", ""]
    lines += [
        t("- `{name}` ({role}): check by hand.", name=cell(m.name), role=t(m.role))
        for m in unsupported
    ] or [t("None.")]
    return lines


def _corrected(spec: ExperimentSpec, corrected: float, lang: str) -> str:
    """How the primary is tested with several treatments (§6.5.5, D-68)."""
    k = len(spec.treatment_keys())
    return text.tr(
        lang,
        "Each treatment is compared with the control at {alpha} / {k} = {corrected} "
        "(Bonferroni), with {level} confidence intervals, so the chance of a false positive "
        "for any treatment stays at or below {alpha}. Treatments are not compared with each "
        "other.",
        alpha=f"{spec.inputs.alpha.value:g}",
        k=k,
        corrected=f"{corrected:.4g}",
        level=level(corrected),
    )


def _assumed_baseline(compared: AssumedBaseline, lang: str) -> str:
    """The design's assumed baseline next to the observed control rate (D-50)."""
    t = text.translator(lang)
    observed = compared.observed_rate
    sentences = [
        t(
            "**Baseline rate assumed in the design:** {assumed} (the user's assumption). The "
            "control group's observed rate is {observed}.",
            assumed=rate(compared.assumed_rate),
            observed=rate(observed),
        )
    ]
    if compared.detectable_rate is None:
        sentences.append(
            t("At the observed rate, these group sizes could not tell any rate apart.")
        )
    else:
        sentences.append(
            t(
                "At the observed rate, the closest rate these group sizes could tell apart is "
                "{detectable} ({change}); the design was planned for {planned} ({planned_change}).",
                detectable=rate(compared.detectable_rate),
                change=points(compared.detectable_rate - observed, lang),
                planned=rate(compared.planned_rate),
                planned_change=points(compared.planned_rate - compared.assumed_rate, lang),
            )
        )
    sentences.append(
        t(
            "Where the two rates differ, the chance of detecting the planned effect differs "
            "from the plan."
        )
    )
    return " ".join(sentences)


def _metric_table(
    metrics: list[MetricResult],
    lang: str,
    *,
    worst_case: bool,
    margins: dict[str, str] | None = None,
    several: bool = False,
) -> list[str]:
    """One row per metric. `worst_case` adds the guardrails' worst case, and `margins` (each
    metric's desired direction) their acceptable worsening and verdict (D-63). `several`
    adds the treatment each row compares with the control (D-68)."""
    t = text.translator(lang)
    variant = f" {t('Variant')} |" if several else ""
    header = (
        f"| {t('Metric')} |{variant} {t('Control')} | {t('Treatment')} "
        f"| {t('Difference (CI)')} | {t('Relative (CI)')} | p-value | {t('Result')} |"
    )
    rule = "|---|---|---|---|---|---|---|" + ("---|" if several else "")
    if worst_case:
        header, rule = header + f" {t('Worst case')} |", rule + "---|"
    if margins is not None:
        header, rule = header + f" {t('Acceptable worsening')} |", rule + "---|"
    rows = [header, rule]
    for m in metrics:
        relative_cell = "-" if m.rel_lift is None else relative(m.rel_lift)
        if m.rel_ci is not None:
            relative_cell += " (" + _span(relative(m.rel_ci[0]), relative(m.rel_ci[1]), t) + ")"
        low, high = (metric_change(end, m.type, lang) for end in m.abs_ci)
        difference = _span(low, high, t)
        key = f" `{cell(m.treatment.variant)}` |" if several else ""
        row = (
            f"| `{cell(m.metric)}` |{key} {group_cell(m.control, m.type)} "
            f"| {group_cell(m.treatment, m.type)} "
            f"| {metric_change(m.abs_diff, m.type, lang)} ({difference}) "
            f"| {relative_cell} | {'-' if m.p_value is None else p_value(m.p_value)} "
            f"| {outcome_text(m, t)} |"
        )
        if worst_case:
            worst = m.worst_case_degradation
            if m.outcome == "not_testable":
                row += " - |"
            else:
                shown = (
                    t("none within the interval")
                    if worst is None
                    else metric_change(worst, m.type, lang)
                )
                row += f" {shown} |"
        if margins is not None:
            row += f" {_margin_cell(m, margins[m.metric], lang)} |"
        rows.append(row)
    return rows


MARGIN_VERDICTS = {
    True: "non-inferior",
    False: "not shown",
    None: "cannot tell",
}


def _margin_cell(m: MetricResult, direction: str, lang: str) -> str:
    """'+0.50 pp: non-inferior', the margin signed as a worsening, or '-' without one."""
    if m.margin is None:
        return "-"
    signed = stats_noninferiority.harmful_margin(m.margin, direction)
    limit = metric_change(signed, m.type, lang) if m.margin_type == "absolute" else relative(signed)
    return f"{limit}: {text.tr(lang, MARGIN_VERDICTS[m.non_inferior])}"


def _directions(spec: ExperimentSpec) -> dict[str, str]:
    return {m.name: m.desired_direction for m in spec.metrics}


def _span(low: str, high: str, t) -> str:
    """'-0.50 pp to +1.20 pp' (an interval)."""
    return t("{low} to {high}", low=low, high=high)


def primary_line(primary: MetricResult | None, lang: str) -> str:
    """The primary result in one line: values, change, interval, p-value and outcome."""
    t = text.translator(lang)
    if primary is None:
        return t("not computed (a data quality check failed).")
    kind = primary.type
    line = (
        f"`{cell(primary.metric)}` {metric_value(primary.control.rate, kind)} → "
        f"{metric_value(primary.treatment.rate, kind)} "
        f"({metric_change(primary.abs_diff, kind, lang)}"
    )
    if primary.p_value is not None:
        low, high = primary.abs_ci
        interval = t(
            "{level} CI {low} to {high}",
            level=level(primary.alpha),
            low=metric_change(low, kind, lang),
            high=metric_change(high, kind, lang),
        )
        line += f", {interval}, {p_phrase(primary.p_value)}"
    return f"{line}): {outcome_text(primary, t)}."


def outcome_text(m: MetricResult, t) -> str:
    """The result cell; a mean or ratio that could not be tested says what it needs."""
    if m.outcome == "not_testable" and m.type != "binary":
        return t(
            "not tested (these values need at least {n} units per group)",
            n=count(m.units_needed or 0),
        )
    return t(OUTCOME_TEXT[m.outcome])


def group_cell(group: GroupStats, kind: str) -> str:
    """'9.80% (392 / 4,000)' for a 0/1 metric, '52,341.20 (n = 4,000)' otherwise."""
    if kind == "binary":
        return f"{rate(group.rate)} ({count(group.conversions)} / {count(group.users)})"
    return f"{metric_value(group.rate, kind)} (n = {count(group.users)})"
