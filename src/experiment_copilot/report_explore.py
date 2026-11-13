"""The "Looking at the data" section of report.html (docs/IMPLEMENTATION_PLAN.md §10.2.2,
D-66).

Everything here is read from AnalysisResult.exploration, which the code computed; nothing
is estimated. The section is for reference only: it comes after the results, never gates
a value, and every chart has its numbers in a table. Distributions are small multiples on
shared bins and one scale; the trend (report_trend.py) is lines by day, the cumulative
interval a band.
Colors follow report_charts: treatment blue, control gray, no status color. Text is
escaped.
"""

import math
from html import escape

from experiment_copilot import config, report_trend, text
from experiment_copilot.analysis_models import AnalysisResult, Distribution
from experiment_copilot.exploration import quantile_name
from experiment_copilot.models import ExperimentSpec
from experiment_copilot.report import count, number
from experiment_copilot.report_charts import (
    LABEL_END,
    PLOT_START,
    figure_html,
    group_names,
    linear_scale,
    nice_ticks,
    svg,
    svg_line,
    svg_text,
    table_html,
)

HEADING = "Looking at the data (for reference, not used for decisions)"
INTRO = (
    "Nothing in this section is used for the decision. The code computed every number from "
    "the data, and none of it is sent to the AI."
)
PARTS = {"value": "Value", "numerator": "Numerator", "denominator": "Denominator"}
HIST_END = 470  # the bins end here; the top bin follows after a gap
TOP_GAP = 14
ROW_TITLE, ROW_PLOT, ROW_GAP = 18, 46, 10
MAX_X_LABELS = 6


def section(result: AnalysisResult, spec: ExperimentSpec, lang: str) -> tuple[str, str]:
    """The section's heading and note, and its charts; ("", "") when there is nothing to
    show."""
    found = result.exploration
    if found is None or not result.metrics:
        return "", ""
    t = text.translator(lang)
    parts = []
    if found.distributions:
        parts.append(f"<h3>{escape(t('Distribution by group'))}</h3>")
        parts += [_distribution(d, spec, lang) for d in found.distributions]
    if found.trend is not None or found.trend_problem:
        parts.append(f"<h3>{escape(t('Over time'))}</h3>")
        if found.trend_problem:
            parts.append(f"<p>{escape(found.trend_problem)}</p>")
        if found.trend is not None:
            parts += report_trend.figures(found.trend, result, spec, lang)
    if not parts:
        return "", ""
    return f"<h2>{escape(t(HEADING))}</h2>\n<p>{escape(t(INTRO))}</p>\n", "\n".join(parts)


# --- distributions ------------------------------------------------------------------------


def _distribution(d: Distribution, spec: ExperimentSpec, lang: str) -> str:
    """One row per group on the same bins and scale, the top bin apart, the median dashed."""
    t = text.translator(lang)
    groups = group_names(spec, t)
    k = len(d.edges) - 1
    has_above = any(d.above.values())
    shares = {
        key: [n / d.quantiles[key].n for n in [*d.counts[key], d.above[key]]]
        for key, _, _ in groups
    }
    ticks = nice_ticks(0.0, max(max(s) for s in shares.values()) or 1.0, target=4)
    x = linear_scale(d.edges[0], d.edges[-1], PLOT_START, HIST_END)
    width = (HIST_END - PLOT_START) / k
    above_x, above_w = HIST_END + TOP_GAP, min(width, 40.0)
    right = above_x + above_w if has_above else HIST_END
    pct = _percent(ticks)
    parts, summary = [], []
    for row, (key, name, css) in enumerate(groups):
        top = row * (ROW_TITLE + ROW_PLOT + ROW_GAP)
        base = top + ROW_TITLE + ROW_PLOT
        height = linear_scale(0, ticks[-1], 0, ROW_PLOT)
        median = d.quantiles[key].values["p50"]
        title = f"{name} · {t('Median')} {number(median)}"
        summary.append(title)
        parts.append(svg_text(PLOT_START, top + 8, title, "viz-label viz-small"))
        for tick in ticks:
            y = base - height(tick)
            parts.append(svg_line(PLOT_START, y, right, y, "viz-grid"))
            parts.append(svg_text(LABEL_END, y, pct(tick), "viz-label viz-small", anchor="end"))
        for j, share in enumerate(shares[key]):
            if j == k and not has_above:
                break
            low = x(d.edges[j]) if j < k else above_x
            shown = f"{_tick(d.edges[j])} – {_tick(d.edges[j + 1])}" if j < k else _above(d, t)
            n = d.counts[key][j] if j < k else d.above[key]
            path = _column(low + 0.5, (width if j < k else above_w) - 1, base, height(share))
            tip = escape(f"{name}: {shown}: {share:.1%} ({count(n)})")
            parts.append(f'<path class="viz-{css}" d="{path}"><title>{tip}</title></path>')
        mx = x(median) if median < d.edges[-1] else above_x + above_w / 2
        parts.append(svg_line(mx, top + ROW_TITLE - 2, mx, base, "viz-ref"))
        parts.append(svg_line(PLOT_START, base, right, base, "viz-axis"))
    rows = len(groups) * (ROW_TITLE + ROW_PLOT + ROW_GAP)
    step = max(1, math.ceil(k / (MAX_X_LABELS - 1)))
    for j in range(0, k + 1, step):
        if j == k and has_above:
            continue  # the top bin's label names this edge
        parts.append(
            svg_text(x(d.edges[j]), rows + 4, _tick(d.edges[j]), "viz-label viz-small", "middle")
        )
    if has_above:
        parts.append(
            svg_text(above_x + above_w / 2, rows + 4, _above(d, t), "viz-label viz-small", "middle")
        )
    title = f"{escape(d.metric)} · {escape(t(PARTS[d.part]))} (<code>{escape(d.column)}</code>)"
    return figure_html(
        title,
        None,
        [
            f'<p class="viz-sub">{escape(t("Share of each group in each range"))}</p>',
            svg(rows + 14, "; ".join(summary), parts),
            _quantile_table(d, groups, t),
        ],
        code=True,
        metric=d.metric,
    )


def _quantile_table(d: Distribution, groups, t) -> str:
    head = [t("Group"), t("Units"), t("Share of zeros")]
    head += [t("Median") if q == 0.5 else quantile_name(q) for q in config.DIST_QUANTILES]
    head.append(t("Maximum"))
    rows = []
    for key, name, _ in groups:
        q = d.quantiles[key]
        rows.append(
            [name, count(q.n), f"{q.zero_share:.1%}"]
            + [number(q.values[quantile_name(p)]) for p in config.DIST_QUANTILES]
            + [number(q.maximum)]
        )
    return table_html(head, rows)


def _column(left: float, width: float, base: float, height: float) -> str:
    """A bar up from the baseline: square at the baseline, its top corners rounded."""
    if height < 0.05 or width <= 0:
        return f"M{left:.1f},{base:g}h0v0z"
    r = min(2.0, width / 2, height)
    top = base - height
    return (
        f"M{left:.1f},{base:g}V{top + r:.1f}Q{left:.1f},{top:.1f} {left + r:.1f},{top:.1f}"
        f"H{left + width - r:.1f}Q{left + width:.1f},{top:.1f} {left + width:.1f},{top + r:.1f}"
        f"V{base:g}Z"
    )


def _above(d: Distribution, t) -> str:
    return t("{edge} or more", edge=_tick(d.edges[-1]))


def _tick(value: float) -> str:
    """An axis number: 0.25, 10, 1,500."""
    return f"{value:,.6g}"


def _percent(ticks: list[float]):
    """Shares on an axis, with as many decimals as the step needs."""
    step = (ticks[1] - ticks[0]) * 100
    decimals = 0 if step >= 1 else 1 if step >= 0.1 else 2
    return lambda value: "0" if value == 0 else f"{value:.{decimals}%}"
