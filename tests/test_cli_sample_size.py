"""Tests for `expcopilot sample-size` (docs/IMPLEMENTATION_PLAN.md §4.2)."""

import json
import re

import pytest
from typer.testing import CliRunner

from experiment_copilot.cli import app

runner = CliRunner()
# Typer and Rich may color output on CI, so text is compared with ANSI styles removed.
ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")
SIGNUP = ["--baseline", "0.10", "--mde-rel", "0.10", "--daily-users", "2000"]


def run(*args):
    # A wide terminal keeps Rich tables from wrapping values across lines.
    result = runner.invoke(app, ["sample-size", *args], env={"COLUMNS": "200"})
    return result, ANSI_ESCAPE.sub("", result.output)


def run_json(*args):
    result = runner.invoke(app, ["sample-size", *args, "--json"])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def test_signup_example_prints_sample_size_and_duration():
    """Week 1 completion condition in docs/IMPLEMENTATION_PLAN.md §12.1."""
    result, out = run(*SIGNUP)

    assert result.exit_code == 0, out
    assert "14,749 users" in out
    assert "29,498 users" in out
    assert "15 days" in out
    assert "21 days" in out
    assert "Assumptions:" in out


def test_json_records_results_and_where_each_input_came_from():
    data = run_json(*SIGNUP)

    assert data["sample_size"]["n_control"] == 14749
    assert data["sample_size"]["n_treatment"] == 14749
    assert data["duration"]["required_days"] == 15
    assert data["duration"]["recommended_days"] == 21
    assert data["exceeds_max_days"] is False
    assert data["inputs"]["baseline_rate"] == {
        "value": 0.10,
        "source": "user",
        "evidence": "CLI --baseline",
    }
    assert data["inputs"]["mde_type"]["value"] == "relative"
    assert data["inputs"]["alpha"]["source"] == "default"
    assert data["direction"] == "increase"


def test_a_value_given_explicitly_is_user_input_even_if_it_equals_the_default():
    data = run_json(*SIGNUP, "--alpha", "0.05")

    assert data["inputs"]["alpha"]["source"] == "user"


def test_absolute_mde_gives_the_same_result_as_the_equivalent_relative_mde():
    data = run_json("--baseline", "0.10", "--mde-abs", "0.01")

    assert data["sample_size"]["n_control"] == 14749
    assert data["inputs"]["mde_type"]["value"] == "absolute"


def test_decrease_applies_the_mde_downward():
    data = run_json("--baseline", "0.10", "--mde-rel", "0.10", "--decrease")

    assert data["sample_size"]["n_control"] == 13493
    assert data["sample_size"]["p_treatment"] == pytest.approx(0.09)
    assert data["direction"] == "decrease"


def test_without_daily_users_the_duration_is_left_out():
    result, out = run("--baseline", "0.10", "--mde-rel", "0.10")

    assert result.exit_code == 0, out
    assert "pass --daily-users" in out
    assert run_json("--baseline", "0.10", "--mde-rel", "0.10")["duration"] is None


def test_a_duration_over_the_maximum_is_flagged():
    result, out = run("--baseline", "0.10", "--mde-rel", "0.05", "--daily-users", "2000")

    assert result.exit_code == 0, out
    assert "63 days" in out
    assert "Warning: the recommended duration is over 56 days" in out


def test_table_lists_every_mde_candidate():
    data = run_json("--baseline", "0.10", "--table", "--daily-users", "2000")
    result, out = run("--baseline", "0.10", "--table", "--daily-users", "2000")

    assert [o["sample_size"]["n_control"] for o in data["options"]] == [
        356332,
        57760,
        14749,
        6690,
        3839,
        1772,
    ]
    assert result.exit_code == 0, out
    assert "356,332" in out
    assert "over 56 days" in out


@pytest.mark.parametrize(
    "args",
    [
        ["--baseline", "0.10"],  # no MDE
        ["--baseline", "0.10", "--mde-rel", "0.1", "--mde-abs", "0.01"],  # two MDEs
        ["--baseline", "0.10", "--table", "--mde-rel", "0.1"],  # table with an MDE
        ["--baseline", "0.10", "--mde-rel", "0.1", "--alpha", "0.3"],  # outside ALPHA_RANGE
        ["--baseline", "0.10", "--mde-rel", "0.1", "--power", "0.4"],  # outside POWER_RANGE
        ["--baseline", "1.5", "--mde-rel", "0.1"],
        ["--baseline", "0.10", "--mde-rel", "0.1", "--daily-users", "0"],
        ["--mde-rel", "0.1"],  # no baseline
    ],
)
def test_usage_errors_exit_with_code_2(args):
    result, _ = run(*args)

    assert result.exit_code == 2


def test_an_impossible_target_rate_is_an_input_error():
    result, out = run("--baseline", "0.95", "--mde-rel", "0.10")

    assert result.exit_code == 1
    assert "target rate" in out


def test_a_mean_and_its_sd_give_the_continuous_sample_size():
    """§6.2.1: mean 50, SD 100, relative 10% -> 6,280 per group (D-56)."""
    result, out = run("--mean", "50", "--sd", "100", "--mde-rel", "0.1", "--daily-users", "500")

    assert result.exit_code == 0, out
    assert "6,280 users" in out and "12,560 users" in out
    assert "Target value" in out and "55.00 (+5.00, +10.0%)" in out
    assert "26 days" in out
    assert "two-sided normal approximation for a difference in means" in out
    data = run_json("--mean", "50", "--sd", "100", "--mde-abs", "5")
    assert data["sample_size"]["n_control"] == 6280
    assert data["inputs"]["baseline_mean"]["evidence"] == "CLI --mean"


def test_the_mean_table_uses_the_same_grid():
    result, out = run("--mean", "50", "--sd", "100", "--table")

    assert result.exit_code == 0, out
    assert "baseline mean 50.00 (standard deviation 100.00)" in out
    assert "6,280" in out


@pytest.mark.parametrize(
    "args",
    [
        ["--baseline", "0.1", "--mean", "50", "--sd", "100", "--mde-rel", "0.1"],
        ["--mean", "50", "--mde-rel", "0.1"],
        ["--mde-rel", "0.1"],
    ],
)
def test_a_rate_or_a_mean_but_not_both(args):
    result, out = run(*args)

    assert result.exit_code == 2
    assert "Give --baseline for a conversion rate, or both --mean and --sd" in out
