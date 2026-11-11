"""The Markdown this tool writes, as safe HTML for the local screen (D-51)."""

from pathlib import Path

from experiment_copilot.markdown_html import inline, render

GOLDEN = Path(__file__).parent / "golden"


def test_headings_paragraphs_and_line_breaks():
    rendered = render("# Title\n\nFirst line\nsecond line\n\n## Part")

    assert rendered == "<h1>Title</h1>\n<p>First line<br>second line</p>\n<h2>Part</h2>"


def test_lists_keep_indented_continuation_lines():
    rendered = render("- one\n- two starts\n  and goes on\n\nafter")

    assert rendered == "<ul><li>one</li><li>two starts and goes on</li></ul>\n<p>after</p>"


def test_tables_split_on_pipes_but_not_on_escaped_ones():
    rendered = render("| a | b |\n|---|---|\n| x \\| y | `z` |")

    assert rendered == (
        '<div class="table-wrap"><table><thead><tr><th>a</th><th>b</th></tr></thead>'
        "<tbody><tr><td>x | y</td><td><code>z</code></td></tr></tbody></table></div>"
    )


def test_quotes_and_fenced_code_keep_their_text():
    rendered = render("> asked\n> twice\n\n```text\n<b>a</b> | b\n  c\n```")

    assert rendered == (
        "<blockquote><p>asked<br>twice</p></blockquote>\n"
        "<pre><code>&lt;b&gt;a&lt;/b&gt; | b\n  c</code></pre>"
    )


def test_inline_bold_italic_and_code():
    assert inline("**나:** 안녕") == "<strong>나:</strong> 안녕"
    assert inline("*종료: 확정.*") == "<em>종료: 확정.</em>"
    assert inline("`**not bold**`") == "<code>**not bold**</code>"
    # report.md and design.md write variants as "**Variant `control` (control):**".
    assert inline("**변형 `control` (대조군):** 지금처럼") == (
        "<strong>변형 <code>control</code> (대조군):</strong> 지금처럼"
    )
    assert inline("`<b>` and *`x`*") == "<code>&lt;b&gt;</code> and <em><code>x</code></em>"


def test_a_lone_star_is_not_italic():
    """Feasibility cells end in " *" and their note starts with "* " (D-44)."""
    assert inline("51.51% (+21.51%p) *") == "51.51% (+21.51%p) *"
    assert render("* 단위 수가 적어") == "<p>* 단위 수가 적어</p>"


def test_text_from_users_and_models_cannot_become_markup():
    rendered = render(
        '**나:** <script>alert(1)</script>\n\n| <img src=x onerror=alert(1)> |\n|---|\n| "q" |'
    )

    assert "<script>" not in rendered and "<img" not in rendered
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
    assert "&lt;img src=x onerror=alert(1)&gt;" in rendered
    assert "&quot;q&quot;" in rendered


def test_a_whole_design_document_renders_every_table():
    markdown = (GOLDEN / "design_signup_ko.md").read_text(encoding="utf-8")

    rendered = render(markdown)

    tables = sum(1 for line in markdown.splitlines() if line.startswith("|---"))
    assert rendered.count("<table>") == tables
    assert "|---|" not in rendered
    assert "<h1>실험 설계서: 회원가입 버튼 개편</h1>" in rendered
    assert "<h2>이 설계서를 읽는 법</h2>" in rendered
