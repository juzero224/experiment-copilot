"""Continuous and ratio metrics in the analysis (docs/IMPLEMENTATION_PLAN.md §6.5.1-§6.5.3,
§8.3, D-56, D-58): data checks, the comparison by metric type, totals, and the report.

The primary metric stays the 0/1 signup metric here; a continuous or ratio primary needs
the design inputs of §6.2.1 and is tested with the design (CM-3).
"""

import numpy as np
import pytest
from csvdata import ANALYZED_AT, SCENARIO_B, designed_spec

from experiment_copilot import analysis_report
from experiment_copilot.analysis import analyze
from experiment_copilot.data import check_quality, load_csv, metric_groups

YES = {f"U0{i}": "yes" for i in range(1, 5)}
REVENUE = {
    "name": "revenue",
    "role": "guardrail",
    "type": "continuous",
    "definition": "Revenue per visitor",
    "desired_direction": "increase",
    "data_source": "orders table",
}
CLICKS = {
    "name": "clicks_per_session",
    "role": "secondary",
    "type": "ratio",
    "definition": "Clicks per session",
    "desired_direction": "increase",
    "column": "clicks",
    "denominator_column": "sessions",
    "data_source": "event log",
}
HEADER = "user_id,variant,signup,had_error,revenue,clicks,sessions"


def numeric_spec(spec_data, *extra):
    return designed_spec(spec_data, metrics=[*spec_data["metrics"], *extra])


def write_rows(path, revenue_mean=None, skewed=False, extra_rows=(), seed=3):
    """Scenario B's 0/1 metrics with a revenue, clicks and sessions column per user."""
    rng = np.random.default_rng(seed)
    lines = [HEADER]
    for variant, (users, signups, errors) in SCENARIO_B.items():
        mean = (revenue_mean or {}).get(variant, 50.0)
        if skewed:  # almost everyone 0, a handful of very large orders
            revenue = np.where(rng.random(users) < 0.0005, 500000.0, 0.0)
        else:
            revenue = rng.gamma(2.0, mean / 2.0, users)
        sessions = rng.poisson(3, users) + 1
        clicks = rng.binomial(sessions, 0.3 if variant == "A" else 0.32)
        lines += [
            f"{variant}{i:06d},{variant},{int(i < signups)},{int(i < errors)},"
            f"{revenue[i]:.2f},{clicks[i]},{sessions[i]}"
            for i in range(users)
        ]
    lines += list(extra_rows)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path


def run(spec, path, answers=YES):
    loaded = load_csv(path)
    return analyze(spec, loaded, check_quality(loaded, spec), answers, ANALYZED_AT)


def by_name(result, name):
    return next(m for m in result.metrics if m.metric == name)


def test_each_metric_is_compared_by_its_type(tmp_path, spec_data):
    spec = numeric_spec(spec_data, REVENUE, CLICKS)

    result = run(spec, write_rows(tmp_path / "results.csv"))

    signup, revenue, clicks = (
        by_name(result, n) for n in ("signup", "revenue", "clicks_per_session")
    )
    assert (signup.type, revenue.type, clicks.type) == ("binary", "continuous", "ratio")
    assert revenue.t is not None and revenue.df is not None and revenue.z is None
    assert clicks.z is not None and clicks.t is None
    assert revenue.control.conversions is None and revenue.control.sd > 0
    assert clicks.control.rate == pytest.approx(0.3, abs=0.01)
    assert clicks.outcome == "improvement"  # 0.30 → 0.32 over about 59,000 sessions
    assert result.decision.code == "LAUNCH_CANDIDATE"
    assert "Welch" in revenue.method and "delta-method" in clicks.method


def test_s15_a_revenue_guardrail_that_drops_blocks_launch(tmp_path, spec_data):
    spec = numeric_spec(spec_data, REVENUE)

    result = run(spec, write_rows(tmp_path / "results.csv", revenue_mean={"A": 50.0, "B": 45.0}))

    assert by_name(result, "revenue").outcome == "degradation"
    assert result.decision.code == "DO_NOT_LAUNCH"
    assert any("`revenue`" in reason for reason in result.decision.reasons)


def test_s16_too_skewed_a_guardrail_is_not_tested_and_flagged(tmp_path, spec_data):
    spec = numeric_spec(spec_data, REVENUE)

    result = run(spec, write_rows(tmp_path / "results.csv", skewed=True))

    revenue = by_name(result, "revenue")
    assert revenue.outcome == "not_testable"
    assert revenue.units_needed > 14760
    assert any("too few units for how skewed" in item for item in result.decision.before_launch)
    report_md = analysis_report.render_report(result, spec, spec_path="spec.json", command="x")
    assert f"these values need at least {revenue.units_needed:,} units per group" in report_md


@pytest.mark.parametrize(
    ("extra_row", "code", "words"),
    [
        ("Z000001,A,0,0,abc,1,2", "Q04", "Values that are not numbers: revenue: 'abc'"),
        ("Z000001,A,0,0,inf,1,2", "Q04", "revenue: 'inf'"),
        ("Z000001,A,0,0,,1,2", "Q02", "revenue 1"),
        ("Z000001,A,0,0,1.5,1,-2", "Q04", "Negative denominators in sessions"),
    ],
)
def test_numeric_values_are_checked(tmp_path, spec_data, extra_row, code, words):
    spec = numeric_spec(spec_data, REVENUE, CLICKS)
    loaded = load_csv(write_rows(tmp_path / "results.csv", extra_rows=[extra_row]))

    quality = check_quality(loaded, spec)

    assert code in quality.failures
    assert words in quality.failures[code]


def test_a_group_whose_denominators_add_up_to_zero_fails(tmp_path, spec_data):
    path = tmp_path / "results.csv"
    path.write_text(
        "user_id,variant,signup,had_error,clicks,sessions\n"
        "a1,A,1,0,0,0\na2,A,0,0,0,0\nb1,B,1,0,2,3\nb2,B,0,0,1,1\n",
        encoding="utf-8",
    )

    quality = check_quality(load_csv(path), numeric_spec(spec_data, CLICKS))

    assert "Denominators that add up to 0 in a group: sessions: A" in quality.failures["Q04"]


def test_the_data_check_wording_names_numbers_when_there_are_numeric_metrics(tmp_path, spec_data):
    spec = numeric_spec(spec_data, REVENUE)

    result = run(spec, write_rows(tmp_path / "results.csv"))

    q04 = next(c for c in result.validity.checks if c.code == "Q04")
    assert "numbers for the others" in q04.message


# --- totals (D-58) -----------------------------------------------------------------------


def totals_file(path, rows, header="variant,users,signup,had_error,revenue_mean,revenue_sd"):
    path.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8", newline="\n")
    return path


def test_totals_with_skewness_give_the_per_unit_statistics(tmp_path, spec_data):
    spec = numeric_spec(spec_data, REVENUE)
    per_unit = load_csv(write_rows(tmp_path / "results.csv"))
    _, groups = metric_groups(per_unit, spec, check_quality(per_unit, spec))
    rows = []
    for variant, (users, signups, errors) in SCENARIO_B.items():
        g = groups["revenue"][variant]
        rows.append(f"{variant},{users},{signups},{errors},{g.rate!r},{g.sd!r},{g.skewness!r}")
    totals = totals_file(
        tmp_path / "totals.csv",
        rows,
        "variant,users,signup,had_error,revenue_mean,revenue_sd,revenue_skew",
    )

    from_totals = run(spec, totals, YES | {"U05": "yes"})
    from_rows = run(spec, tmp_path / "results.csv")

    assert by_name(from_totals, "revenue").t == pytest.approx(by_name(from_rows, "revenue").t)
    assert by_name(from_totals, "revenue").p_value == pytest.approx(
        by_name(from_rows, "revenue").p_value
    )
    assert not any(c.code == "U06" for c in from_totals.validity.checks)


def test_totals_without_skewness_ask_u06(tmp_path, spec_data):
    spec = numeric_spec(spec_data, REVENUE)
    path = totals_file(
        tmp_path / "totals.csv",
        ["A,14800,1480,148,50.1,49.0", "B,14760,1640,151,50.3,51.2"],
    )
    loaded = load_csv(path)
    quality = check_quality(loaded, spec)

    unanswered = analyze(spec, loaded, quality, YES | {"U05": "yes"}, ANALYZED_AT)
    answered = analyze(spec, loaded, quality, YES | {"U05": "yes", "U06": "yes"}, ANALYZED_AT)

    assert quality.passed and quality.skew_unknown == ("revenue",)
    u06 = next(c for c in unanswered.validity.checks if c.code == "U06")
    assert u06.message.startswith("For revenue: before totaling")
    assert unanswered.validity.status == "incomplete"
    assert answered.validity.status == "valid"
    assert by_name(answered, "revenue").outcome == "not_significant"


@pytest.mark.parametrize(
    ("rows", "words"),
    [
        (["A,14800,1480,148,abc,49", "B,14760,1640,151,50,51"], "revenue_mean: 'abc'"),
        (["A,14800,1480,148,50,-1", "B,14760,1640,151,50,51"], "revenue_sd: '-1'"),
    ],
)
def test_totals_numbers_are_checked(tmp_path, spec_data, rows, words):
    quality = check_quality(
        load_csv(totals_file(tmp_path / "totals.csv", rows)), numeric_spec(spec_data, REVENUE)
    )

    assert words in quality.failures["Q04"]


def test_ratio_metrics_are_refused_as_totals(tmp_path, spec_data):
    path = totals_file(
        tmp_path / "totals.csv", ["A,100,10,1", "B,100,12,1"], "variant,users,signup,had_error"
    )

    quality = check_quality(load_csv(path), numeric_spec(spec_data, CLICKS))

    assert (
        "Ratio metrics need one row per unit, not totals: clicks_per_session."
        in (quality.failures["Q01"])
    )


# --- report ------------------------------------------------------------------------------


def test_the_report_shows_numbers_in_the_metric_units(tmp_path, spec_data):
    spec = numeric_spec(spec_data, REVENUE, CLICKS)
    result = run(spec, write_rows(tmp_path / "results.csv"))

    report_md = analysis_report.render_report(result, spec, spec_path="spec.json", command="x")

    revenue = by_name(result, "revenue")
    row = next(line for line in report_md.splitlines() if line.startswith("| `revenue` |"))
    assert f"(n = {revenue.control.users:,})" in row
    assert "%" not in row.split("|")[4]  # the difference is in the metric's units, not pp
    assert row.split("|")[4].strip().startswith(("+", "-"))
    clicks_row = next(
        line for line in report_md.splitlines() if line.startswith("| `clicks_per_session` |")
    )
    assert "0.3" in clicks_row
