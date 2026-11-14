"""Tests for agent.interpret with a fake LLM (docs/IMPLEMENTATION_PLAN.md §5.6, §9.5)."""

import json

import pytest
from csvdata import ANALYZED_AT, SCENARIO_B, designed_spec, results_csv
from fakes import FakeLLMClient, call, text

from experiment_copilot.agent.client import LLMError
from experiment_copilot.agent.interpret import TOOL, TOOL_CHOICE, interpret, payload
from experiment_copilot.agent.prompts import INTERPRET_SYSTEM_PROMPT
from experiment_copilot.analysis import analyze
from experiment_copilot.data import check_quality, load_csv

YES = {f"U0{i}": "yes" for i in range(1, 5)}


@pytest.fixture
def analyzed(tmp_path, spec_data):
    """Scenario B, a launch candidate; the guardrail's name contains a digit."""
    spec_data["metrics"][1] |= {"name": "error_v2", "column": "had_error"}
    spec = designed_spec(spec_data)
    loaded = load_csv(results_csv(tmp_path / "results.csv", SCENARIO_B))
    return analyze(spec, loaded, check_quality(loaded, spec), YES, ANALYZED_AT), spec


def answer(**changes):
    args = {
        "decision_echo": "LAUNCH_CANDIDATE",
        "validity_echo": "valid",
        "summary": "The new button looks better for signups.",
        "interpretation": "The signup rate rose, and error_v2 shows no clear change.",
        "limitations": ["Novelty may fade."],
        "next_actions": ["Watch error_v2 after launch."],
    }
    return call("write_interpretation", **(args | changes))


def test_a_checked_interpretation_is_kept(analyzed):
    result, spec = analyzed
    fake = FakeLLMClient([answer()])

    note, warning = interpret(fake, result, spec)

    assert warning is None
    assert note.summary == "The new button looks better for signups."
    assert note.next_actions == ["Watch error_v2 after launch."]
    assert note.model == "fake-model"
    request = fake.requests[0]
    assert request["tools"] == [TOOL]
    assert request["tool_choice"] == TOOL_CHOICE
    assert request["messages"][0] == {"role": "system", "content": INTERPRET_SYSTEM_PROMPT}


@pytest.mark.parametrize("changes", [{"decision_echo": "HOLD"}, {"validity_echo": "incomplete"}])
def test_an_echo_that_differs_from_the_code_is_dropped_without_retry(analyzed, changes):
    result, spec = analyzed
    fake = FakeLLMClient([answer(**changes), answer()])

    note, warning = interpret(fake, result, spec)

    assert note is None
    assert "did not match the decision guidance" in warning
    assert len(fake.requests) == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"summary": "Signups rose by 1.1 points."},
        {"interpretation": "p is below 0.05."},
        {"limitations": ["Only 3 weeks of data."]},
        {"next_actions": ["Recheck in 7 days."]},
        {"summary": "Signups rose by ３ points."},  # full-width digit
    ],
)
def test_digits_get_one_retry(analyzed, changes):
    result, spec = analyzed
    fake = FakeLLMClient([answer(**changes), answer()])

    note, warning = interpret(fake, result, spec)

    assert (note is not None, warning) == (True, None)
    retry = fake.requests[1]["messages"]
    assert retry[-1]["role"] == "tool"
    assert "contains digits" in retry[-1]["content"]
    assert "to variants by key, never by their description" in retry[-1]["content"]


def test_digits_from_a_variant_description_are_still_digits_so_variants_go_by_key(analyzed):
    """A description such as a trial length is design text, yet its digits are not allowed
    (D-26): the prompt and the retry ask for the variant's key instead (§5.6)."""
    result, spec = analyzed
    longer = spec.variants[1].model_copy(update={"description": "A 14-day trial"})
    spec = spec.model_copy(update={"variants": [spec.variants[0], longer]})
    first, second = answer(summary="The 14-day trial did better."), answer(summary="B did better.")
    fake = FakeLLMClient([first, second])

    note, warning = interpret(fake, result, spec)

    system, retry = fake.requests[0]["messages"][0], fake.requests[1]["messages"][-1]
    assert (note.summary, warning) == ("B did better.", None)
    assert "to variants by key (variants[].key), never by their description" in system["content"]
    assert "to variants by key" in retry["content"]


def test_digits_twice_leave_the_interpretation_out(analyzed):
    result, spec = analyzed
    fake = FakeLLMClient([answer(summary="Up 1 point."), answer(summary="Up 2 points.")])

    note, warning = interpret(fake, result, spec)

    assert note is None
    assert warning == "The AI interpretation was left out: it contained numbers."
    assert len(fake.requests) == 2


def test_digits_inside_metric_names_and_variant_keys_are_allowed(analyzed):
    result, spec = analyzed

    note, _ = interpret(FakeLLMClient([answer()]), result, spec)

    assert "error_v2" in note.interpretation


def test_a_malformed_call_or_plain_text_gets_one_retry(analyzed):
    result, spec = analyzed

    for first in (call("write_interpretation", summary="only this"), text("Here you go.")):
        fake = FakeLLMClient([first, answer()])
        note, warning = interpret(fake, result, spec)

        assert (note is not None, warning) == (True, None)
        assert len(fake.requests) == 2


def test_two_malformed_replies_leave_the_interpretation_out(analyzed):
    result, spec = analyzed
    fake = FakeLLMClient([text("no"), text("still no")])

    note, warning = interpret(fake, result, spec)

    assert note is None
    assert "did not return an interpretation" in warning


def test_an_api_error_leaves_the_interpretation_out(analyzed):
    result, spec = analyzed

    class Failing(FakeLLMClient):
        def complete(self, messages, tools=None, tool_choice=None):
            raise LLMError("Could not reach the OpenAI API.")

    note, warning = interpret(Failing([]), result, spec)

    assert note is None
    assert warning == "The AI interpretation was left out: Could not reach the OpenAI API."


def test_the_payload_has_aggregates_and_design_text_only(analyzed):
    result, spec = analyzed

    sent = payload(result, spec)
    dumped = json.dumps(sent, ensure_ascii=False)

    assert set(sent) == {
        "request",
        "context",
        "hypothesis",
        "variants",
        "randomization_unit",
        "metrics",
        "measurement_window",
        "risks",
        "planned",
        "srm",
        "results",
        "validity",
        "decision",
    }
    assert "A000001" not in dumped and "B000001" not in dumped  # user ids
    assert result.input.sha256 not in dumped and "results.csv" not in dumped
    assert len(dumped) < 20_000  # no rows: the CSV has 29,560 of them


def test_no_user_id_reaches_the_model(tmp_path, spec_data):
    spec = designed_spec(spec_data)
    rows = ["A000001,B,0,0"]  # cross-assigned: its id is in the quality check data
    loaded = load_csv(results_csv(tmp_path / "results.csv", SCENARIO_B, rows))
    quality = check_quality(loaded, spec)
    result = analyze(spec, loaded, quality, YES, ANALYZED_AT)
    hold = answer(
        decision_echo="HOLD",
        validity_echo="invalid",
        interpretation="The data has a problem, so there is no conclusion yet.",
        next_actions=["Fix the source data."],
    )
    fake = FakeLLMClient([hold])

    interpret(fake, result, spec)

    assert quality.cross_assigned_examples == ("A000001",)
    assert "A000001" not in json.dumps(fake.requests, ensure_ascii=False)
