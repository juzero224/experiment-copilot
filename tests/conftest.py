import pytest


@pytest.fixture
def spec_data() -> dict:
    """A valid draft spec for the signup scenario, as JSON-ready data that tests can edit.

    No validation issues: two variants, one binary primary, one binary guardrail, and all
    inputs given. Expected plan: 14,749 users per group, 15 days required, 21 recommended.
    """
    return {
        "id": "20261024-signup-button",
        "title": "Signup button redesign",
        "created_at": "2026-10-24T09:00:00+00:00",
        "updated_at": "2026-10-24T09:00:00+00:00",
        "request": "회원가입 버튼 디자인을 바꾸면 가입 전환율이 오를까?",
        "context": {
            "situation": "The signup button has not changed in years",
            "decision": "Whether to replace the signup button with the new design",
        },
        "measurement_window": "Signup within the same visit",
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
                "desired_direction": "increase",
            },
            {
                "name": "had_error",
                "role": "guardrail",
                "type": "binary",
                "definition": "Share of visitors who hit an error during signup",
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
