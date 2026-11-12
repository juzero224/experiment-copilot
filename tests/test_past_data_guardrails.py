"""Guardrail baselines from past data (docs/IMPLEMENTATION_PLAN.md §8.4, D-63): each analyzed
guardrail whose columns are in the file gets its baseline, kept beside its margin, so the
plan can be sized for its non-inferiority test."""

import copy
import json
import re
from datetime import UTC, datetime

import numpy as np
import pytest
from typer.testing import CliRunner

from experiment_copilot import data, past_data
from experiment_copilot.cli import app
from experiment_copilot.data import load_csv
from experiment_copilot.design import recompute
from experiment_copilot.models import ExperimentSpec, Source

ANSI = re.compile(r"\x1b\[[0-9;]*m")
NOW = datetime(2026, 11, 12, 9, 0, tzinfo=UTC)
REVENUE_GUARDRAIL = {
    "name": "revenue",
    "role": "guardrail",
    "type": "continuous",
    "definition": "Revenue per visitor within 7 days",
    "desired_direction": "increase",
    "data_source": "orders table",
}
MARGIN = {
    "margin": {"value": 0.005, "source": "user", "evidence": "0.5%p"},
    "margin_type": {"value": "absolute", "source": "user", "evidence": "0.5%p"},
}


def draft(spec_data) -> ExperimentSpec:
    spec = copy.deepcopy(spec_data)
    spec["metrics"].append(REVENUE_GUARDRAIL)
    spec["inputs"]["guardrails"] = {"had_error": copy.deepcopy(MARGIN)}
    return recompute(ExperimentSpec.model_validate(spec))


def past_csv(path, rows=4000, seed=7, errors=0.02, columns=("signup", "had_error", "revenue")):
    rng = np.random.default_rng(seed)
    values = {
        "signup": (rng.random(rows) < 0.1).astype(int),
        "had_error": (rng.random(rows) < errors).astype(int),
        "revenue": rng.gamma(2, 25, rows).round(2),
    }
    lines = [",".join(["user_id", *columns])] + [
        ",".join([f"u{i:05d}", *(str(values[c][i]) for c in columns)]) for i in range(rows)
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path


def test_guardrails_in_the_file_get_their_baselines(tmp_path, spec_data):
    loaded = load_csv(past_csv(tmp_path / "past.csv"))
    spec = draft(spec_data)

    summary = past_data.summarize(loaded, spec)
    updated, replaced = past_data.record(spec, summary, loaded.info, NOW)

    rate = float(loaded.frame["had_error"].astype(int).mean())
    assert summary.guardrails["had_error"] == {"baseline_rate": pytest.approx(rate)}
    assert set(summary.guardrails["revenue"]) == {
        "baseline_mean",
        "baseline_sd",
        "baseline_skewness",
    }
    assert summary.skipped == {}
    entry = updated.inputs.guardrails["had_error"]
    assert entry.margin.value == 0.005  # the user's margin is left as it was
    assert (entry.baseline_rate.source, entry.baseline_rate.value) == (
        Source.DATA,
        pytest.approx(rate),
    )
    assert entry.baseline_rate.evidence.startswith("past.csv (SHA-256 ")
    assert updated.inputs.guardrails["revenue"].margin is None
    assert [n.metric for n in updated.plan.needs] == ["signup", "had_error"]  # revenue: no margin
    assert replaced == ["baseline_rate"]


def test_a_guardrail_missing_from_the_file_is_skipped(tmp_path, spec_data):
    loaded = load_csv(past_csv(tmp_path / "past.csv", columns=("signup", "revenue")))

    summary = past_data.summarize(loaded, draft(spec_data))

    assert set(summary.guardrails) == {"revenue"}
    assert summary.skipped == {"had_error": "its columns are not in the file"}


def test_a_guardrail_that_cannot_be_a_baseline_is_skipped_and_the_rest_is_kept(tmp_path, spec_data):
    loaded = load_csv(past_csv(tmp_path / "past.csv", errors=0))

    summary = past_data.summarize(loaded, draft(spec_data))

    assert "baseline_rate" in summary.values
    assert "had_error" not in summary.guardrails
    assert "The past rate is 0%" in summary.skipped["had_error"]


def test_a_problem_in_a_guardrail_column_records_nothing(tmp_path, spec_data):
    path = past_csv(tmp_path / "past.csv")
    with path.open("a", encoding="utf-8", newline="\n") as file:
        file.write("u99999,1,,10.0\n")

    with pytest.raises(data.DataError, match="Empty values: had_error 1"):
        past_data.summarize(load_csv(path), draft(spec_data))


def test_new_past_data_says_which_guardrail_baseline_it_replaced(tmp_path, spec_data):
    first = load_csv(past_csv(tmp_path / "first.csv", seed=1))
    spec = draft(spec_data)
    spec, _ = past_data.record(spec, past_data.summarize(first, spec), first.info, NOW)
    second = load_csv(past_csv(tmp_path / "second.csv", seed=2))

    _, replaced = past_data.record(spec, past_data.summarize(second, spec), second.info, NOW)

    assert "had_error.baseline_rate" in replaced
    assert "revenue.baseline_mean" in replaced


def test_the_command_shows_the_guardrail_baselines(tmp_path, spec_data):
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(draft(spec_data).model_dump_json(indent=2), encoding="utf-8")
    past = past_csv(tmp_path / "past.csv", columns=("signup", "had_error"))

    result = CliRunner().invoke(
        app, ["baseline", str(past), "--spec", str(spec_path)], env={"COLUMNS": "200"}
    )
    out = ANSI.sub("", result.output)

    assert result.exit_code == 0, out
    assert "`had_error`: Baseline rate" in out
    assert "Also for the guardrails `had_error`." in out
    assert "Guardrail `revenue` was not computed: its columns are not in the file" in out
    saved = json.loads(spec_path.read_text(encoding="utf-8"))
    assert saved["inputs"]["guardrails"]["had_error"]["baseline_rate"]["source"] == "data"
    assert "`had_error`: baseline rate" in (tmp_path / "design.md").read_text(encoding="utf-8")
