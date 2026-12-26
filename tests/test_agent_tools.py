"""Tests for the design agent tools and evidence checks (docs/IMPLEMENTATION_PLAN.md §5.2, §5.3)."""

import copy
import json

import pytest
from fakes import unsourced

from experiment_copilot import config
from experiment_copilot.agent.evidence import evidence_problem
from experiment_copilot.agent.tools import TOOL_SCHEMAS, execute
from experiment_copilot.design import validate_design
from experiment_copilot.models import ExperimentSpec, Source
from experiment_copilot.stats import duration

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


def test_where_the_data_is_recorded_is_saved_in_the_users_words(spec_data):
    """D-55: where the assignment and each metric are recorded; D020 and D021 go away."""
    spec_data.pop("assignment_source")
    metrics = [{k: v for k, v in m.items() if k != "data_source"} for m in spec_data["metrics"]]
    spec = ExperimentSpec.model_validate(spec_data | {"metrics": metrics})
    assert {"D020", "D021"} <= {issue.code for issue in validate_design(spec)}

    said = ["배정은 CRM의 실험 그룹 필드에 남고, 결과는 CRM 통화 기록에서 뽑아."]
    updated = run(spec, "update_experiment", said, assignment_source="CRM의 실험 그룹 필드")
    sourced = [m | {"data_source": "CRM 통화 기록"} for m in metrics]
    outcome = run(updated.spec, "set_metrics", said, metrics=sourced)

    assert updated.result["applied"] == ["assignment_source"]
    assert outcome.spec.assignment_source == "CRM의 실험 그룹 필드"
    assert {m.data_source for m in outcome.spec.metrics} == {"CRM 통화 기록"}
    assert not {"D020", "D021"} & {issue["code"] for issue in outcome.result["issues"]}


def test_data_sources_cannot_carry_unsaid_numbers(spec_data):
    spec = ExperimentSpec.model_validate(spec_data)
    metrics = [dict(m) for m in spec_data["metrics"]]
    metrics[0]["data_source"] = "events 테이블, 최근 90일"

    by_metric = run(spec, "set_metrics", metrics=metrics)
    by_assignment = run(spec, "update_experiment", assignment_source="배정 표, 매일 3시 갱신")

    assert by_metric.result["rejected"][0]["field"] == "metrics"
    assert by_assignment.result["rejected"][0]["field"] == "assignment_source"
    assert by_metric.spec.metrics == spec.metrics
    assert by_assignment.spec.assignment_source == spec.assignment_source


# --- data sources and names (D-59) ---------------------------------------------------

SOURCES_SAID = ["가입은 signup_completed 이벤트로 남고, 우리 데이터 열 이름은 가입 완료 여부야."]


@pytest.mark.parametrize(
    ("source", "applied"),
    [("signup_completed 이벤트", True), ("주문 데이터베이스", False), ("미정", False)],
)
def test_a_data_source_must_be_the_users_words(spec_data, source, applied):
    metrics = unsourced(spec_data["metrics"])
    metrics[0]["data_source"] = source

    outcome = run(
        ExperimentSpec.model_validate(spec_data), "set_metrics", SOURCES_SAID, metrics=metrics
    )

    assert (outcome.result["applied"] == ["metrics"]) is applied
    if not applied:
        assert "only in the user's own words" in outcome.result["rejected"][0]["reason"]


def test_an_unsaid_assignment_source_is_refused_and_the_rest_applies(spec_data):
    spec = ExperimentSpec.model_validate(spec_data)

    outcome = run(spec, "update_experiment", SOURCES_SAID, title="Kept", assignment_source="미정")

    assert outcome.result["applied"] == ["title"]
    assert outcome.result["rejected"][0]["field"] == "assignment_source"
    assert outcome.spec.assignment_source == spec.assignment_source


@pytest.mark.parametrize(
    ("change", "applied", "words"),
    [
        ({"name": "개설 여부"}, False, "snake_case"),
        ({"name": "Signup"}, False, "snake_case"),
        ({"name": "signup_7d"}, True, None),
        ({"column": "개설 여부 (공방별 0/1)"}, False, "column '개설 여부 (공방별 0/1)'"),
        ({"column": "가입_완료"}, True, None),
        ({"column": "가입 완료 여부"}, True, None),  # the user's own column name
        ({"column": "sessions per user"}, False, "letters, digits and _"),
    ],
)
def test_metric_and_column_names(spec_data, change, applied, words):
    metrics = unsourced(spec_data["metrics"])
    metrics[0] |= change

    outcome = run(
        ExperimentSpec.model_validate(spec_data), "set_metrics", SOURCES_SAID, metrics=metrics
    )

    assert (outcome.result["applied"] == ["metrics"]) is applied
    if words:
        assert words in outcome.result["rejected"][0]["reason"]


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
    only_secondary = [{**unsourced(spec_data["metrics"])[0], "role": "secondary"}]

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


def test_tool_schemas_describe_eight_tools_and_computing_tools_take_no_arguments():
    by_name = {schema["function"]["name"]: schema["function"] for schema in TOOL_SCHEMAS}

    assert list(by_name) == [
        "update_experiment",
        "set_metrics",
        "record_inputs",
        "mde_tradeoff",
        "feasibility",
        "offer_choices",
        "finalize_design",
        "pause_design",
    ]
    for name in ("mde_tradeoff", "feasibility", "finalize_design"):
        assert by_name[name]["parameters"]["properties"] == {}
    assert all(f["description"] and f["parameters"]["type"] == "object" for f in by_name.values())


# --- P4: volume per period, feasibility, computed tables, pausing (D-43 to D-47) -------

MONTHLY_MESSAGES = [*SIGNUP_MESSAGES, "대상 공방은 한 달에 13곳 정도 생겨."]
SIGNUP_NUMBERS = (
    ("baseline_rate", 0.10, "가입 전환율은 10% 정도고"),
    ("mde", 0.10, "상대 10% 개선"),
    ("mde_type", "relative", "상대 10% 개선"),
)


def test_a_monthly_figure_is_kept_as_said_and_the_code_works_out_the_days(empty_inputs):
    outcome = record(
        empty_inputs,
        *SIGNUP_NUMBERS,
        ("monthly_eligible_users", 13, "한 달에 13곳"),
        messages=MONTHLY_MESSAGES,
    )

    inputs, plan = outcome.spec.inputs, outcome.spec.plan
    assert outcome.result["rejected"] == []
    assert inputs.monthly_eligible_users.value == 13
    assert inputs.monthly_eligible_users.evidence == "한 달에 13곳"
    assert inputs.daily_eligible() == pytest.approx(13 / 30)
    assert plan.required_days == duration(plan.n_total, 13 / 30, 1.0).required_days
    assert "daily_eligible_users" not in outcome.result["missing_inputs"]


def test_recording_another_period_replaces_the_earlier_figure(spec_data):
    spec = ExperimentSpec.model_validate(spec_data)  # 2,000 a day

    outcome = record(
        spec, ("monthly_eligible_users", 13, "한 달에 13곳"), messages=MONTHLY_MESSAGES
    )

    assert outcome.result["replaced"] == ["daily_eligible_users"]
    assert outcome.spec.inputs.daily_eligible_users is None
    assert outcome.spec.inputs.monthly_eligible_users.value == 13
    assert "D018" not in [issue.code for issue in outcome.spec.validation]


@pytest.mark.parametrize("field", ["weekly_eligible_users", "monthly_eligible_users"])
def test_a_period_figure_must_be_a_whole_number(empty_inputs, field):
    messages = ["한 달에 13.5곳"]

    outcome = record(empty_inputs, (field, 13.5, "13.5곳"), messages=messages)

    assert outcome.result["rejected"][0]["reason"] == f"{field} must be a whole number."


def test_a_new_or_changed_plan_is_shown_as_the_code_computed_it(empty_inputs, spec_data):
    partial = record(empty_inputs, *SIGNUP_NUMBERS[:2]).spec  # no plan yet
    completed = record(partial, SIGNUP_NUMBERS[2])
    renamed = run(completed.spec, "update_experiment", title="Renamed")

    assert completed.shown.title == "Computed by code: sample size and duration"
    rows = dict(completed.shown.rows)
    assert rows["Control group"] == "14,749 users"
    assert rows["Required duration"] == "not estimated (new eligible units missing)"
    assert renamed.shown is None  # the numbers did not change


def test_mde_tradeoff_shows_its_rows(spec_data):
    outcome = run(ExperimentSpec.model_validate(spec_data), "mde_tradeoff")

    assert outcome.shown.title == "Computed by code: sample size by MDE"
    assert [row[0] for row in outcome.shown.rows] == [
        "+2.0%",
        "+5.0%",
        "+10.0%",
        "+15.0%",
        "+20.0%",
        "+30.0%",
    ]
    assert outcome.shown.rows[2][2] == "14,749"


def test_feasibility_without_a_baseline_covers_the_baseline_grid(empty_inputs):
    spec = record(
        empty_inputs, ("monthly_eligible_users", 13, "한 달에 13곳"), messages=MONTHLY_MESSAGES
    ).spec

    outcome = run(spec, "feasibility", messages=MONTHLY_MESSAGES)

    result = outcome.result
    assert result["ok"] is True and result["baseline_known"] is False
    assert [row["baseline_rate"] for row in result["rows"]] == list(config.BASELINE_GRID)
    assert [p["days"] for p in result["periods"]] == [91, 182, 364]
    # Totals and names come from the code, so the model need not add or convert (D-45).
    assert result["periods"][0] == {
        "days": 91,
        "name": "3 months (91 days)",
        "n_control": 20,
        "n_treatment": 19,
        "n_total": 39,
    }
    thirty = result["rows"][config.BASELINE_GRID.index(0.30)]
    assert [cell["days"] for cell in thirty["by_period"]] == [91, 182, 364]
    assert thirty["by_period"][2]["smallest_detectable_rate"] == pytest.approx(0.515094, abs=1e-6)
    assert "Do not restate or add up its numbers" in result["note"]
    assert outcome.spec == spec  # a computation, not a change
    shown = outcome.shown
    assert shown.title == "Computed by code: the smallest change each period can detect"
    assert shown.columns == (
        "Baseline rate",
        "3 months (91 days)",
        "6 months (182 days)",
        "12 months (364 days)",
    )
    assert shown.rows[0] == ("Control / treatment", "20 / 19", "39 / 39", "79 / 78")
    # 30% over a year: only a large change (78 per group; brentq gives 0.515094)
    assert shown.rows[4][3] == "51.51% (+21.51 pp)"
    assert "The baseline rate is not known yet, so several are shown." in shown.notes


def test_feasibility_with_a_known_baseline_has_one_row(spec_data):
    outcome = run(ExperimentSpec.model_validate(spec_data), "feasibility")

    assert outcome.result["baseline_known"] is True
    assert [row["baseline_rate"] for row in outcome.result["rows"]] == [0.10]
    assert [p["days"] for p in outcome.result["periods"]] == [14, 28, 56]


@pytest.mark.parametrize(
    ("change", "error"),
    [
        (lambda d: d["inputs"].pop("daily_eligible_users"), "new eligible units"),
        (lambda d: d.update(metrics=[]), "primary metric"),
    ],
)
def test_feasibility_explains_what_is_missing(spec_data, change, error):
    change(spec_data)

    outcome = run(ExperimentSpec.model_validate(spec_data), "feasibility")

    assert error in outcome.result["error"]
    assert outcome.shown is None


def test_feasibility_is_shown_in_the_request_language(spec_data_ko):
    outcome = run(ExperimentSpec.model_validate(spec_data_ko), "feasibility")

    assert outcome.shown.title == "코드 계산: 기간별로 확인할 수 있는 가장 작은 변화"
    assert outcome.shown.columns[1] == "2주"


def test_pause_design_ends_without_changing_the_spec(empty_inputs):
    messages = [*SIGNUP_MESSAGES, "알겠어, 여기서 멈추고 알아본 뒤에 다시 할게."]

    outcome = run(empty_inputs, "pause_design", messages, user_agreed="여기서 멈추고")

    assert outcome.pause is True and outcome.result["ok"] is True
    assert outcome.spec == empty_inputs


@pytest.mark.parametrize("agreed", ["여기서 멈추고", "  ", "기준 전환율을 모르겠어"])
def test_pause_design_needs_the_users_agreement_from_their_latest_message(empty_inputs, agreed):
    """D-47: a quote from an earlier message, or none, does not end the conversation."""
    messages = ["기준 전환율을 모르겠어", "과거 기록으로도 알 수 없어."]

    outcome = run(empty_inputs, "pause_design", messages, user_agreed=agreed)

    assert outcome.pause is False
    assert "Ask the user whether to stop here" in outcome.result["error"]


ASSUMING = [*SIGNUP_MESSAGES, "모르니까 30% 정도로 가정하고 가자."]


def test_an_assumed_baseline_is_recorded_as_an_assumption(empty_inputs):
    """D-49: the user's own words, marked as their assumption, with a D019 warning."""
    outcome = run(
        empty_inputs,
        "record_inputs",
        ASSUMING,
        items=[
            {"field": "baseline_rate", "value": 0.3, "evidence": "30% 정도로 가정", "assumed": True}
        ],
    )

    baseline = outcome.spec.inputs.baseline_rate
    assert (baseline.value, baseline.source, baseline.evidence) == (
        0.3,
        "assumed",
        "30% 정도로 가정",
    )
    assert "D019" in [issue["code"] for issue in outcome.result["issues"]]


def test_an_assumption_still_needs_the_users_words(empty_inputs):
    outcome = run(
        empty_inputs,
        "record_inputs",
        SIGNUP_MESSAGES,
        items=[{"field": "baseline_rate", "value": 0.3, "evidence": "30%", "assumed": True}],
    )

    assert outcome.spec.inputs.baseline_rate is None
    assert "not a quote" in outcome.result["rejected"][0]["reason"]


def test_only_the_baseline_rate_can_be_assumed(empty_inputs):
    outcome = run(
        empty_inputs,
        "record_inputs",
        SIGNUP_MESSAGES,
        items=[{"field": "mde", "value": 0.1, "evidence": "상대 10% 개선", "assumed": True}],
    )

    assert outcome.result["rejected"][0]["reason"] == (
        "Only baseline_rate can be recorded as an assumption."
    )


# --- a continuous primary (D-56, D-57) --------------------------------------------------

REVENUE_MESSAGES = [
    "사용자당 평균 매출은 5만 원, 표준편차는 10만 원 정도야. 상대 10% 개선을 보고 싶어."
]


def revenue_spec(spec_data) -> ExperimentSpec:
    data = copy.deepcopy(spec_data)
    data["metrics"][0] = {
        "name": "revenue",
        "role": "primary",
        "type": "continuous",
        "definition": "Revenue per visitor",
        "desired_direction": "increase",
        "data_source": "orders table",
    }
    data["inputs"] = {"daily_eligible_users": spec_data["inputs"]["daily_eligible_users"]}
    return ExperimentSpec.model_validate(data)


def test_a_stated_mean_and_sd_give_a_continuous_plan(spec_data):
    spec = revenue_spec(spec_data)
    before = run(spec, "update_experiment", REVENUE_MESSAGES, title="Revenue test")
    assert set(before.result["missing_inputs"]) >= {"baseline_mean", "baseline_sd"}

    outcome = record(
        spec,
        ("baseline_mean", 50000, "평균 매출은 5만 원"),
        ("baseline_sd", 100000, "표준편차는 10만 원"),
        ("mde", 0.1, "상대 10% 개선"),
        ("mde_type", "relative", "상대 10% 개선"),
        messages=REVENUE_MESSAGES,
    )

    assert outcome.result["rejected"] == []
    assert outcome.spec.plan.n_control == 6280  # σ/μ = 2, the same as mean 50, SD 100
    assert outcome.result["plan"]["target_value"] == 55000
    assert outcome.shown.rows[0] == ("Target value", "55,000.00 (+5,000.00, +10.0%)")


def test_numeric_tables_need_the_mean_and_sd(spec_data):
    spec = revenue_spec(spec_data)

    tradeoff = run(spec, "mde_tradeoff")
    feasibility = run(spec, "feasibility")

    for outcome in (tradeoff, feasibility):
        assert outcome.result["ok"] is False
        assert "expcopilot baseline" in outcome.result["error"]


def test_numeric_tables_once_the_mean_and_sd_are_known(spec_data):
    spec = record(
        revenue_spec(spec_data),
        ("baseline_mean", 50000, "평균 매출은 5만 원"),
        ("baseline_sd", 100000, "표준편차는 10만 원"),
        messages=REVENUE_MESSAGES,
    ).spec

    tradeoff = run(spec, "mde_tradeoff")
    feasibility = run(spec, "feasibility")

    assert tradeoff.result["rows"][2]["target_value"] == 55000
    assert tradeoff.shown.rows[2][1] == "55,000.00"
    [row] = feasibility.result["rows"]
    assert row["baseline_mean"] == 50000
    assert all(cell["smallest_detectable_value"] > 50000 for cell in row["by_period"])
    assert feasibility.shown.columns[0] == "Baseline mean (or ratio)"


def test_hand_written_names_with_spaces_are_warned(spec_data):
    """D024: no tool checks a hand-written spec, so validation warns (D-59)."""
    spec_data["metrics"][0] |= {"name": "가입 완료", "column": "signup (0/1)"}

    issues = validate_design(ExperimentSpec.model_validate(spec_data))

    d024 = next(issue for issue in issues if issue.code == "D024")
    assert d024.severity == "warning"
    assert "가입 완료, signup (0/1)" in d024.message
    clean = validate_design(ExperimentSpec.model_validate({**spec_data, "metrics": []}))
    assert "D024" not in {issue.code for issue in clean}
