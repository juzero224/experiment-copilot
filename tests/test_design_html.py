"""The design document as one HTML file (docs/IMPLEMENTATION_PLAN.md §10.1.1, D-84): made
only when the user wants it, with the text of design.md and nothing else."""

import html
import json
import re

import pytest
from test_report_design import designed_spec
from typer.testing import CliRunner

from experiment_copilot import cli, cli_ui_experiments, design_html
from experiment_copilot.design_report import render_design
from experiment_copilot.models import ExperimentSpec
from experiment_copilot.report_html import NO_HEADINGS


@pytest.fixture
def designed(spec_data):
    return designed_spec(spec_data)


@pytest.fixture
def path(tmp_path, spec_data_ko):
    """A Korean draft that can be confirmed, in its own folder."""
    folder = tmp_path / "trial"
    folder.mkdir()
    (folder / "spec.json").write_text(json.dumps(spec_data_ko), encoding="utf-8")
    return folder / "spec.json"


def validate(path, *options, answer=None):
    return CliRunner().invoke(cli.app, ["validate", str(path), *options], input=answer)


def files(path):
    return {p.name for p in path.parent.iterdir()}


def words(page):
    """What a reader sees in the page, without the print button."""
    body = page[page.index("</button>") : page.index("</main>")]
    return html.unescape(re.sub(r"<[^>]+>", " ", body)).split()


def test_it_says_what_design_md_says(designed):
    written = render_design(designed)
    plain = re.sub(r"^(#+ |> ?|- |```.*$)", "", written, flags=re.MULTILINE)
    plain = re.sub(r"^\|[-|]+\|$", "", plain, flags=re.MULTILINE).replace("\\|", "\0")
    plain = re.sub(r"\*\*|`|\|", " ", plain).replace("\0", "|")
    shown = words(design_html.document(written, "en"))
    assert "".join(shown) == "".join(plain.split())


def test_the_page_needs_nothing_from_outside_and_escapes_the_users_words(designed):
    evil = designed.model_copy(update={"title": "<script>alert(1)</script>"})
    page = design_html.document(render_design(evil), "ko")
    assert "<script" not in page and "&lt;script&gt;" in page
    assert not re.search(r"(?:src|href)=|url\(|@import", page)
    assert '<html lang="ko">' in page and ">인쇄</button>" in page
    assert NO_HEADINGS not in page  # the table of the id and status


def test_names_break_after_an_underscore_and_only_very_long_words_anywhere():
    """A short word cut in two is hard to read; an address that cannot break would push its
    table off the paper."""
    address = "https://example.com/tables/signups?group=variant&day=all"
    table = f"| Role | Where |\n|---|---|\n| Guardrail | `had_error` in {address} |"
    page = design_html.document(table, "en")
    assert "<td>Guardrail</td>" in page and "<code>had_<wbr>error</code>" in page
    assert f'in <span class="long">{address.replace("&", "&amp;")}</span></td>' in page


def test_only_markdown_is_saved_unless_html_is_asked_for(path):
    result = validate(path, "--confirm", "--yes")
    assert result.exit_code == 0 and files(path) == {"spec.json", "design.md"}
    assert "validate" in result.output and "--html" in result.output  # how to get it

    result = validate(path, "--html")
    assert result.exit_code == 0 and files(path) == {"spec.json", "design.md", "design.html"}
    assert "design.html" in result.output


def test_a_draft_can_be_printed_and_says_that_it_is_one(path):
    before = path.read_bytes()
    assert validate(path, "--html").exit_code == 0
    page = path.with_name("design.html").read_text(encoding="utf-8")
    assert "<td>초안</td>" in page
    assert files(path) == {"spec.json", "design.html"} and path.read_bytes() == before


def test_a_design_that_is_not_confirmed_leaves_no_files(path):
    result = validate(path, "--confirm", "--html", answer="n\n")
    assert result.exit_code == 0 and files(path) == {"spec.json"}


def test_an_earlier_page_follows_the_design(path):
    """An old copy must not be printed as the current design."""
    validate(path, "--html")
    validate(path, "--confirm", "--yes")
    page = path.with_name("design.html").read_text(encoding="utf-8")
    assert "<td>확정</td>" in page and "<td>초안</td>" not in page


def test_the_screen_gives_both_files(path):
    validate(path, "--confirm", "--yes")
    spec = ExperimentSpec.model_validate_json(path.read_text(encoding="utf-8"))
    shown = cli_ui_experiments.detail(path, spec, "ko")
    assert shown["design_md"] == path.with_name("design.md").read_text(encoding="utf-8")
    assert shown["design_page"] == design_html.document(shown["design_md"], "ko")
    assert files(path) == {"spec.json", "design.md"}
