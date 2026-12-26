"""Scripted conversations for the design loop (docs/IMPLEMENTATION_PLAN.md §5.1, §5.5)."""

import copy
import json
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from fakes import FakeLLMClient, call, calls, text, unsourced

from experiment_copilot import config
from experiment_copilot.agent.client import LLMError
from experiment_copilot.agent.design_agent import (
    CONFIRMED_REFUSAL,
    CONFIRMED_RESUME_NOTE,
    INVALID_CALLS_NOTICE,
    RESUME_NOTE,
    Session,
    foreign_characters,
    run,
)
from experiment_copilot.agent.prompts import DESIGN_SYSTEM_PROMPT
from experiment_copilot.design import recompute
from experiment_copilot.models import ExperimentSpec
from experiment_copilot.text import tr

NOW = datetime(2026, 10, 24, 9, 0, tzinfo=UTC)
REQUEST = "회원가입 버튼 디자인을 바꾸면 가입 전환율이 오를까?"
NUMBERS = (
    "지금 가입 전환율은 10% 정도고, 가입 페이지에 새로 들어오는 사람은 하루 2,000명쯤이야. "
    "상대 10% 개선을 보고 싶어."
)


class Recorder:
    """A Session whose inputs are scripted and whose outputs are recorded."""

    def __init__(self, inputs=(), confirm_answers=()):
        self.inputs = list(inputs)
        self.confirm_answers = list(confirm_answers)
        self.said, self.saved, self.confirmed, self.shown = [], [], [], []
        self.offered = []

    def ask(self):
        if not self.inputs:
            raise EOFError
        answer = self.inputs.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def session(self):
        return Session(
            ask=self.ask,
            say=self.said.append,
            show=self.shown.append,
            offer=self.offered.append,
            confirm=lambda spec: self.confirmed.append(spec) or self.confirm_answers.pop(0),
            save=lambda spec: self.saved.append(spec) or spec,
        )


def new_spec() -> ExperimentSpec:
    return recompute(
        ExperimentSpec(
            id="20261024-experiment",
            title="Untitled experiment",
            created_at=NOW,
            updated_at=NOW,
            request=REQUEST,
        )
    )


def structure(spec_data, slug="signup-cta"):
    """The model's first move: hypothesis, variants and metrics."""
    return calls(
        (
            "update_experiment",
            {
                "title": "Signup button redesign",
                "slug": slug,
                "hypothesis": spec_data["hypothesis"],
                "variants": spec_data["variants"],
            },
        ),
        ("set_metrics", {"metrics": unsourced(spec_data["metrics"])}),
    )


RECORD_NUMBERS = call(
    "record_inputs",
    items=[
        {"field": "baseline_rate", "value": 0.10, "evidence": "가입 전환율은 10% 정도고"},
        {"field": "daily_eligible_users", "value": 2000, "evidence": "하루 2,000명쯤이야"},
        {"field": "mde", "value": 0.10, "evidence": "상대 10% 개선"},
        {"field": "mde_type", "value": "relative", "evidence": "상대 10% 개선"},
    ],
)


def tool_results(fake) -> list[dict]:
    """Every tool result the model saw, in order."""
    last = fake.requests[-1]["messages"]
    return [json.loads(m["content"]) for m in last if m["role"] == "tool"]


def test_signup_scenario_from_request_to_confirmed_design(spec_data):
    fake = FakeLLMClient(
        [
            structure(spec_data),
            text("현재 전환율, 하루 신규 방문자 수, 감지할 개선 폭을 알려 주세요."),
            RECORD_NUMBERS,
            text("그룹당 14,749명, 21일이 필요합니다. 확정할까요?"),
            call("finalize_design"),
        ]
    )
    user = Recorder(inputs=[NUMBERS, "확정해줘"], confirm_answers=[None])

    result = run(fake, new_spec(), REQUEST, user.session())

    assert result.ended == "confirmed"
    assert result.spec.status == "designed"
    assert result.spec.confirmed_at is not None
    assert result.spec.id == "20261024-signup-cta"
    assert result.spec.plan.n_control == 14749
    assert result.spec.inputs.baseline_rate.evidence == "가입 전환율은 10% 정도고"
    assert user.saved[-1] == result.spec
    assert user.said[0].startswith("현재 전환율")  # missing information -> a question
    assert len(user.confirmed) == 1


def test_every_request_starts_with_the_prompt_and_the_latest_design(spec_data):
    fake = FakeLLMClient([structure(spec_data), text("질문")])

    run(fake, new_spec(), REQUEST, Recorder().session())

    first, second = fake.requests
    assert first["messages"][0] == {"role": "system", "content": DESIGN_SYSTEM_PROMPT}
    assert "Untitled experiment" in first["messages"][1]["content"]
    assert "Signup button redesign" in second["messages"][1]["content"]
    assert first["messages"][2] == {"role": "user", "content": REQUEST}
    assert first["tools"] is not None


def test_text_that_comes_with_tool_calls_is_shown_and_waits_for_the_answer(spec_data):
    question = replace(structure(spec_data), text="현재 전환율을 알려 주세요.")
    fake = FakeLLMClient([question, text("고맙습니다.")])
    user = Recorder(inputs=["10%야"])

    result = run(fake, new_spec(), REQUEST, user.session())

    assert user.said == ["현재 전환율을 알려 주세요.", "고맙습니다."]
    assert result.spec.title == "Signup button redesign"  # the tools still ran
    second = fake.requests[1]["messages"]
    assert [m["role"] for m in second[-4:]] == ["assistant", "tool", "tool", "user"]
    assert second[-1]["content"] == "10%야"


def test_text_that_comes_with_finalize_is_shown_before_the_confirm_prompt(spec_data):
    fake = FakeLLMClient(
        [
            structure(spec_data),
            text("숫자를 알려 주세요."),
            RECORD_NUMBERS,
            replace(call("finalize_design"), text="그룹당 14,749명입니다."),
        ]
    )
    user = Recorder(inputs=[NUMBERS], confirm_answers=[None])

    result = run(fake, new_spec(), REQUEST, user.session())

    assert result.ended == "confirmed"
    assert user.said[-1] == "그룹당 14,749명입니다."


def test_a_number_the_user_never_said_is_rejected(spec_data):
    fabricated = call(
        "record_inputs",
        items=[{"field": "baseline_rate", "value": 0.10, "evidence": "전환율은 10%"}],
    )
    fake = FakeLLMClient([structure(spec_data), fabricated, text("전환율을 알려 주세요.")])

    result = run(fake, new_spec(), REQUEST, Recorder().session())

    assert result.spec.inputs.baseline_rate is None
    assert tool_results(fake)[-1]["rejected"][0]["field"] == "baseline_rate"


def test_finalize_with_errors_is_refused_and_the_user_is_not_asked(spec_data):
    fake = FakeLLMClient([call("finalize_design"), text("아직 정보가 부족합니다.")])
    user = Recorder()

    result = run(fake, new_spec(), REQUEST, user.session())

    assert result.ended == "quit"
    assert user.confirmed == []
    assert tool_results(fake)[0]["ok"] is False
    assert result.spec.status == "draft"


def test_declining_sends_the_reason_back_and_its_words_count_as_evidence(spec_data):
    reason = "MDE를 상대 5%로 바꾸고 싶어"
    fake = FakeLLMClient(
        [
            structure(spec_data),
            text("숫자를 알려 주세요."),
            RECORD_NUMBERS,
            call("finalize_design"),
            call(
                "record_inputs",
                items=[{"field": "mde", "value": 0.05, "evidence": "상대 5%"}],
            ),
            call("finalize_design"),
        ]
    )
    user = Recorder(inputs=[NUMBERS], confirm_answers=[reason, None])

    result = run(fake, new_spec(), REQUEST, user.session())

    assert result.ended == "confirmed"
    assert result.spec.inputs.mde.value == 0.05
    sent = fake.requests[4]["messages"]
    assert {"role": "user", "content": f"I am not confirming the design yet. {reason}"} in sent


def test_too_many_tool_calls_in_one_turn_stop_with_the_draft_saved(spec_data):
    replies = [call("update_experiment", title=f"Title {i}") for i in range(20)]
    user = Recorder()

    result = run(FakeLLMClient(replies), new_spec(), REQUEST, user.session())

    assert result.ended == "tool_limit"
    assert len(user.saved) == config.AGENT_MAX_TOOL_CALLS_PER_TURN
    assert user.saved[-1].title == f"Title {config.AGENT_MAX_TOOL_CALLS_PER_TURN - 1}"


def test_too_many_turns_stop_with_the_draft_saved(monkeypatch):
    monkeypatch.setattr(config, "AGENT_MAX_TURNS", 2)
    fake = FakeLLMClient([text("첫 질문"), text("두 번째 질문")])
    user = Recorder(inputs=["답", "이 답은 읽지 않는다"])

    result = run(fake, new_spec(), REQUEST, user.session())

    assert result.ended == "turn_limit"
    assert user.said == ["첫 질문", "두 번째 질문"]
    assert user.inputs == ["이 답은 읽지 않는다"]  # no question that would go unanswered


def test_repeated_invalid_calls_hand_control_back_to_the_user():
    fake = FakeLLMClient([call("no_such_tool")] * 3)
    user = Recorder(inputs=["/quit"])

    result = run(fake, new_spec(), REQUEST, user.session())

    assert user.said == [tr("ko", INVALID_CALLS_NOTICE)]  # the request is Korean (D-41)
    assert result.ended == "quit"


def test_show_prints_the_design_and_quit_ends_without_another_request(spec_data):
    fake = FakeLLMClient([structure(spec_data), text("질문")])
    user = Recorder(inputs=["/show", "", "/quit"])

    result = run(fake, new_spec(), REQUEST, user.session())

    assert result.ended == "quit"
    assert user.said[1].startswith("Signup button redesign (20261024-signup-cta), 상태: 초안")
    assert (
        "없는 입력값: 기준 전환율, MDE, MDE 유형(상대·절대), 신규 대상 수(하루·주·월)"
        in user.said[1]
    )
    assert "D004" not in user.said[1]  # the line above already says it
    assert len(fake.requests) == 2


def test_end_of_input_and_ctrl_c_end_the_session():
    assert run(FakeLLMClient([text("q")]), new_spec(), REQUEST, Recorder().session()).ended == (
        "quit"
    )
    interrupted = Recorder(inputs=[KeyboardInterrupt()])
    assert run(FakeLLMClient([text("q")]), new_spec(), REQUEST, interrupted.session()).ended == (
        "interrupted"
    )


def test_llm_errors_propagate_after_changes_are_saved(spec_data):
    class FailingClient(FakeLLMClient):
        def complete(self, messages, tools=None, tool_choice=None):
            if not self.replies:
                raise LLMError("Could not reach the OpenAI API.")
            return super().complete(messages, tools, tool_choice)

    user = Recorder()

    with pytest.raises(LLMError):
        run(FailingClient([structure(spec_data)]), new_spec(), REQUEST, user.session())
    assert user.saved[-1].title == "Signup button redesign"


def test_changing_a_confirmed_design_returns_it_to_draft(spec_data):
    designed = recompute(ExperimentSpec.model_validate(spec_data)).model_copy(
        update={"status": "designed", "confirmed_at": NOW}
    )
    fake = FakeLLMClient([call("update_experiment", title="Changed"), text("바꿨습니다.")])

    result = run(fake, designed, "제목 바꿔줘", Recorder().session(), slug_locked=True)

    assert result.spec.status == "draft"
    assert result.spec.confirmed_at is None


def test_the_slug_is_fixed_after_the_first_save(spec_data):
    fake = FakeLLMClient(
        [
            structure(spec_data, slug="first-name"),
            call("update_experiment", slug="second"),
            text("q"),
        ]
    )

    result = run(fake, new_spec(), REQUEST, Recorder().session())

    assert result.spec.id == "20261024-first-name"
    assert tool_results(fake)[-1]["rejected"][0]["field"] == "slug"


def test_resuming_a_draft_starts_with_the_resume_note(spec_data):
    draft = recompute(ExperimentSpec.model_validate(copy.deepcopy(spec_data)))
    fake = FakeLLMClient([text("Nothing is missing.")])

    run(fake, draft, None, Recorder().session(), slug_locked=True)

    assert fake.requests[0]["messages"][2] == {"role": "system", "content": RESUME_NOTE}


def confirmed(spec_data) -> ExperimentSpec:
    return recompute(ExperimentSpec.model_validate(copy.deepcopy(spec_data))).model_copy(
        update={"status": "designed", "confirmed_at": NOW}
    )


def test_resuming_a_confirmed_design_asks_what_to_change(spec_data):
    fake = FakeLLMClient([text("It is confirmed. What would you like to change?")])

    result = run(fake, confirmed(spec_data), None, Recorder().session(), slug_locked=True)

    assert fake.requests[0]["messages"][2] == {"role": "system", "content": CONFIRMED_RESUME_NOTE}
    assert result.spec.status == "designed"


def test_a_confirmed_design_changes_only_after_the_user_asks(spec_data):
    """D-71: a change the model makes on reopening is refused and nothing is saved; once
    the user asks, the change applies and the design goes back to draft."""
    user = Recorder(inputs=["제목을 바꿔줘"])
    fake = FakeLLMClient(
        [
            call("update_experiment", title="Rewritten"),
            text("It is confirmed. What would you like to change?"),
            call("update_experiment", title="Changed"),
            text("Changed."),
        ]
    )

    result = run(fake, confirmed(spec_data), None, user.session(), slug_locked=True)

    refused = json.loads(fake.requests[1]["messages"][-1]["content"])
    assert refused == {"ok": False, "error": CONFIRMED_REFUSAL}
    assert [spec.title for spec in user.saved] == ["Changed"]
    assert (result.spec.status, result.spec.title) == ("draft", "Changed")


# --- P4: computed tables, pausing and the reply check (D-45 to D-47) -------------------


def test_tables_computed_by_code_are_shown_to_the_user(spec_data):
    spec = recompute(ExperimentSpec.model_validate(copy.deepcopy(spec_data)))
    fake = FakeLLMClient([call("feasibility"), text("This is what the volume allows.")])
    user = Recorder()

    run(fake, spec, "How long would it take?", user.session(), slug_locked=True)

    assert [table.title for table in user.shown] == [
        "Computed by code: the smallest change each period can detect"
    ]
    assert user.said == ["This is what the volume allows."]


def test_pause_design_ends_the_conversation_with_the_draft_saved(spec_data):
    fake = FakeLLMClient(
        [
            structure(spec_data),
            text("기준 전환율을 알아 오실 수 있나요? 여기서 멈출까요?"),
            call("pause_design", user_agreed="알아보고 다시 올게"),
        ]
    )
    user = Recorder(inputs=["모르겠어. 응, 알아보고 다시 올게"])

    result = run(fake, new_spec(), REQUEST, user.session())

    assert result.ended == "paused"
    assert result.spec.status == "draft"
    assert user.saved  # the structure was saved before the pause
    assert len(fake.requests) == 3


def test_a_reply_in_another_writing_system_is_asked_for_again():
    fake = FakeLLMClient(
        [text("좋습니다 મ】【。 다음 질문입니다."), text("좋습니다. 다음 질문입니다.")]
    )
    user = Recorder()

    run(fake, new_spec(), REQUEST, user.session())

    assert user.said == ["좋습니다. 다음 질문입니다."]
    retry = fake.requests[1]["messages"]
    assert retry[-1]["role"] == "system" and "મ 】 【 。" in retry[-1]["content"]
    assert all("મ" not in str(message.get("content")) for message in retry[:-1])


def test_a_second_reply_with_other_characters_is_shown_as_it_is():
    fake = FakeLLMClient([text("첫 답 મ"), text("둘째 답 મ")])
    user = Recorder()

    run(fake, new_spec(), REQUEST, user.session())

    assert user.said == ["둘째 답 મ"]  # the code never edits the model's text
    assert len(fake.requests) == 2


def test_what_the_tools_write_into_the_design_is_checked_too():
    """A real model once saved the measurement window in Chinese."""
    chinese = call("update_experiment", measurement_window="分配后")
    korean = call("update_experiment", measurement_window="배정 후")
    fake = FakeLLMClient([chinese, korean, text("저장했어요.")])
    recorder = Recorder()

    result = run(fake, new_spec(), REQUEST, recorder.session())

    assert result.spec.measurement_window == "배정 후"
    assert len(fake.requests) == 3


def test_characters_the_user_typed_are_not_foreign():
    request = "【긴급】 회원가입 버튼을 바꾸면 가입이 늘까?"
    fake = FakeLLMClient([text("【긴급】 실험이군요. 무엇을 결정하시나요?")])

    run(fake, new_spec(), request, Recorder().session())

    assert len(fake.requests) == 1


@pytest.mark.parametrize(
    ("reply", "lang", "foreign"),
    [
        ("유의수준 α는 0.05입니다. MDE는 상대 10%예요.", "ko", []),
        ("Hello 世界", "en", ["世", "界"]),
        ("안녕하세요 Привет", "ko", ["П", "р", "и", "в", "е", "т"]),
        ("전환율「10%」", "ko", ["「", "」"]),
        ("Résumé, naïve", "en", []),
        ("가입", "en", ["가", "입"]),
    ],
)
def test_foreign_characters(reply, lang, foreign):
    assert foreign_characters(reply, lang, []) == foreign
