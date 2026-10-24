"""Live checks against the real API (docs/IMPLEMENTATION_PLAN.md §9.1).

Excluded from the default run. Run with `uv run pytest -m llm` and OPENAI_API_KEY set;
each run makes one small request and costs a little.
"""

import os

import pytest

from experiment_copilot.agent.client import OpenAIClient

pytestmark = [
    pytest.mark.llm,
    pytest.mark.skipif(not os.environ.get("OPENAI_API_KEY"), reason="needs OPENAI_API_KEY"),
]


def test_configured_model_can_call_a_tool_through_chat_completions():
    """The default model must support tool calling in Chat Completions (D-34)."""
    tool = {
        "type": "function",
        "function": {
            "name": "record_answer",
            "description": "Record the user's answer.",
            "parameters": {
                "type": "object",
                "properties": {"answer": {"type": "string"}},
                "required": ["answer"],
            },
        },
    }

    reply = OpenAIClient().complete(
        [{"role": "user", "content": "Record the answer 'hello' with the tool."}],
        tools=[tool],
        tool_choice="required",
    )

    assert [c.name for c in reply.tool_calls] == ["record_answer"]
