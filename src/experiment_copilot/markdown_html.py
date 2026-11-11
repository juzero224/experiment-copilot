"""The Markdown this tool writes, as HTML for the local screen (docs/IMPLEMENTATION_PLAN.md
§2.2, D-51).

Only what design.md, report.md and conversation.md use: headings, paragraphs (line breaks
kept), "- " lists with indented continuation lines, tables (cells escape "|" as "\\|"),
"> " quotes, fenced code blocks, and **bold**, *italic* and `code`. Every character is
escaped first, so text from the user or the model can never become markup.
"""

import html
import re

HEADING = re.compile(r"^(#{1,6}) (.*)$")
TABLE_SEPARATOR = re.compile(r"^\|(\s*:?-+:?\s*\|)+\s*$")
CODE = re.compile(r"`([^`]+)`")
PLACEHOLDER = re.compile(r"\0(\d+)\0")  # where inline() set a code span aside
BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")
ITALIC = re.compile(r"(?<![*\w])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![*\w])")


def render(markdown: str) -> str:
    lines = markdown.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            end = i + 1
            while end < len(lines) and not lines[end].startswith("```"):
                end += 1
            out.append(f"<pre><code>{html.escape(chr(10).join(lines[i + 1 : end]))}</code></pre>")
            i = end + 1
        elif heading := HEADING.match(line):
            level = len(heading.group(1))
            out.append(f"<h{level}>{inline(heading.group(2))}</h{level}>")
            i += 1
        elif line.startswith("|") and i + 1 < len(lines) and TABLE_SEPARATOR.match(lines[i + 1]):
            end = i + 2
            while end < len(lines) and lines[end].startswith("|"):
                end += 1
            out.append(_table(lines[i], lines[i + 2 : end]))
            i = end
        elif line.startswith(">"):
            end = i
            while end < len(lines) and lines[end].startswith(">"):
                end += 1
            quoted = [quote.removeprefix(">").removeprefix(" ") for quote in lines[i:end]]
            out.append(f"<blockquote>{_paragraphs(quoted)}</blockquote>")
            i = end
        elif line.startswith("- "):
            items: list[list[str]] = []
            while i < len(lines) and (
                lines[i].startswith("- ") or (items and lines[i].startswith("  "))
            ):
                if lines[i].startswith("- "):
                    items.append([lines[i][2:]])
                else:
                    items[-1].append(lines[i].strip())
                i += 1
            out.append(
                "<ul>" + "".join(f"<li>{inline(' '.join(it))}</li>" for it in items) + "</ul>"
            )
        elif not line.strip():
            i += 1
        else:
            end = i
            while end < len(lines) and _plain(lines, end):
                end += 1
            out.append(_paragraphs(lines[i:end]))
            i = end
    return "\n".join(out)


def inline(text: str) -> str:
    """Escape, then mark up code spans, bold and italic (never inside code spans). Code
    spans are set aside first, so bold may hold one ("**Variant `control`:**")."""
    codes: list[str] = []

    def set_aside(match: re.Match) -> str:
        codes.append(f"<code>{html.escape(match.group(1))}</code>")
        return f"\0{len(codes) - 1}\0"

    marked = html.escape(CODE.sub(set_aside, text.replace("\0", "")))
    marked = ITALIC.sub(r"<em>\1</em>", BOLD.sub(r"<strong>\1</strong>", marked))
    return PLACEHOLDER.sub(lambda match: codes[int(match.group(1))], marked)


def _plain(lines: list[str], i: int) -> bool:
    """A line that continues a paragraph: not blank and not the start of another block."""
    line = lines[i]
    if not line.strip() or line.startswith(("```", ">", "- ")) or HEADING.match(line):
        return False
    return not (line.startswith("|") and i + 1 < len(lines) and TABLE_SEPARATOR.match(lines[i + 1]))


def _paragraphs(lines: list[str]) -> str:
    blocks, current = [], []
    for line in [*lines, ""]:
        if line.strip():
            current.append(inline(line))
        elif current:
            blocks.append("<p>" + "<br>".join(current) + "</p>")
            current = []
    return "".join(blocks)


def _table(header: str, rows: list[str]) -> str:
    head = "".join(f"<th>{inline(c)}</th>" for c in _cells(header))
    body = "".join(
        "<tr>" + "".join(f"<td>{inline(c)}</td>" for c in _cells(row)) + "</tr>" for row in rows
    )
    # The wrapper lets a wide table scroll inside the page instead of squeezing it.
    table = f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"
    return f'<div class="table-wrap">{table}</div>'


def _cells(row: str) -> list[str]:
    """Split a table row on "|" but not on the escaped "\\|" that report.cell writes."""
    inner = row.strip()
    inner = inner[1:] if inner.startswith("|") else inner
    inner = inner[:-1] if inner.endswith("|") and not inner.endswith("\\|") else inner
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", inner)]
