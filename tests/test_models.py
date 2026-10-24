from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from experiment_copilot import config
from experiment_copilot.models import (
    DesignInputs,
    ExperimentSpec,
    Hypothesis,
    Metric,
    SampleSizePlan,
    Source,
    ValidationIssue,
    Variant,
)

CREATED = datetime(2026, 10, 24, 9, 0, tzinfo=UTC)


def user_input(value, evidence):
    return {"value": value, "source": "user", "evidence": evidence}


def signup_spec() -> ExperimentSpec:
    return ExperimentSpec(
        id="20261024-signup-button",
        title="회원가입 버튼 디자인 변경",
        status="designed",
        created_at=CREATED,
        updated_at=CREATED,
        confirmed_at=CREATED,
        request="회원가입 버튼 디자인을 바꾸면 가입 전환율이 오를까?",
        hypothesis=Hypothesis(
            change="회원가입 버튼 디자인",
            population="가입 페이지 방문 사용자",
            exposure_trigger="가입 페이지 첫 방문",
            expected_effect="가입 완료율 변화",
            null_hypothesis="가입 완료율에 차이가 없다",
            alternative_hypothesis="가입 완료율에 차이가 있다",
        ),
        variants=[
            Variant(key="A", role="control", description="기존 버튼"),
            Variant(key="B", role="treatment", description="새 버튼"),
        ],
        metrics=[
            Metric(
                name="signup",
                role="primary",
                type="binary",
                definition="방문 사용자 중 가입 완료 비율",
                desired_direction="increase",
            ),
            Metric(
                name="page_load_time",
                role="guardrail",
                type="unsupported",
                definition="페이지 로딩 시간",
                desired_direction="decrease",
                note="연속형 지표라 수동 확인",
            ),
        ],
        inputs=DesignInputs(
            baseline_rate=user_input(0.10, "전환율은 10% 정도고"),
            mde=user_input(0.10, "상대 10% 개선으로 하자"),
            mde_type=user_input("relative", "상대 10% 개선으로 하자"),
            daily_eligible_users=user_input(2000, "하루 2,000명쯤이야"),
        ),
        plan=SampleSizePlan(
            method="two-sided two-proportion z-test, unpooled variance",
            p_control=0.10,
            p_treatment=0.11,
            absolute_effect=0.01,
            relative_effect=0.10,
            n_control=14749,
            n_treatment=14749,
            n_total=29498,
            required_days=15,
            recommended_days=21,
            stopping_rule="두 그룹 모두 계획 표본에 도달한 뒤 한 번 분석한다",
            assumptions=["독립 관측"],
            computed_with="experiment-copilot 0.1.0.dev0",
        ),
        validation=[ValidationIssue(code="D012", severity="info", message="수동 확인 필요")],
    )


def test_spec_round_trips_through_utf8_json_file(tmp_path):
    spec = signup_spec()
    path = tmp_path / "spec.json"

    path.write_text(spec.model_dump_json(indent=2), encoding="utf-8")
    loaded = ExperimentSpec.model_validate_json(path.read_text(encoding="utf-8"))

    assert loaded == spec


def test_design_input_defaults_come_from_config():
    inputs = DesignInputs()

    assert (inputs.alpha.value, inputs.alpha.source) == (config.DEFAULT_ALPHA, Source.DEFAULT)
    assert (inputs.power.value, inputs.power.source) == (config.DEFAULT_POWER, Source.DEFAULT)
    assert inputs.treatment_share.value == config.DEFAULT_TREATMENT_SHARE
    assert inputs.traffic_fraction.value == config.DEFAULT_TRAFFIC_FRACTION
    assert inputs.baseline_rate is None
    assert inputs.mde is None
    assert inputs.mde_type is None
    assert inputs.daily_eligible_users is None


def test_new_spec_starts_as_draft_with_current_schema_version():
    spec = ExperimentSpec(
        id="20261024-x", title="t", created_at=CREATED, updated_at=CREATED, request="r"
    )

    assert spec.status == "draft"
    assert spec.schema_version == "0.1"
    assert spec.plan is None


def test_unknown_field_is_rejected():
    data = signup_spec().model_dump(mode="json")
    data["inputs"]["baseline"] = user_input(0.1, "10%")

    with pytest.raises(ValidationError, match="baseline"):
        ExperimentSpec.model_validate(data)


def test_other_schema_version_is_rejected():
    data = signup_spec().model_dump(mode="json")
    data["schema_version"] = "0.2"

    with pytest.raises(ValidationError, match="schema_version"):
        ExperimentSpec.model_validate(data)


def test_timestamp_without_timezone_is_rejected():
    data = signup_spec().model_dump(mode="json")
    data["created_at"] = "2026-10-24T09:00:00"

    with pytest.raises(ValidationError, match="created_at"):
        ExperimentSpec.model_validate(data)


def test_out_of_range_values_are_left_to_design_validation():
    inputs = DesignInputs(alpha=user_input(0.5, "알파는 0.5로"))

    assert inputs.alpha.value == 0.5
