"""The signup scenario through the design loop with the real model (§12.2 W2-6).

Excluded from the default run. Run with `uv run pytest -m llm -s` and OPENAI_API_KEY set to
see the conversation; each run makes about ten small requests.
"""

import os
import re
from datetime import UTC, datetime

import pytest

from experiment_copilot.agent import choices
from experiment_copilot.agent.client import OpenAIClient
from experiment_copilot.agent.design_agent import Session, run
from experiment_copilot.design import recompute
from experiment_copilot.models import ExperimentSpec

pytestmark = [
    pytest.mark.llm,
    pytest.mark.skipif(not os.environ.get("OPENAI_API_KEY"), reason="needs OPENAI_API_KEY"),
]

REQUEST = "회원가입 버튼 디자인을 바꾸면 가입 전환율이 오를까?"
# A user who knows the product and the numbers but not the statistics, answering the
# interview roughly in its order (D-39) and agreeing with the proposals.
ANSWERS = [
    "버튼 색을 회색에서 파란색으로, 문구를 '무료로 시작하기'로 바꿔. 새 버튼으로 교체할지 "
    "정하려고 해. 대조군은 지금 버튼 그대로야.",
    "가입 페이지에 처음 들어올 때 사용자별로 반반 무작위로 나눠. 배정 결과는 실험 배정 "
    "테이블에 남아. 가입은 그 방문 안에 완료했는지로 보고, signup_completed 이벤트로 "
    "기록돼서 사용자별 0/1로 뽑을 수 있어. 가입 과정 오류는 늘면 안 돼. 오류는 "
    "signup_error 이벤트로 기록돼.",
    "가입 페이지에 들어온 사람 중 가입을 완료하는 비율은 지금 10% 정도야. "
    "가입 페이지에 새로 들어오는 사람은 하루 2,000명쯤이고, 상대 10% 개선을 감지하고 싶어.",
    "맞아, 하루 2,000명은 가입 페이지에 처음 들어오는 중복 없는 사용자 수야.",
    "실험하는 동안 가입 페이지의 다른 변경은 배포하지 않을게.",
    *["응, 좋아. 그대로 진행해줘."] * 6,
]

STUDIO_REQUEST = (
    "클래스 플랫폼에 입점하고 열흘이 지나도 첫 수업을 올리지 않은 공방에 전화를 "
    "돌리려고 해. 실험으로 효과를 확인하자는 의견이 나왔는데, 어떤 실험을 해야 할지 모르겠어."
)
# One answer per interview stage (D-39), in the order the prompt asks for them.
STUDIO_ANSWERS = [
    "입점하고 열흘이 지나도 첫 수업을 안 올린 공방이 꽤 있어. "
    "전화 안내를 모든 신규 공방으로 확대할지 정하고 싶어.",
    "입점 담당자가 입점 11일째에 한 번 전화해서 첫 수업 등록을 도와줘. "
    "대조군은 지금처럼 안내 메일만 받아.",
    "입점 후 10일 시점에 첫 수업이 없는 공방이 대상이야. "
    "공방 단위로 나누고, 그날 시스템이 무작위로 반반 나눠. 배정 결과는 운영 도구의 공방 "
    "실험 그룹 필드에 기록돼.",
    "성공은 배정 후 30일 안에 첫 수업을 올리고 예약을 1건 이상 받은 것으로 "
    "보면 돼. 예약 시스템의 수업·예약 기록에서 공방별로 0/1로 뽑을 수 있어. "
    "입점 취소 요청은 늘면 안 돼. 취소 요청은 고객 문의 게시판에 남아.",
    "지금 그런 공방 중 30일 안에 성공하는 비율은 30% 정도야. 대상 공방은 하루 2곳 정도 "
    "생기고, 절대 15%p 개선이면 의미 있다고 봐.",
    "기간이 길어도 괜찮아. 그대로 가자.",
    "입점 담당자가 대조군 공방에도 전화할 수 있어서, 대조군 목록은 담당자에게 주지 않을게.",
    "응, 요약 맞아. 확정해줘.",
    *["응, 좋아."] * 4,
]
# A letter that is neither Hangul nor ASCII: the reply drifted into another language.
FOREIGN_LETTER = re.compile(r"[^\W\d_a-zA-Z가-힣ㄱ-ㅎㅏ-ㅣ]")


class LoggingClient:
    """Prints every tool call so a failing run can be read."""

    def __init__(self) -> None:
        self.client = OpenAIClient()

    def complete(self, messages, tools=None, tool_choice=None):
        reply = self.client.complete(messages, tools, tool_choice)
        if reply.tool_calls and reply.text:
            print(f"  [text with tool calls] {reply.text}")
        for call in reply.tool_calls:
            print(f"  [tool] {call.name} {call.arguments}")
        return reply


def converse(request, scripted_answers):
    """Run the design loop with the real model and a scripted user; return (result, said)."""
    answers = list(scripted_answers)
    said = []

    def say(text):
        said.append(text)
        print(f"Copilot > {text}")

    def show(table):
        print(f"[{table.title}] {table.rows}")

    def ask():
        if not answers:
            raise EOFError
        print(f"You > {answers[0]}")
        return answers.pop(0)

    now = datetime.now(UTC)
    spec = recompute(
        ExperimentSpec(
            id=f"{now:%Y%m%d}-experiment",
            title="Untitled experiment",
            created_at=now,
            updated_at=now,
            request=request,
        )
    )

    def offer(asked):  # the scripted answers are in words; what is offered counts as said
        say(choices.written(asked, "ko"))

    session = Session(
        ask=ask,
        say=say,
        show=show,
        offer=offer,
        confirm=lambda spec: None,
        save=lambda s: s,
    )

    print(f"You > {request}")
    return run(LoggingClient(), spec, request, session), said


def test_signup_scenario_reaches_a_confirmed_design():
    result, said = converse(REQUEST, ANSWERS)

    assert result.ended == "confirmed"
    assert said and not [text for text in said if FOREIGN_LETTER.search(text)]
    design = result.spec
    inputs = design.inputs
    assert (inputs.baseline_rate.value, inputs.daily_eligible_users.value) == (0.10, 2000)
    assert (inputs.mde.value, inputs.mde_type.value) == (0.10, "relative")
    assert all(
        getattr(inputs, name).source == "user"
        for name in ("baseline_rate", "mde", "mde_type", "daily_eligible_users")
    )
    assert design.plan.n_control == 14749
    primary = [m for m in design.metrics if m.role == "primary"]
    assert [(m.type, m.desired_direction) for m in primary] == [("binary", "increase")]
    assert any(m.role == "guardrail" for m in design.metrics)
    assert len(design.variants) == 2
    assert not design.id.endswith("-experiment")  # the model proposed a slug
    assert_sources_recorded(design)


def test_studio_call_experiment_is_designed_through_an_interview():
    """D-39: a user who does not know what to test is led to an account-level design."""
    result, said = converse(STUDIO_REQUEST, STUDIO_ANSWERS)

    assert result.ended == "confirmed"
    assert len(said) >= 5  # an interview, not one question
    assert said and not [text for text in said if FOREIGN_LETTER.search(text)]
    design = result.spec
    assert "공방" in design.randomization_unit
    assert design.context and design.context.decision
    assert design.measurement_window and design.risks
    inputs = design.inputs
    assert (inputs.baseline_rate.value, inputs.daily_eligible_users.value) == (0.30, 2)
    assert (inputs.mde.value, inputs.mde_type.value) == (0.15, "absolute")
    assert design.plan.n_control == 160
    assert any(m.role == "guardrail" for m in design.metrics)
    assert not {"D016", "D017"} & {issue.code for issue in design.validation}
    assert_sources_recorded(design)


def assert_sources_recorded(design):
    """D-55: where the assignment and each 0/1 metric are recorded, in the user's words."""
    print(f"assignment_source: {design.assignment_source}")
    print({m.name: m.data_source for m in design.metrics})
    assert design.assignment_source
    assert all(m.data_source for m in design.metrics if m.type == "binary")
    assert not {"D020", "D021"} & {issue.code for issue in design.validation}


REVENUE_REQUEST = "상품 상세 페이지의 추천 위젯을 바꾸면 방문자당 매출이 오를까?"
REVENUE_ANSWERS = [
    "추천 위젯 알고리즘을 새 것으로 바꿀지 정하려고 해. 대조군은 지금 위젯 그대로야.",
    "상품 상세 페이지에 처음 들어올 때 방문자별로 반반 무작위로 나눠. 배정 결과는 실험 "
    "배정 테이블에 남아.",
    "방문자별로 배정 후 7일 동안의 구매 금액 합계를 보면 돼. 주문 테이블에 남고 방문자별로 "
    "숫자로 뽑을 수 있어. 반품 요청은 늘면 안 돼. 반품 요청은 CS 시스템에 방문자별 0/1로 남아.",
    "방문자당 7일 매출은 평균 5만 원이고 표준편차는 10만 원 정도야. 상세 페이지에 새로 "
    "들어오는 방문자는 하루 3,000명쯤이고, 상대 10% 개선을 감지하고 싶어.",
    "실험하는 동안 상세 페이지의 다른 변경은 배포하지 않을게.",
    *["응, 좋아. 그대로 진행해줘."] * 6,
]


def test_a_revenue_primary_is_continuous_with_the_stated_mean_and_sd():
    """D-56: a number per unit becomes a continuous primary with its sample size."""
    result, said = converse(REVENUE_REQUEST, REVENUE_ANSWERS)

    assert result.ended == "confirmed"
    design = result.spec
    primary = next(m for m in design.metrics if m.role == "primary")
    print({m.name: m.type for m in design.metrics})
    assert primary.type == "continuous"
    inputs = design.inputs
    assert (inputs.baseline_mean.value, inputs.baseline_sd.value) == (50000, 100000)
    assert inputs.baseline_mean.source == "user"
    assert design.plan.n_control == 6280
    assert any(m.role == "guardrail" for m in design.metrics)
