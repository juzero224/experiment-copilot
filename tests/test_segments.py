"""Segment analysis (docs/IMPLEMENTATION_PLAN.md §6.10, §9.5, §10.2.5, D-69): the design's
segments, the columns looked at after the results, scenarios S28-S30, the invariance of
every judgment, and how the section is shown."""

import copy
import json
from datetime import timedelta

import pytest
from csvdata import ANALYZED_AT, designed_spec, results_csv
from test_analysis_abn import YES, with_c

from experiment_copilot import config, history, report_html
from experiment_copilot.agent.interpret import payload
from experiment_copilot.agent.tools import execute
from experiment_copilot.analysis import analyze
from experiment_copilot.analysis_report import render_report
from experiment_copilot.data import check_quality, load_csv, needed_columns
from experiment_copilot.design_report import render_design


def with_segments(spec_data, *columns) -> dict:
    data = copy.deepcopy(spec_data)
    data["segments"] = [{"column": c, "description": f"by {c}"} for c in columns]
    return data


def csv(path, groups, extra: dict | None = None):
    """One row per user; `extra` maps a column name to a function of (variant, i, signed up)."""
    extra = extra or {}
    lines = [",".join(["user_id", "variant", "signup", "had_error", *extra])]
    for key, (users, signups, errors) in groups.items():
        for i in range(users):
            cells = [f"{key}{i:06d}", key, str(int(i < signups)), str(int(i < errors))]
            cells += [str(f(key, i, i < signups)) for f in extra.values()]
            lines.append(",".join(cells))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def run(spec, path, earlier=None):
    loaded = load_csv(path, columns=needed_columns(spec), extra_columns=config.SEGMENT_MAX_POSTHOC)
    return analyze(spec, loaded, check_quality(loaded, spec), YES, ANALYZED_AT, earlier)


def judged(result):
    """Everything the decision depends on, and the decision."""
    return (result.metrics, result.validity, result.decision, result.decisions, result.srm)


GROUPS = {"A": (15000, 1500, 150), "B": (15000, 1800, 150)}


def platform(key, i, signed_up):
    # Treatment signups all fall on ios: the effect is on ios alone.
    if key == "A":
        return "ios" if i % 2 == 0 else "android"
    return (
        "ios" if signed_up and i < 1800 and i % 3 != 2 or (not signed_up and i % 2) else "android"
    )


# --- S28: a registered segment ------------------------------------------------------------


def test_s28_a_registered_segment_shows_where_the_effect_is(tmp_path, spec_data):
    spec = designed_spec(with_segments(spec_data, "platform"))
    plain = run(designed_spec(spec_data), csv(tmp_path / "plain.csv", GROUPS))

    result = run(spec, csv(tmp_path / "r.csv", GROUPS, {"platform": platform}))

    assert judged(result) == judged(plain)  # segments never change a judgment
    found = result.segments
    assert found.metric == "signup"
    column = found.columns[0]
    assert (column.column, column.registered, column.problem) == ("platform", True, None)
    assert column.values == ["ios", "android"]
    assert column.alpha == pytest.approx(0.025)
    assert [(s.value, s.result.alpha) for s in column.results] == [
        ("ios", 0.025),
        ("android", 0.025),
    ]
    assert sum(s.result.control.users for s in column.results) == 15000
    het = column.heterogeneity[0]
    assert het.treatment == "B" and het.df == 1 and het.p_value < 0.05
    assert found.posthoc_seen == []


# --- S29: columns looked at after the results ---------------------------------------------


def test_s29_other_columns_are_looked_at_after_the_results(tmp_path, spec_data):
    spec = designed_spec(spec_data)
    extra = {
        "browser": lambda k, i, s: "chrome" if i % 3 else "safari",
        "new_user": lambda k, i, s: "yes" if i % 4 == 0 else "no",
    }
    earlier_spec_path = tmp_path / "exp" / "spec.json"
    earlier_spec_path.parent.mkdir()
    old = run(
        spec, csv(tmp_path / "old.csv", GROUPS, {"region": lambda k, i, s: "kr" if i % 2 else "us"})
    )
    history.save(
        old.model_copy(update={"analyzed_at": ANALYZED_AT - timedelta(days=3)}),
        "",
        earlier_spec_path,
    )
    path = csv(tmp_path / "new.csv", GROUPS, extra)
    loaded = load_csv(path, columns=needed_columns(spec), extra_columns=config.SEGMENT_MAX_POSTHOC)
    earlier = history.earlier(earlier_spec_path, spec, loaded.info.sha256)

    result = analyze(spec, loaded, check_quality(loaded, spec), YES, ANALYZED_AT, earlier)

    assert [(c.column, c.registered) for c in result.segments.columns] == [
        ("browser", False),
        ("new_user", False),
    ]
    assert earlier.posthoc == ["region"]
    assert result.segments.posthoc_seen == ["region", "browser", "new_user"]
    report = render_report(result, spec, spec_path="spec.json", command="x")
    assert "### `browser` (looked at after the results, so a difference may be chance)" in report
    assert "so far: `region`, `browser`, `new_user`. A difference found by trying" in report


def test_only_the_first_other_columns_are_read(tmp_path, spec_data, monkeypatch):
    monkeypatch.setattr(config, "SEGMENT_MAX_POSTHOC", 2)
    spec = designed_spec(spec_data)
    extra = {f"c{n}": (lambda k, i, s, n=n: "x" if (i + n) % 2 else "y") for n in range(4)}
    path = csv(tmp_path / "r.csv", GROUPS, extra)

    loaded = load_csv(path, columns=needed_columns(spec), extra_columns=2)
    result = analyze(spec, loaded, check_quality(loaded, spec), YES, ANALYZED_AT)

    assert list(loaded.frame.columns) == ["user_id", "variant", "signup", "had_error", "c0", "c1"]
    assert loaded.header[-4:] == ("c0", "c1", "c2", "c3")
    assert [c.column for c in result.segments.columns] == ["c0", "c1"]
    assert result.segments.not_read == ["c2", "c3"]


# --- S30: columns that cannot be segments --------------------------------------------------


def test_s30_problem_columns_are_not_analyzed_and_nothing_else_changes(tmp_path, spec_data):
    spec = designed_spec(with_segments(spec_data, "platform", "missing"))
    extra = {
        "platform": lambda k, i, s: "" if i == 5 else ("ios" if i % 2 else "android"),
        "visitor_no": lambda k, i, s: i,  # an id: far too many values
        "country": lambda k, i, s: "KR",  # one value
    }
    plain = run(designed_spec(spec_data), csv(tmp_path / "plain.csv", GROUPS))

    result = run(spec, csv(tmp_path / "r.csv", GROUPS, extra))

    assert judged(result) == judged(plain)
    problems = {c.column: c.problem for c in result.segments.columns}
    assert problems["platform"].startswith("2 rows have no value in this column.")
    assert problems["missing"] == "The results CSV has no column `missing`."
    assert problems["visitor_no"].startswith("It has 15,000 values, more than 10")
    assert problems["country"] == "Every row has the same value, so there is nothing to compare."
    assert all(not c.results for c in result.segments.columns)


# --- invariance (§9.5) ---------------------------------------------------------------------


SCENARIOS = {
    "improvement": {"A": (15000, 1500, 150), "B": (15000, 1800, 150)},
    "no_effect": {"A": (15000, 1500, 150), "B": (15000, 1510, 150)},
    "harm": {"A": (15000, 1500, 150), "B": (15000, 1800, 400)},
    "short": {"A": (5000, 500, 50), "B": (5000, 600, 50)},
    "srm": {"A": (16000, 1600, 160), "B": (14000, 1700, 140)},
}


@pytest.mark.parametrize("name", SCENARIOS)
@pytest.mark.parametrize("several", [False, True])
def test_segments_never_change_a_judgment(tmp_path, spec_data, name, several):
    groups = dict(SCENARIOS[name])
    data = with_c(spec_data) if several else spec_data
    if several:
        groups["C"] = groups["A"]
    extra = {
        "platform": lambda k, i, s: "ios" if (i * 7 + len(k)) % 3 else "android",
        "plan": lambda k, i, s: ("free", "pro", "team")[i % 3],
        "note": lambda k, i, s: "" if i % 11 == 0 else "ok",  # blanks: not analyzed
    }
    plain = run(designed_spec(data), csv(tmp_path / "plain.csv", groups))

    result = run(
        designed_spec(with_segments(data, "platform")), csv(tmp_path / "r.csv", groups, extra)
    )

    assert judged(result) == judged(plain)
    assert {c.column for c in result.segments.columns} == {"platform", "plan", "note"}
    if several:
        het = result.segments.columns[0].heterogeneity
        assert [h.treatment for h in het] == ["B", "C"]
        assert result.segments.columns[1].alpha == pytest.approx(0.025 / 3)


def test_totals_and_failed_checks_have_no_segments(tmp_path, spec_data):
    spec = designed_spec(with_segments(spec_data, "platform"))
    bad = csv(tmp_path / "bad.csv", GROUPS, {"platform": lambda k, i, s: "ios"})
    text = bad.read_text(encoding="utf-8") + "A000001,B,0,0,ios\n"  # cross-assigned
    bad.write_text(text, encoding="utf-8")

    assert run(spec, bad).segments is None


# --- design ------------------------------------------------------------------------------


@pytest.mark.parametrize("columns", [("signup",), ("variant",), ("platform", "platform")])
def test_a_segment_must_be_another_column_registered_once(spec_data, columns):
    spec = designed_spec(with_segments(spec_data, *columns))

    assert any(i.code == "D033" and i.severity == "error" for i in spec.validation)


def test_registered_segments_are_in_the_design_and_read(spec_data):
    spec = designed_spec(with_segments(spec_data, "platform"))

    design = render_design(spec)

    assert "## Segments (exploratory)" in design
    assert "| `platform` | by platform |" in design
    assert "| D034 | info |" in design
    assert "platform" in needed_columns(spec)
    assert "## Segments" not in render_design(designed_spec(spec_data))


def test_the_design_agent_records_segments_with_the_users_words(spec_data):
    from experiment_copilot.models import ExperimentSpec

    spec = ExperimentSpec.model_validate(spec_data)
    messages = ["플랫폼(ios, android)별로도 보고 싶어요"]
    segments = [{"column": "platform", "description": "앱 플랫폼"}]

    outcome = execute(spec, "update_experiment", json.dumps({"segments": segments}), messages)

    assert outcome.spec.segments[0].column == "platform"
    assert "segments" in outcome.result["applied"]
    unsaid = [{"column": "platform", "description": "상위 3개 플랫폼"}]
    rejected = execute(spec, "update_experiment", json.dumps({"segments": unsaid}), messages)
    assert rejected.result["rejected"][0]["field"] == "segments"


# --- display -------------------------------------------------------------------------------


def test_the_section_follows_the_decision_and_is_left_out_of_the_llm(tmp_path, spec_data):
    spec = designed_spec(with_segments(spec_data, "platform"))
    result = run(spec, csv(tmp_path / "r.csv", GROUPS, {"platform": platform}))

    report = render_report(result, spec, spec_path="spec.json", command="x")
    page = report_html.document(result, spec, report)

    order = [
        report.index("## Decision guidance"),
        report.index("## Segment analysis (exploratory, not used for the decision)"),
        report.index("## Method and assumptions"),
    ]
    assert order == sorted(order)
    assert "### `platform` (registered in the design)" in report
    assert "2 segments, each compared at 0.05 / 2 = 0.025 (Bonferroni) with 97.5%" in report
    assert "| Segment | Control | Treatment | Difference (CI) | p-value | Result |" in report
    assert "The effect differs between these segments (Cochran's Q =" in report
    assert "- Segments: each value's interval" in report
    assert "platform · registered in the design" in page
    assert page.index("Segment analysis (exploratory") < page.index("platform · registered")
    assert "segments" not in json.dumps(payload(result, spec))


def test_a_korean_report_writes_the_section_in_korean(tmp_path, spec_data_ko):
    spec = designed_spec(with_segments(spec_data_ko, "platform"))
    result = run(spec, csv(tmp_path / "r.csv", GROUPS, {"platform": platform}))

    report = render_report(result, spec, spec_path="spec.json", command="x")

    assert "## 세그먼트 분석 (탐색적, 판단에 쓰지 않음)" in report
    assert "### `platform` (설계에 등록)" in report
    assert "세그먼트 2개를 각각 0.05 / 2 = 0.025(Bonferroni)로 비교하고 97.5% 신뢰구간" in report


def test_several_treatments_get_a_variant_column_and_one_test_each(tmp_path, spec_data):
    spec = designed_spec(with_segments(with_c(spec_data), "platform"))
    groups = {**GROUPS, "C": GROUPS["A"]}
    result = run(spec, csv(tmp_path / "r.csv", groups, {"platform": platform}))

    report = render_report(result, spec, spec_path="spec.json", command="x")

    column = result.segments.columns[0]
    assert column.alpha == pytest.approx(0.0125)  # 0.05 / 2 treatments / 2 segments
    assert "| Segment | Variant | Control | Treatment |" in report
    assert "`B`: The effect differs between these segments" in report
    lines = report.splitlines()
    assert any(line.startswith("`C`: ") and "these segments" in line for line in lines)


def test_without_segments_the_report_is_as_before(tmp_path, spec_data):
    result = run(designed_spec(spec_data), results_csv(tmp_path / "r.csv", GROUPS))

    report = render_report(result, designed_spec(spec_data), spec_path="spec.json", command="x")

    assert result.segments is None and "Segment" not in report
