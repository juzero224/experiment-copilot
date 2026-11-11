"""Test doubles for the LLM (docs/IMPLEMENTATION_PLAN.md §2.3, §9.3).

FakeLLMClient has the same complete() method as agent.client.OpenAIClient, so agent
code can be tested without a network or an API key.
"""

import copy
import json
from itertools import count

from experiment_copilot.agent.client import Reply, ToolCall

_ids = count(1)


def unsourced(metrics: list[dict]) -> list[dict]:
    """Metrics as a model writes them before the user has said where the data is
    recorded: without data_source (the tools refuse an unsaid one, D-59)."""
    return [{k: v for k, v in m.items() if k != "data_source"} for m in metrics]


def text(content: str) -> Reply:
    """A reply that only says something to the user."""
    return Reply(text=content)


def call(name: str, **arguments) -> Reply:
    """A reply that calls one tool with the given arguments."""
    return calls((name, arguments))


def calls(*named_arguments: tuple[str, dict]) -> Reply:
    """A reply that calls several tools in one turn."""
    return Reply(
        text=None,
        tool_calls=tuple(
            ToolCall(id=f"call_{next(_ids)}", name=name, arguments=json.dumps(arguments))
            for name, arguments in named_arguments
        ),
    )


class FakeLLMClient:
    """Replays scripted replies in order and records every request it receives."""

    def __init__(self, replies: list[Reply], model: str = "fake-model") -> None:
        self.model = model
        self.replies = list(replies)
        self.requests: list[dict] = []

    def complete(self, messages, tools=None, tool_choice=None) -> Reply:
        self.requests.append(
            {"messages": copy.deepcopy(messages), "tools": tools, "tool_choice": tool_choice}
        )
        if not self.replies:
            raise AssertionError("FakeLLMClient ran out of scripted replies")
        return self.replies.pop(0)
