"""The "Looking at the data" section of report.html and its script
(docs/IMPLEMENTATION_PLAN.md §10.2.2, §10.2.3, D-66).

The charts are checked as geometry and text: every bar, line, band and hover column is
where the computed numbers say, the tables hold the same numbers, the reference notes are
there, and text is escaped. The script is checked as a file: it is the one script of the
page, makes no request and keeps nothing.
"""

import copy
import re
import xml.etree.ElementTree as ET

import pytest
from csvdata import SCENARIO_B, designed_spec, results_csv
from test_analysis_numeric import CLICKS, REVENUE, numeric_spec
from test_exploration import day, rows_csv, run

from experiment_copilot import cli_ui, report_html, report_trend
from experiment_copilot.analysis_report import render_report
from experiment_copilot.report import number
from experiment_copilot.report_explore import section
from experiment_copilot.report_html import document, fragment

WEB = report_html.SCRIPT.parent


def page_of(result, spec):
    report = render_report(result, spec, spec_path="spec.json", command="expcopilot analyze")
    return fragment(result, spec, report)


def explore_html(page: str) -> str:
    start = page.index('<section class="viz-explore">')
    return page[start : page.index("</section>", start)]


def figures(html: str) -> list[str]:
    return re.findall(r"<figure .*?</figure>", html, re.S)


def svgs(html: str) -> list[ET.Element]:
    """The charts; the conclusion card's decorative mark (aria-hidden, D-73) is not one."""
    found = [ET.fromstring(s) for s in re.findall(r"<svg .*?</svg>", html, re.S)]
    return [svg for svg in found if svg.get("aria-hidden") != "true"]


@pytest.fixture
def numeric(tmp_path, spec_data):
    spec = numeric_spec(spec_data, REVENUE, CLICKS)
    return run(spec, rows_csv(tmp_path / "rows.csv")), spec


def test_the_section_comes_with_the_exploratory_parts_before_the_method(numeric):
    """After the results and the validity, before the method (D-73)."""
    result, spec = numeric

    page = page_of(result, spec)

    explore = page.index('<section class="viz-explore">')
    assert page.index('class="viz-root"') < explore  # the results charts come first
    assert page.index(">Experiment validity</h2>") < explore
    assert explore < page.index(">Method and assumptions</h2>")
    assert ">Looking at the data (for reference, not used for decisions)</h2>" in page
    assert "none of it is sent to the AI" in page


def test_distributions_draw_every_bin_as_its_share(numeric):
    result, spec = numeric
    revenue = result.exploration.distributions[0]

    html = explore_html(page_of(result, spec))
    figure = figures(html)[0]
    [svg] = svgs(figure)

    assert 'data-metric="revenue"' in figure
    bars = [p for p in svg.iter("path")]
    # Both groups: one bar per bin, and the top bin when some value reaches it.
    per_group = len(revenue.edges) - 1 + (1 if any(revenue.above.values()) else 0)
    assert len(bars) == 2 * per_group
    tips = [p.find("title").text for p in bars]
    a_shares = [n / revenue.quantiles["A"].n for n in revenue.counts["A"]]
    assert tips[0].startswith("Control A: 0 – ")
    assert tips[0].endswith(f": {a_shares[0]:.1%} ({revenue.counts['A'][0]:,})")
    heights = [_height(p.get("d")) for p in bars[: len(a_shares)]]
    tallest = max(range(len(a_shares)), key=a_shares.__getitem__)
    assert max(range(len(heights)), key=heights.__getitem__) == tallest
    assert f"{revenue.edges[-1]:,.6g} or more" in figure


def _height(d: str) -> float:
    """A bar's height from its path: the baseline is the first point, the top the highest."""
    pairs = [(float(x), float(y)) for x, y in re.findall(r"(-?[\d.]+),(-?[\d.]+)", d)]
    return pairs[0][1] - min(y for _, y in pairs)


def test_the_quantile_table_holds_the_computed_numbers(numeric):
    result, spec = numeric
    revenue = result.exploration.distributions[0]

    figure = figures(explore_html(page_of(result, spec)))[0]

    table = figure[figure.index("<table") :]
    assert "<th>Median</th>" in table and "<th>p99</th>" in table
    p75 = revenue.quantiles["B"].values["p75"]
    assert f"<td>{number(p75)}</td>" in table
    assert f"<td>{revenue.quantiles['A'].zero_share:.1%}</td>" in table


def test_ratio_metrics_show_numerator_and_denominator(numeric):
    result, spec = numeric

    html = explore_html(page_of(result, spec))

    assert "clicks_per_session · Numerator (<code>clicks</code>)" in html
    assert "clicks_per_session · Denominator (<code>sessions</code>)" in html


def test_the_trend_has_one_hover_column_and_one_table_row_a_day(numeric):
    result, spec = numeric
    trend = result.exploration.trend

    html = explore_html(page_of(result, spec))
    assignment = next(f for f in figures(html) if "Assignment" in f)

    assert "data-metric" not in assignment.split(">")[0]  # always shown
    arrivals, share = svgs(assignment)
    for svg in (arrivals, share):
        hits = [r for r in svg.iter("rect") if r.get("class") == "viz-hit"]
        assert len(hits) == len(trend.days)
        assert hits[0].find("title").text.startswith("2026-11-01: Control A ")
    assert len(arrivals.findall("polyline")) == 2
    assert "Planned 50%" in ET.tostring(share, encoding="unicode")
    rows = re.findall(r"<tr><td>2026-11-\d\d</td>", assignment)
    assert len(rows) == len(trend.days)


def test_each_metric_has_its_values_and_the_interval_band(numeric):
    result, spec = numeric

    html = explore_html(page_of(result, spec))
    signup = next(f for f in figures(html) if 'data-metric="signup"' in f and "so far" in f)
    values, difference = svgs(signup)

    assert "Each day shows the units assigned by that day" in signup
    assert "Difference so far and 95% confidence interval" in signup
    assert "The daily intervals are not a basis for decisions." in signup
    assert len(values.findall("polyline")) == 2
    assert difference.findall("polygon"), "the interval is drawn as a band"
    assert "+MDE" in ET.tostring(difference, encoding="unicode")
    last = result.exploration.trend.metrics[0].points[-1]
    final = result.metrics[0]
    assert last.abs_ci == final.abs_ci
    tips = [r.find("title").text for r in difference.iter("rect")]
    assert tips[-1].startswith(f"{result.exploration.trend.days[-1]}: +")


def test_a_relative_margin_puts_the_trend_on_the_relative_axis(tmp_path, spec_data):
    data = copy.deepcopy(spec_data)
    data["inputs"]["guardrails"] = {
        "had_error": {
            "margin": {"value": 0.2, "source": "user", "evidence": "x"},
            "margin_type": {"value": "relative", "source": "user", "evidence": "x"},
        }
    }
    spec = designed_spec(data)
    result = run(spec, rows_csv(tmp_path / "rows.csv", per_day=400))

    html = explore_html(page_of(result, spec))
    had_error = next(f for f in figures(html) if 'data-metric="had_error"' in f)

    assert report_trend.RELATIVE_TITLE.format(level="95%") in had_error
    assert "Acceptable worsening" in had_error


def test_a_time_column_that_cannot_be_used_says_why(tmp_path, spec_data):
    spec = designed_spec(spec_data)
    path = rows_csv(tmp_path / "rows.csv", time=lambda d, i, v: "<b>x</b>" if i == 0 else day(d, i))

    html = explore_html(page_of(run(spec, path), spec))

    assert "<h3>Over time</h3>" in html and "Assignment" not in html
    assert "&#x27;&lt;b&gt;x&lt;/b&gt;&#x27;" in html and "<b>x</b>" not in html


def test_no_section_without_anything_to_show(tmp_path, spec_data):
    spec = designed_spec(spec_data)
    result = run(spec, results_csv(tmp_path / "r.csv", SCENARIO_B))

    assert section(result, spec, "en") == ("", "")
    assert "viz-explore" not in page_of(result, spec)


def test_a_korean_report_labels_the_section_in_korean(tmp_path, spec_data_ko):
    spec = designed_spec(spec_data_ko)
    result = run(spec, rows_csv(tmp_path / "rows.csv"))

    page = page_of(result, spec)

    assert ">데이터 살펴보기 (참고용, 판단에 쓰지 않음)</h2>" in page
    assert "날짜별 구간은 판단 근거가 아닙니다." in page and "누적 처리군 비율" in page
    assert 'data-all="모든 지표"' in page and 'data-label="차트 보기"' in page


def test_every_svg_is_well_formed(numeric):
    result, spec = numeric

    for svg in svgs(page_of(result, spec)):
        assert svg.get("role") == "img" and svg.get("aria-label")


# --- the script -----------------------------------------------------------------------


def test_the_page_carries_the_script_once_and_runs_it(numeric):
    result, spec = numeric
    report = render_report(result, spec, spec_path="spec.json", command="expcopilot analyze")

    page = document(result, spec, report)

    [script] = re.findall(r"<script>(.*?)</script>", page, re.S)
    assert script.strip().startswith((WEB / "report.js").read_text(encoding="utf-8").strip()[:80])
    assert "expcopilotReport(document.querySelector('main'));" in script
    assert page.index("</main>") < page.index("<script>")


def test_the_script_makes_no_request_and_keeps_nothing():
    code = (WEB / "report.js").read_text(encoding="utf-8")

    for word in (
        "fetch(",
        "XMLHttpRequest",
        "eval(",
        "Function(",
        "localStorage",
        "sessionStorage",
        "indexedDB",
        "cookie",
        "http",
        "import(",
    ):
        assert word not in code, word
    assert "</script" not in code.lower()


def test_a_script_that_would_close_its_element_is_refused(tmp_path, monkeypatch):
    bad = tmp_path / "report.js"
    bad.write_text('var s = "</SCRIPT>";\n', encoding="utf-8")
    monkeypatch.setattr(report_html, "SCRIPT", bad)

    with pytest.raises(ValueError):
        report_html.script()


def test_the_screen_loads_the_same_script_before_its_own():
    index = (WEB / "index.html").read_text(encoding="utf-8")

    assert cli_ui.STATIC["report.js"].startswith("text/javascript")
    assert index.index('src="/static/report.js"') < index.index('src="/static/app.js"')
    assert "window.expcopilotReport?.(doc)" in (WEB / "app.js").read_text(encoding="utf-8")
    assert "window.expcopilotReport?.(report)" in (WEB / "analysis.js").read_text(encoding="utf-8")
