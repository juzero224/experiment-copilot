"""OpenAI Chat Completions wrapper (docs/IMPLEMENTATION_PLAN.md §2.2, D-01, D-34).

This is the only module that imports openai. complete() is the one boundary the agent
calls, so tests can pass a fake with the same method; it is not a provider abstraction.
"""

import os
from dataclasses import dataclass

import openai

from experiment_copilot import config


class LLMError(Exception):
    """The LLM could not be used. The message says what went wrong and what to do."""


class MissingApiKeyError(LLMError):
    """OPENAI_API_KEY is not set."""


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON text exactly as the model produced it


@dataclass(frozen=True)
class Reply:
    text: str | None
    tool_calls: tuple[ToolCall, ...] = ()

    def as_message(self) -> dict:
        """The assistant message to append to the conversation before any tool results."""
        message: dict = {"role": "assistant", "content": self.text}
        if self.tool_calls:
            message["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": call.arguments},
                }
                for call in self.tool_calls
            ]
        return message


class OpenAIClient:
    """Calls the Chat Completions API with the configured model."""

    def __init__(self, model: str | None = None, *, api: object | None = None) -> None:
        self.model = config.model_name(model)
        if api is None:
            if not os.environ.get("OPENAI_API_KEY"):
                raise MissingApiKeyError("OPENAI_API_KEY is not set.")
            # Reads OPENAI_API_KEY and OPENAI_BASE_URL itself; keeps its default retries.
            api = openai.OpenAI(timeout=config.LLM_TIMEOUT_SECONDS)
        self._api = api

    def complete(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        tool_choice: str | dict | None = None,
    ) -> Reply:
        request: dict = {
            "model": self.model,
            "messages": messages,
            "reasoning_effort": config.LLM_REASONING_EFFORT,
            "max_completion_tokens": config.LLM_MAX_OUTPUT_TOKENS,
        }
        if tools:
            request["tools"] = tools
        if tool_choice is not None:
            request["tool_choice"] = tool_choice
        try:
            response = self._api.chat.completions.create(**request)
        except openai.APIError as error:
            raise LLMError(_describe(error, self.model)) from error

        message = response.choices[0].message
        calls = tuple(
            ToolCall(id=call.id, name=call.function.name, arguments=call.function.arguments)
            for call in message.tool_calls or []
            if call.type == "function"
        )
        return Reply(text=message.content, tool_calls=calls)


def _describe(error: openai.APIError, model: str) -> str:
    if isinstance(error, openai.AuthenticationError):
        return "OpenAI rejected the API key. Check OPENAI_API_KEY."
    if isinstance(error, openai.RateLimitError):
        return "OpenAI rate limit or quota exceeded. Wait and retry, or check your plan."
    if isinstance(error, openai.APITimeoutError):
        return (
            f"OpenAI did not answer within {config.LLM_TIMEOUT_SECONDS} seconds, even after "
            "retrying. Try again in a moment."
        )
    if isinstance(error, openai.APIConnectionError):
        return "Could not reach the OpenAI API. Check your network and OPENAI_BASE_URL."
    if isinstance(error, openai.NotFoundError):
        return f"Model '{model}' was not found. Check EXPCOPILOT_MODEL."
    if isinstance(error, openai.BadRequestError):
        return (
            f"OpenAI rejected the request for model '{model}': {error.message} "
            "If you changed EXPCOPILOT_MODEL, use a model that supports tool calling in "
            "Chat Completions."
        )
    if isinstance(error, openai.APIStatusError):
        return f"OpenAI API error {error.status_code}: {error.message}"
    return f"OpenAI API error: {error.message}"
