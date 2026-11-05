"""The signup scenario through the design loop with the real model (§12.2 W2-6).

Excluded from the default run. Run with `uv run pytest -m llm -s` and OPENAI_API_KEY set to
see the conversation; each run makes about ten small requests.
"""

import os
import re
from datetime import UTC, datetime

import pytest

from experiment_copilot.agent.client import OpenAIClient
from experiment_copilot.agent.design_agent import Session, run
from experiment_copilot.design import recompute
from experiment_copilot.models import ExperimentSpec

pytestmark = [
    pytest.mark.llm,
    pytest.mark.skipif(not os.environ.get("OPENAI_API_KEY"), reason="needs OPENAI_API_KEY"),
]

REQUEST = "회원가입 버튼 디자인을 바꾸면 가입 전환율이 오를까?"
# A user who knows the numbers but not the statistics, and agrees with the proposals. The
# second answer settles whether the daily count is unique users, which a careful model asks.
ANSWERS = [
    "가입 페이지에 들어온 사람 중 가입을 완료하는 비율은 지금 10% 정도야. "
    "가입 페이지에 새로 들어오는 사람은 하루 2,000명쯤이고, 상대 10% 개선을 감지하고 싶어.",
    "맞아, 하루 2,000명은 가입 페이지에 처음 들어오는 중복 없는 사용자 수야.",
    *["응, 좋아. 그대로 진행해줘."] * 3,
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


def test_signup_scenario_reaches_a_confirmed_design():
    answers = list(ANSWERS)
    confirmed, said = [], []

    def say(text):
        said.append(text)
        print(f"Copilot > {text}")

    def ask():
        if not answers:
            raise EOFError
        print(f"You > {answers[0]}")
        return answers.pop(0)

    def confirm(spec):
        confirmed.append(spec)
        return None

    now = datetime.now(UTC)
    spec = recompute(
        ExperimentSpec(
            id=f"{now:%Y%m%d}-experiment",
            title="Untitled experiment",
            created_at=now,
            updated_at=now,
            request=REQUEST,
        )
    )
    session = Session(ask=ask, say=say, confirm=confirm, save=lambda s: s)

    print(f"You > {REQUEST}")
    result = run(LoggingClient(), spec, REQUEST, session)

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
