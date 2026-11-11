"""End-to-end tests for `expcopilot analyze` (docs/IMPLEMENTATION_PLAN.md §4.2, §9.1, §9.3)."""

import json
import re
import shlex

import pytest
from csvdata import SCENARIO_B, designed_spec, results_csv, totals_csv
from fakes import FakeLLMClient, call
from typer.testing import CliRunner

from experiment_copilot import cli
from experiment_copilot.agent.client import MissingApiKeyError
from experiment_copilot.analysis import DECISION_LABELS
from experiment_copilot.cli import app

runner = CliRunner()
# Typer and Rich may color output on CI, so text is compared with ANSI styles removed.
ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")
YES = "y\ny\ny\ny\n"


@pytest.fixture
def paths(tmp_path, spec_data):
    folder = tmp_path / "experiment"
    folder.mkdir()
    spec_path = folder / "spec.json"
    spec_path.write_text(designed_spec(spec_data).model_dump_json(indent=2), encoding="utf-8")
    return spec_path, results_csv(tmp_path / "results.csv", SCENARIO_B)


def run(data, spec_path, *options, input=None):
    args = ["analyze", str(data), "--spec", str(spec_path), *map(str, options)]
    result = runner.invoke(app, args, input=input, env={"COLUMNS": "200"})
    return result, ANSI_ESCAPE.sub("", result.output)


def saved(spec_path):
    folder = spec_path.parent
    analysis = json.loads((folder / "analysis.json").read_text(encoding="utf-8"))
    return analysis, (folder / "report.md").read_text(encoding="utf-8")


def statuses(analysis):
    return {c["code"]: c["status"] for c in analysis["validity"]["checks"]}


def test_a_launch_candidate_from_csv_to_report(paths):
    spec_path, data = paths

    result, out = run(data, spec_path, "--no-llm", input=YES)

    assert result.exit_code == 0, out
    analysis, report_md = saved(spec_path)
    assert analysis["decision"]["code"] == "LAUNCH_CANDIDATE"
    assert analysis["interpretation"] is None
    assert DECISION_LABELS["LAUNCH_CANDIDATE"] in report_md
    assert "U01 Did the experiment run for at least 21 days, in whole weeks? [y/n/?]" in out
    assert f"Decision guidance: {DECISION_LABELS['LAUNCH_CANDIDATE']}" in out
    assert "Saved" in out and "report.md" in out


def test_no_input_records_every_question_as_dont_know(paths):
    spec_path, data = paths

    result, out = run(data, spec_path, "--no-llm", "--no-input")

    assert result.exit_code == 0, out
    analysis, _ = saved(spec_path)
    assert {statuses(analysis)[f"U0{i}"] for i in range(1, 5)} == {"unknown"}
    assert analysis["decision"]["code"] == "HOLD"
    assert "[y/n/?]" not in out


def test_answers_are_parsed_and_unclear_ones_asked_again(paths):
    spec_path, data = paths

    result, out = run(data, spec_path, "--no-llm", input="maybe\nyes\nY\nn\n?\n")

    assert result.exit_code == 0, out
    assert out.count("Please answer y, n or ?.") == 1
    analysis, _ = saved(spec_path)
    codes = statuses(analysis)
    assert [codes[f"U0{i}"] for i in range(1, 5)] == ["pass", "pass", "fail", "unknown"]
    assert analysis["validity"]["status"] == "invalid"


def test_a_byte_order_mark_before_the_first_answer_is_ignored(paths):
    """PowerShell puts a BOM in front of text piped into a program."""
    spec_path, data = paths

    result, out = run(data, spec_path, "--no-llm", input="﻿" + YES)

    assert result.exit_code == 0, out
    assert "Please answer" not in out
    assert saved(spec_path)[0]["decision"]["code"] == "LAUNCH_CANDIDATE"


def test_running_out_of_input_records_the_rest_as_dont_know(paths):
    spec_path, data = paths

    result, out = run(data, spec_path, "--no-llm", input="y\ny\n")

    assert result.exit_code == 0, out
    assert "remaining questions are recorded as don't know" in out
    codes = statuses(saved(spec_path)[0])
    assert (codes["U02"], codes["U03"], codes["U04"]) == ("pass", "unknown", "unknown")


def test_a_quality_failure_asks_nothing_and_shows_ids_only_in_the_terminal(tmp_path, paths):
    spec_path, _ = paths
    data = results_csv(tmp_path / "bad.csv", SCENARIO_B, ["A000001,B,0,0"])

    result, out = run(data, spec_path, "--no-llm", input=YES)

    assert result.exit_code == 0, out
    assert "[y/n/?]" not in out
    assert "Q06 1 id appears in both groups" in out
    assert "(shown here only, not saved): A000001" in out
    analysis, report_md = saved(spec_path)
    assert analysis["decision"]["code"] == "HOLD"
    assert "A000001" not in json.dumps(analysis) and "A000001" not in report_md


def test_a_draft_spec_is_refused(tmp_path, spec_data):
    spec_path = tmp_path / "spec.json"
    draft = designed_spec(spec_data).model_copy(update={"status": "draft"})
    spec_path.write_text(draft.model_dump_json(), encoding="utf-8")
    data = results_csv(tmp_path / "results.csv", SCENARIO_B)

    result, out = run(data, spec_path, "--no-llm")

    assert result.exit_code == 1
    assert "is not confirmed (status: draft)" in out
    assert f"expcopilot validate {spec_path} --confirm" in out
    assert not (tmp_path / "report.md").exists()


def test_an_unreadable_csv_file_exits_1(tmp_path, paths):
    spec_path, _ = paths

    missing, missing_out = run(tmp_path / "missing.csv", spec_path, "--no-llm")

    assert missing.exit_code == 1
    assert "Cannot read" in missing_out


def test_totals_ask_u05_too_and_give_the_same_decision(tmp_path, paths):
    spec_path, _ = paths
    totals = totals_csv(tmp_path / "totals.csv", SCENARIO_B)

    result, out = run(totals, spec_path, "--no-llm", input=YES + "y\n")

    assert result.exit_code == 0, out
    assert "U05 Before totaling, did you check in the source data" in out
    analysis, report_md = saved(spec_path)
    assert analysis["input"]["format"] == "aggregated"
    assert analysis["decision"]["code"] == "LAUNCH_CANDIDATE"
    assert statuses(analysis)["Q06"] == "skipped" and statuses(analysis)["U05"] == "pass"
    command = shlex.join(
        ["expcopilot", "analyze", str(totals), "--spec", str(spec_path), "--no-llm"]
    )
    assert f"- Command: `{command}`" in report_md  # the format was found, so it is left out
    assert "Every data check passed" not in report_md
    assert (
        report_md.count("Every data check that totals allow passed") == 3
    )  # summary, validity, reason


def test_a_format_given_is_used_and_written_in_the_command(tmp_path, paths):
    spec_path, _ = paths
    totals = totals_csv(tmp_path / "totals.csv", SCENARIO_B)

    result, out = run(totals, spec_path, "--format", "user", "--no-llm")

    assert result.exit_code == 0, out
    analysis, report_md = saved(spec_path)
    assert analysis["input"]["format"] == "user"
    assert "Missing columns: user_id." in out
    assert "--format user" in report_md


def test_a_cp949_file_is_read_with_a_warning(tmp_path, paths):
    spec_path, _ = paths
    lines = ["user_id,variant,signup,had_error,메모"]
    for variant, (users, signups, errors) in SCENARIO_B.items():
        lines += [
            f"{variant}{i:06d},{variant},{int(i < signups)},{int(i < errors)},없음"
            for i in range(users)
        ]
    data = tmp_path / "results.csv"
    data.write_bytes(("\n".join(lines) + "\n").encode("cp949"))

    result, out = run(data, spec_path, "--no-llm", input=YES)

    assert result.exit_code == 0, out
    assert "Warning: The file is not UTF-8, so it was read as CP949" in out
    assert saved(spec_path)[0]["input"]["encoding"] == "cp949"


def test_out_puts_the_files_elsewhere(tmp_path, paths):
    spec_path, data = paths
    out_dir = tmp_path / "reports"

    result, out = run(data, spec_path, "--no-llm", "--no-input", "--out", out_dir)

    assert result.exit_code == 0, out
    assert (out_dir / "analysis.json").exists() and (out_dir / "report.md").exists()
    assert not (spec_path.parent / "report.md").exists()


def test_the_report_records_the_command_and_the_answers(paths):
    spec_path, data = paths

    run(data, spec_path, "--no-llm", "--user-col", "user_id", input=YES)

    _, report_md = saved(spec_path)
    command = shlex.join(["expcopilot", "analyze", str(data), "--spec", str(spec_path), "--no-llm"])
    assert f"- Command: `{command}`" in report_md  # the default --user-col is left out
    assert "- Your answers: U01 yes, U02 yes, U03 yes, U04 yes" in report_md


def test_the_same_input_and_answers_give_the_same_analysis(paths):
    spec_path, data = paths

    run(data, spec_path, "--no-llm", input=YES)
    first, _ = saved(spec_path)
    run(data, spec_path, "--no-llm", input=YES)
    second, _ = saved(spec_path)

    assert first.pop("analyzed_at") != "" and second.pop("analyzed_at") != ""
    assert first == second


def interpretation(**changes):
    args = {
        "decision_echo": "LAUNCH_CANDIDATE",
        "validity_echo": "valid",
        "summary": "Signups look better with the new button.",
        "interpretation": "The primary metric improved; the guardrail did not clearly change.",
        "limitations": ["Novelty may fade."],
        "next_actions": ["Watch had_error after launch."],
    }
    return call("write_interpretation", **(args | changes))


def test_a_checked_interpretation_is_saved_and_rendered(monkeypatch, paths):
    spec_path, data = paths
    monkeypatch.setattr(cli, "_llm_client", lambda model: FakeLLMClient([interpretation()]))

    result, out = run(data, spec_path, input=YES)

    assert result.exit_code == 0, out
    analysis, report_md = saved(spec_path)
    assert analysis["interpretation"]["model"] == "fake-model"
    assert "## AI interpretation (review needed)" in report_md


def test_without_an_api_key_the_report_has_no_interpretation(monkeypatch, paths):
    spec_path, data = paths

    def no_key(model):
        raise MissingApiKeyError("OPENAI_API_KEY is not set.")

    monkeypatch.setattr(cli, "_llm_client", no_key)

    result, out = run(data, spec_path, input=YES)

    assert result.exit_code == 0, out
    assert "Note: OPENAI_API_KEY is not set, so the report has no AI interpretation" in out
    assert "AI interpretation" not in saved(spec_path)[1]


def test_a_rejected_interpretation_is_left_out_with_a_note(monkeypatch, paths):
    spec_path, data = paths
    replies = [interpretation(summary="Up 1 point."), interpretation(summary="Up 2 points.")]
    monkeypatch.setattr(cli, "_llm_client", lambda model: FakeLLMClient(replies))

    result, out = run(data, spec_path, input=YES)

    assert result.exit_code == 0, out
    assert "Note: The AI interpretation was left out: it contained numbers." in out
    analysis, report_md = saved(spec_path)
    assert analysis["interpretation"] is None
    assert analysis["decision"]["code"] == "LAUNCH_CANDIDATE"
    assert "AI interpretation" not in report_md


def test_a_result_on_hold_shows_its_direction_so_far(tmp_path, paths):
    """D-42: one line in the terminal; the decision stays on hold."""
    spec_path, _ = paths
    data = results_csv(tmp_path / "interim.csv", {"A": (9000, 900, 90), "B": (9000, 1000, 90)})

    result, out = run(data, spec_path, "--no-llm", input=YES)

    assert result.exit_code == 0, out
    assert f"Decision guidance: {DECISION_LABELS['HOLD']}" in out
    assert (
        "Direction so far (not a conclusion): toward improvement, with 61% of the planned "
        "sample." in " ".join(out.split())
    )
