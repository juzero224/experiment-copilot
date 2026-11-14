"""The segment analysis section of report.md and its charts in report.html
(docs/IMPLEMENTATION_PLAN.md §10.2.5, D-69).

Exploratory: the section sits after the decision guidance and says it does not change it.
Columns looked at after the results are marked so, with every such column of this
experiment so far. Wording follows the expression rules (§10.4).
"""

from html import escape

from experiment_copilot import config, report_charts, text
from experiment_copilot.analysis_models import AnalysisResult, SegmentColumn
from experiment_copilot.models import ExperimentSpec
from experiment_copilot.report import cell, level, metric_change, p_phrase, p_value
from experiment_copilot.report_results import group_cell, outcome_text

HEADING = "Segment analysis (exploratory, not used for the decision)"
INTRO = (
    "The primary metric `{metric}` for each value of these columns. Nothing in this section "
    "changes the decision guidance above. Segments are assumed to be set before assignment; "
    "a trait the change itself could alter would bias the comparison."
)
POSTHOC = "looked at after the results, so a difference may be chance"


def section(result: AnalysisResult, spec: ExperimentSpec, lang: str) -> list[str]:
    """The section's lines, or none without a segment analysis."""
    found = result.segments
    if found is None:
        return []
    t = text.translator(lang)
    several = len(spec.treatment_keys()) > 1
    lines = ["", f"## {t(HEADING)}", "", t(INTRO, metric=cell(found.metric))]
    for column in found.columns:
        kind = t("registered in the design") if column.registered else t(POSTHOC)
        lines += ["", f"### `{cell(column.column)}` ({kind})", ""]
        if column.problem is not None:
            lines.append(t("Not analyzed: {problem}", problem=column.problem))
            continue
        lines += [_corrected(column, spec, lang), "", *_table(column, several, lang), ""]
        alpha = spec.inputs.alpha.value  # heterogeneity is not corrected (§6.10)
        for i, h in enumerate(column.heterogeneity):  # a paragraph each
            lines += [""] * (i > 0) + [_heterogeneity(h, several, alpha, lang)]
    if found.posthoc_seen:
        lines += [
            "",
            t(
                "Columns looked at after the results in this experiment so far: {names}. A "
                "difference found by trying column after column may be chance.",
                names=", ".join(f"`{cell(name)}`" for name in found.posthoc_seen),
            ),
        ]
    if found.not_read:
        lines += [
            "",
            t(
                "Not looked at (only the first {max} other columns are): {names}.",
                max=config.SEGMENT_MAX_POSTHOC,
                names=", ".join(f"`{cell(name)}`" for name in found.not_read),
            ),
        ]
    return lines


def method_line(spec: ExperimentSpec, lang: str) -> str:
    return text.tr(
        lang,
        "- Segments: each value's interval at the primary metric's level divided by the "
        "number of values in that column (Bonferroni); whether the effect differs between "
        "segments, Cochran's Q at {alpha}. Exploratory only.",
        alpha=f"{spec.inputs.alpha.value:g}",
    )


def _corrected(column: SegmentColumn, spec: ExperimentSpec, lang: str) -> str:
    m = len(column.values)
    return text.tr(
        lang,
        "{m} segments, each compared at {level_p} / {m} = {corrected} (Bonferroni) with "
        "{level} confidence intervals.",
        m=m,
        level_p=f"{column.alpha * m:.4g}",
        corrected=f"{column.alpha:.4g}",
        level=level(column.alpha),
    )


def _table(column: SegmentColumn, several: bool, lang: str) -> list[str]:
    t = text.translator(lang)
    variant = f" {t('Variant')} |" if several else ""
    rows = [
        f"| {t('Segment')} |{variant} {t('Control')} | {t('Treatment')} "
        f"| {t('Difference (CI)')} | p-value | {t('Result')} |",
        "|---|---|---|---|---|---|" + ("---|" if several else ""),
    ]
    for segment in column.results:
        m = segment.result
        low, high = (metric_change(end, m.type, lang) for end in m.abs_ci)
        key = f" `{cell(m.treatment.variant)}` |" if several else ""
        span = t("{low} to {high}", low=low, high=high)
        rows.append(
            f"| {cell(segment.value)} |{key} {group_cell(m.control, m.type)} "
            f"| {group_cell(m.treatment, m.type)} "
            f"| {metric_change(m.abs_diff, m.type, lang)} ({span}) "
            f"| {'-' if m.p_value is None else p_value(m.p_value)} | {outcome_text(m, t)} |"
        )
    return rows


def _heterogeneity(h, several: bool, alpha: float, lang: str) -> str:
    t = text.translator(lang)
    owner = f"`{h.treatment}`: " if several else ""
    if h.q is None:
        return owner + t(
            "Whether the effect differs between segments could not be tested (fewer than two "
            "segments could be tested)."
        )
    values = {"q": f"{h.q:.3g}", "df": h.df, "p": p_phrase(h.p_value)}
    if h.p_value < alpha:
        return owner + t(
            "The effect differs between these segments (Cochran's Q = {q}, df {df}, {p}). "
            "Exploratory: it does not change the decision.",
            **values,
        )
    return owner + t(
        "No evidence that the effect differs between these segments (Cochran's Q = {q}, df "
        "{df}, {p}). This does not show that it is the same.",
        **values,
    )


def figures(result: AnalysisResult, spec: ExperimentSpec, lang: str) -> str:
    """One figure per analyzed column: each segment's difference and interval."""
    found = result.segments
    if found is None:
        return ""
    t = text.translator(lang)
    several = len(spec.treatment_keys()) > 1
    out = []
    for column in found.columns:
        if column.problem is not None or not column.results:
            continue
        ms = [s.result for s in column.results]
        labels = [
            f"{s.value} · {s.result.treatment.variant}" if several else s.value
            for s in column.results
        ]
        kind = t("registered in the design") if column.registered else t(POSTHOC)
        title = f"{escape(column.column)} · {escape(kind)}"
        sub = t("Difference and {level} confidence interval", level=level(column.alpha))
        out.append(
            report_charts.figure_html(
                title,
                None,
                [
                    f'<p class="viz-sub">{escape(sub)}</p>',
                    report_charts.interval(ms, spec, lang, labels),
                ],
                code=True,
            )
        )
    return "\n".join(out)
