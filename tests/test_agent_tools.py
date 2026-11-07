"""Tests for the design agent tools and evidence checks (docs/IMPLEMENTATION_PLAN.md §5.2, §5.3)."""

import copy
import json

import pytest

from experiment_copilot.agent.tools import TOOL_SCHEMAS, evidence_problem, execute
from experiment_copilot.design import validate_design
from experiment_copilot.models import ExperimentSpec, Source

SIGNUP_MESSAGES = [
    "회원가입 버튼 디자인을 바꾸면 가입 전환율이 오를까?",
    "지금 가입 전환율은 10% 정도고, 가입 페이지에 새로 들어오는 사람은 하루 2,000명쯤이야.",
    "상대 10% 개선으로 하자.",
]
STUDIO_MESSAGES = [
    "수업이 없는 공방에 전화하는 실험을 하고 싶어. 하루 2,000곳은 아니고 몇 곳 정도야.",
    "성공은 배정 후 30일 안에 첫 수업을 올렸는지로 보면 돼.",
]


@pytest.fixture
def empty_inputs(spec_data) -> ExperimentSpec:
    """The signup spec before any number has been recorded (spec_data itself is untouched)."""
    data = copy.deepcopy(spec_data)
    data["inputs"] = {}
    return ExperimentSpec.model_validate(data)


def run(spec, name, messages=SIGNUP_MESSAGES, **arguments):
    return execute(spec, name, json.dumps(arguments, ensure_ascii=False), messages)


def record(spec, *items, messages=SIGNUP_MESSAGES):
    items = [{"field": f, "value": v, "evidence": e} for f, v, e in items]
    return run(spec, "record_inputs", messages, items=items)


# --- evidence rules (§5.3) -----------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value", "evidence", "message"),
    [
        ("baseline_rate", 0.10, "전환율은 10% 정도고", "지금 가입 전환율은 10% 정도고, 좋아"),
        ("daily_eligible_users", 2000, "하루 방문자는 2,000명쯤", "하루 방문자는 2,000명쯤"),
        ("daily_eligible_users", 20000, "2만 명", "대략 2만 명이에요"),
        ("daily_eligible_users", 15000, "1.5만", "1.5만 정도"),
        ("daily_eligible_users", 3000, "3k", "around 3k users a day"),
        ("mde", 0.10, "상대 10% 개선", "상대 10% 개선으로 하자"),
        ("mde", 0.01, "1%p", "절대값으로 1%p요"),
        ("baseline_rate", 0.10, "10퍼센트", "전환율은 10퍼센트"),
        ("baseline_rate", 0.10, "10프로", "한 10프로쯤"),
        ("baseline_rate", 0.10, "１０％", "전환율 １０％"),  # full-width digits
        ("alpha", 0.10, "0.1", "유의수준은 0.1로 해줘"),
        ("mde_type", "relative", "상대 10%", "상대 10% 개선"),
    ],
)
def test_values_stated_by_the_user_are_accepted(field, value, evidence, message):
    assert evidence_problem(field, value, evidence, [message]) is None


@pytest.mark.parametrize(
    ("field", "value", "evidence", "message", "reason"),
    [
        ("baseline_rate", 0.10, "전환율 10%", "전환율은 모르겠어", "not a quote"),  # fabricated
        ("baseline_rate", 0.01, "10%", "전환율 10%", "does not state this number"),
        ("daily_eligible_users", 2, "2", "하루 2,000명", "cuts a number"),
        ("daily_eligible_users", 2, "2,", "하루 2,000명", "cuts a number"),
        ("daily_eligible_users", 0, "000", "하루 2,000명", "cuts a number"),
        ("daily_eligible_users", 2000, "이천 명", "이천 명이요", "in digits"),
        ("daily_eligible_users", 2, "2만", "2만 명", "does not state this number"),
        ("mde_type", "relative", "상대적으로", "잘 모르겠어", "not a quote"),
        ("baseline_rate", 0.10, "   ", "10%", "empty"),
    ],
)
def test_values_without_matching_words_are_rejected(field, value, evidence, message, reason):
    assert reason in evidence_problem(field, value, evidence, [message])


def test_evidence_may_come_from_any_user_message():
    assert evidence_problem("mde", 0.10, "상대 10% 개선", SIGNUP_MESSAGES) is None


# --- record_inputs -------------------------------------------------------------------


def test_recording_the_signup_numbers_produces_the_plan(empty_inputs):
    outcome = record(
        empty_inputs,
        ("baseline_rate", 0.10, "가입 전환율은 10% 정도고"),
        ("daily_eligible_users", 2000, "하루 2,000명쯤이야"),
        ("mde", 0.10, "상대 10% 개선"),
        ("mde_type", "relative", "상대 10% 개선"),
    )

    assert outcome.result["ok"] is True
    assert outcome.result["rejected"] == []
    assert outcome.result["missing_inputs"] == []
    assert outcome.result["plan"]["n_control"] == 14749
    assert outcome.spec.inputs.baseline_rate.source == Source.USER
    assert outcome.spec.inputs.baseline_rate.evidence == "가입 전환율은 10% 정도고"
    assert outcome.spec.plan.recommended_days == 21


def test_rejected_items_are_reported_and_accepted_items_still_apply(empty_inputs):
    outcome = record(
        empty_inputs,
        ("baseline_rate", 0.10, "가입 전환율은 10% 정도고"),
        ("daily_eligible_users", 5000, "하루 5,000명"),  # the user never said this
    )

    assert outcome.result["ok"] is False
    assert outcome.result["applied"] == ["baseline_rate"]
    assert [r["field"] for r in outcome.result["rejected"]] == ["daily_eligible_users"]
    assert outcome.spec.inputs.baseline_rate.value == 0.10
    assert outcome.spec.inputs.daily_eligible_users is None
    assert "daily_eligible_users" in outcome.result["missing_inputs"]


def test_unit_confusion_is_caught_by_the_range_check(empty_inputs):
    outcome = record(empty_inputs, ("baseline_rate", 10, "가입 전환율은 10% 정도고"))

    assert "outside the allowed range (0, 1)" in outcome.result["rejected"][0]["reason"]
    assert outcome.spec.inputs.baseline_rate is None


def test_changing_a_default_needs_the_users_words(empty_inputs):
    messages = [*SIGNUP_MESSAGES, "유의수준은 0.1로 해줘"]

    unsupported = record(empty_inputs, ("alpha", 0.10, "알파 0.1"))
    supported = record(empty_inputs, ("alpha", 0.10, "유의수준은 0.1로"), messages=messages)

    assert unsupported.spec.inputs.alpha.source == Source.DEFAULT
    assert supported.spec.inputs.alpha.value == 0.10
    assert supported.spec.inputs.alpha.source == Source.USER
    assert "D013" in [issue["code"] for issue in supported.result["issues"]]


@pytest.mark.parametrize(
    ("item", "reason"),
    [
        (("mde_type", "percent", "상대 10% 개선"), "'relative' or 'absolute'"),
        (("daily_eligible_users", 2000.5, "하루 2,000명쯤이야"), "whole number"),
        (("mde", "ten", "상대 10% 개선"), "must be a number"),
        (("alpha", 0.3, "0.3"), "not a quote"),
    ],
)
def test_bad_values_are_rejected_with_a_reason(empty_inputs, item, reason):
    outcome = record(empty_inputs, item)

    assert reason in outcome.result["rejected"][0]["reason"]


# --- other tools ---------------------------------------------------------------------


def test_update_experiment_changes_only_the_given_fields(spec_data):
    spec = ExperimentSpec.model_validate(spec_data)

    outcome = run(spec, "update_experiment", title="New title", hypothesis={"change": "Bigger"})

    assert outcome.spec.title == "New title"
    assert outcome.spec.hypothesis.change == "Bigger"
    assert outcome.spec.hypothesis.population == spec.hypothesis.population
    assert outcome.spec.variants == spec.variants
    assert outcome.result["applied"] == ["title", "hypothesis"]


def test_update_experiment_records_the_discovery_items(spec_data):
    """D-38, D-40: context, unit, measurement window and risks."""
    for name in ("context", "measurement_window"):
        spec_data.pop(name)
    spec = ExperimentSpec.model_validate(spec_data)
    assert {"D016", "D017"} <= {issue.code for issue in validate_design(spec)}

    outcome = run(
        spec,
        "update_experiment",
        STUDIO_MESSAGES,
        context={"decision": "전화 프로그램을 확대할지"},
        randomization_unit=" 고객사 ",
        measurement_window="배정 후 30일",
        risks=["입점 담당자가 대조군에도 전화할 수 있음: 대조군 목록을 주지 않는다"],
    )

    assert outcome.spec.context.decision == "전화 프로그램을 확대할지"
    assert outcome.spec.context.situation == ""
    assert outcome.spec.randomization_unit == "고객사"
    assert outcome.spec.measurement_window == "배정 후 30일"
    assert len(outcome.spec.risks) == 1
    assert outcome.result["applied"] == [
        "context",
        "randomization_unit",
        "measurement_window",
        "risks",
    ]
    assert not {"D016", "D017"} & {issue["code"] for issue in outcome.result["issues"]}


def test_free_text_cannot_carry_numbers_the_user_never_said(spec_data):
    """CLAUDE.md rule 2: a model-chosen window ("7 days") is rejected, the rest applies."""
    spec = ExperimentSpec.model_validate(spec_data)

    outcome = run(
        spec,
        "update_experiment",
        title="Kept",
        measurement_window="가입 페이지 첫 방문 후 7일",
        hypothesis={"expected_effect": "가입률이 10%에서 11%로 오른다"},
        risks=["주 3회 점검한다"],
    )

    rejected = {item["field"]: item["reason"] for item in outcome.result["rejected"]}
    assert set(rejected) == {"measurement_window", "hypothesis", "risks"}
    assert "7" in rejected["measurement_window"] and "11" in rejected["hypothesis"]
    assert outcome.spec.title == "Kept"
    assert outcome.spec.measurement_window == spec.measurement_window
    assert outcome.spec.hypothesis == spec.hypothesis
    assert outcome.result["ok"] is False


def test_numbers_the_user_said_are_allowed_in_any_form(spec_data):
    spec = ExperimentSpec.model_validate(spec_data)

    outcome = run(
        spec,
        "update_experiment",
        STUDIO_MESSAGES,
        measurement_window="배정 후 ３０일",  # full-width digits
        context={"situation": "하루 2,000곳 중 일부가 미개설", "decision": "error_v2 지표로 판단"},
    )

    assert outcome.result["rejected"] == []
    assert outcome.spec.measurement_window == "배정 후 ３０일"


def test_metric_definitions_cannot_carry_unsaid_numbers(spec_data):
    spec = ExperimentSpec.model_validate(spec_data)
    metrics = [dict(m) for m in spec_data["metrics"]]
    metrics[0]["definition"] = "가입 페이지 방문 후 7일 안에 가입한 비율"

    outcome = run(spec, "set_metrics", metrics=metrics)

    assert outcome.result["rejected"][0]["field"] == "metrics"
    assert outcome.spec.metrics == spec.metrics


def test_a_partial_context_keeps_the_other_field(spec_data):
    spec = ExperimentSpec.model_validate(spec_data)

    outcome = run(spec, "update_experiment", context={"situation": "새 상황"})

    assert outcome.spec.context.situation == "새 상황"
    assert outcome.spec.context.decision == spec.context.decision


def test_an_empty_unit_name_is_rejected(spec_data):
    spec = ExperimentSpec.model_validate(spec_data)

    outcome = run(spec, "update_experiment", randomization_unit="  ", title="Kept")

    assert outcome.spec.randomization_unit == "user"
    assert outcome.spec.title == "Kept"
    assert outcome.result["rejected"][0]["field"] == "randomization_unit"


def test_partial_hypothesis_on_an_empty_spec_leaves_the_rest_blank(spec_data):
    spec_data["hypothesis"] = None
    spec = ExperimentSpec.model_validate(spec_data)

    outcome = run(spec, "update_experiment", hypothesis={"change": "New button"})

    assert outcome.spec.hypothesis.change == "New button"
    assert outcome.spec.hypothesis.population == ""
    assert "D011" in [issue["code"] for issue in outcome.result["issues"]]


def test_slug_sets_the_id_and_a_bad_slug_is_rejected(spec_data):
    spec = ExperimentSpec.model_validate(spec_data)

    good = run(spec, "update_experiment", slug="signup-cta")
    bad = run(spec, "update_experiment", slug="Signup CTA!", title="Kept")

    assert good.spec.id == "20261024-signup-cta"
    assert bad.spec.id == spec.id
    assert bad.spec.title == "Kept"
    assert bad.result["rejected"][0]["field"] == "slug"


def test_set_metrics_replaces_the_list_and_reports_issues(spec_data):
    spec = ExperimentSpec.model_validate(spec_data)
    only_secondary = [{**spec_data["metrics"][0], "role": "secondary"}]

    outcome = run(spec, "set_metrics", metrics=only_secondary)

    assert [m.role for m in outcome.spec.metrics] == ["secondary"]
    assert "D002" in [issue["code"] for issue in outcome.result["issues"]]
    assert outcome.result["plan"] is None


def test_mde_tradeoff_uses_the_primary_metric_direction(spec_data):
    spec_data["metrics"][0]["desired_direction"] = "decrease"
    spec = ExperimentSpec.model_validate(spec_data)

    outcome = run(spec, "mde_tradeoff")

    assert outcome.result["direction"] == "decrease"
    rows = outcome.result["rows"]
    assert [row["relative_mde"] for row in rows] == [0.02, 0.05, 0.10, 0.15, 0.20, 0.30]
    assert rows[2]["n_control"] == 13493
    assert outcome.spec == spec  # a computation, not a change


@pytest.mark.parametrize(
    ("change", "error"),
    [
        (lambda d: d["inputs"].pop("baseline_rate"), "Record baseline_rate first"),
        (lambda d: d["metrics"].pop(0), "primary metric first"),
    ],
)
def test_mde_tradeoff_explains_what_is_missing(spec_data, change, error):
    change(spec_data)

    outcome = run(ExperimentSpec.model_validate(spec_data), "mde_tradeoff")

    assert error in outcome.result["error"]


def test_finalize_hands_over_to_the_user_only_without_errors(spec_data, empty_inputs):
    ready = run(ExperimentSpec.model_validate(spec_data), "finalize_design")
    not_ready = run(empty_inputs, "finalize_design")

    assert ready.finalize is True and ready.result["ok"] is True
    assert not_ready.finalize is False and not_ready.result["ok"] is False
    assert "D004" in [issue["code"] for issue in not_ready.result["issues"]]


@pytest.mark.parametrize(
    ("name", "arguments", "error"),
    [
        ("drop_database", "{}", "Unknown tool"),
        ("record_inputs", "{not json", "Invalid arguments"),
        ("record_inputs", '{"items": [{"field": "colour", "value": 1, "evidence": "x"}]}', "field"),
        ("set_metrics", '{"metrics": [{"name": "x"}]}', "metrics.0.role"),
        ("mde_tradeoff", '{"mde": 0.1}', "Invalid arguments"),  # calculations take no numbers
    ],
)
def test_bad_calls_change_nothing_and_say_what_is_wrong(spec_data, name, arguments, error):
    spec = ExperimentSpec.model_validate(spec_data)

    outcome = execute(spec, name, arguments, SIGNUP_MESSAGES)

    assert outcome.spec == spec
    assert outcome.result["ok"] is False
    assert error in outcome.result["error"]


def test_tools_do_not_modify_the_spec_they_are_given(spec_data):
    spec = ExperimentSpec.model_validate(spec_data)
    before = spec.model_copy(deep=True)

    run(spec, "update_experiment", title="Changed")
    record(spec, ("baseline_rate", 0.10, "가입 전환율은 10% 정도고"))

    assert spec == before


def test_tool_schemas_describe_five_tools_and_computing_tools_take_no_arguments():
    by_name = {schema["function"]["name"]: schema["function"] for schema in TOOL_SCHEMAS}

    assert list(by_name) == [
        "update_experiment",
        "set_metrics",
        "record_inputs",
        "mde_tradeoff",
        "finalize_design",
    ]
    assert by_name["mde_tradeoff"]["parameters"]["properties"] == {}
    assert by_name["finalize_design"]["parameters"]["properties"] == {}
    assert all(f["description"] and f["parameters"]["type"] == "object" for f in by_name.values())
