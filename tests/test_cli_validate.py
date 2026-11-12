"""Tests for `expcopilot validate` (docs/IMPLEMENTATION_PLAN.md §4.2, §3.4)."""

import json
import re

import pytest
from typer.testing import CliRunner

from experiment_copilot.cli import app
from experiment_copilot.models import ExperimentSpec

runner = CliRunner()
# Typer and Rich may color output on CI, so text is compared with ANSI styles removed.
ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")


def write_spec(tmp_path, spec_data):
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(spec_data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def run(*args, input=None):
    # A wide terminal keeps Rich tables from wrapping values across lines.
    result = runner.invoke(app, ["validate", *args], input=input, env={"COLUMNS": "200"})
    return result, ANSI_ESCAPE.sub("", result.output)


def test_validate_reports_the_plan_without_changing_the_file(tmp_path, spec_data):
    path = write_spec(tmp_path, spec_data)
    before = path.read_bytes()

    result, out = run(str(path))

    assert result.exit_code == 0, out
    assert "14,749 users" in out
    assert "21 days" in out
    # The fixture's guardrail has no acceptable worsening (D-63).
    assert re.findall(r"\bD\d{3}\b", out) == ["D028"]
    assert path.read_bytes() == before
    assert not (tmp_path / "design.md").exists()


def test_validate_exits_1_on_errors_and_lists_them(tmp_path, spec_data):
    del spec_data["inputs"]["baseline_rate"]
    path = write_spec(tmp_path, spec_data)

    result, out = run(str(path))

    assert result.exit_code == 1
    assert "D004" in out
    assert "Plan: not computed" in out


def test_warnings_alone_do_not_fail(tmp_path, spec_data):
    del spec_data["inputs"]["daily_eligible_users"]
    path = write_spec(tmp_path, spec_data)

    result, out = run(str(path))

    assert result.exit_code == 0, out
    assert "D007" in out


def test_confirm_with_yes_marks_the_spec_designed_and_saves_it(tmp_path, spec_data):
    """The LLM-free path: a hand-written spec without a plan is confirmed and saved."""
    path = write_spec(tmp_path, spec_data)

    result, out = run(str(path), "--confirm", "--yes")

    assert result.exit_code == 0, out
    saved = ExperimentSpec.model_validate_json(path.read_text(encoding="utf-8"))
    assert saved.status == "designed"
    assert saved.confirmed_at is not None
    assert saved.updated_at == saved.confirmed_at
    assert saved.plan.n_control == 14749
    # The fixture's guardrail has no acceptable worsening (D-63).
    assert [issue.code for issue in saved.validation] == ["D028"]
    assert saved.request == spec_data["request"]  # Korean text survives the round trip
    assert b"\r\n" not in path.read_bytes()

    design_md = (tmp_path / "design.md").read_text(encoding="utf-8")
    assert design_md.startswith("# Experiment design: Signup button redesign")
    assert "| Status | designed |" in design_md
    assert "14,749 users" in design_md
    assert "Will a new signup button design raise" in design_md
    assert b"\r\n" not in (tmp_path / "design.md").read_bytes()


def test_confirm_shows_inputs_with_their_sources_before_asking(tmp_path, spec_data):
    path = write_spec(tmp_path, spec_data)

    result, out = run(str(path), "--confirm", input="y\n")

    assert result.exit_code == 0, out
    assert "user (전환율은 10% 정도)" in out
    assert "Significance level" in out
    assert "default" in out
    assert "Confirm this design?" in out
    assert ExperimentSpec.model_validate_json(path.read_text(encoding="utf-8")).status == "designed"


def test_declining_the_prompt_changes_nothing(tmp_path, spec_data):
    path = write_spec(tmp_path, spec_data)
    before = path.read_bytes()

    result, out = run(str(path), "--confirm", input="n\n")

    assert result.exit_code == 0, out
    assert "Not confirmed" in out
    assert path.read_bytes() == before
    assert not (tmp_path / "design.md").exists()


def test_confirm_is_refused_while_errors_remain(tmp_path, spec_data):
    spec_data["metrics"][0]["type"] = "unsupported"
    path = write_spec(tmp_path, spec_data)
    before = path.read_bytes()

    result, out = run(str(path), "--confirm", "--yes")

    assert result.exit_code == 1
    assert "D003" in out
    assert "Cannot confirm" in out
    assert path.read_bytes() == before
    assert not (tmp_path / "design.md").exists()


def test_yes_without_confirm_is_a_usage_error(tmp_path, spec_data):
    result, _ = run(str(write_spec(tmp_path, spec_data)), "--yes")

    assert result.exit_code == 2


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (None, "Cannot read"),
        ("{not json", "is not a valid spec"),
        ('{"id": "x"}', "is not a valid spec"),
    ],
)
def test_unreadable_or_invalid_files_exit_1(tmp_path, content, expected):
    path = tmp_path / "spec.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")

    result, out = run(str(path))

    assert result.exit_code == 1
    assert expected in out


def test_unknown_field_is_named_in_the_error(tmp_path, spec_data):
    spec_data["inputs"]["baseline"] = spec_data["inputs"].pop("baseline_rate")
    path = write_spec(tmp_path, spec_data)

    result, out = run(str(path))

    assert result.exit_code == 1
    assert "inputs.baseline" in out


def test_confirm_screen_shows_a_monthly_figure_and_its_daily_average(tmp_path, spec_data):
    """D-43: the confirmation table shows the figure as stated and the code's average."""
    del spec_data["inputs"]["daily_eligible_users"]
    spec_data["inputs"]["monthly_eligible_users"] = {
        "value": 60000,
        "source": "user",
        "evidence": "60,000 a month",
    }
    path = write_spec(tmp_path, spec_data)

    result, out = run(str(path), "--confirm", input="n\n")

    assert result.exit_code == 0, out
    assert "Monthly eligible users" in out
    assert "60,000 a month" in out
    assert "Daily average of new eligible units" in out
    assert "derived (60,000 ÷ 30 days)" in out
