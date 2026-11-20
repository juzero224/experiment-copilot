"""The results dashboard as HTML (docs/IMPLEMENTATION_PLAN.md §4.5, §6.11, D-75): key
numbers as tiles, then the report's own figures (report_charts, report_trend,
report_explore, report_segments) in a grid with its metric buttons.

Every number is read from an AnalysisResult the code computed. An explored part of the
units says so on top and on every group of figures, and never shows a decision (§10.4).
Text is escaped.
"""

from html import escape

from experiment_copilot import (
    report_charts,
    report_explore,
    report_impact,
    report_segments,
    report_trend,
    text,
)
from experiment_copilot.analysis_models import AnalysisResult, MetricResult
from experiment_copilot.dashboard import Explored
from experiment_copilot.decision import DECISION_LABELS
from experiment_copilot.models import ExperimentSpec
from experiment_copilot.report import count, level, metric_change, metric_value, p_phrase, relative
from experiment_copilot.report_html import ICON, REPORT_STYLE, SERIES_STYLE, TONE, VIZ_STYLE, root
from experiment_copilot.report_results import outcome_text

EXPLORED = "Explored, not used for decisions"
EMPTY = "No unit of group {groups} meets these conditions, so nothing was computed."
LOOKS = (
    "You have looked at {n} combinations of conditions on this data. The more you look at, "
    "the likelier one of them seems significant by chance."
)

STYLE = """
.db{gap:14px}.db-head{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.db-head p{margin:0;flex-basis:100%;font-size:.9em;color:var(--viz-text-2)}
.db-tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:8px}
.db-tile{border:1px solid var(--viz-grid);border-radius:12px;padding:10px 12px;
background:var(--viz-surface)}
.db-tile .k{font-size:.8em;color:var(--viz-text-2)}
.db-tile .v{font-size:1.25em;font-weight:650;color:var(--viz-text);line-height:1.35;
font-variant-numeric:tabular-nums}
.db-tile .d{font-size:.8em;color:var(--viz-text-2);font-variant-numeric:tabular-nums}
.db-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));
gap:12px;align-items:start}.db-grid>h3{grid-column:1/-1;margin:8px 0 0;font-size:1em}
.db-label{display:inline-flex;align-items:center;gap:6px;font-weight:600;font-size:1em;margin:0}
.db-label svg{width:1.2em;height:1.2em;color:var(--rp-tone)}
"""


def render(
    spec: ExperimentSpec,
    saved: AnalysisResult,
    explored: Explored | None = None,
    looks: int = 0,
) -> str:
    """The saved analysis, or with `explored` the units that met the conditions."""
    lang = text.language(spec.request)
    t = text.translator(lang)
    result = explored.result if explored else saved
    head = [_label(saved, lang)] if explored is None else _explored_head(explored, lang)
    if looks:
        head.append(f"<p>{escape(t(LOOKS, n=looks))}</p>")
    body = f'<div class="db-head">{"".join(head)}</div>'
    if result is not None and result.metrics:
        note = t(EXPLORED) if explored else None
        cards = _tiles(result, spec, lang)
        if explored is None:  # assumptions over the saved analysis only (D-76)
            cards += [_tile(*tile) for tile in report_impact.tiles(spec, saved, lang)]
        body += f'<div class="db-tiles">{"".join(cards)}</div>'
        body += f'<div class="db-grid">{_figures(result, spec, lang, note)}</div>'
    style = REPORT_STYLE + VIZ_STYLE + STYLE + (SERIES_STYLE if saved.decisions else "")
    block = root(body, lang).replace('class="viz-root"', 'class="viz-root db"', 1)
    return f"<style>{style}</style>{block}"


def _label(saved: AnalysisResult, lang: str) -> str:
    """The saved decision with its mark; with several treatments, each one's (D-68)."""
    t = text.translator(lang)
    if saved.decisions:
        items = [
            (d.decision.code, f"{d.treatment}: {t(DECISION_LABELS[d.decision.code])}")
            for d in saved.decisions
        ]
    elif saved.decision:
        items = [(saved.decision.code, t(DECISION_LABELS[saved.decision.code]))]
    else:
        return ""
    return "".join(
        f'<p class="db-label rp-label rp-{TONE[code]}"><svg viewBox="0 0 24 24" '
        'fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
        f'aria-hidden="true"><circle cx="12" cy="12" r="9.5"/><path d="{ICON[TONE[code]]}"/>'
        f"</svg>{escape(words)}</p>"
        for code, words in items
    )


def _explored_head(explored: Explored, lang: str) -> list[str]:
    t = text.translator(lang)
    chips = [t(EXPLORED)]
    if explored.partial_period:
        chips.append(t("Part of the period"))
    if explored.below_plan:
        chips.append(t("Below the planned sample"))
    head = [f'<span class="rp-chip rp-warn">{escape(chip)}</span>' for chip in chips]
    f = explored.filters
    conditions = []
    if f.start or f.end:
        conditions.append(f"{f.start or '…'} ~ {f.end or '…'}")
    conditions += [f"{column}: {', '.join(values)}" for column, values in f.segments.items()]
    if conditions:
        head.append(f"<p>{escape(t('Conditions: {list}', list=' · '.join(conditions)))}</p>")
    if explored.empty:
        head.append(f"<p>{escape(t(EMPTY, groups=', '.join(explored.empty)))}</p>")
    return head


def _tiles(result: AnalysisResult, spec: ExperimentSpec, lang: str) -> list[str]:
    t = text.translator(lang)
    several = len(spec.treatment_keys()) > 1
    tiles = []
    primaries = [m for m in result.metrics if m.role == "primary"] or result.metrics
    for m in primaries:
        name = f"{m.metric} · {m.treatment.variant}" if several else m.metric
        tiles.append(
            _tile(
                t("{metric} (Primary) difference", metric=name),
                metric_change(m.abs_diff, m.type, lang),
                f"{_values(m)} · {_interval(m, m.abs_ci, lang, absolute=True)}",
            )
        )
        if m.rel_lift is not None and m.rel_ci is not None:
            p = f" · {p_phrase(m.p_value)}" if m.p_value is not None else ""
            tiles.append(
                _tile(
                    t("Relative change"),
                    relative(m.rel_lift),
                    f"{_interval(m, m.rel_ci, lang, absolute=False)}{p} · {outcome_text(m, t)}",
                )
            )
    planned = result.planned
    groups = [(spec.control_key(), planned["n_control"])] + [
        (key, planned["n_treatment"]) for key in spec.treatment_keys()
    ]
    users = {primaries[0].control.variant: primaries[0].control.users} | {
        m.treatment.variant: m.treatment.users for m in primaries
    }
    tiles.append(
        _tile(
            t("Units (share of the planned sample)"),
            " · ".join(f"{users[key] / n:.0%}" for key, n in groups),
            " · ".join(f"{key} {count(users[key])} / {count(n)}" for key, n in groups),
        )
    )
    if result.srm is not None:
        found = t("Mismatch") if result.srm.detected else t("No mismatch found")
        tiles.append(_tile(t("Sample ratio (SRM)"), found, p_phrase(result.srm.p_value)))
    for m in (m for m in result.metrics if m.role == "guardrail"):
        name = f"{m.metric} · {m.treatment.variant}" if several else m.metric
        if m.non_inferior is None:
            detail = outcome_text(m, t)
        elif m.non_inferior:
            detail = t("within the margin (non-inferiority shown)")
        else:
            detail = t("non-inferiority not shown")
        tiles.append(
            _tile(
                t("Guardrail {metric}", metric=name),
                metric_change(m.abs_diff, m.type, lang),
                f"{_values(m)} · {detail}",
            )
        )
    return tiles


def _tile(key: str, value: str, detail: str) -> str:
    return (
        f'<div class="db-tile"><div class="k">{escape(key)}</div>'
        f'<div class="v">{escape(value)}</div><div class="d">{escape(detail)}</div></div>'
    )


def _values(m: MetricResult) -> str:
    return f"{metric_value(m.control.rate, m.type)} → {metric_value(m.treatment.rate, m.type)}"


def _interval(m: MetricResult, ci, lang: str, absolute: bool) -> str:
    low, high = ci
    if absolute:
        low, high = metric_change(low, m.type, lang), metric_change(high, m.type, lang)
    else:
        low, high = relative(low), relative(high)
    return f"{level(m.alpha)} CI {low} ~ {high}"


def _figures(result: AnalysisResult, spec: ExperimentSpec, lang: str, note: str | None) -> str:
    """The report's figures; an explored part says so on every group of them."""
    t = text.translator(lang)

    def heading(words: str) -> str:
        tag = f' <span class="rp-chip rp-warn">{escape(note)}</span>' if note else ""
        return f"<h3>{escape(words)}{tag}</h3>"

    parts = [report_charts.charts(result, spec, lang, note)]
    found = result.exploration
    if found is not None and found.trend is not None:
        parts.append(heading(t("Over time")))
        parts += report_trend.figures(found.trend, result, spec, lang)
    segment_figures = report_segments.figures(result, spec, lang)
    if segment_figures:
        parts += [heading(t(report_segments.HEADING)), segment_figures]
    if found is not None and found.distributions:
        parts.append(heading(t("Distribution by group")))
        parts += [report_explore.distribution(d, spec, lang) for d in found.distributions]
    return "\n".join(parts)
