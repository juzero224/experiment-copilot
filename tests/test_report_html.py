"""report.html and its charts (docs/IMPLEMENTATION_PLAN.md §10.2.1, D-65).

The charts are checked as geometry: the estimate sits inside its interval, 0 and the
reference lines fall where their values say, and text is escaped. The document is one
file with no script or external resource."""

import copy
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from csvdata import ANALYZED_AT, SCENARIO_B, designed_spec, results_csv
from typer.testing import CliRunner

from experiment_copilot import cli_ui_analysis, report_html
from experiment_copilot.analysis import analyze
from experiment_copilot.analysis_models import AnalysisHistory
from experiment_copilot.analysis_report import render_report
from experiment_copilot.cli import app
from experiment_copilot.data import check_quality, load_csv
from experiment_copilot.report_charts import charts, nice_ticks
from experiment_copilot.report_html import document, fragment

YES = {f"U0{i}": "yes" for i in range(1, 5)}
INTERIM = {"A": (9000, 900, 90), "B": (9000, 1000, 90)}


def run(tmp_path, data, groups=SCENARIO_B, extra_rows=()):
    spec = designed_spec(data)
    loaded = load_csv(results_csv(tmp_path / "results.csv", groups, extra_rows))
    answers = YES if not extra_rows else {}
    result = analyze(spec, loaded, check_quality(loaded, spec), answers, ANALYZED_AT)
    report = render_report(result, spec, spec_path="spec.json", command="expcopilot analyze")
    return result, spec, report


def with_margin(spec_data, value, kind="absolute"):
    data = copy.deepcopy(spec_data)
    data["inputs"]["guardrails"] = {
        "had_error": {
            "margin": {"value": value, "source": "user", "evidence": "x"},
            "margin_type": {"value": kind, "source": "user", "evidence": "x"},
        }
    }
    return data


def svgs(html):
    return [ET.fromstring(svg) for svg in re.findall(r"<svg .*?</svg>", html, re.S)]


def interval(svg):
    """x of 0, the interval's ends, the estimate, and the dashed lines by label."""
    zero = float(svg.find("line[@class='viz-zero']").get("x1"))
    group = svg.find("g")
    line, dot = group.find("line"), group.find("circle")
    refs = svg.findall("line[@class='viz-ref']")
    labels = [t.text for t in svg.findall("text") if t.get("class") == "viz-label viz-small"]
    return {
        "zero": zero,
        "low": float(line.get("x1")),
        "high": float(line.get("x2")),
        "estimate": float(dot.get("cx")),
        "refs": dict(zip(labels, (float(r.get("x1")) for r in refs), strict=False)),
        "css": group.get("class"),
    }


@pytest.mark.parametrize(
    ("low", "high"), [(-0.0205, 0.0251), (0.0041, 0.0181), (-40.0, 260.0), (0.2, 0.21)]
)
def test_ticks_are_round_and_cover_the_range(low, high):
    ticks = nice_ticks(low, high)
    step = ticks[1] - ticks[0]

    assert ticks[0] <= low and ticks[-1] >= high
    assert 3 <= len(ticks) <= 7
    assert all(t2 - t1 == pytest.approx(step) for t1, t2 in zip(ticks, ticks[1:], strict=False))
    mantissa = step / 10 ** math.floor(math.log10(step))
    assert any(mantissa == pytest.approx(m) for m in (1, 2, 2.5, 5))


def test_ticks_need_a_range():
    with pytest.raises(ValueError):
        nice_ticks(1.0, 1.0)


def test_the_primary_interval_sits_where_its_numbers_say(tmp_path, spec_data):
    result, spec, _ = run(tmp_path, spec_data)

    figures = svgs(charts(result, spec, "en"))
    progress, primary_groups, primary = figures[0], figures[1], interval(figures[2])

    # 95% CI +0.41 pp to +1.81 pp: right of 0, with the planned effect (+1.00 pp) inside.
    assert primary["zero"] < primary["low"] < primary["estimate"] < primary["high"]
    assert primary["refs"]["−MDE"] < primary["zero"] < primary["low"]
    assert primary["low"] < primary["refs"]["+MDE"] < primary["high"]
    assert primary["css"] == "viz-ci"
    # Control 10.00% and treatment 11.11%: the treatment bar is the longer one.
    bars = [p.get("d") for p in primary_groups.findall("path")]
    ends = [max(float(x) for x in re.findall(r"H([\d.]+)", d)) for d in bars]
    assert ends[0] < ends[1]
    assert "100% (14,800 / 14,749)" in ET.tostring(progress, encoding="unicode")


def test_a_guardrail_margin_is_drawn_on_the_harmful_side(tmp_path, spec_data):
    result, spec, _ = run(tmp_path, with_margin(spec_data, 0.005))

    guardrail = interval(svgs(charts(result, spec, "en"))[4])

    # had_error should decrease: the margin (+0.50 pp) is right of the interval's end.
    assert guardrail["zero"] < guardrail["high"] < guardrail["refs"]["Acceptable worsening"]


def test_a_relative_margin_uses_the_relative_interval(tmp_path, spec_data):
    result, spec, _ = run(tmp_path, with_margin(spec_data, 0.2, "relative"))

    html = charts(result, spec, "en")
    guardrail = interval(svgs(html)[4])

    assert "Relative change and 95% confidence interval" in html
    # +28.2% reaches past +20%: not shown inside, as the decision says (HOLD).
    assert guardrail["refs"]["Acceptable worsening"] < guardrail["high"]
    assert result.decision.code == "HOLD"


def test_interim_charts_say_they_are_for_reference(tmp_path, spec_data):
    interim, spec, _ = run(tmp_path, spec_data, INTERIM)
    final, _, _ = run(tmp_path, spec_data)

    assert charts(interim, spec, "en").count("For reference, not a basis for decisions") == 3
    assert "For reference" not in charts(final, spec, "en")
    assert "61% (9,000 / 14,749)" in charts(interim, spec, "en")


def test_an_untestable_metric_is_drawn_in_gray(tmp_path, spec_data):
    result, spec, _ = run(tmp_path, spec_data, {"A": (14800, 1480, 3), "B": (14760, 1640, 4)})

    assert interval(svgs(charts(result, spec, "en"))[4])["css"] == "viz-ci viz-untested"


def test_no_charts_when_nothing_was_computed(tmp_path, spec_data):
    result, spec, report = run(tmp_path, spec_data, extra_rows=["A000001,B,0,0"])

    assert charts(result, spec, "en") == ""
    assert 'class="viz-root"' not in fragment(result, spec, report)


def test_text_is_escaped_and_long_names_are_cut(tmp_path, spec_data):
    result, spec, _ = run(tmp_path, spec_data)
    odd = "<b>&control_group_name"
    metrics = [
        m.model_copy(update={"control": m.control.model_copy(update={"variant": odd})})
        for m in result.metrics
    ]

    html = charts(result.model_copy(update={"metrics": metrics}), spec, "en")

    assert "<b>" not in html and "&lt;b&gt;&amp;control" in html
    assert "Control &lt;b&gt;&amp;c…" in html  # 13 characters and "…"; the rest in <title>
    for svg in re.findall(r"<svg .*?</svg>", html, re.S):
        ET.fromstring(svg)  # still well-formed


def test_the_document_is_one_file_with_the_charts_under_the_results(tmp_path, spec_data):
    result, spec, report = run(tmp_path, spec_data)

    page = document(result, spec, report)

    assert page.startswith('<!doctype html>\n<html lang="en">')
    assert '<meta charset="utf-8">' in page
    assert "<title>Analysis report: Signup button redesign</title>" in page
    # One script, written into the file (D-66); nothing is loaded from anywhere. The only
    # links are the contents' anchors within the page (D-73).
    assert page.count("<script") == 1 and " src=" not in page and "<link" not in page
    assert re.findall(r' href="([^#][^"]*)"', page) == []
    assert "http://" not in page and "https://" not in page
    assert page.index(">Results</h2>") < page.index('class="viz-root"')
    assert page.index('class="viz-root"') < page.index("<h3>Primary metric</h3>")
    assert "prefers-color-scheme:dark" in page
    assert page.count('<svg class="viz-svg"') == 5  # progress, two per metric (signup, had_error)


def test_the_page_is_made_for_paper_and_says_the_same(tmp_path, spec_data):
    # §10.2.1: only where words may break changes, and the screen's part is left alone.
    result, spec, report = run(tmp_path, spec_data)
    page, screen = document(result, spec, report), fragment(result, spec, report)

    assert "<code>had_<wbr>error</code>" in page and "<wbr>" not in screen
    assert report_html.NO_HEADINGS in screen and report_html.NO_HEADINGS not in page
    assert "@media print" in page and "@media print" not in screen
    cells = [
        [re.sub(r"<[^>]+>", "", c) for c in re.findall(r"<td>(.*?)</td>", html, re.S)]
        for html in (page, screen)
    ]
    assert cells[0] == cells[1] != []


def test_a_korean_report_labels_its_charts_in_korean(tmp_path, spec_data_ko):
    result, spec, report = run(tmp_path, spec_data_ko)

    page = document(result, spec, report)

    assert '<html lang="ko">' in page
    assert "계획 표본 대비" in page and "그룹별 값" in page and "차이와 95% 신뢰구간" in page
    assert "대조군 A" in page and "처리군 B" in page


def test_analyze_writes_report_html_and_keeps_it_in_the_history(tmp_path, spec_data):
    folder = tmp_path / "experiment"
    folder.mkdir()
    spec_path = folder / "spec.json"
    spec_path.write_text(designed_spec(spec_data).model_dump_json(indent=2), encoding="utf-8")
    data = results_csv(tmp_path / "results.csv", SCENARIO_B)

    result = CliRunner().invoke(
        app,
        ["analyze", str(data), "--spec", str(spec_path), "--no-llm"],
        input="y\ny\ny\ny\n",
        env={"COLUMNS": "2000"},  # the line names three paths: no wrap, however long they are
    )

    assert result.exit_code == 0, result.output
    page = (folder / "report.html").read_text(encoding="utf-8")
    assert 'class="viz-root"' in page
    [kept] = (folder / "analyses").iterdir()
    assert (kept / "report.html").read_text(encoding="utf-8") == page
    assert "report.html (the report with charts, opens in a browser)" in result.output


def test_the_screen_shows_the_saved_report_with_charts(tmp_path, spec_data):
    result, spec, report = run(tmp_path, spec_data)
    spec_path = tmp_path / "spec.json"
    (tmp_path / "report.md").write_text(report, encoding="utf-8")

    assert cli_ui_analysis.saved_report(spec_path, spec).count("<svg") == 0  # no analysis.json
    (tmp_path / "analysis.json").write_text(result.model_dump_json(), encoding="utf-8")
    assert cli_ui_analysis.saved_report(spec_path, spec).count('<svg class="viz-svg"') == 5
    (tmp_path / "analysis.json").write_text("{broken", encoding="utf-8")
    shown = cli_ui_analysis.saved_report(spec_path, spec)
    assert "<h2>Results</h2>" in shown and "<svg" not in shown
    (tmp_path / "report.md").unlink()
    assert cli_ui_analysis.saved_report(spec_path, spec) == ""


def test_the_history_copy_is_optional(tmp_path, spec_data):
    from experiment_copilot import history

    result, _, report = run(tmp_path, spec_data)
    spec_path = tmp_path / "spec.json"

    kept = history.save(result.model_copy(update={"history": AnalysisHistory()}), report, spec_path)

    assert sorted(p.name for p in kept.iterdir()) == ["analysis.json", "report.md"]


def _colors(css: str, prefix: str) -> dict[str, str]:
    found = re.findall(rf"--{prefix}(good|neutral|warn|bad|accent):\s*(#[0-9a-f]{{6}})", css)
    return dict(found)


def test_the_screen_and_the_report_use_the_same_status_colors():
    # D-74: the local screen and the report mark good, neutral, warn and bad (and links and
    # focus) with one set of colors, in the light and in the dark scheme.
    screen = (Path(report_html.__file__).parent / "web" / "style.css").read_text(encoding="utf-8")
    dark = "@media (prefers-color-scheme:dark)"
    screen_light, screen_dark = screen.split("@media (prefers-color-scheme: dark)", 1)
    report_light, report_dark = report_html.REPORT_STYLE.split(dark, 1)
    page_light, page_dark = report_html.PAGE_STYLE.split(dark, 1)

    for screen_part, report_part, page_part in [
        (screen_light, report_light, page_light),
        (screen_dark, report_dark, page_dark),
    ]:
        shown = _colors(screen_part, "")
        status = {k: shown[k] for k in ("good", "neutral", "warn", "bad")}
        assert status == _colors(report_part, "rp-")
        assert shown["accent"] == _colors(page_part, "")["accent"]
