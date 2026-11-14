"""report.html: the analysis report with charts, as one file (docs/IMPLEMENTATION_PLAN.md
§10.2.1-§10.2.3, D-65, D-66).

The text is report.md through markdown_html, which escapes everything first; the charts
from report_charts go right under the results heading, and the "Looking at the data"
section from report_explore right after the results section. The page's one script is
web/report.js, written into the file: tooltips, sortable tables and metric buttons. No
external file, font or network request is used, so the file opens anywhere, and without
the script every number and chart is still there. Colors are CSS variables with a light
and a dark set; the local screen gets the same fragment and loads the same script.
"""

from html import escape
from pathlib import Path

from experiment_copilot import (
    analysis_report,
    markdown_html,
    report_charts,
    report_explore,
    report_segments,
    text,
)
from experiment_copilot.analysis_models import AnalysisResult
from experiment_copilot.models import ExperimentSpec

MARK = "@@EXPCOPILOT-CHARTS@@"  # stands where the charts go; markdown_html keeps it as is
EXPLORE_MARK = "@@EXPCOPILOT-EXPLORE@@"  # where the look at the data goes (D-66)
SEGMENT_MARK = "@@EXPCOPILOT-SEGMENTS@@"  # the segment charts, under their heading (D-69)
SCRIPT = Path(__file__).parent / "web" / "report.js"

# Chart colors (§10.2.1): one blue for treatment, estimates and fills; gray for control;
# a lighter or darker step of the blue for tracks and bands; text in text colors only.
VIZ_STYLE = """
.viz-root{--viz-surface:#fcfcfb;--viz-text:#0b0b0b;--viz-text-2:#52514e;--viz-muted:#898781;
--viz-grid:#e1e0d9;--viz-axis:#c3c2b7;--viz-series:#2a78d6;--viz-ctrl:#898781;--viz-track:#cde2fb}
@media (prefers-color-scheme:dark){.viz-root{--viz-surface:#1a1a19;--viz-text:#f0efec;
--viz-text-2:#c3c2b7;--viz-grid:#2c2c2a;--viz-axis:#383835;--viz-series:#3987e5;
--viz-track:#184f95}}
.viz-root{display:grid;gap:12px;margin:8px 0 20px}
.viz-figure{margin:0;padding:12px 14px;border:1px solid var(--viz-grid);border-radius:8px;
background:var(--viz-surface);overflow-x:auto}
.viz-figure figcaption{font-weight:600;font-size:.95em;color:var(--viz-text);margin-bottom:4px}
.viz-note{font-weight:400;color:var(--viz-text-2);font-size:.9em}
.viz-sub{margin:8px 0 0;color:var(--viz-text-2);font-size:.8em}.viz-warn{color:var(--viz-text)}
.viz-svg{display:block;width:100%;max-width:640px;min-width:480px;height:auto;
font:12px system-ui,-apple-system,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums}
.viz-label{fill:var(--viz-text-2)}.viz-value{fill:var(--viz-text)}.viz-small{font-size:11px}
.viz-treat,.viz-fill,.viz-dot-treat{fill:var(--viz-series)}.viz-ctrl,.viz-dot-ctrl{fill:var(--viz-ctrl)}
.viz-track,.viz-band{fill:var(--viz-track)}
.viz-grid{stroke:var(--viz-grid);stroke-width:1}.viz-axis{stroke:var(--viz-axis);stroke-width:1}
.viz-zero{stroke:var(--viz-muted);stroke-width:1}
.viz-ref{stroke:var(--viz-text-2);stroke-width:1;stroke-dasharray:4 3}
.viz-ci line{stroke:var(--viz-series);stroke-width:2;stroke-linecap:round}
.viz-ci circle{fill:var(--viz-series);stroke:var(--viz-surface);stroke-width:2}
.viz-untested line{stroke:var(--viz-ctrl)}.viz-untested circle{fill:var(--viz-ctrl)}
.viz-line{fill:none;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.viz-line-treat{stroke:var(--viz-series)}.viz-line-ctrl{stroke:var(--viz-ctrl)}
.viz-hit{fill:transparent}.viz-cross{stroke:var(--viz-text-2);stroke-width:1;pointer-events:none}
.viz-legend{display:flex;flex-wrap:wrap;gap:14px;margin:6px 0 0;font-size:.8em;
color:var(--viz-text-2)}
.viz-key{display:inline-flex;align-items:center;gap:6px}
.viz-swatch{display:inline-block;width:10px;height:10px;border-radius:2px}
.viz-swatch.viz-ctrl{background:var(--viz-ctrl)}.viz-swatch.viz-treat{background:var(--viz-series)}
.viz-figure table{margin:10px 0 0;font-size:.85em}
.viz-figure th,.viz-figure td{white-space:nowrap}
.viz-figure details summary{margin-top:8px;color:var(--viz-text-2);font-size:.85em;cursor:pointer}
.viz-picker{display:flex;flex-wrap:wrap;gap:6px}
.viz-picker button{font:inherit;font-size:.8em;padding:3px 10px;border-radius:999px;
border:1px solid var(--viz-grid);background:var(--viz-surface);color:var(--viz-text-2);
cursor:pointer}
.viz-picker button[aria-pressed="true"]{background:var(--viz-text);color:var(--viz-surface);
border-color:var(--viz-text)}
.viz-sort{all:unset;cursor:pointer}.viz-sort:focus-visible{outline:2px solid #2a78d6}
th[aria-sort=ascending] .viz-sort::after{content:" ▲"}
th[aria-sort=descending] .viz-sort::after{content:" ▼"}
.viz-tip{position:fixed;z-index:20;max-width:320px;padding:6px 8px;border-radius:6px;
background:#0b0b0b;color:#fcfcfb;font:12px/1.4 system-ui,-apple-system,"Segoe UI",sans-serif;
pointer-events:none;box-shadow:0 2px 8px rgb(0 0 0 / .2)}
@media (prefers-color-scheme:dark){.viz-tip{background:#f0efec;color:#1a1a19}}
"""

# Treatments 2-4 of an A/B/n test (§10.2.4, D-68): orange, aqua, yellow from the dataviz
# categorical order, checked against both surfaces; their bands mix the color into the surface.
SERIES_STYLE = """
.viz-s2{--viz-series:#eb6834}.viz-s3{--viz-series:#1baf7a}.viz-s4{--viz-series:#eda100}
@media (prefers-color-scheme:dark){.viz-s2{--viz-series:#d95926}.viz-s3{--viz-series:#199e70}
.viz-s4{--viz-series:#c98500}}
.viz-s2,.viz-s3,.viz-s4{--viz-track:color-mix(in oklab,var(--viz-series) 25%,var(--viz-surface))}
"""

PAGE_STYLE = """
:root{color-scheme:light dark;--page:#f9f9f7;--ink:#0b0b0b;--ink-2:#52514e;--rule:#e1e0d9;
--code:#efeee9}
@media (prefers-color-scheme:dark){:root{--page:#0d0d0d;--ink:#f0efec;--ink-2:#c3c2b7;
--rule:#2c2c2a;--code:#232321}}
body{margin:0;background:var(--page);color:var(--ink);
font:15px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:880px;margin:0 auto;padding:24px 16px 48px}
h1{font-size:1.6em;line-height:1.25}h2{margin-top:2em;border-bottom:1px solid var(--rule);
padding-bottom:4px}
table{border-collapse:collapse;display:block;overflow-x:auto;margin:8px 0;font-size:.92em}
th,td{border:1px solid var(--rule);padding:4px 8px;text-align:left;vertical-align:top}
th{background:var(--code)}code{background:var(--code);padding:1px 4px;border-radius:4px;
overflow-wrap:anywhere}p,li{overflow-wrap:anywhere}
blockquote{margin:8px 0;padding:4px 12px;border-left:3px solid var(--rule);color:var(--ink-2)}
"""


def fragment(result: AnalysisResult, spec: ExperimentSpec, report_md: str) -> str:
    """The report as HTML with its charts and the look at the data, for a page that has
    its own layout. The page runs web/report.js on it for the interactive parts."""
    lang = text.language(spec.request)
    figures = report_charts.charts(result, spec, lang)
    if not figures:
        return markdown_html.render(report_md)
    heading = "## " + text.tr(lang, analysis_report.RESULTS_HEADING[result.validity.status])
    lines = report_md.split("\n")
    if heading not in lines:
        return markdown_html.render(report_md)
    at = lines.index(heading) + 1
    after = next((i for i in range(at, len(lines)) if lines[i].startswith("## ")), len(lines))
    head, body = report_explore.section(result, spec, lang)
    explore = ["", EXPLORE_MARK, ""] if body else []
    marked = [*lines[:at], "", MARK, "", *lines[at:after], *explore, *lines[after:]]
    segment_figures = report_segments.figures(result, spec, lang)
    segment_heading = "## " + text.tr(lang, report_segments.HEADING)
    if segment_figures and segment_heading in marked:
        under = marked.index(segment_heading) + 3  # after the heading and its first paragraph
        marked[under:under] = ["", SEGMENT_MARK, ""]
    rendered = markdown_html.render("\n".join(marked))
    style = VIZ_STYLE + (SERIES_STYLE if result.decisions is not None else "")
    charts = f"<style>{style}</style>{_root(figures, lang)}"
    rendered = rendered.replace(f"<p>{MARK}</p>", charts, 1)
    if body:
        section = f'<section class="viz-explore">{head}{_root(body, lang)}</section>'
        rendered = rendered.replace(f"<p>{EXPLORE_MARK}</p>", section, 1)
    if segment_figures:
        rendered = rendered.replace(f"<p>{SEGMENT_MARK}</p>", _root(segment_figures, lang), 1)
    return rendered


def _root(content: str, lang: str) -> str:
    """A block of figures; the script puts metric buttons on top, labeled from here."""
    t = text.translator(lang)
    return (
        f'<div class="viz-root" data-all="{escape(t("All metrics"))}" '
        f'data-label="{escape(t("Show the charts of"))}">{content}</div>'
    )


def document(result: AnalysisResult, spec: ExperimentSpec, report_md: str) -> str:
    """report.html: a whole page in one file."""
    lang = text.language(spec.request)
    first = next((line for line in report_md.split("\n") if line.startswith("# ")), "# Report")
    title = escape(first[2:].replace("`", ""))  # plain text: <title> takes no markup
    return (
        f'<!doctype html>\n<html lang="{lang}">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{title}</title>\n<style>{PAGE_STYLE}</style>\n</head>\n<body>\n<main>\n"
        f"{fragment(result, spec, report_md)}\n</main>\n"
        f"<script>\n{script()}\nexpcopilotReport(document.querySelector('main'));\n</script>\n"
        "</body>\n</html>\n"
    )


def script() -> str:
    """web/report.js, which must not close its own <script> element."""
    code = SCRIPT.read_text(encoding="utf-8")
    if "</script" in code.lower():
        raise ValueError("web/report.js must not contain </script")
    return code.strip()
