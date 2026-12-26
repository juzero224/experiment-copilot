"""OpenAI wrapper (docs/IMPLEMENTATION_PLAN.md §2.2, D-01, D-34, D-79).

This is the only module that imports openai. complete() is the one boundary the agent
calls, so tests can pass a fake with the same method; it is not a provider abstraction.
Two ways to pay for the same calls: an API key (Chat Completions) or the user's ChatGPT
plan, which OpenAI serves through the Responses API only (§5.7).
"""

import os
import time
from collections.abc import Iterator
from dataclasses import dataclass

import httpx2  # openai's own HTTP library; it does not wrap an error in mid-stream
import openai

from experiment_copilot import config
from experiment_copilot.agent import chatgpt_auth
from experiment_copilot.agent.chatgpt_auth import Account, LoginError

# Fixed, whatever OPENAI_BASE_URL says: the plan's token goes to OpenAI only.
PLAN_URL = "https://api.openai.com/v1"
USAGE_URL = "https://chatgpt.com/settings/usage"
NAMESPACE = "expcopilot"


class LLMError(Exception):
    """The LLM could not be used. The message says what went wrong and what to do.

    template and values let the CLI show the message in the request's language (D-41);
    str(error) is the English message.
    """

    def __init__(self, template: str, **values: object) -> None:
        super().__init__(template.format(**values) if values else template)
        self.template = template
        self.values = values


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
    phase: str | None = None  # the plan's label of the text, sent back with it (§5.7)

    def as_message(self) -> dict:
        """The assistant message to append to the conversation before any tool results."""
        message: dict = {"role": "assistant", "content": self.text}
        if self.phase:
            message["phase"] = self.phase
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


def connect(model: str | None = None) -> "ChatGPTClient | OpenAIClient":
    """The ChatGPT plan when an account is connected, the API key otherwise (D-79). Never
    one in place of the other when it fails: that would change who pays without a word."""
    try:
        account = chatgpt_auth.account()
    except LoginError as error:
        raise LLMError(error.template, **error.values) from None
    return OpenAIClient(model) if account is None else ChatGPTClient(account, model)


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
            template, values = _describe(error, self.model)
            raise LLMError(template, **values) from error

        message = response.choices[0].message
        calls = tuple(
            ToolCall(id=call.id, name=call.function.name, arguments=call.function.arguments)
            for call in message.tool_calls or []
            if call.type == "function"
        )
        return Reply(text=message.content, tool_calls=calls)


def _describe(error: openai.APIError, model: str) -> tuple[str, dict]:
    """The message for an API error, as a template and its values."""
    if isinstance(error, openai.AuthenticationError):
        return "OpenAI rejected the API key. Check OPENAI_API_KEY.", {}
    if isinstance(error, openai.RateLimitError):
        return "OpenAI rate limit or quota exceeded. Wait and retry, or check your plan.", {}
    if isinstance(error, openai.APITimeoutError):
        return (
            "OpenAI did not answer within {seconds} seconds, even after retrying. Try again "
            "in a moment.",
            {"seconds": config.LLM_TIMEOUT_SECONDS},
        )
    if isinstance(error, openai.APIConnectionError):
        return "Could not reach the OpenAI API. Check your network and OPENAI_BASE_URL.", {}
    if isinstance(error, openai.NotFoundError):
        return "Model '{model}' was not found. Check EXPCOPILOT_MODEL.", {"model": model}
    if isinstance(error, openai.BadRequestError):
        return (
            "OpenAI rejected the request for model '{model}': {detail} If you changed "
            "EXPCOPILOT_MODEL, use a model that supports tool calling in Chat Completions.",
            {"model": model, "detail": error.message},
        )
    if isinstance(error, openai.APIStatusError):
        return (
            "OpenAI API error {status}: {detail}",
            {"status": error.status_code, "detail": error.message},
        )
    return "OpenAI API error: {detail}", {"detail": error.message}


class ChatGPTClient:
    """Calls the Responses API on the user's ChatGPT plan (§5.7). The agent keeps its
    history in Chat Completions form; each request converts it."""

    def __init__(self, account: Account, model: str | None = None) -> None:
        self.email = account.email
        # The token is asked for before every request, so a long conversation keeps going.
        self._api = openai.OpenAI(
            api_key=chatgpt_auth.access_token,
            base_url=PLAN_URL,
            timeout=config.LLM_TIMEOUT_SECONDS,
            max_retries=0,
        )
        self._api.organization = self._api.project = None  # those of an API key
        self.model = self._offered(model or os.environ.get("EXPCOPILOT_MODEL"))

    def _offered(self, wanted: str | None) -> str:
        """The wanted model, or the default one, if the plan offers it; without a wish, the
        plan's first."""
        try:
            answer = self._api.get("/models", cast_to=object)
        except LoginError as error:
            raise LLMError(error.template, **error.values) from None
        except openai.APIError as error:
            raise _plan_error(error) from error
        listed = answer.get("models") if isinstance(answer, dict) else None
        offered = [m["slug"] for m in listed or [] if m.get("visibility") == "list"]
        if not offered:
            raise LLMError("Your ChatGPT plan lists no model this program can use.")
        if wanted and wanted not in offered:
            raise LLMError(
                "Your ChatGPT plan does not offer the model '{model}'. Choose one of these with "
                "--model or EXPCOPILOT_MODEL: {offered}",
                model=wanted,
                offered=", ".join(offered),
            )
        default = config.DEFAULT_MODEL if config.DEFAULT_MODEL in offered else offered[0]
        return wanted or default

    def complete(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        tool_choice: str | dict | None = None,
    ) -> Reply:
        request: dict = {
            "model": self.model,
            "input": _input_items(messages),
            "store": False,
            "stream": True,
        }
        if tools:
            request["tools"] = [_namespace(tools)]
        if tool_choice is not None:
            # One named tool is asked for only where it is the only one given.
            request["tool_choice"] = tool_choice if isinstance(tool_choice, str) else "required"
        try:
            for _ in range(1 + config.LLM_OUTPUT_MAX_RETRIES):
                try:
                    with self._api.responses.create(**request) as events:
                        events.response.stream = _TimedStream(events.response.stream)
                        return _collected(events)
                except _EndlessError:
                    pass
            raise LLMError(CUT_OFF)
        except LoginError as error:
            raise LLMError(error.template, **error.values) from None
        except openai.APIError as error:
            raise _plan_error(error) from error
        except httpx2.HTTPError as error:
            raise LLMError(CUT_OFF) from error


def _input_items(messages: list[dict]) -> list[dict]:
    """Chat Completions messages as Responses input. This route takes no system role."""
    items: list[dict] = []
    for message in messages:
        role = message["role"]
        if role == "tool":
            call_id = message["tool_call_id"]
            output = {"type": "function_call_output", "call_id": call_id}
            items.append(output | {"output": message["content"]})
            continue
        if message.get("content"):
            sent_as = "developer" if role == "system" else role
            phase = {"phase": message["phase"]} if "phase" in message else {}
            items.append({"role": sent_as, "content": message["content"]} | phase)
        items += [
            {
                "type": "function_call",
                "call_id": call["id"],
                "namespace": NAMESPACE,
                "name": call["function"]["name"],
                "arguments": call["function"]["arguments"],
            }
            for call in message.get("tool_calls", ())
        ]
    return items


def _namespace(tools: list[dict]) -> dict:
    """This route takes functions grouped in a namespace. strict is off, as Chat Completions
    has it: the tools' own checks decide."""
    return {
        "type": "namespace",
        "name": NAMESPACE,
        "description": "Tools of Experiment Copilot.",
        "tools": [{"type": "function", "strict": False} | tool["function"] for tool in tools],
    }


class _EndlessError(Exception):
    """An answer that does not come to an end by itself (D-83)."""


class _TimedStream(httpx2.SyncByteStream):
    """The bytes of one answer, for LLM_TIMEOUT_SECONDS in all: the library's own limit is
    only for the time in which nothing arrives."""

    def __init__(self, stream: httpx2.SyncByteStream) -> None:
        self._stream = stream
        self._deadline = time.monotonic() + config.LLM_TIMEOUT_SECONDS

    def __iter__(self) -> Iterator[bytes]:
        for received in self._stream:
            if time.monotonic() > self._deadline:
                raise _EndlessError
            yield received

    def close(self) -> None:
        self._stream.close()


def _collected(events) -> Reply:
    """The whole answer of a stream; only response.completed makes it one.

    The model can write a note while it works ("commentary") and then the answer, saying
    nearly the same thing twice; or it writes all of it in the note and leaves the answer
    empty, or a dash. So only the longer of the two is shown."""
    said: dict[str | None, list[str]] = {}  # by phase
    calls: list[ToolCall] = []
    blanks = 0
    for event in events:
        if event.type.endswith(".delta"):
            blanks = blanks + len(event.delta) if event.delta.isspace() else 0
            if blanks > config.LLM_MAX_BLANKS:
                raise _EndlessError
        elif event.type == "response.output_item.done":
            item = event.item
            if item.type == "message":
                for part in item.content:
                    if part.type == "output_text" and part.text.strip():  # it can be empty
                        said.setdefault(item.phase, []).append(part.text)
            elif item.type == "function_call":
                calls.append(ToolCall(id=item.call_id, name=item.name, arguments=item.arguments))
        elif event.type == "response.completed":
            phase = max(said, key=lambda p: sum(map(len, said[p])), default=None)
            text = "\n\n".join(said.get(phase, ())) or None
            return Reply(text=text, tool_calls=tuple(calls), phase=phase)
        elif event.type == "response.failed":
            failed = event.response.error
            raise _plan_failure(failed and failed.code, failed and failed.message)
        elif event.type == "response.incomplete":
            details = event.response.incomplete_details
            raise _plan_failure(None, details and details.reason)
        elif event.type == "error":
            raise _plan_failure(event.code, event.message)
    raise LLMError(CUT_OFF)


CUT_OFF = "OpenAI's answer was cut off. Try again in a moment."
# What to do about the plan's own error codes, whether they come as a status or in a stream.
PLAN_LIMIT = (
    "You have reached your ChatGPT plan's usage limit. See when it resets at {url}. To use "
    "OPENAI_API_KEY instead, disconnect ChatGPT (`expcopilot logout`)."
)
PLAN_BUSY = "OpenAI cannot serve ChatGPT plans right now. Try again in a moment."
PLAN_NOT_ELIGIBLE = (
    "This ChatGPT account cannot use its plan in this program: the plan or its workspace does "
    "not allow it. To use OPENAI_API_KEY instead, disconnect ChatGPT (`expcopilot logout`)."
)
PLAN_SIGN_IN = (
    "OpenAI no longer accepts the ChatGPT sign-in. Sign in again (`expcopilot login`, or the "
    "button on the local screen)."
)
PLAN_CODES = {
    "subscription_sharing_usage_limit_exceeded": PLAN_LIMIT,
    "subscription_sharing_usage_unavailable": PLAN_BUSY,
    "subscription_sharing_user_unavailable": PLAN_BUSY,
    "subscription_sharing_user_not_eligible": PLAN_NOT_ELIGIBLE,
    "subscription_sharing_invalid_user": PLAN_SIGN_IN,
    "chatpass_v2_scope_not_authorized": PLAN_SIGN_IN,
}


def _plan_failure(code: str | None, detail: str | None) -> LLMError:
    if code == "subscription_sharing_usage_limit_exceeded":
        return LLMError(PLAN_LIMIT, url=USAGE_URL)
    if code in PLAN_CODES:
        return LLMError(PLAN_CODES[code])
    detail = detail or code or "unknown error"
    return LLMError("OpenAI could not answer on your ChatGPT plan: {detail}", detail=detail)


def _plan_error(error: openai.APIError) -> LLMError:
    if error.code in PLAN_CODES:
        return _plan_failure(error.code, None)
    if isinstance(error, openai.AuthenticationError):
        return LLMError(PLAN_SIGN_IN)
    if isinstance(error, openai.APITimeoutError):
        return LLMError(
            "OpenAI did not answer within {seconds} seconds. Try again in a moment.",
            seconds=config.LLM_TIMEOUT_SECONDS,
        )
    if isinstance(error, openai.APIConnectionError):
        return LLMError("Could not reach the OpenAI API. Check your network.")
    return _plan_failure(error.code, error.message)
