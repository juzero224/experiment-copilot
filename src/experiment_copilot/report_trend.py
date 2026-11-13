"""The time trend in the "Looking at the data" section of report.html
(docs/IMPLEMENTATION_PLAN.md §10.2.2, D-66). Split from report_explore.py, which passed
400 lines (§2.3).

Lines by day, read from Exploration.trend: arrivals and the treatment share, and per
metric the cumulative group values and the cumulative difference with its interval as a
band. Each day is the units assigned by then, measured at this analysis; the daily
intervals say they are not a basis for decisions (§6.9.2). Every figure has a table by
day, and one hover column a day carries that day's numbers.
"""

import math
from html import escape

from experiment_copilot import text
from experiment_copilot.analysis_models import AnalysisResult, MetricResult, Trend
from experiment_copilot.models import ExperimentSpec
from experiment_copilot.report import count, metric_change, metric_value, relative
from experiment_copilot.report import level as confidence
from experiment_copilot.report_charts import (
    figure_html,
    group_names,
    linear_scale,
    nice_ticks,
    references,
    svg,
    svg_line,
    svg_text,
    table_html,
)

SO_FAR = (
    "Each day shows the units assigned by that day, measured at this analysis: not what "
    "could be seen on that day."
)
DAILY_INTERVALS = (
    "The daily intervals are not a basis for decisions. Looking at results every day makes "
    "false positives more likely."
)
DIFFERENCE_TITLE = "Difference so far and {level} confidence interval"
RELATIVE_TITLE = "Relative change so far and {level} confidence interval"
X0, X1 = 64, 430  # the time axis; names of lines and reference lines follow on the right
PLOT_TOP, PLOT_BOTTOM = 14, 134
MAX_X_LABELS = 6


def figures(trend: Trend, result: AnalysisResult, spec: ExperimentSpec, lang: str) -> list[str]:
    """The assignment figure, then one figure per analyzed metric."""
    t = text.translator(lang)
    groups = group_names(spec, t)
    dates = [day.isoformat() for day in trend.days]
    arrivals = [trend.new_units[key] for key, _, _ in groups]
    totals = [0] * len(groups)
    shares = []
    for day in zip(*arrivals, strict=True):
        totals = [total + n for total, n in zip(totals, day, strict=True)]
        shares.append(sum(totals[1:]) / sum(totals) if sum(totals) else None)
    k = len(groups) - 1  # with several treatments, all of them together (D-68)
    planned = spec.inputs.treatment_share.value if k == 1 else k / (k + 1)
    share_name = t("Treatment share so far")
    tips = [
        f"{day}: "
        + " · ".join(f"{name} {count(n)}" for (_, name, _), n in zip(groups, ns, strict=True))
        + (f" · {share_name} {s:.1%}" if s is not None else "")
        for day, s, *ns in zip(dates, shares, *arrivals, strict=True)
    ]
    assignment = figure_html(
        t("Assignment"),
        None,
        [
            f'<p class="viz-sub">{escape(t("New units per day"))}</p>',
            _legend(groups),
            _lines(
                trend,
                [
                    # one treatment keeps its short names; several are told apart by key
                    (
                        name if k > 1 else t("Control") if css == "ctrl" else t("Treatment"),
                        css,
                        line,
                    )
                    for (_, name, css), line in zip(groups, arrivals, strict=True)
                ],
                _whole,
                tips,
                floor=0.0,
            ),
            f'<p class="viz-sub">{escape(share_name)}</p>',
            _lines(
                trend,
                [("", "treat", shares)],
                _percent_of,
                tips,
                refs=[(planned, t("Planned {share}", share=f"{planned:.0%}"))],
            ),
            _details(
                t,
                [t("Date"), *(name for _, name, _ in groups), share_name],
                [
                    [day, *(count(n) for n in ns), f"{s:.1%}" if s is not None else "—"]
                    for day, s, *ns in zip(dates, shares, *arrivals, strict=True)
                ],
            ),
        ],
    )
    finals = {(m.metric, m.treatment.variant): m for m in result.metrics}
    figures = [assignment]
    for metric_trend in trend.metrics:
        # One treatment, or one figure per treatment with its own color (D-68).
        key = metric_trend.treatment or groups[1][0]
        pair = [groups[0], next(g for g in groups if g[0] == key)]
        final = finals[(metric_trend.metric, key)]
        figures.append(_metric_trend(metric_trend, final, trend, spec, pair, lang))
    return figures


def _metric_trend(metric_trend, final: MetricResult, trend: Trend, spec, groups, lang) -> str:
    t = text.translator(lang)
    (_, ctrl_name, _), (treat_key, treat_name, treat_css) = groups
    dates = [day.isoformat() for day in trend.days]
    points = metric_trend.points
    kind = final.type
    relative_axis = (
        final.margin_type == "relative" and final.margin is not None and final.rel_ci is not None
    )
    if relative_axis:
        fmt = relative
        diffs = [p.rel_lift for p in points]
        intervals = [p.rel_ci for p in points]
        diff_title = RELATIVE_TITLE
    else:
        fmt = lambda v: metric_change(v, kind, lang)  # noqa: E731
        diffs = [p.abs_diff for p in points]
        intervals = [p.abs_ci for p in points]
        diff_title = DIFFERENCE_TITLE
    level = confidence(final.alpha)
    value = lambda v: "—" if v is None else metric_value(v, kind)  # noqa: E731
    shown = [
        "—"
        if d is None
        else f"{fmt(d)} ({fmt(ci[0])} ~ {fmt(ci[1])})"
        if ci
        else f"{fmt(d)} ({t('no interval')})"
        for d, ci in zip(diffs, intervals, strict=True)
    ]
    value_tips = [
        f"{day}: {ctrl_name} {value(p.control)} · {treat_name} {value(p.treatment)}"
        for day, p in zip(dates, points, strict=True)
    ]
    diff_tips = [f"{day}: {s}" for day, s in zip(dates, shown, strict=True)]
    title = f"{escape(final.metric)} · {escape(t(final.role))}"
    several = metric_trend.treatment is not None
    if several:  # D-68: whose comparison this is
        title += f" · {escape(treat_name)}"
    return figure_html(
        title,
        None,
        [
            f'<p class="viz-sub">{escape(t(SO_FAR))}</p>',
            f'<p class="viz-sub">{escape(t("Group values so far"))}</p>',
            _legend(groups),
            _lines(
                trend,
                [
                    (t("Control"), "ctrl", [p.control for p in points]),
                    (t("Treatment"), "treat", [p.treatment for p in points]),
                ],
                lambda v: metric_value(v, kind),
                value_tips,
            ),
            f'<p class="viz-sub">{escape(t(diff_title, level=level))}</p>',
            f'<p class="viz-sub viz-warn">{escape(t(DAILY_INTERVALS))}</p>',
            _lines(
                trend,
                [("", "treat", diffs)],
                fmt,
                diff_tips,
                band=intervals,
                refs=references(final, spec, relative_axis, t),
                zero=True,
            ),
            _details(
                t,
                [
                    t("Date"),
                    ctrl_name,
                    treat_name,
                    t("Relative" if relative_axis else "Difference"),
                ],
                [
                    [day, value(p.control), value(p.treatment), s]
                    for day, p, s in zip(dates, points, shown, strict=True)
                ],
            ),
        ],
        code=True,
        metric=final.metric,
        css=treat_css[len("treat") :] if several else "",
    )


def _lines(trend: Trend, series, fmt, tips, *, band=None, refs=(), zero=False, floor=None) -> str:
    """Lines by day on one axis: gridlines and their labels, an optional band, dashed
    reference lines, the lines with their names at the end, and one hover column a day."""
    n = len(trend.days)
    values = [v for _, _, line in series for v in line if v is not None]
    values += [v for ci in band or () if ci for v in ci]
    values += [v for v, _ in refs]
    if zero or floor is not None:
        values.append(0.0 if floor is None else floor)
    low, high = (min(values), max(values)) if values else (0.0, 1.0)
    pad = (high - low) * 0.06 or abs(high) * 0.1 or 1.0
    bottom = low if floor is not None and low == floor else low - pad
    ticks = nice_ticks(bottom, high + pad, target=5)
    y = linear_scale(ticks[0], ticks[-1], PLOT_BOTTOM, PLOT_TOP)
    step = (X1 - X0) / (n - 1) if n > 1 else 0.0
    x = (lambda i: X0 + i * step) if n > 1 else (lambda i: (X0 + X1) / 2)
    parts = []
    for tick in ticks:
        parts.append(svg_line(X0, y(tick), X1, y(tick), "viz-grid"))
        parts.append(
            svg_text(X0 - 6, y(tick), "0" if tick == 0 else fmt(tick), "viz-label viz-small", "end")
        )
    if band:
        parts += [
            f'<polygon class="viz-band" points="{_polygon(segment, x, y)}"/>'
            for segment in _runs([(i, ci) for i, ci in enumerate(band) if ci])
        ]
    if zero and ticks[0] <= 0 <= ticks[-1]:  # over the band, so 0 shows through it
        parts.append(svg_line(X0, y(0.0), X1, y(0.0), "viz-zero"))
    names = []  # [y, x, text] of the labels right of the plot: reference lines, then lines
    for value, label in refs:
        parts.append(svg_line(X0, y(value), X1, y(value), "viz-ref"))
        names.append([y(value), X1 + 6, label])
    for name, css, line in series:
        for run in _runs([(i, v) for i, v in enumerate(line) if v is not None]):
            if len(run) == 1:
                i, v = run[0]
                parts.append(
                    f'<circle class="viz-dot-{css}" cx="{x(i):.1f}" cy="{y(v):.1f}" r="3"/>'
                )
            else:
                points = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in run)
                parts.append(f'<polyline class="viz-line viz-line-{css}" points="{points}"/>')
        last = next(((i, v) for i, v in reversed(list(enumerate(line))) if v is not None), None)
        if name and last is not None:
            names.append([y(last[1]), x(last[0]) + 6, name])
    names.sort()
    for a, b in zip(names, names[1:], strict=False):
        if b[0] - a[0] < 12:  # keep each label 12 units below the one above it
            b[0] = a[0] + 12
    parts += [svg_text(nx, ny, name, "viz-label viz-small") for ny, nx, name in names]
    parts.append(svg_line(X0, PLOT_BOTTOM, X1, PLOT_BOTTOM, "viz-axis"))
    shown = range(0, n, max(1, math.ceil((n - 1) / (MAX_X_LABELS - 1))))  # evenly apart
    parts += [
        svg_text(
            x(i), PLOT_BOTTOM + 14, trend.days[i].strftime("%m-%d"), "viz-label viz-small", "middle"
        )
        for i in shown
    ]
    width = step if n > 1 else X1 - X0
    parts += [
        f'<rect class="viz-hit" x="{x(i) - width / 2:.1f}" y="{PLOT_TOP}" width="{width:.1f}" '
        f'height="{PLOT_BOTTOM - PLOT_TOP}" data-x="{x(i):.1f}"><title>{escape(tip)}</title></rect>'
        for i, tip in enumerate(tips)
    ]
    return svg(PLOT_BOTTOM + 24, tips[-1] if tips else "", parts)


def _runs(items: list[tuple[int, object]]) -> list[list[tuple[int, object]]]:
    """Consecutive days as separate runs, so a missing day leaves a gap."""
    runs: list[list] = []
    for i, value in items:
        if runs and runs[-1][-1][0] == i - 1:
            runs[-1].append((i, value))
        else:
            runs.append([(i, value)])
    return runs


def _polygon(run, x, y) -> str:
    """A band's outline: along the upper ends, back along the lower ends."""
    upper = [f"{x(i):.1f},{y(ci[1]):.1f}" for i, ci in run]
    lower = [f"{x(i):.1f},{y(ci[0]):.1f}" for i, ci in reversed(run)]
    if len(run) == 1:  # one day: a thin bar
        i, ci = run[0]
        left, right, top, bottom = x(i) - 1.5, x(i) + 1.5, y(ci[1]), y(ci[0])
        corners = ((left, top), (right, top), (right, bottom), (left, bottom))
        return " ".join(f"{cx:.1f},{cy:.1f}" for cx, cy in corners)
    return " ".join(upper + lower)


def _whole(value: float) -> str:
    """A count on an axis: 600, 1,200, or 0.5 when the step is that small."""
    return f"{value:,.6g}"


def _percent_of(value: float) -> str:
    return f"{value:.1%}"


def _legend(groups) -> str:
    keys = "".join(
        f'<span class="viz-key"><span class="viz-swatch viz-{css}"></span>{escape(name)}</span>'
        for _, name, css in groups
    )
    return f'<p class="viz-legend">{keys}</p>'


def _details(t, head: list[str], rows: list[list[str]]) -> str:
    summary = escape(t("Table by day"))
    return f"<details><summary>{summary}</summary>{table_html(head, rows)}</details>"
