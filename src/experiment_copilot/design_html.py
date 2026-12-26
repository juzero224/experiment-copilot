"""design.html: the design document as one file to print or share, made only when the user
wants it (docs/IMPLEMENTATION_PLAN.md §10.1.1, D-84).

The text is design.md through markdown_html, which escapes everything first; nothing is
added or left out. The page looks like report.html on a screen and on paper (§10.2.1).
No external file, font or network request is used.
"""

from html import escape
from pathlib import Path

from experiment_copilot import design_report, markdown_html, storage, text
from experiment_copilot.models import ExperimentSpec
from experiment_copilot.report_html import PAGE_STYLE, for_paper

FILE = "design.html"
# Told once a design is confirmed in the terminal; the local screen has a button instead.
HINT = "For one HTML file to print or share: expcopilot validate {spec} --html"

STYLE = """
code{font-family:ui-monospace, "SF Mono", "Cascadia Mono", "D2Coding", Consolas, monospace}
pre{background:var(--code);padding:10px 12px;border-radius:8px;overflow-x:auto}
pre code{background:none;padding:0}blockquote p{margin:4px 0}
.print{float:right;margin:0 0 8px 16px;padding:6px 16px;border:1px solid var(--rule);
border-radius:999px;background:var(--surface);color:var(--ink);font:inherit;font-size:.9em;
cursor:pointer}
@media print{.print{display:none}pre{white-space:pre-wrap;overflow-wrap:anywhere}}
"""


def document(design_md: str, lang: str) -> str:
    """The whole page for a design document's text."""
    first = next((line for line in design_md.split("\n") if line.startswith("# ")), "# Design")
    title = escape(first[2:].replace("`", ""))  # plain text: <title> takes no markup
    body = for_paper(markdown_html.render(design_md))
    return (
        f'<!doctype html>\n<html lang="{lang}">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{title}</title>\n<style>{PAGE_STYLE}{STYLE}</style>\n</head>\n<body>\n<main>\n"
        f'<button class="print" type="button" onclick="print()">{escape(text.tr(lang, "Print"))}'
        f"</button>\n{body}\n</main>\n</body>\n</html>\n"
    )


def save_page(spec: ExperimentSpec, spec_path: Path) -> Path:
    """Write design.html beside the spec."""
    path = spec_path.with_name(FILE)
    written = design_report.render_design(spec)
    storage.save_text(path, document(written, text.language(spec.request)))
    return path


def save(spec: ExperimentSpec, spec_path: Path, page: bool = False) -> None:
    """Write design.md beside the spec, and design.html when asked for or when there is one
    already: an old copy must not be printed as the current design."""
    storage.save_text(spec_path.with_name("design.md"), design_report.render_design(spec))
    if page or spec_path.with_name(FILE).is_file():
        save_page(spec, spec_path)
