"""A look at the data for report.html (docs/IMPLEMENTATION_PLAN.md §6.9, D-66).

Reference values for the bins, counts and quantiles; cross-checks against numpy and
pandas; each day of the trend against the same analysis run on the rows assigned by that
day; and the time column left out, never guessed at, when it cannot be read.
"""

import json
from datetime import date

import numpy as np
import pandas as pd
import pytest
from csvdata import ANALYZED_AT, SCENARIO_B, asked, designed_spec, results_csv, totals_csv
from test_analysis_numeric import CLICKS, REVENUE, numeric_spec

from experiment_copilot import config, exploration, text
from experiment_copilot.agent.interpret import payload
from experiment_copilot.analysis import COMPARE, analyze
from experiment_copilot.analysis_models import AnalysisResult
from experiment_copilot.data import check_quality, load_csv, metric_groups

YES = {f"U0{i}": "yes" for i in range(1, 5)}
HEADER = "user_id,variant,signup,had_error,revenue,clicks,sessions,assigned_at"
T = text.translator("en")


def day(d, i, variant=""):
    return f"2026-11-{1 + d:02d}"


def rows_csv(path, days=5, per_day=40, seed=7, time=day):
    """Rows per user over `days` days, with every metric type and an assigned_at column.
    `time(d, i, variant)` writes the i-th unit of day d."""
    rng = np.random.default_rng(seed)
    lines = [HEADER]
    for variant, rate in (("A", 0.10), ("B", 0.14)):
        for d in range(days):
            for i in range(per_day + (d % 2) * 7):  # uneven arrivals
                revenue = rng.gamma(2.0, 20.0) * (rng.random() < 0.4)
                sessions = int(rng.poisson(3)) + 1
                lines.append(
                    f"{variant}{d:02d}{i:04d},{variant},{int(rng.random() < rate)},"
                    f"{int(rng.random() < 0.05)},{revenue:.2f},"
                    f"{int(rng.binomial(sessions, 0.3))},{sessions},{time(d, i, variant)}"
                )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path


def run(spec, path, answers=YES):
    loaded = load_csv(path)
    quality = check_quality(loaded, spec)
    return analyze(spec, loaded, quality, asked(answers, spec, loaded, quality), ANALYZED_AT)


# --- bins, counts and quantiles (§6.9.1) -----------------------------------------------


@pytest.mark.parametrize(
    ("raw", "step"),
    [(0.15, 0.2), (0.3, 0.5), (1.0, 1.0), (2.4, 2.5), (7.0, 10.0), (0.012, 0.02), (4.9, 5.0)],
)
def test_steps_are_round(raw, step):
    assert exploration.nice_step(raw) == pytest.approx(step)


def test_bins_of_whole_numbers_reach_past_the_99th_percentile():
    values = np.arange(100, dtype=float)  # p99 = 98.01, step 98.01 / 20 → 5

    edges = exploration.bin_edges(values)

    assert edges == [float(x) for x in range(0, 105, 5)]
    assert exploration.bin_counts(values, edges) == ([5] * 20, 0)


def test_small_whole_numbers_get_bins_of_one():
    values = np.array([0, 0, 1, 1, 2, 3, 3, 3], dtype=float)  # p99 = 3: steps of 1, not 0.2

    edges = exploration.bin_edges(values)

    assert edges == [0.0, 1.0, 2.0, 3.0, 4.0]
    assert exploration.bin_counts(values, edges) == ([2, 2, 1, 3], 0)


def test_values_above_the_99th_percentile_share_the_top_bin():
    values = np.concatenate([np.linspace(0, 10, 990), [500.0] * 10])

    edges = exploration.bin_edges(values)
    counts, above = exploration.bin_counts(values, edges)

    assert edges[0] == 0 and edges[-1] > np.quantile(values, config.DIST_TAIL_QUANTILE)
    assert len(edges) - 1 <= config.DIST_BINS + 1
    assert above == 10 and sum(counts) == 990


def test_a_99th_percentile_at_the_minimum_falls_back_to_the_maximum():
    values = np.array([0.0] * 999 + [42.5])

    edges = exploration.bin_edges(values)

    assert edges[0] == 0 and edges[-1] > 42.5
    assert exploration.bin_counts(values, edges)[1] == 0


def test_one_value_everywhere_is_one_bin():
    assert exploration.bin_edges(np.array([5.0, 5.0, 5.0])) == [5.0, 6.0]
    assert exploration.bin_counts(np.array([5.0, 5.0, 5.0]), [5.0, 6.0]) == ([3], 0)


def test_edges_are_rounded_so_decimal_steps_stay_exact():
    values = np.array([0.3, 0.35, 0.41, 0.52, 0.66, 0.7])

    edges = exploration.bin_edges(values)

    assert edges[:3] == [0.3, 0.32, 0.34]  # not 0.30000000000000004


def test_counts_match_numpy_histogram():
    rng = np.random.default_rng(1)
    values = rng.lognormal(3, 1, 5000)
    edges = exploration.bin_edges(values)

    counts, above = exploration.bin_counts(values, edges)

    inside = values[values < edges[-1]]
    assert counts == np.histogram(inside, bins=edges)[0].tolist()
    assert above == int(np.sum(values >= edges[-1]))
    assert sum(counts) + above == values.size


def test_quantiles_reference_values():
    found = exploration.quantiles(np.array([0.0, 1.0, 2.0, 3.0, 4.0]))

    assert found.n == 5 and found.zero_share == 0.2
    assert (found.minimum, found.maximum) == (0.0, 4.0)
    assert found.values == pytest.approx(
        {"p10": 0.4, "p25": 1.0, "p50": 2.0, "p75": 3.0, "p90": 3.6, "p99": 3.96}
    )


def test_quantiles_match_pandas():
    values = np.random.default_rng(2).gamma(2.0, 3.0, 777)

    found = exploration.quantiles(values)

    for q in config.DIST_QUANTILES:
        expected = pd.Series(values).quantile(q)
        assert found.values[exploration.quantile_name(q)] == pytest.approx(expected, rel=1e-12)


def test_distributions_cover_continuous_values_and_ratio_parts(tmp_path, spec_data):
    spec = numeric_spec(spec_data, REVENUE, CLICKS)

    result = run(spec, rows_csv(tmp_path / "rows.csv"))

    found = [(d.metric, d.part, d.column) for d in result.exploration.distributions]
    assert found == [
        ("revenue", "value", "revenue"),
        ("clicks_per_session", "numerator", "clicks"),
        ("clicks_per_session", "denominator", "sessions"),
    ]
    revenue = result.exploration.distributions[0]
    signup = result.metrics[0]
    for key, n in ((signup.control.variant, signup.control.users), ("B", signup.treatment.users)):
        assert sum(revenue.counts[key]) + revenue.above[key] == n == revenue.quantiles[key].n


# --- the time column (§6.9.2) ----------------------------------------------------------


def series(*values):
    return pd.Series(values, dtype=object)


def test_days_are_counted_from_the_first_date_as_written():
    days, first, problem = exploration.day_numbers(
        series(
            "2026-11-03",
            "2026-11-01T23:59:59.5+09:00",
            "2026-11-01 08:00",
            "2026-11-05T00:00Z",
            "2026-11-03T10:00:00-0500",
        ),
        T,
    )

    assert problem is None and first == date(2026, 11, 1)
    assert days.tolist() == [2, 0, 0, 4, 2]


@pytest.mark.parametrize(
    ("values", "words"),
    [
        (("2026-11-01", ""), "empty values (1)"),
        (("2026-11-01", "2026/11/02"), "'2026/11/02'"),
        (("2026-11-01", "2026-02-30"), "'2026-02-30'"),
        (("2026-11-01", "2026-11-02T25"), "'2026-11-02T25'"),
        (("2026-11-01", "1 Nov 2026"), "'1 Nov 2026'"),
    ],
)
def test_a_time_column_that_cannot_be_read_is_left_out(values, words):
    days, first, problem = exploration.day_numbers(series(*values), T)

    assert days is None and first is None
    assert problem.startswith("The time trend is left out.") and words in problem
    assert "Nothing is filled in." in problem


def test_too_long_a_span_is_left_out():
    days, _, problem = exploration.day_numbers(series("2025-01-01", "2026-11-01"), T)

    assert days is None and "spans 670 days, more than 366" in problem


# --- the trend against the analysis of each day's rows ----------------------------------


def test_each_day_is_the_analysis_of_the_rows_assigned_by_then(tmp_path, spec_data):
    spec = numeric_spec(spec_data, REVENUE, CLICKS)
    path = rows_csv(tmp_path / "rows.csv")
    result = run(spec, path)
    trend = result.exploration.trend
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)

    assert trend.days == [date(2026, 11, d) for d in range(1, 6)]
    for key in ("A", "B"):
        expected = frame[frame.variant == key].groupby("assigned_at").size().tolist()
        assert trend.new_units[key] == expected
    for d, day in enumerate(trend.days):
        subset = frame[frame.assigned_at <= day.isoformat()]
        subset_path = tmp_path / f"day{d}.csv"
        subset.to_csv(subset_path, index=False, lineterminator="\n")
        loaded = load_csv(subset_path)
        _, groups = metric_groups(loaded, spec, check_quality(loaded, spec))
        for m, metric_trend in zip(spec.metrics, trend.metrics, strict=True):
            point = metric_trend.points[d]
            alpha = spec.inputs.alpha.value
            direct = COMPARE[m.type](
                m.name, m.role, m.desired_direction, *groups[m.name].values(), alpha
            )
            assert point.control == direct.control.rate
            assert point.treatment == direct.treatment.rate
            assert point.abs_diff == direct.abs_diff
            testable = direct.outcome != "not_testable"
            assert point.abs_ci == (direct.abs_ci if testable else None)


def test_the_last_day_is_the_final_result(tmp_path, spec_data):
    spec = numeric_spec(spec_data, REVENUE, CLICKS)

    result = run(spec, rows_csv(tmp_path / "rows.csv", days=9))

    for final, metric_trend in zip(result.metrics, result.exploration.trend.metrics, strict=True):
        last = metric_trend.points[-1]
        assert metric_trend.metric == final.metric
        assert (last.abs_diff, last.abs_ci) == (final.abs_diff, final.abs_ci)
        assert (last.rel_lift, last.rel_ci) == (final.rel_lift, final.rel_ci)


def test_a_day_without_arrivals_is_kept_and_repeats_the_day_before(tmp_path, spec_data):
    spec = designed_spec(spec_data)
    path = rows_csv(tmp_path / "rows.csv", days=3, time=lambda d, i, v: f"2026-11-{1 + 2 * d:02d}")

    trend = run(spec, path).exploration.trend

    assert trend.days == [date(2026, 11, d) for d in range(1, 6)]
    assert trend.new_units["A"][1] == trend.new_units["A"][3] == 0
    assert trend.metrics[0].points[1] == trend.metrics[0].points[0]


def test_a_group_with_no_units_yet_has_no_comparison(tmp_path, spec_data):
    # Group B's first arrivals come a day later: on the first day only A has units.
    path = rows_csv(tmp_path / "rows.csv", days=3, time=lambda d, i, v: day(max(d, v == "B"), i))

    point = run(designed_spec(spec_data), path).exploration.trend.metrics[0].points[0]

    assert point.control is not None and point.treatment is None
    assert point.abs_diff is None and point.abs_ci is None


# --- when it runs, and what it changes ---------------------------------------------------


def test_nothing_to_show_for_0_1_metrics_without_a_time_column(tmp_path, spec_data):
    result = run(designed_spec(spec_data), results_csv(tmp_path / "r.csv", SCENARIO_B))

    assert result.exploration is None


def test_0_1_metrics_with_a_time_column_get_only_the_trend(tmp_path, spec_data):
    result = run(designed_spec(spec_data), rows_csv(tmp_path / "rows.csv"))

    assert result.exploration.distributions == []
    assert [m.metric for m in result.exploration.trend.metrics] == ["signup", "had_error"]


def test_totals_and_failed_checks_have_no_look_at_the_data(tmp_path, spec_data):
    spec = designed_spec(spec_data)
    totals = totals_csv(tmp_path / "t.csv", SCENARIO_B)
    loaded = load_csv(totals)
    answers = {**YES, "U05": "yes"}
    quality = check_quality(loaded, spec)
    result = analyze(spec, loaded, quality, asked(answers, spec, loaded, quality), ANALYZED_AT)
    assert result.exploration is None

    failed = rows_csv(tmp_path / "rows.csv")
    failed.write_text(
        failed.read_text(encoding="utf-8") + "A000000,B,0,0,0,0,1,2026-11-01\n", encoding="utf-8"
    )
    assert run(spec, failed, answers={}).exploration is None


def test_a_broken_time_column_changes_only_the_trend_and_where_the_period_comes_from(
    tmp_path, spec_data
):
    """Nothing is filled in (D-66). Since D-72 the dates also show the period: without
    usable dates V04 says why and question U01 asks instead."""
    spec = numeric_spec(spec_data, REVENUE, CLICKS)
    good = run(spec, rows_csv(tmp_path / "good.csv"))
    broken_path = rows_csv(
        tmp_path / "broken.csv", time=lambda d, i, v: "" if i == 3 else day(d, i)
    )

    broken = run(spec, broken_path)

    assert broken.exploration.trend is None
    assert "assigned_at has empty values (10)." in broken.exploration.trend_problem
    assert broken.metrics == good.metrics
    assert broken.exploration.distributions == good.exploration.distributions
    statuses = [{c.code: c.status for c in r.validity.checks} for r in (good, broken)]
    assert (statuses[0]["V04"], statuses[1]["V04"]) == ("fail", "skipped")  # 5 days, too few
    assert ("U01" in statuses[0], statuses[1]["U01"]) == (False, "pass")
    v04 = next(c.message for c in broken.validity.checks if c.code == "V04")
    assert v04.endswith("assigned_at has empty values (10). Question U01 asks instead.")


def test_the_time_column_is_never_a_quality_problem(tmp_path, spec_data):
    spec = designed_spec(spec_data)

    result = run(spec, rows_csv(tmp_path / "rows.csv", time=lambda d, i, v: "someday"))

    assert all(c.status == "pass" for c in result.validity.checks if c.code.startswith("Q"))
    assert "'someday'" in result.exploration.trend_problem


def test_the_trend_problem_follows_the_request_language(tmp_path, spec_data_ko):
    spec = designed_spec(spec_data_ko)

    result = run(spec, rows_csv(tmp_path / "rows.csv", time=lambda d, i, v: "someday"))

    assert "시간 추이" in result.exploration.trend_problem


def test_the_llm_never_sees_the_look_at_the_data(tmp_path, spec_data):
    spec = numeric_spec(spec_data, REVENUE, CLICKS)
    result = run(spec, rows_csv(tmp_path / "rows.csv"))

    sent = json.dumps(payload(result, spec), default=str)

    assert result.exploration.trend is not None
    for word in ("exploration", "distributions", "trend", "edges", "new_units"):
        assert word not in sent
    # The dates never go (D-72): V04 names the column and counts days, nothing more.
    for word in ("2026-11-0", "first_day", "empty_days", "units_per_day", "period"):
        assert word not in sent


def test_analysis_json_keeps_it_and_reads_it_back(tmp_path, spec_data):
    spec = numeric_spec(spec_data, REVENUE, CLICKS)
    result = run(spec, rows_csv(tmp_path / "rows.csv"))

    again = AnalysisResult.model_validate_json(result.model_dump_json())

    assert again.exploration == result.exploration
    assert again.exploration.trend.days[0] == date(2026, 11, 1)
