"""Baseline inputs from past data and continuous or ratio primary metrics in the design
(docs/IMPLEMENTATION_PLAN.md §6.2.1, §8.4, D-56, D-57), up to the analysis (S17, S18)."""

import copy
import json
import re
from datetime import UTC, datetime

import numpy as np
import pytest
from csvdata import ANALYZED_AT
from typer.testing import CliRunner

from experiment_copilot import config, data, past_data, stats_means
from experiment_copilot.analysis import analyze
from experiment_copilot.cli import app
from experiment_copilot.data import check_quality, load_csv
from experiment_copilot.design import recompute
from experiment_copilot.design_report import render_design
from experiment_copilot.models import ExperimentSpec, Source

ANSI = re.compile(r"\x1b\[[0-9;]*m")
NOW = datetime(2026, 11, 12, 9, 0, tzinfo=UTC)
REVENUE_PRIMARY = {
    "name": "revenue",
    "role": "primary",
    "type": "continuous",
    "definition": "Revenue per visitor within 7 days",
    "desired_direction": "increase",
    "data_source": "orders table",
}
CLICKS_PRIMARY = {
    "name": "clicks_per_session",
    "role": "primary",
    "type": "ratio",
    "definition": "Clicks per session",
    "desired_direction": "increase",
    "column": "clicks",
    "denominator_column": "sessions",
    "data_source": "event log",
}


def numeric_draft(spec_data, primary=REVENUE_PRIMARY) -> ExperimentSpec:
    spec = copy.deepcopy(spec_data)
    spec["metrics"] = [primary, spec["metrics"][1]]
    spec["inputs"].pop("baseline_rate")
    return recompute(ExperimentSpec.model_validate(spec))


def past_csv(path, rows=2000, seed=1, skewed=False):
    rng = np.random.default_rng(seed)
    # Skewed: nearly everyone spends 100 and a few spend 10,000, so the skewness is far
    # larger than the spread alone would suggest (D023).
    revenue = (
        100 + np.where(rng.random(rows) < 0.001, 9900.0, 0.0) if skewed else rng.gamma(2, 25, rows)
    )
    sessions = rng.poisson(3, rows) + 1
    clicks = rng.binomial(sessions, 0.3)
    signup = rng.random(rows) < 0.1
    lines = ["user_id,revenue,clicks,sessions,signup"] + [
        f"u{i:05d},{revenue[i]:.2f},{clicks[i]},{sessions[i]},{int(signup[i])}" for i in range(rows)
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path


def test_a_continuous_primary_needs_a_mean_and_sd(spec_data):
    spec = numeric_draft(spec_data)

    missing = [issue.message for issue in spec.validation if issue.code == "D004"]
    assert spec.plan is None
    assert missing == ["Missing input: baseline_mean.", "Missing input: baseline_sd."]


def test_summary_and_record_for_a_continuous_primary(tmp_path, spec_data):
    path = past_csv(tmp_path / "past.csv")
    loaded = load_csv(path)
    spec = numeric_draft(spec_data)

    summary = past_data.summarize(loaded, spec)
    updated, replaced = past_data.record(spec, summary, loaded.info, NOW)

    values = np.array([float(line.split(",")[1]) for line in path.read_text().split()[1:]])
    n, mean, sd, skewness = stats_means.moments(values)
    assert summary.values == {
        "baseline_mean": pytest.approx(mean),
        "baseline_sd": pytest.approx(sd),
        "baseline_skewness": pytest.approx(skewness),
    }
    inputs = updated.inputs
    assert inputs.baseline_mean.source == Source.DATA
    assert inputs.baseline_mean.evidence.startswith(f"past.csv (SHA-256 {loaded.info.sha256[:12]})")
    assert inputs.baseline_mean.evidence.endswith("2,000 units")
    assert updated.baseline_data.sha256 == loaded.info.sha256 and updated.baseline_data.rows == n
    assert replaced == []
    expected = stats_means.mean_sample_size(mean, sd, 0.10, "relative", "increase", 0.05, 0.8, 0.5)
    assert updated.plan.n_control == expected.n_control
    assert updated.plan.p_control == pytest.approx(mean)
    assert updated.updated_at == NOW


def test_a_ratio_primary_gets_the_linearized_sd(tmp_path, spec_data):
    loaded = load_csv(past_csv(tmp_path / "past.csv"))
    spec = numeric_draft(spec_data, CLICKS_PRIMARY)

    summary = past_data.summarize(loaded, spec)

    frame = loaded.frame
    group = stats_means.ratio_stats(
        "x", frame["clicks"].astype(float), frame["sessions"].astype(float)
    )
    assert summary.values["baseline_mean"] == pytest.approx(group.rate)
    assert summary.values["baseline_sd"] == pytest.approx(group.sd)


def test_a_binary_primary_gets_its_rate_and_replaces_the_stated_one(tmp_path, spec_data):
    loaded = load_csv(past_csv(tmp_path / "past.csv"))
    spec = recompute(ExperimentSpec.model_validate(spec_data))  # signup, stated 10%

    summary = past_data.summarize(loaded, spec)
    updated, replaced = past_data.record(spec, summary, loaded.info, NOW)

    rate = float(loaded.frame["signup"].astype(int).mean())
    assert summary.values == {"baseline_rate": pytest.approx(rate)}
    assert replaced == ["baseline_rate"]
    assert updated.inputs.baseline_rate.source == Source.DATA


@pytest.mark.parametrize(
    ("change", "words"),
    [
        (
            lambda lines: [lines[0].replace("revenue", "amount"), *lines[1:]],
            "Missing columns: revenue",
        ),
        (lambda lines: [*lines, "u99999,,1,1,0"], "Empty values: revenue 1"),
        (lambda lines: [*lines, lines[1]], "ids appear more than once"),
        (lambda lines: [*lines, "u99999,abc,1,1,0"], "Values that are not numbers: revenue: 'abc'"),
        (lambda lines: lines[:11], "Only 10 rows; a mean or ratio needs at least 30"),
    ],
)
def test_problems_are_reported_and_nothing_is_computed(tmp_path, spec_data, change, words):
    path = past_csv(tmp_path / "past.csv")
    lines = path.read_text(encoding="utf-8").split("\n")[:-1]
    path.write_text("\n".join(change(lines)) + "\n", encoding="utf-8")

    with pytest.raises(data.DataError, match=re.escape(words)):
        past_data.summarize(load_csv(path), numeric_draft(spec_data))


def test_the_design_document_shows_the_baseline_and_its_file(tmp_path, spec_data):
    loaded = load_csv(past_csv(tmp_path / "past.csv"))
    spec = numeric_draft(spec_data)
    updated, _ = past_data.record(spec, past_data.summarize(loaded, spec), loaded.info, NOW)

    design_md = render_design(updated)

    assert "| Baseline mean (or ratio) | " in design_md
    assert '| data: "past.csv (SHA-256' in design_md
    assert "| Target value | " in design_md
    assert "- Past data for the baseline: " in design_md
    assert "| `revenue` | A number: the user's value within the measurement window" in design_md
    assert "revenue_mean,revenue_sd,revenue_skew" in design_md
    assert "- **U06** (Only with an aggregated CSV that has no skewness column)" in design_md


def test_skewed_past_data_warns_that_the_plan_is_too_small(tmp_path, spec_data):
    loaded = load_csv(past_csv(tmp_path / "past.csv", rows=5000, skewed=True))
    spec = numeric_draft(spec_data)

    updated, _ = past_data.record(spec, past_data.summarize(loaded, spec), loaded.info, NOW)

    d023 = next(issue for issue in updated.validation if issue.code == "D023")
    assert "each group needs at least" in d023.message


# --- the command -----------------------------------------------------------------------


def invoke(*args):
    result = CliRunner().invoke(app, [str(a) for a in args], env={"COLUMNS": "200"})
    return result, ANSI.sub("", result.output)


def test_the_command_records_and_saves(tmp_path, spec_data):
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(numeric_draft(spec_data).model_dump_json(indent=2), encoding="utf-8")

    result, out = invoke("baseline", past_csv(tmp_path / "past.csv"), "--spec", spec_path)

    assert result.exit_code == 0, out
    assert "Computed by code: baseline from past data" in out
    assert "From 2,000 units of past.csv, for the primary metric `revenue`." in out
    saved = json.loads(spec_path.read_text(encoding="utf-8"))
    assert saved["inputs"]["baseline_mean"]["source"] == "data"
    assert saved["plan"] is not None
    assert (tmp_path / "design.md").exists()


def test_the_command_refuses_confirmed_designs_and_bad_data(tmp_path, spec_data):
    spec_path = tmp_path / "spec.json"
    confirmed = numeric_draft(spec_data).model_copy(update={"status": "designed"})
    spec_path.write_text(confirmed.model_dump_json(indent=2), encoding="utf-8")
    bad = tmp_path / "bad.csv"
    bad.write_text("user_id,revenue\nu1,1\n", encoding="utf-8")

    refused, refused_out = invoke("baseline", past_csv(tmp_path / "past.csv"), "--spec", spec_path)
    spec_path.write_text(numeric_draft(spec_data).model_dump_json(indent=2), encoding="utf-8")
    failed, failed_out = invoke("baseline", bad, "--spec", spec_path)

    assert refused.exit_code == failed.exit_code == 1
    assert "is confirmed; its inputs are not changed" in refused_out
    assert "Nothing was recorded." in failed_out and "Only 1 rows" in failed_out
    assert json.loads(spec_path.read_text(encoding="utf-8"))["inputs"].get("baseline_mean") is None


# --- a continuous or ratio primary up to the analysis ----------------------------------


def results_csv(path, means, n, seed=9):
    rng = np.random.default_rng(seed)
    lines = ["user_id,variant,revenue,had_error"]
    for variant, mean in means.items():
        values = rng.gamma(2, mean / 2, n)
        lines += [f"{variant}{i:06d},{variant},{values[i]:.2f},0" for i in range(n)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path


def test_s17_a_continuous_primary_from_past_data_to_launch_review(tmp_path, spec_data):
    loaded = load_csv(past_csv(tmp_path / "past.csv"))
    spec = numeric_draft(spec_data)
    designed, _ = past_data.record(spec, past_data.summarize(loaded, spec), loaded.info, NOW)
    designed = designed.model_copy(update={"status": "designed", "confirmed_at": ANALYZED_AT})
    n = designed.plan.n_control
    results = load_csv(results_csv(tmp_path / "results.csv", {"A": 50.0, "B": 56.0}, n))

    result = analyze(
        designed,
        results,
        check_quality(results, designed),
        {f"U0{i}": "yes" for i in range(1, 5)},
        ANALYZED_AT,
    )

    primary = result.metrics[0]
    assert (primary.type, primary.outcome) == ("continuous", "improvement")
    assert result.decision.code == "LAUNCH_CANDIDATE"


def test_s18_a_primary_too_skewed_to_test_is_on_hold(tmp_path, spec_data):
    spec = numeric_draft(spec_data)
    spec_data_inputs = spec.inputs.model_dump()
    spec_data_inputs["baseline_mean"] = {"value": 50, "source": "user", "evidence": "50"}
    spec_data_inputs["baseline_sd"] = {"value": 200, "source": "user", "evidence": "200"}
    stated = recompute(
        spec.model_copy(update={"inputs": type(spec.inputs).model_validate(spec_data_inputs)})
    )
    designed = stated.model_copy(update={"status": "designed", "confirmed_at": ANALYZED_AT})
    n = designed.plan.n_control
    rng = np.random.default_rng(4)
    lines = ["user_id,variant,revenue,had_error"]
    for variant in ("A", "B"):
        values = np.where(rng.random(n) < 0.0002, 2_000_000.0, 0.0)
        lines += [f"{variant}{i:06d},{variant},{values[i]:.0f},0" for i in range(n)]
    path = tmp_path / "results.csv"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    results = load_csv(path)

    result = analyze(
        designed,
        results,
        check_quality(results, designed),
        {f"U0{i}": "yes" for i in range(1, 5)},
        ANALYZED_AT,
    )

    primary = result.metrics[0]
    assert primary.outcome == "not_testable"
    assert primary.units_needed > n
    assert result.decision.code == "HOLD"
    assert any("too few units in a group for how skewed" in r for r in result.decision.reasons)
    assert config.MIN_UNITS_FOR_MEAN <= n
