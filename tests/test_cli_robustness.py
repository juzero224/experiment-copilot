"""Failure paths of the CLI (docs/IMPLEMENTATION_PLAN.md §4.4, W4-2).

Files that cannot be saved, Ctrl+C, and output redirected in an encoding that lacks
some characters all end with a message and an exit code, never a traceback.
"""

import builtins
import json
import os
import subprocess
import sys

from csvdata import SCENARIO_B, designed_spec, results_csv
from fakes import FakeLLMClient, calls
from typer.testing import CliRunner

from experiment_copilot import cli, storage
from experiment_copilot.cli import app

runner = CliRunner()


def invoke(*args, input=None):
    return runner.invoke(app, [str(a) for a in args], input=input, env={"COLUMNS": "200"})


def confirmed_spec(tmp_path, spec_data):
    spec_path = tmp_path / "experiment" / "spec.json"
    spec_path.parent.mkdir()
    spec_path.write_text(designed_spec(spec_data).model_dump_json(), encoding="utf-8")
    return spec_path


def test_analyze_cannot_save_into_a_file(tmp_path, spec_data):
    spec_path = confirmed_spec(tmp_path, spec_data)
    data = results_csv(tmp_path / "results.csv", SCENARIO_B)
    blocker = tmp_path / "blocker"
    blocker.write_text("not a folder", encoding="utf-8")

    result = invoke(
        "analyze", data, "--spec", spec_path, "--no-llm", "--no-input", "--out", blocker
    )

    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)  # a message, not a traceback
    assert f"Cannot save to {blocker}" in result.output


def test_validate_cannot_save_the_confirmed_design(tmp_path, monkeypatch, spec_data):
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(spec_data, ensure_ascii=False), encoding="utf-8")

    def refuse(spec, path):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(storage, "save_spec", refuse)

    result = invoke("validate", spec_path, "--confirm", "--yes")

    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert f"Cannot save to {tmp_path}: Permission denied" in result.output


def test_design_cannot_save_the_draft(tmp_path, monkeypatch, spec_data):
    first_move = calls(("update_experiment", {"title": "Signup", "slug": "signup-cta"}))
    monkeypatch.setattr(cli, "_llm_client", lambda model: FakeLLMClient([first_move]))

    def refuse(spec, path):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(storage, "save_spec", refuse)

    result = invoke("design", "Will a new button help?", "--out", tmp_path / "experiments")

    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert "Cannot save to" in result.output and "Permission denied" in result.output


def test_ctrl_c_during_the_questions_saves_nothing(tmp_path, monkeypatch, spec_data):
    spec_path = confirmed_spec(tmp_path, spec_data)
    data = results_csv(tmp_path / "results.csv", SCENARIO_B)

    def interrupt(prompt=""):
        raise KeyboardInterrupt

    monkeypatch.setattr(builtins, "input", interrupt)

    result = invoke("analyze", data, "--spec", spec_path, "--no-llm")

    assert result.exit_code == 130
    assert "Stopped. Nothing was saved." in result.output
    assert sorted(p.name for p in spec_path.parent.iterdir()) == ["spec.json"]


def test_output_redirected_in_a_narrow_encoding_does_not_crash(tmp_path, spec_data):
    """CP949 has no '—', which the decision labels use; it is shown as '?' instead."""
    spec_path = confirmed_spec(tmp_path, spec_data)
    data = results_csv(tmp_path / "results.csv", SCENARIO_B)
    run_cli = (
        "import sys; from experiment_copilot.cli import app; sys.argv[0] = 'expcopilot'; app()"
    )
    args = ["analyze", str(data), "--spec", str(spec_path), "--no-llm", "--no-input"]

    finished = subprocess.run(
        [sys.executable, "-c", run_cli, *args],
        capture_output=True,
        env=os.environ | {"PYTHONIOENCODING": "cp949", "COLUMNS": "200"},
        timeout=120,
    )

    output = finished.stdout.decode("cp949")
    assert finished.returncode == 0, finished.stderr.decode("cp949", "replace")
    assert "Decision guidance: On hold ? do not make a decision" in output
    assert "—" in (spec_path.parent / "report.md").read_text(encoding="utf-8")
