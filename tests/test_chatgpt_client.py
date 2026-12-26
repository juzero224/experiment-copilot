"""Calls on a ChatGPT plan (docs/IMPLEMENTATION_PLAN.md §5.7, D-79): the real openai
library against a stand-in for OpenAI's servers on 127.0.0.1."""

import json

import pytest
from fake_openai import streamed
from fakes import call, calls, text
from test_chatgpt_login import change_saved, sign_in
from test_cli_analyze import YES, interpretation, paths, saved  # noqa: F401
from test_cli_analyze import run as analyze
from test_cli_design import NUMBERS, REQUEST, run, signup_replies

from experiment_copilot import config
from experiment_copilot.agent.client import (
    ChatGPTClient,
    LLMError,
    MissingApiKeyError,
    OpenAIClient,
    connect,
)

TOOL = {
    "type": "function",
    "function": {
        "name": "record_inputs",
        "description": "Records inputs.",
        "parameters": {"type": "object", "properties": {}},
    },
}
HELLO = [{"role": "user", "content": "hello"}]


@pytest.fixture
def plan(openai_server, monkeypatch):
    """A signed-in server; an API key and its settings are there but must not be used."""
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-a-real-secret")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:9/elsewhere")
    monkeypatch.setenv("OPENAI_ORG_ID", "org-of-the-key")
    monkeypatch.setenv("OPENAI_PROJECT_ID", "project-of-the-key")
    monkeypatch.delenv("EXPCOPILOT_MODEL", raising=False)
    sign_in(openai_server)
    return openai_server


def answer(plan, *events) -> object:
    plan.streams.append(list(events))
    return connect().complete(HELLO)


def test_the_plan_is_used_when_signed_in_and_the_key_otherwise(plan, monkeypatch):
    assert isinstance(connect(), ChatGPTClient)

    monkeypatch.setattr("experiment_copilot.agent.chatgpt_auth.account", lambda: None)
    assert isinstance(connect(), OpenAIClient)
    monkeypatch.delenv("OPENAI_API_KEY")
    with pytest.raises(MissingApiKeyError):
        connect()


def test_a_request_in_the_form_this_route_takes(plan):
    messages = [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": "10%"},
        calls(("record_inputs", {"items": []}), ("feasibility", {})).as_message(),
    ]
    ids = [c["id"] for c in messages[2]["tool_calls"]]
    messages += [{"role": "tool", "tool_call_id": i, "content": '{"ok": true}'} for i in ids]
    messages.append({"role": "assistant", "content": "Saved."})
    plan.streams.append(streamed(text("Fine.")))

    reply = connect().complete(messages, tools=[TOOL], tool_choice="auto")

    assert reply.text == "Fine." and reply.tool_calls == ()
    request = plan.sent("/responses")[0]
    assert request["path"] == "/v1/responses"
    assert request["headers"]["authorization"] == "Bearer access-1"
    assert not set(request["headers"]) & {"openai-organization", "openai-project"}
    assert request["body"] == {
        "model": "gpt-6-luna",
        "store": False,
        "stream": True,
        "tool_choice": "auto",
        "tools": [
            {
                "type": "namespace",
                "name": "expcopilot",
                "description": "Tools of Experiment Copilot.",
                "tools": [{"type": "function", "strict": False} | TOOL["function"]],
            }
        ],
        "input": [
            {"role": "developer", "content": "Be brief."},
            {"role": "user", "content": "10%"},
            {
                "type": "function_call",
                "call_id": ids[0],
                "namespace": "expcopilot",
                "name": "record_inputs",
                "arguments": '{"items": []}',
            },
            {
                "type": "function_call",
                "call_id": ids[1],
                "namespace": "expcopilot",
                "name": "feasibility",
                "arguments": "{}",
            },
            {"type": "function_call_output", "call_id": ids[0], "output": '{"ok": true}'},
            {"type": "function_call_output", "call_id": ids[1], "output": '{"ok": true}'},
            {"role": "assistant", "content": "Saved."},
        ],
    }


def test_text_and_tool_calls_are_collected_from_the_stream(plan):
    asked = call("record_inputs", items=[{"field": "mde", "evidence": "상대 10%"}])
    plan.streams.append(streamed(asked))
    assert connect().complete(HELLO, tools=[TOOL]) == asked

    one_tool = {"type": "function", "function": {"name": "record_inputs"}}
    plan.streams.append(streamed(asked))
    connect().complete(HELLO, tools=[TOOL], tool_choice=one_tool)
    assert plan.sent("/responses")[-1]["body"]["tool_choice"] == "required"


def said(phase, words):
    content = [{"type": "output_text", "text": words, "annotations": []}]
    item = {"type": "message", "id": "m", "role": "assistant", "phase": phase, "content": content}
    return {"type": "response.output_item.done", "output_index": 0, "item": item}


def test_of_a_note_and_an_answer_the_longer_is_shown(plan):
    """They say nearly the same, but a real model often leaves the answer empty or writes
    only a dash, with everything it had to say in the note."""
    note, done = said("commentary", "Who gets the mail?"), streamed(text("x"))[-1]
    whole = "Your plan fits. Who gets the mail?"

    assert answer(plan, note, said("final_answer", whole), done).text == whole
    assert answer(plan, note, done).text == "Who gets the mail?"  # nothing else was said
    for nothing in ("", "\n", "—\n", "(no content)"):
        final = said("final_answer", nothing)
        assert answer(plan, note, final, done).text == "Who gets the mail?"


def test_a_note_with_tool_calls_is_shown_and_its_label_goes_back(plan):
    _, called, done = streamed(calls(("feasibility", {})))
    reply = answer(plan, said("commentary", "I will check."), called, done)
    assert reply.text == "I will check." and len(reply.tool_calls) == 1

    plan.streams.append(streamed(text("Fine.")))
    connect().complete([*HELLO, reply.as_message()])

    sent = plan.sent("/responses")[-1]["body"]["input"]
    assert sent[1] == {"role": "assistant", "content": "I will check.", "phase": "commentary"}


def writing(*pieces):
    return [
        {"type": "response.function_call_arguments.delta", "item_id": "f", "delta": piece}
        for piece in pieces
    ]


def test_an_answer_that_goes_on_in_blanks_is_cut_and_asked_again(plan):
    """A real model once wrote nothing but line breaks for over a minute (D-83)."""
    stuck = writing('{"message": "Saved.",', *["\n  \t"] * config.LLM_MAX_BLANKS)
    client = connect()

    plan.streams += [stuck, streamed(text("Here."))]
    assert client.complete(HELLO).text == "Here."
    first, second = plan.sent("/responses")
    assert first["body"] == second["body"]

    plan.streams += [stuck, stuck]
    with pytest.raises(LLMError, match="cut off"):
        client.complete(HELLO)


def test_an_answer_that_never_ends_is_cut_and_asked_again(plan, monkeypatch):
    """Something arrives all the time, so the library's own time limit never ends it."""
    client = connect()
    monkeypatch.setattr(config, "LLM_TIMEOUT_SECONDS", 0.5)

    plan.streams += [None, streamed(text("Here."))]
    assert client.complete(HELLO).text == "Here."

    plan.streams += [None, None]
    with pytest.raises(LLMError, match="cut off"):
        client.complete(HELLO)
    assert len(plan.sent("/responses")) == 4


def test_blanks_between_words_do_not_cut_an_answer(plan):
    indented = writing(*['{"a":', "\n    "] * config.LLM_MAX_BLANKS)

    assert answer(plan, *indented, *streamed(text("Fine."))).text == "Fine."


def test_a_long_conversation_renews_its_token(plan):
    client = connect()
    plan.streams += [streamed(text("one")), streamed(text("two"))]
    client.complete(HELLO)
    change_saved(expires_at=0)
    client.complete(HELLO)

    used = [r["headers"]["authorization"] for r in plan.sent("/responses")]
    assert used == ["Bearer access-1", "Bearer access-2"]


@pytest.mark.parametrize(
    ("events", "message"),
    [
        ([], "cut off"),
        (streamed(text("half"))[:-1], "cut off"),
        ([{"type": "error", "code": "server_error", "message": "Broken"}], "Broken"),
        (
            [{"type": "response.incomplete", "response": {"incomplete_details": None}}],
            "unknown error",
        ),
        (
            [
                {
                    "type": "response.failed",
                    "response": {
                        "error": {
                            "code": "subscription_sharing_usage_limit_exceeded",
                            "message": "limit",
                        }
                    },
                }
            ],
            "usage limit.*chatgpt.com/settings/usage",
        ),
    ],
    ids=["nothing", "no completed event", "error event", "incomplete", "limit in the stream"],
)
def test_only_a_completed_answer_counts(plan, events, message):
    with pytest.raises(LLMError, match=message):
        answer(plan, *events)


@pytest.mark.parametrize(
    ("status", "code", "message"),
    [
        (429, "subscription_sharing_usage_limit_exceeded", "usage limit.*expcopilot logout"),
        (503, "subscription_sharing_usage_unavailable", "right now"),
        (503, "subscription_sharing_user_unavailable", "right now"),
        (403, "subscription_sharing_user_not_eligible", "plan or its workspace does not allow"),
        (401, "subscription_sharing_invalid_user", "Sign in again"),
        (403, "chatpass_v2_scope_not_authorized", "Sign in again"),
        (401, "anything", "Sign in again"),
        (400, "subscription_sharing_unsupported_capability", "Not here"),
    ],
)
def test_an_error_says_what_to_do_and_is_not_tried_again(plan, status, code, message):
    client = connect()
    plan.refusals["responses"] = (status, {"error": {"code": code, "message": "Not here"}})

    with pytest.raises(LLMError, match=message):
        client.complete(HELLO)

    assert len(plan.sent("/responses")) == 1


def test_an_ended_session_never_falls_back_to_the_api_key(plan):
    change_saved(expires_at=0, refresh_token="refresh-used")

    with pytest.raises(LLMError, match="has ended"):
        connect()
    with pytest.raises(LLMError, match="has ended"):
        connect()


MODELS = [
    {"slug": "hidden", "visibility": "hide"},
    {"slug": "gpt-6.2-sol", "visibility": "list"},
    {"slug": "gpt-6.1-sol", "visibility": "list"},
]


def test_the_model_is_one_the_plan_offers(plan, monkeypatch):
    assert connect().model == config.DEFAULT_MODEL  # it is in this list
    plan.models = MODELS
    assert connect().model == "gpt-6.2-sol"  # the list's first, in the server's order
    assert connect("gpt-6.1-sol").model == "gpt-6.1-sol"
    monkeypatch.setenv("EXPCOPILOT_MODEL", "gpt-6.1-sol")
    assert connect().model == "gpt-6.1-sol"
    with pytest.raises(LLMError, match="'hidden'.*: gpt-6.2-sol, gpt-6.1-sol$"):
        connect("hidden")
    plan.models = []
    with pytest.raises(LLMError, match="lists no model"):
        connect()


# --- The whole tool on the plan ----------------------------------------------------------------


def test_a_design_conversation_on_the_plan(plan, tmp_path, spec_data):
    plan.streams += [streamed(reply) for reply in signup_replies(spec_data)]

    result, out = run(REQUEST, "--out", str(tmp_path / "out"), input=f"{NUMBERS}\ny\n")

    assert result.exit_code == 0, out
    assert "ChatGPT 요금제 사용 중 (user@example.com, gpt-6-luna)" in out
    assert "https://chatgpt.com/settings/usage" in out
    spec = json.loads(next((tmp_path / "out").glob("*/spec.json")).read_text(encoding="utf-8"))
    assert spec["status"] == "designed" and spec["plan"]["n_control"] == 14749
    assert "access-1" not in out


def test_the_interpretation_on_the_plan(plan, paths):  # noqa: F811
    spec_path, data = paths
    plan.streams.append(streamed(interpretation()))

    result, out = analyze(data, spec_path, input=YES)

    assert result.exit_code == 0, out
    assert saved(spec_path)[0]["interpretation"]["model"] == "gpt-6-luna"
    assert "Using your ChatGPT plan (user@example.com, gpt-6-luna)" in out
    assert "user_id" not in json.dumps(plan.sent("/responses")[0]["body"])


def test_a_plan_that_cannot_be_used_leaves_the_report_without_interpretation(
    plan,
    paths,  # noqa: F811
):
    spec_path, data = paths
    refusal = {"error": {"code": "subscription_sharing_user_not_eligible", "message": "no"}}
    plan.refusals["models"] = (403, refusal)

    result, out = analyze(data, spec_path, input=YES)

    assert result.exit_code == 0, out
    assert "The AI interpretation was left out: This ChatGPT account cannot use its plan" in out
    result, out = run(REQUEST, "--out", str(spec_path.parent))
    assert result.exit_code == 1 and "요금제를 쓸 수 없습니다" in out
