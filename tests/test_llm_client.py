"""Tests for agent.client and tests/fakes.py, without network access (§9.3)."""

from types import SimpleNamespace

import httpx2
import openai
import pytest
from fakes import FakeLLMClient, call, text

from experiment_copilot import config
from experiment_copilot.agent.client import (
    LLMError,
    MissingApiKeyError,
    OpenAIClient,
    Reply,
    ToolCall,
)

TOOL = {
    "type": "function",
    "function": {"name": "record_inputs", "parameters": {"type": "object", "properties": {}}},
}
REQUEST = httpx2.Request("POST", "https://api.openai.com/v1/chat/completions")


class StubAPI:
    """Stands in for openai.OpenAI(): records requests and returns or raises a result."""

    def __init__(self, result):
        self.requests = []
        self.result = result
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **request):
        self.requests.append(request)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def response(content=None, tool_calls=None):
    message = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def function_call(call_id, name, arguments):
    return SimpleNamespace(
        type="function", id=call_id, function=SimpleNamespace(name=name, arguments=arguments)
    )


def status_error(cls, status):
    return cls("boom", response=httpx2.Response(status, request=REQUEST), body=None)


def test_request_sends_model_messages_tools_and_no_reasoning():
    api = StubAPI(response("hi"))
    messages = [{"role": "user", "content": "hello"}]

    OpenAIClient("some-model", api=api).complete(messages, tools=[TOOL], tool_choice="required")

    assert api.requests == [
        {
            "model": "some-model",
            "messages": messages,
            "reasoning_effort": config.LLM_REASONING_EFFORT,
            "max_completion_tokens": config.LLM_MAX_OUTPUT_TOKENS,
            "tools": [TOOL],
            "tool_choice": "required",
        }
    ]


def test_tools_and_tool_choice_are_left_out_when_not_given():
    api = StubAPI(response("hi"))

    OpenAIClient("m", api=api).complete([{"role": "user", "content": "hello"}])

    assert "tools" not in api.requests[0]
    assert "tool_choice" not in api.requests[0]


def test_response_is_converted_to_a_reply_and_non_function_calls_are_ignored():
    custom = SimpleNamespace(type="custom", id="c2")
    api = StubAPI(response(None, [function_call("c1", "set_metrics", '{"a": 1}'), custom]))

    reply = OpenAIClient("m", api=api).complete([{"role": "user", "content": "x"}])

    assert reply == Reply(text=None, tool_calls=(ToolCall("c1", "set_metrics", '{"a": 1}'),))


def test_reply_as_message_matches_the_chat_completions_format():
    reply = Reply(text="ok", tool_calls=(ToolCall("c1", "set_metrics", "{}"),))

    assert reply.as_message() == {
        "role": "assistant",
        "content": "ok",
        "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "set_metrics", "arguments": "{}"}}
        ],
    }
    assert Reply(text="only text").as_message() == {"role": "assistant", "content": "only text"}


def test_default_model_comes_from_config(monkeypatch):
    monkeypatch.delenv("EXPCOPILOT_MODEL", raising=False)

    assert OpenAIClient(api=StubAPI(response())).model == config.DEFAULT_MODEL


def test_missing_api_key_is_reported_before_any_request(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    with pytest.raises(MissingApiKeyError, match="OPENAI_API_KEY"):
        OpenAIClient()


def test_sdk_client_reads_key_and_base_url_from_the_environment(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-a-real-secret")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:8080/v1")

    client = OpenAIClient()

    assert str(client._api.base_url).startswith("http://localhost:8080/v1")
    assert client._api.timeout == config.LLM_TIMEOUT_SECONDS


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (openai.APIConnectionError(request=REQUEST), "OPENAI_BASE_URL"),
        (openai.APITimeoutError(request=REQUEST), "did not answer within 60 seconds"),
        (status_error(openai.AuthenticationError, 401), "Check OPENAI_API_KEY"),
        (status_error(openai.RateLimitError, 429), "rate limit"),
        (status_error(openai.NotFoundError, 404), "Model 'm' was not found"),
        (status_error(openai.BadRequestError, 400), "supports tool calling"),
        (status_error(openai.InternalServerError, 500), "OpenAI API error 500"),
    ],
)
def test_api_errors_become_llm_errors_that_say_what_to_do(error, expected):
    client = OpenAIClient("m", api=StubAPI(error))

    with pytest.raises(LLMError, match=expected):
        client.complete([{"role": "user", "content": "x"}])


def test_fake_client_replays_replies_and_records_requests():
    fake = FakeLLMClient([call("record_inputs", items=[]), text("done")])
    messages = [{"role": "user", "content": "hi"}]

    first = fake.complete(messages, tools=[TOOL])
    messages.append(first.as_message())
    second = fake.complete(messages)

    assert first.tool_calls[0].name == "record_inputs"
    assert first.tool_calls[0].arguments == '{"items": []}'
    assert second.text == "done"
    assert len(fake.requests[0]["messages"]) == 1  # recorded as a copy, not a live list
    assert fake.requests[0]["tools"] == [TOOL]


def test_fake_client_fails_loudly_when_the_script_runs_out():
    with pytest.raises(AssertionError, match="ran out"):
        FakeLLMClient([]).complete([])
