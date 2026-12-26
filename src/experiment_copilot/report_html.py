"""report.html: the analysis report with charts, as one file (docs/IMPLEMENTATION_PLAN.md
§10.2.1-§10.2.3, D-65, D-66).

The text is report.md through markdown_html, which escapes everything first; the charts
from report_charts go right under the results heading, and the "Looking at the data"
section from report_explore before the method, with the other exploratory parts (D-73).
The conclusion becomes a card with each decision's icon and tone, long reference parts
fold, and check results are marked as well as worded. The page's one script is
web/report.js, written into the file: tooltips, sortable tables, metric buttons, and
folded parts opened for printing. No external file, font or network request is used, so
the file opens anywhere, and without the script every number and chart is still there.
Colors are CSS variables with a light and a dark set; the local screen gets the same
fragment and loads the same script.
"""

import re
from html import escape
from pathlib import Path

from experiment_copilot import (
    analysis_report,
    decision,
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

# The conclusion card, check marks and folds (§10.2.1, D-73), in the page and the screen. Tones
# mark a decision or a check result beside its words, never alone; text keeps the ink color.
# The local screen's --good, --neutral, --warn, --bad and --accent have the same values (D-74).
REPORT_STYLE = """
.rp-verdict,.rp-chip,.rp-label{--rp-good:#1a7445;--rp-neutral:#6b6a66;--rp-warn:#8a5300;
--rp-bad:#b42318}
@media (prefers-color-scheme:dark){.rp-verdict,.rp-chip,.rp-label{--rp-good:#4cc28a;
--rp-neutral:#a3a29b;--rp-warn:#f0b45c;--rp-bad:#ff8a80}}
.rp-good{--rp-tone:var(--rp-good)}.rp-neutral{--rp-tone:var(--rp-neutral)}
.rp-warn{--rp-tone:var(--rp-warn)}.rp-bad{--rp-tone:var(--rp-bad)}
.rp-verdict{margin:16px 0 24px;padding:18px 22px 10px;border-radius:12px;
border:1px solid color-mix(in oklab,var(--rp-tone) 35%,transparent);
border-left:6px solid var(--rp-tone);background:color-mix(in oklab,var(--rp-tone) 7%,transparent)}
.rp-verdict>h2{margin-top:0;border:0;padding:0}
.rp-label{display:flex;align-items:center;gap:10px;margin:6px 0 12px;font-size:1.3em;
line-height:1.3}
.rp-label svg{flex:none;width:1.25em;height:1.25em;color:var(--rp-tone)}
.rp-chip{display:inline-block;padding:1px 9px;border-radius:999px;font-size:.88em;
white-space:nowrap;border:1px solid color-mix(in oklab,var(--rp-tone) 45%,transparent);
background:color-mix(in oklab,var(--rp-tone) 14%,transparent)}
.rp-fold>summary{cursor:pointer}.rp-fold>summary>h2,.rp-fold>summary>h3{display:inline}
.rp-count{font-weight:400;font-size:.8em;margin-left:.5em;opacity:.85}
"""

PAGE_STYLE = """
:root{color-scheme:light dark;--page:#f9f9f7;--surface:#fff;--ink:#141413;--ink-2:#55544f;
--rule:#e1e0d9;--code:#efeee9;--accent:#1d63c4}
@media (prefers-color-scheme:dark){:root{--page:#0f0f0e;--surface:#191918;--ink:#f0efec;
--ink-2:#bdbcb4;--rule:#2e2e2b;--code:#262624;--accent:#6aa6f2}}
body{margin:0;background:var(--page);color:var(--ink);
font:16px/1.6 system-ui,-apple-system,"Segoe UI",sans-serif;-webkit-text-size-adjust:100%}
html:lang(ko){word-break:keep-all}
main{max-width:920px;margin:0 auto;padding:32px 20px 64px}
h1{font-size:2em;line-height:1.2;margin:0 0 .3em;letter-spacing:-.01em}
h1+p{margin-top:0;color:var(--ink-2)}
h2{font-size:1.4em;line-height:1.3;margin:2.2em 0 .6em;padding-bottom:6px;
border-bottom:1px solid var(--rule)}
h3{font-size:1.12em;margin:1.6em 0 .5em}h4{font-size:1em;margin:1.2em 0 .4em}
ul{padding-left:1.3em}li{margin:.2em 0}h1,h3,p,li{overflow-wrap:anywhere}
table{border-collapse:collapse;display:block;overflow-x:auto;margin:10px 0;font-size:.92em;
font-variant-numeric:tabular-nums}
th,td{border-bottom:1px solid var(--rule);padding:6px 10px;text-align:left;vertical-align:top}
th{background:var(--code);font-weight:600;border-top:1px solid var(--rule);word-break:keep-all}
code{background:var(--code);padding:1px 5px;border-radius:4px;font-size:.92em;
overflow-wrap:anywhere}td code{overflow-wrap:normal}.long{overflow-wrap:anywhere}
blockquote{margin:12px 0;padding:6px 14px;border-left:3px solid var(--rule);color:var(--ink-2)}
a{color:var(--accent)}:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.rp-toc{margin:0 0 8px;padding:12px 18px;border:1px solid var(--rule);border-radius:12px;
background:var(--surface)}.rp-toc>p{margin:0;font-weight:600}
.rp-toc ol{margin:6px 0 0;padding-left:1.4em;columns:2 240px;column-gap:28px}
.rp-toc li{margin:0;line-height:1.9}.rp-toc a{color:var(--ink);text-decoration:none}
.rp-toc a:hover{text-decoration:underline}
@media (max-width:560px){main{padding:24px 16px 48px}main .rp-verdict{padding:14px 16px 6px}}
"""

# On paper (§10.2.1, D-84), for report.html and design.html. "main" outranks the styles that
# come with the report's fragment, later in the page. Each :has() rule stands alone: a
# browser without it drops only that rule. A sort button is laid out as plain text, or Edge
# leaves the headings blank where a table goes on to the next page.
PRINT_STYLE = """
@page{margin:16mm 14mm}
@media print{:root{color-scheme:light;--ink-2:#3d3c38;--rule:#c9c8c0;--code:#f1f0ec}
body{background:#fff;color:#000;font-size:10.5pt;line-height:1.5}main{max-width:none;padding:0}
.rp-toc,main .viz-picker{display:none}main .viz-sort{display:contents}h2{margin-top:1.6em}
table{display:table;width:100%;font-size:.9em}thead{display:table-header-group}
main .viz-figure{overflow:visible}main .viz-figure table{width:auto}
h1,h2,h3,summary,figcaption,.viz-sub,.viz-legend{break-after:avoid}
p:has(+pre),p:has(+.table-wrap){break-after:avoid}
tr,pre,blockquote,.facts,.viz-svg{break-inside:avoid}
.viz-figure:not(:has(table)){break-inside:avoid}
th,code,pre,.viz-swatch{print-color-adjust:exact;-webkit-print-color-adjust:exact}}
"""
PAGE_STYLE += PRINT_STYLE

NO_HEADINGS = "<table><thead><tr><th></th><th></th></tr></thead>"  # "| | |" in Markdown
CELL = re.compile(r"<td>.*?</td>", re.DOTALL)
LONG_WORD = re.compile(r"[^\s_]{25,}")  # such as a web address

TONE = {
    "LAUNCH_CANDIDATE": "good",
    "NO_CLEAR_BENEFIT": "neutral",
    "HOLD": "warn",
    "DO_NOT_LAUNCH": "bad",
}
# Each decision's mark: a check, a dash, a pause and a cross, drawn in its tone.
ICON = {
    "good": "M7 12.5l3.2 3.2L17 9",
    "neutral": "M7.5 12h9",
    "warn": "M10 8.5v7M14 8.5v7",
    "bad": "M8.5 8.5l7 7M15.5 8.5l-7 7",
}
# How many data checks ended each way, beside the folded heading.
COUNTS = {"pass": "{n} passed", "fail": "{n} failed", "skipped": "{n} not run"}
# Check results as report.md words them, and the tone each gets.
CHECK_TONES = (
    (analysis_report.DATA_STATUS, {"pass": "good", "fail": "bad", "skipped": "neutral"}),
    (
        analysis_report.USER_STATUS,
        {"pass": "good", "fail": "bad", "unknown": "warn", "skipped": "neutral"},
    ),
)
FOLDED = ("Method and assumptions", "Reproducibility")


def fragment(result: AnalysisResult, spec: ExperimentSpec, report_md: str) -> str:
    """The report as HTML with its charts, the look at the data and the conclusion card,
    for a page that has its own layout. The page runs web/report.js on it for the
    interactive parts."""
    lang = text.language(spec.request)
    t = text.translator(lang)
    marked = report_md.split("\n")
    figures = report_charts.charts(result, spec, lang)
    heading = "## " + t(analysis_report.RESULTS_HEADING[result.validity.status])
    if figures and heading in marked:
        at = marked.index(heading) + 1
        marked[at:at] = ["", MARK, ""]
    head, body = report_explore.section(result, spec, lang)
    method = "## " + t("Method and assumptions")
    if body and method in marked:  # with the other exploratory parts, before the method (D-73)
        at = marked.index(method)
        marked[at:at] = [EXPLORE_MARK, ""]
    segment_figures = report_segments.figures(result, spec, lang)
    segment_heading = "## " + t(report_segments.HEADING)
    if segment_figures and segment_heading in marked:
        under = marked.index(segment_heading) + 3  # after the heading and its first paragraph
        marked[under:under] = ["", SEGMENT_MARK, ""]
    rendered = markdown_html.render("\n".join(marked))
    if figures:
        rendered = rendered.replace(f"<p>{MARK}</p>", root(figures, lang), 1)
    if body:
        section = f'<section class="viz-explore">{head}{root(body, lang)}</section>'
        rendered = rendered.replace(f"<p>{EXPLORE_MARK}</p>", section, 1)
    if segment_figures:
        rendered = rendered.replace(f"<p>{SEGMENT_MARK}</p>", root(segment_figures, lang), 1)
    style = REPORT_STYLE + VIZ_STYLE + (SERIES_STYLE if result.decisions is not None else "")
    return f"<style>{style}</style>{_dress(rendered, result, lang)}"


def _dress(html: str, result: AnalysisResult, lang: str) -> str:
    """Ids on the sections, the conclusion card, check marks and folds (D-73)."""
    t = text.translator(lang)
    counter = iter(range(1000))
    html = re.sub(r"<h2>", lambda _: f'<h2 id="rp-{next(counter)}">', html)
    for words, tones in CHECK_TONES:
        for status, tone in tones.items():
            said = escape(t(words[status]))
            html = html.replace(
                f"<td>{said}</td>", f'<td><span class="rp-chip rp-{tone}">{said}</span></td>'
            )
    html = _card(html, result, lang)
    statuses = [c.status for c in result.validity.checks if c.kind == "data"]
    count = ", ".join(
        t(words, n=statuses.count(status)) for status, words in COUNTS.items() if status in statuses
    )
    opened = "fail" in statuses  # a failed check stays in view; the count shows the rest
    html = _fold(html, "h3", escape(t("Checked from the data")), opened, count)
    for title in FOLDED:
        html = _fold(html, "h2", escape(t(title)), False)
    return html


def _card(html: str, result: AnalysisResult, lang: str) -> str:
    """The conclusion as a card, each decision with its mark (§10.2.1, D-73)."""
    title = escape(text.tr(lang, "Conclusion"))
    start = html.find(f">{title}</h2>")
    if start < 0:
        return html
    start = html.rfind("<h2", 0, start)
    end = html.find("<h2", start + 1)
    end = len(html) if end < 0 else end
    codes = [d.decision.code for d in result.decisions] if result.decisions else []
    tone = TONE[result.decision.code] if result.decision else "neutral"
    card = html[start:end]
    for code in {result.decision.code} if result.decision else set(codes):
        label = escape(text.tr(lang, decision.DECISION_LABELS[code]))
        icon = (
            '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" '
            'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            f'<circle cx="12" cy="12" r="10"/><path d="{ICON[TONE[code]]}"/></svg>'
        )
        card = card.replace(
            f"<p><strong>{label}</strong></p>",
            f'<p class="rp-label rp-{TONE[code]}">{icon}<strong>{label}</strong></p>',
        )
    section = f'<section class="rp-verdict rp-{tone}">{card}</section>'
    return html[:start] + section + html[end:]


def _fold(html: str, level: str, title: str, opened: bool, count: str = "") -> str:
    """A heading and what follows it, up to the next heading of the same or a higher
    level, folded under the heading."""
    found = re.search(rf"<{level}( id=\"[^\"]*\")?>{re.escape(title)}</{level}>", html)
    if found is None:
        return html
    stops = ("<h2",) if level == "h2" else ("<h2", "<h3")
    ends = [i for i in (html.find(stop, found.end()) for stop in stops) if i >= 0]
    end = min(ends) if ends else len(html)
    note = f'<span class="rp-count">{escape(count)}</span>' if count else ""
    heading = found.group(0).replace(f"</{level}>", f"{note}</{level}>")
    folded = (
        f'<details class="rp-fold"{" open" if opened else ""}><summary>{heading}</summary>'
        f"{html[found.end() : end]}</details>"
    )
    return html[: found.start()] + folded + html[end:]


def root(content: str, lang: str) -> str:
    """A block of figures; the script puts metric buttons on top, labeled from here."""
    t = text.translator(lang)
    return (
        f'<div class="viz-root" data-all="{escape(t("All metrics"))}" '
        f'data-label="{escape(t("Show the charts of"))}">{content}</div>'
    )


def document(result: AnalysisResult, spec: ExperimentSpec, report_md: str) -> str:
    """report.html: a whole page in one file, with a list of its sections."""
    lang = text.language(spec.request)
    first = next((line for line in report_md.split("\n") if line.startswith("# ")), "# Report")
    title = escape(first[2:].replace("`", ""))  # plain text: <title> takes no markup
    return (
        f'<!doctype html>\n<html lang="{lang}">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{title}</title>\n<style>{PAGE_STYLE}</style>\n</head>\n<body>\n<main>\n"
        f"{_contents(for_paper(fragment(result, spec, report_md)), lang)}\n</main>\n"
        f"<script>\n{script()}\nexpcopilotReport(document.querySelector('main'));\n</script>\n"
        "</body>\n</html>\n"
    )


def _contents(html: str, lang: str) -> str:
    """The sections after the conclusion, listed right under its card."""
    entries = re.findall(r'<h2 id="(rp-\d+)">(.*?)</h2>', html)
    links = [
        f'<li><a href="#{anchor}">{re.sub(r"<[^>]+>", "", heading)}</a></li>'
        for anchor, heading in entries[1:]
    ]
    if not links:
        return html
    nav = (
        f'<nav class="rp-toc" aria-label="{escape(text.tr(lang, "Contents"))}">'
        f"<p>{escape(text.tr(lang, 'Contents'))}</p><ol>{''.join(links)}</ol></nav>"
    )
    end = html.find("</section>", html.find('class="rp-verdict'))
    return html if end < 0 else html[: end + len("</section>")] + nav + html[end + 10 :]


def for_paper(html: str) -> str:
    """What the print rules need in a page's tables: no line for headings that are empty, and
    where a word may break. A name breaks after "_" and only a very long word anywhere, so
    that no table is wider than the paper and no short word is cut in two."""
    html = html.replace(NO_HEADINGS, '<table class="facts">')
    return CELL.sub(lambda cell: re.sub(r"(?<=>)[^<]+", _breakable, cell.group()), html)


def _breakable(words: re.Match) -> str:
    marked = LONG_WORD.sub(r'<span class="long">\g<0></span>', words.group())
    return re.sub(r"_(?=\w)", "_<wbr>", marked)


def script() -> str:
    """web/report.js, which must not close its own <script> element."""
    code = SCRIPT.read_text(encoding="utf-8")
    if "</script" in code.lower():
        raise ValueError("web/report.js must not contain </script")
    return code.strip()
