"""The design tools and a guardrail's margin and baseline (docs/IMPLEMENTATION_PLAN.md §5.2,
§5.3, D-63): record_inputs with `metric`, its evidence and target checks, and set_metrics
clearing the inputs of a guardrail it removes or retypes."""

import copy
import json

import pytest

from experiment_copilot.agent.tools import TOOL_SCHEMAS, execute
from experiment_copilot.models import ExperimentSpec

MESSAGES = [
    "회원가입 버튼 디자인을 바꾸면 가입 전환율이 오를까?",
    "가입 오류율은 지금 1% 정도인데, 0.5%p 넘게 늘면 안 돼요.",
    "매출은 3% 넘게 줄면 곤란하고, 평균 50,000원에 표준편차 80,000원쯤이에요.",
]


@pytest.fixture
def spec(spec_data) -> ExperimentSpec:
    data = copy.deepcopy(spec_data)
    data["metrics"].append(
        {
            "name": "revenue",
            "role": "guardrail",
            "type": "continuous",
            "definition": "Revenue per visitor",
            "data_source": "orders table",
            "desired_direction": "increase",
        }
    )
    return ExperimentSpec.model_validate(data)


def record(spec, *items, messages=MESSAGES):
    keys = ("metric", "field", "value", "evidence")
    arguments = {"items": [dict(zip(keys, item, strict=True)) for item in items]}
    return execute(spec, "record_inputs", json.dumps(arguments, ensure_ascii=False), messages)


def test_a_guardrails_margin_and_baseline_are_recorded_from_the_users_words(spec):
    outcome = record(
        spec,
        ("had_error", "margin", 0.005, "0.5%p 넘게 늘면 안 돼요"),
        ("had_error", "margin_type", "absolute", "0.5%p 넘게 늘면 안 돼요"),
        ("had_error", "baseline_rate", 0.01, "가입 오류율은 지금 1% 정도"),
        ("revenue", "margin", 0.03, "3% 넘게 줄면 곤란하고"),
        ("revenue", "margin_type", "relative", "3% 넘게 줄면 곤란하고"),
        ("revenue", "baseline_mean", 50000, "평균 50,000원"),
        ("revenue", "baseline_sd", 80000, "표준편차 80,000원"),
    )

    assert outcome.result["ok"], outcome.result
    assert outcome.result["applied"][0] == "had_error.margin"
    entry = outcome.spec.inputs.guardrails["had_error"]
    assert (entry.margin.value, entry.margin.source) == (0.005, "user")
    assert entry.margin.evidence == "0.5%p 넘게 늘면 안 돼요"
    assert outcome.spec.inputs.guardrails["revenue"].baseline_sd.value == 80000
    assert [n.metric for n in outcome.spec.plan.needs] == ["signup", "had_error", "revenue"]
    assert outcome.shown is not None  # the plan changed, so the user sees the new table
    assert outcome.shown.notes[0] == "The plan uses the largest sample any test needs:"


@pytest.mark.parametrize(
    ("item", "reason"),
    [
        ((None, "margin", 0.005, "0.5%p 넘게"), "set metric to the guardrail's name"),
        (("signup", "margin", 0.005, "0.5%p 넘게"), "not a binary, continuous or ratio guardrail"),
        (("nothing", "margin", 0.005, "0.5%p 넘게"), "add it with set_metrics first"),
        (("had_error", "mde", 0.005, "0.5%p 넘게"), "A guardrail takes only margin"),
        (("had_error", "baseline_mean", 1, "1% 정도"), "0/1 guardrail's baseline is baseline_rate"),
        (("revenue", "baseline_rate", 0.03, "3% 넘게"), "baseline_mean and baseline_sd"),
        (("had_error", "margin", 0.004, "0.5%p 넘게"), "does not state this number"),
        (("had_error", "margin", 0.005, "0.6%p 넘게"), "not a quote"),
        (("had_error", "margin_type", "both", "0.5%p 넘게"), "'relative' or 'absolute'"),
        (("had_error", "margin", 0, "0.5%p 넘게 늘면 안 돼요"), "does not state this number"),
    ],
)
def test_a_guardrail_input_that_does_not_fit_is_rejected(spec, item, reason):
    outcome = record(spec, item)

    [rejected] = outcome.result["rejected"]
    assert reason in rejected["reason"]
    assert outcome.spec.inputs.guardrails == {}


def test_a_margin_of_zero_is_rejected_even_when_said(spec):
    said = ["오류율은 조금도 늘면 안 돼요, 허용 폭은 0이에요"]

    outcome = record(spec, ("had_error", "margin", 0, "허용 폭은 0이에요"), messages=said)

    assert "> 0" in outcome.result["rejected"][0]["reason"]


def test_a_guardrails_baseline_cannot_be_an_assumption(spec):
    arguments = {
        "items": [
            {
                "metric": "had_error",
                "field": "baseline_rate",
                "value": 0.01,
                "evidence": "가입 오류율은 지금 1% 정도",
                "assumed": True,
            }
        ]
    }

    outcome = execute(spec, "record_inputs", json.dumps(arguments, ensure_ascii=False), MESSAGES)

    assert outcome.result["rejected"][0]["reason"] == (
        "A guardrail's baseline cannot be recorded as an assumption."
    )


def test_the_tool_schema_offers_metric_and_the_margin_fields():
    schema = next(s for s in TOOL_SCHEMAS if s["function"]["name"] == "record_inputs")
    item = schema["function"]["parameters"]["$defs"]["InputItem"]["properties"]

    assert "metric" in item
    assert {"margin", "margin_type"} <= set(item["field"]["enum"])


def test_set_metrics_clears_the_inputs_of_a_guardrail_it_removes_or_retypes(spec):
    recorded = record(
        spec,
        ("had_error", "margin", 0.005, "0.5%p 넘게 늘면 안 돼요"),
        ("revenue", "margin", 0.03, "3% 넘게 줄면 곤란하고"),
    ).spec
    # data_source must quote the user (D-59); these messages do not name one.
    metrics = [m.model_dump(exclude_none=True, exclude={"data_source"}) for m in recorded.metrics]
    metrics = [m for m in metrics if m["name"] != "revenue"]  # removed
    metrics[1]["type"] = "continuous"  # had_error retyped

    outcome = execute(recorded, "set_metrics", json.dumps({"metrics": metrics}), MESSAGES)

    assert outcome.result["ok"]
    assert outcome.result["cleared"] == [
        "guardrail inputs of had_error",
        "guardrail inputs of revenue",
    ]
    assert outcome.spec.inputs.guardrails == {}


def test_set_metrics_keeps_the_inputs_of_an_unchanged_guardrail(spec):
    recorded = record(spec, ("had_error", "margin", 0.005, "0.5%p 넘게 늘면 안 돼요")).spec
    # data_source must quote the user (D-59); these messages do not name one.
    metrics = [m.model_dump(exclude_none=True, exclude={"data_source"}) for m in recorded.metrics]
    metrics[1]["definition"] = "Share of visitors who see an error page"

    outcome = execute(recorded, "set_metrics", json.dumps({"metrics": metrics}), MESSAGES)

    assert "cleared" not in outcome.result
    assert outcome.spec.inputs.guardrails["had_error"].margin.value == 0.005
