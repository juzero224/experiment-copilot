"""The charts of report.html (docs/IMPLEMENTATION_PLAN.md §10.2.1, D-65).

Every number is read from the AnalysisResult the code computed; nothing is estimated here.
The charts sit right above the report's tables, which hold the same numbers, so they
never gate a value. Form and color follow one rule each: a meter per group for the
planned sample, and per metric the group values as bars and the difference as an
interval against 0, the MDE and a guardrail's margin. Treatment, estimates and fills are
one blue; control is gray; no status color says "good" or "bad" (§10.4). Text is escaped.
With several treatments (D-68) each gets its own categorical color, in a fixed order, and
a metric's figure has a bar and an interval row per treatment (§10.2.4).
"""

import math
from html import escape

from experiment_copilot import stats_noninferiority, text
from experiment_copilot.analysis_models import AnalysisResult, MetricResult
from experiment_copilot.exploration import nice_step, roles
from experiment_copilot.models import ExperimentSpec
from experiment_copilot.report import count, metric_change, metric_value, rate, relative
from experiment_copilot.report import level as confidence
from experiment_copilot.report_results import SECTION_ROLES, outcome_text

WIDTH = 560  # viewBox width; the SVG scales to its container
LABEL_END = 110  # names end here (right aligned)
LABEL_CHARS = 14  # longer names are cut with "…"; the full name is in the tooltip
PLOT_START, PLOT_END = 118, 440  # bars; their values follow to the right
METER_END = 360  # meters end earlier: "104% (14,800 / 14,749)" follows them
AXIS_START, AXIS_END = 118, 515  # the interval axis, leaving room for its last tick label
BAR = 16  # bar thickness (≤ 24, §10.2.1)
ROW = 28
REFERENCE = "For reference, not a basis for decisions"
# Treatments 1-4: blue, orange, aqua, yellow (§10.2.4). The first keeps the one-treatment look.
SLOTS = ("", " viz-s2", " viz-s3", " viz-s4")


def charts(result: AnalysisResult, spec: ExperimentSpec, lang: str, note: str | None = None) -> str:
    """The figures for the results section, or "" when nothing was computed. Without a
    `note`, an invalid or incomplete result's figures say they are for reference; the
    dashboard passes its own (D-75)."""
    if not result.metrics:
        return ""
    t = text.translator(lang)
    if note is None and result.validity.status != "valid":
        note = t(REFERENCE)
    figures = [_progress(result, spec, lang, note)]
    for role in SECTION_ROLES:
        names = dict.fromkeys(m.metric for m in result.metrics if m.role == role)
        figures += [
            _metric([m for m in result.metrics if m.metric == name], spec, lang, note)
            for name in names
        ]
    return "\n".join(figures)


def slot(spec: ExperimentSpec, key: str) -> str:
    """The color class of a treatment: none for the first, then orange, aqua, yellow."""
    keys = spec.treatment_keys()
    return SLOTS[keys.index(key) % len(SLOTS)] if key in keys else ""


# --- figures ------------------------------------------------------------------------------


def _progress(result: AnalysisResult, spec: ExperimentSpec, lang: str, note: str | None) -> str:
    """One meter per group: the planned sample is the full track."""
    t = text.translator(lang)
    primaries = [m for m in result.metrics if m.role == "primary"]
    # With several treatments the control is gray, as everywhere else (D-68).
    control_css = " viz-ctrl" if len(primaries) > 1 else ""
    groups = [(t("Control"), primaries[0].control, result.planned["n_control"], control_css)] + [
        (
            t("Treatment"),
            m.treatment,
            result.planned["n_treatment"],
            slot(spec, m.treatment.variant),
        )
        for m in primaries
    ]
    rows = []
    for name, group, planned, css in groups:
        share = group.users / planned
        label = f"{name} {group.variant}"
        figure = f"{share:.0%} ({count(group.users)} / {count(planned)})"
        rows.append((label, share, figure, css))
    height = ROW * len(rows) + 8
    parts = []
    for i, (label, share, figure, css) in enumerate(rows):
        y = 4 + i * ROW + ROW / 2
        width = (METER_END - PLOT_START) * min(share, 1.0)
        parts += [
            svg_text(LABEL_END, y, label, "viz-label", anchor="end"),
            f'<rect class="viz-track" x="{PLOT_START}" y="{y - 5:g}" '
            f'width="{METER_END - PLOT_START}" height="10" rx="5"/>',
            f'<rect class="viz-fill{css}" x="{PLOT_START}" y="{y - 5:g}" width="{width:.1f}" '
            f'height="10" rx="5"><title>{escape(label)}: {escape(figure)}</title></rect>',
            svg_text(METER_END + 8, y, figure, "viz-value"),
        ]
    summary = "; ".join(f"{label}: {figure}" for label, _, figure, _ in rows)
    return figure_html(
        t("Planned sample reached"),
        note,
        [svg(height, summary, parts)],
    )


def _metric(ms: list[MetricResult], spec: ExperimentSpec, lang: str, note: str | None) -> str:
    """One metric's figure: its result for the one treatment, or for each (D-68)."""
    t = text.translator(lang)
    m = ms[0]
    if len(ms) == 1:
        outcomes = outcome_text(m, t)
    else:
        outcomes = "; ".join(f"{x.treatment.variant}: {outcome_text(x, t)}" for x in ms)
    title = f"{escape(m.metric)} · {escape(t(m.role))} · {escape(outcomes)}"
    return figure_html(
        title,
        note,
        [
            f'<p class="viz-sub">{escape(t("Group values"))}</p>',
            _groups(ms, spec, lang),
            f'<p class="viz-sub">{escape(_interval_title(m, spec, lang))}</p>',
            interval(ms, spec, lang),
        ],
        code=True,
        metric=m.metric,
    )


def _groups(ms: list[MetricResult], spec: ExperimentSpec, lang: str) -> str:
    """Control and each treatment as bars from 0, with the value at the tip."""
    t = text.translator(lang)
    m = ms[0]
    groups = [(f"{t('Control')} {m.control.variant}", m.control, "viz-ctrl")] + [
        (
            f"{t('Treatment')} {x.treatment.variant}",
            x.treatment,
            "viz-treat" + slot(spec, x.treatment.variant),
        )
        for x in ms
    ]
    rates = [group.rate for _, group, _ in groups]
    low, high = min(0.0, *rates), max(0.0, *rates)
    scale = linear_scale(low, high if high > low else low + 1, PLOT_START, PLOT_END)
    height = ROW * len(groups) + 8
    parts = []
    summary = []
    for i, (label, group, css) in enumerate(groups):
        y = 4 + i * ROW + (ROW - BAR) / 2
        value = _group_value(group, m.type)
        summary.append(f"{label}: {value}")
        base, end = scale(0.0), scale(group.rate)
        parts += [
            svg_text(LABEL_END, y + BAR / 2, label, "viz-label", anchor="end"),
            f'<path class="{css}" d="{_bar(base, end, y)}">'
            f"<title>{escape(label)}: {escape(value)}</title></path>",
            svg_text(
                max(base, end) + 6, y + BAR / 2, metric_value(group.rate, m.type), "viz-value"
            ),
        ]
    parts.insert(0, svg_line(scale(0.0), 2, scale(0.0), height - 2, "viz-zero"))
    return svg(height, "; ".join(summary), parts)


def interval(
    ms: list[MetricResult], spec: ExperimentSpec, lang: str, labels: list[str] | None = None
) -> str:
    """Each estimate and its interval against 0 and the reference lines, on one axis: one
    row, or one per treatment (D-68), or one per given label (segments, D-69)."""
    t = text.translator(lang)
    m = ms[0]
    relative_axis = (
        m.margin is not None
        and m.margin_type == "relative"
        and all(x.rel_ci is not None for x in ms)
    )
    if relative_axis:
        rows = [(x.rel_lift if x.rel_lift is not None else 0.0, x.rel_ci) for x in ms]
        fmt = relative
    else:
        rows = [(x.abs_diff, x.abs_ci) for x in ms]
        fmt = lambda v: metric_change(v, m.type, lang)  # noqa: E731
    refs = references(m, spec, relative_axis, t)
    values = [0.0, *(v for e, (lo_, hi_) in rows for v in (e, lo_, hi_)), *(v for v, _ in refs)]
    lo, hi = min(values), max(values)
    pad = (hi - lo) * 0.08 or abs(hi) * 0.1 or 1e-6
    ticks = nice_ticks(lo - pad, hi + pad)
    scale = linear_scale(ticks[0], ticks[-1], AXIS_START, AXIS_END)
    top, axis = 18, 62 + ROW * (len(ms) - 1)
    height = axis + 22
    parts = [svg_line(scale(tick), top - 4, scale(tick), axis, "viz-grid") for tick in ticks]
    parts.append(svg_line(scale(0.0), top - 4, scale(0.0), axis, "viz-zero"))
    for value, label in refs:
        x = scale(value)
        parts += [
            svg_line(x, top - 4, x, axis, "viz-ref"),
            svg_text(x, top - 8, label, "viz-label viz-small", anchor="middle"),
        ]
    summary = []
    for i, (x, (estimate, (low, high))) in enumerate(zip(ms, rows, strict=True)):
        mid = 40 + ROW * i
        key = x.treatment.variant
        css = "viz-ci" if x.outcome != "not_testable" else "viz-ci viz-untested"
        css += slot(spec, key) if x.outcome != "not_testable" else ""
        shown = f"{fmt(estimate)} ({fmt(low)} ~ {fmt(high)})"
        summary.append(
            f"{labels[i]}: {shown}" if labels else shown if len(ms) == 1 else f"{key}: {shown}"
        )
        if labels is not None:
            name = labels[i]
        elif len(ms) == 1:
            name = t("Difference") if not relative_axis else t("Relative")
        else:
            name = f"{t('Treatment')} {key}"
        parts += [
            svg_text(LABEL_END, mid, name, "viz-label", anchor="end"),
            f'<g class="{css}"><title>{escape(summary[-1])}</title>'
            f'<line x1="{scale(low):.1f}" y1="{mid}" x2="{scale(high):.1f}" y2="{mid}"/>'
            f'<circle cx="{scale(estimate):.1f}" cy="{mid}" r="5"/></g>',
        ]
    parts += [
        svg_line(AXIS_START, axis, AXIS_END, axis, "viz-axis"),
        *(
            svg_text(
                scale(tick),
                axis + 14,
                "0" if tick == 0 else fmt(tick),
                "viz-label viz-small",
                anchor="middle",
            )
            for tick in ticks
        ),
    ]
    return svg(height, "; ".join(summary), parts)


def references(m: MetricResult, spec: ExperimentSpec, relative_axis: bool, t) -> list:
    """(value, label) of the dashed lines: ±MDE for the primary, the margin for a guardrail."""
    if m.role == "primary" and spec.plan is not None:
        mde = abs(spec.plan.absolute_effect)
        return [(-mde, "−MDE"), (mde, "+MDE")]
    if m.role == "guardrail" and m.margin is not None:
        if (m.margin_type == "relative") != relative_axis:
            return []  # a relative margin without a relative interval cannot be drawn
        direction = next(x.desired_direction for x in spec.metrics if x.name == m.metric)
        return [
            (stats_noninferiority.harmful_margin(m.margin, direction), t("Acceptable worsening"))
        ]
    return []


def _interval_title(m: MetricResult, spec: ExperimentSpec, lang: str) -> str:
    t = text.translator(lang)
    level = confidence(m.alpha)
    if m.margin is not None and m.margin_type == "relative" and m.rel_ci is not None:
        return t("Relative change and {level} confidence interval", level=level)
    return t("Difference and {level} confidence interval", level=level)


# --- pieces -------------------------------------------------------------------------------


def nice_ticks(low: float, high: float, target: int = 5) -> list[float]:
    """Evenly spaced round ticks (1, 2, 2.5 or 5 × 10ⁿ apart) covering [low, high]."""
    if not high > low:
        raise ValueError(f"need low < high, got {low}, {high}")
    step = nice_step((high - low) / (target - 1))
    start = math.floor(low / step + 1e-9) * step
    ticks = []
    value = start
    while value <= high + step * 1e-9 or len(ticks) < 2:
        ticks.append(round(value, 12) + 0.0)
        value += step
    if ticks[-1] < high:
        ticks.append(round(value, 12) + 0.0)
    return ticks


def linear_scale(low: float, high: float, start: float, end: float):
    return lambda value: start + (value - low) / (high - low) * (end - start)


def _bar(base: float, end: float, y: float) -> str:
    """A bar from the baseline to its value: square at the baseline, 4px round at the end."""
    left, right = sorted((base, end))
    width = right - left
    r = min(4.0, width / 2, BAR / 2)
    if width < 1e-9:
        return f"M{left:.1f},{y:.1f}h0v{BAR}h0z"
    if end >= base:
        return (
            f"M{left:.1f},{y:.1f}H{right - r:.1f}Q{right:.1f},{y:.1f} {right:.1f},{y + r:.1f}"
            f"V{y + BAR - r:.1f}Q{right:.1f},{y + BAR:.1f} {right - r:.1f},{y + BAR:.1f}"
            f"H{left:.1f}Z"
        )
    return (
        f"M{right:.1f},{y:.1f}H{left + r:.1f}Q{left:.1f},{y:.1f} {left:.1f},{y + r:.1f}"
        f"V{y + BAR - r:.1f}Q{left:.1f},{y + BAR:.1f} {left + r:.1f},{y + BAR:.1f}"
        f"H{right:.1f}Z"
    )


def _group_value(group, kind: str) -> str:
    if kind == "binary":
        return f"{rate(group.rate)} ({count(group.conversions)} / {count(group.users)})"
    return f"{metric_value(group.rate, kind)} (n = {count(group.users)})"


def group_names(spec: ExperimentSpec, lang_t) -> list[tuple[str, str, str]]:
    """(key, name, css) of the control and each treatment, in that order (D-66); each
    treatment has its color (D-68)."""
    control, *treatments = roles(spec)
    return [
        (control.key, f"{lang_t('Control')} {control.key}", "ctrl"),
        *(
            (v.key, f"{lang_t('Treatment')} {v.key}", "treat" + SLOTS[i % len(SLOTS)])
            for i, v in enumerate(treatments)
        ),
    ]


def table_html(head: list[str], rows: list[list[str]]) -> str:
    """A table of numbers under a chart; every cell is escaped (D-66)."""
    cells = "".join(f"<th>{escape(h)}</th>" for h in head)
    body = "".join(
        "<tr>" + "".join(f"<td>{escape(cell)}</td>" for cell in row) + "</tr>" for row in rows
    )
    return f"<table><thead><tr>{cells}</tr></thead><tbody>{body}</tbody></table>"


def svg_line(x1: float, y1: float, x2: float, y2: float, css: str) -> str:
    return f'<line class="{css}" x1="{x1:.1f}" y1="{y1:g}" x2="{x2:.1f}" y2="{y2:g}"/>'


def svg_text(x: float, y: float, content: str, css: str, anchor: str = "start") -> str:
    if css == "viz-label" and anchor == "end" and len(content) > LABEL_CHARS:
        shown = content[: LABEL_CHARS - 1] + "…"
        return (
            f'<text class="{css}" x="{x:.1f}" y="{y:g}" text-anchor="end" '
            f'dominant-baseline="middle"><title>{escape(content)}</title>{escape(shown)}</text>'
        )
    return (
        f'<text class="{css}" x="{x:.1f}" y="{y:g}" text-anchor="{anchor}" '
        f'dominant-baseline="middle">{escape(content)}</text>'
    )


def svg(height: int, label: str, parts: list[str]) -> str:
    return (
        f'<svg class="viz-svg" viewBox="0 0 {WIDTH} {height}" role="img" '
        f'aria-label="{escape(label)}">{"".join(parts)}</svg>'
    )


def figure_html(
    title: str,
    note: str | None,
    body: list[str],
    code: bool = False,
    metric: str | None = None,
    css: str = "",
) -> str:
    """A chart with its title; `title` is escaped already when `code` (metric names). A
    metric's figures carry its name, for the script's metric buttons (D-66). `css` adds a
    treatment's color class to the whole figure (D-68)."""
    heading = title if code else escape(title)
    tag = f' <span class="viz-note">{escape(note)}</span>' if note else ""
    data = f' data-metric="{escape(metric)}"' if metric is not None else ""
    return (
        f'<figure class="viz-figure{css}"{data}><figcaption>{heading}{tag}</figcaption>'
        f"{''.join(body)}</figure>"
    )
