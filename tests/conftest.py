import os

import pytest
from fake_openai import FakeOpenAI

from experiment_copilot.agent import chatgpt_auth

# Output with no experiment follows EXPCOPILOT_LANG, and help text is read when the CLI is
# imported (D-41). Tests expect the default unless they set it themselves.
os.environ.pop("EXPCOPILOT_LANG", None)


@pytest.fixture(autouse=True)
def _no_real_sign_in(tmp_path, monkeypatch):
    """No test sees, uses or changes the ChatGPT sign-in of whoever runs it (D-79)."""
    monkeypatch.setattr(chatgpt_auth, "FOLDER", tmp_path / "home" / ".expcopilot")


@pytest.fixture
def openai_server(monkeypatch):
    """OpenAI's sign-in and model servers, on this computer (tests/fake_openai.py)."""
    server = FakeOpenAI().start(monkeypatch)
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def spec_data() -> dict:
    """A valid draft spec for the signup scenario, as JSON-ready data that tests can edit.
    The request is in English, so its documents are in English (D-41).

    Two variants, one binary primary, one binary guardrail, and all inputs given; the only
    validation issue is D028 (the guardrail has no acceptable worsening, D-63). Expected
    plan: 14,749 users per group, 15 days required, 21 recommended.
    """
    return {
        "id": "20261024-signup-button",
        "title": "Signup button redesign",
        "created_at": "2026-10-24T09:00:00+00:00",
        "updated_at": "2026-10-24T09:00:00+00:00",
        "request": "Will a new signup button design raise the signup rate?",
        "context": {
            "situation": "The signup button has not changed in years",
            "decision": "Whether to replace the signup button with the new design",
        },
        "measurement_window": "Signup within the same visit",
        "assignment_source": "The experiment table in the product database",
        "hypothesis": {
            "change": "New signup button design",
            "population": "Users who visit the signup page",
            "exposure_trigger": "First visit to the signup page",
            "expected_effect": "Signup completion rate changes",
            "null_hypothesis": "No difference in signup completion rate",
            "alternative_hypothesis": "Signup completion rate differs",
        },
        "variants": [
            {"key": "A", "role": "control", "description": "Current button"},
            {"key": "B", "role": "treatment", "description": "New button"},
        ],
        "metrics": [
            {
                "name": "signup",
                "role": "primary",
                "type": "binary",
                "definition": "Share of visitors who complete signup",
                "data_source": "signup_completed event",
                "desired_direction": "increase",
            },
            {
                "name": "had_error",
                "role": "guardrail",
                "type": "binary",
                "definition": "Share of visitors who hit an error during signup",
                "data_source": "signup_error event",
                "desired_direction": "decrease",
            },
        ],
        "inputs": {
            "baseline_rate": {"value": 0.10, "source": "user", "evidence": "전환율은 10% 정도"},
            "mde": {"value": 0.10, "source": "user", "evidence": "상대 10% 개선"},
            "mde_type": {"value": "relative", "source": "user", "evidence": "상대 10% 개선"},
            "daily_eligible_users": {"value": 2000, "source": "user", "evidence": "하루 2,000명"},
        },
    }


@pytest.fixture
def spec_data_ko() -> dict:
    """The signup scenario written in Korean: the same design and numbers as spec_data,
    so its documents come out in Korean (D-41)."""
    return {
        "id": "20261024-signup-button",
        "title": "회원가입 버튼 개편",
        "created_at": "2026-10-24T09:00:00+00:00",
        "updated_at": "2026-10-24T09:00:00+00:00",
        "request": "회원가입 버튼 디자인을 바꾸면 가입 전환율이 오를까?",
        "context": {
            "situation": "회원가입 버튼을 몇 년째 바꾸지 않았다",
            "decision": "회원가입 버튼을 새 디자인으로 바꿀지",
        },
        "measurement_window": "같은 방문 안에서 가입 완료",
        "assignment_source": "제품 DB의 실험 배정 테이블",
        "hypothesis": {
            "change": "새 회원가입 버튼 디자인",
            "population": "가입 페이지를 방문한 사용자",
            "exposure_trigger": "가입 페이지 첫 방문",
            "expected_effect": "가입 완료율이 달라진다",
            "null_hypothesis": "가입 완료율에 차이가 없다",
            "alternative_hypothesis": "가입 완료율이 다르다",
        },
        "variants": [
            {"key": "A", "role": "control", "description": "지금 버튼"},
            {"key": "B", "role": "treatment", "description": "새 버튼"},
        ],
        "metrics": [
            {
                "name": "signup",
                "role": "primary",
                "type": "binary",
                "definition": "가입을 완료한 방문자 비율",
                "data_source": "signup_completed 이벤트",
                "desired_direction": "increase",
            },
            {
                "name": "had_error",
                "role": "guardrail",
                "type": "binary",
                "definition": "가입 중 오류를 겪은 방문자 비율",
                "data_source": "signup_error 이벤트",
                "desired_direction": "decrease",
            },
        ],
        "inputs": {
            "baseline_rate": {"value": 0.10, "source": "user", "evidence": "전환율은 10% 정도"},
            "mde": {"value": 0.10, "source": "user", "evidence": "상대 10% 개선"},
            "mde_type": {"value": "relative", "source": "user", "evidence": "상대 10% 개선"},
            "daily_eligible_users": {"value": 2000, "source": "user", "evidence": "하루 2,000명"},
        },
    }
