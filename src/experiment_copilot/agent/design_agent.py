"""Design conversation loop (docs/IMPLEMENTATION_PLAN.md §5.1, §5.5).

The spec is the state. A resumed session starts from the saved spec and, when given, the
earlier conversation (D-70): its messages come first, and the user's earlier words can be
quoted as evidence. Input, output, confirmation and saving are passed in as a Session, so
the loop runs the same way from the CLI, the local screen and tests.
"""

import json
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Literal

from experiment_copilot import config, conversation_log, design, report, text
from experiment_copilot.agent import choices, prompts, tables, tools
from experiment_copilot.agent.tool_types import OfferChoicesArgs, ToolOutcome, error_result
from experiment_copilot.models import ExperimentSpec

QUIT, SHOW = conversation_log.COMMANDS
RESUME_NOTE = (
    "The user reopened this saved draft. Briefly say what is still missing and ask for it."
)
# A confirmed design changes only once the user asks for it in this run (D-71).
CONFIRMED_RESUME_NOTE = (
    "The user reopened this confirmed design. Nothing is missing: say briefly that it is "
    "confirmed and ask what they would like to change. Change nothing until they ask; any "
    "change makes it a draft that has to be confirmed again."
)
CONFIRMED_REFUSAL = (
    "Not applied: this design is confirmed, and the user has not asked for a change in this "
    "conversation yet. Ask them what they would like to change first."
)
INVALID_CALLS_NOTICE = (
    "The assistant made several invalid tool calls in a row. "
    "Please rephrase your last message or add detail."
)

Ending = Literal["confirmed", "paused", "quit", "interrupted", "turn_limit", "tool_limit"]

# Letters a reply may use besides those the user typed (D-46); CJK symbols never.
SCRIPTS = {"ko": ("HANGUL", "LATIN", "GREEK"), "en": ("LATIN", "GREEK")}
LANGUAGE_NAMES = {"ko": "Korean (English terms such as MDE are fine)", "en": "English"}
FOREIGN_NOTE = (
    "Your last reply was not shown to the user: it contained characters from another "
    "writing system ({characters}). Write the same reply again using only {language}."
)
MISSING_LABELS = design.MISSING_LABELS  # what /show and a paused design list as missing


@dataclass(frozen=True)
class Session:
    ask: Callable[[], str]  # next user message; raises EOFError when input ends
    say: Callable[[str], None]  # show text to the user
    show: Callable[[tables.Shown], None]  # show a table computed by code (D-45)
    offer: Callable[[OfferChoicesArgs], None]  # show options; ask() returns the pick (D-81)
    confirm: Callable[[ExperimentSpec], str | None]  # None if confirmed, else why not
    save: Callable[[ExperimentSpec], ExperimentSpec]  # store; may adjust the id (folder)


@dataclass(frozen=True)
class DesignResult:
    spec: ExperimentSpec
    ended: Ending


class _State:
    def __init__(self, spec: ExperimentSpec, session: Session, slug_locked: bool) -> None:
        self.spec = spec
        self.session = session
        self.slug_locked = slug_locked
        self.heard = False  # whether the user has written or answered in this run (D-71)

    def change(self, spec: ExperimentSpec, **updates) -> None:
        self.spec = self.session.save(edited(spec, **updates))
        self.slug_locked = True  # the folder now exists, so its name is fixed


def edited(spec: ExperimentSpec, **updates) -> ExperimentSpec:
    """A changed spec, ready to be saved. A confirmed design that changes goes back to
    draft, here and in calls over MCP (D-80)."""
    if spec.status == "designed" and "status" not in updates:
        updates |= {"status": "draft", "confirmed_at": None}
    return spec.model_copy(update=updates | {"updated_at": datetime.now(UTC)})


def run(
    client,
    spec: ExperimentSpec,
    first_message: str | None,
    session: Session,
    *,
    slug_locked: bool = False,
    earlier: list[dict] | None = None,
    earlier_said: list[str] | None = None,
) -> DesignResult:
    """Talk with the user until the design is confirmed, they quit, or a limit is hit.

    `earlier` is the earlier conversation as conversation_log.load gives it, and
    `earlier_said` the user's earlier messages (D-70). LLM errors propagate; every change
    made before them is already saved.
    """
    state = _State(spec, session, slug_locked)
    history: list[dict] = list(earlier or [])
    user_messages: list[str] = list(earlier_said or [])
    if first_message:
        history.append({"role": "user", "content": first_message})
        user_messages.append(first_message)
        state.heard = True
    else:
        note = CONFIRMED_RESUME_NOTE if spec.status == "designed" else RESUME_NOTE
        history.append({"role": "system", "content": note})

    try:
        for turn in range(1, config.AGENT_MAX_TURNS + 1):
            ended = _agent_turn(client, state, history, user_messages)
            if ended is not None:
                return DesignResult(state.spec, ended)
            if turn == config.AGENT_MAX_TURNS:
                break  # do not ask for a message that would go unanswered
            message = _next_user_message(state)
            if message is None:
                return DesignResult(state.spec, "quit")
            history.append({"role": "user", "content": message})
            user_messages.append(message)
            state.heard = True
        return DesignResult(state.spec, "turn_limit")
    except KeyboardInterrupt:
        return DesignResult(state.spec, "interrupted")


def _agent_turn(client, state: _State, history: list[dict], user_messages: list[str]):
    """Let the model work until it speaks to the user. Returns an Ending or None.

    Text that comes with tool calls is shown too, and still ends the turn once the tools
    have run: the model has asked the user something and must not go on without an answer.
    Beside offer_choices it is dropped: it asks the same thing a second time, and the model
    must not take it for something the user has read (D-81).
    """
    tool_calls = invalid_in_a_row = 0
    while True:
        reply = _complete(client, state, history, user_messages)
        if _offers(reply):
            reply = replace(reply, text=None)
        history.append(reply.as_message())
        said = reply.text
        if said:
            state.session.say(said)
        if not reply.tool_calls:
            return None

        finalize = pause = False
        asked = None
        for call in reply.tool_calls:
            outcome = tools.execute(
                state.spec, call.name, call.arguments, user_messages, slug_locked=state.slug_locked
            )
            if outcome.spec != state.spec and state.spec.status == "designed" and not state.heard:
                outcome = ToolOutcome(state.spec, error_result(CONFIRMED_REFUSAL))  # D-71
            history.append(
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": json.dumps(outcome.result, ensure_ascii=False),
                }
            )
            if outcome.spec != state.spec:
                state.change(outcome.spec)
            if outcome.shown is not None:
                state.session.show(outcome.shown)
            invalid_in_a_row = invalid_in_a_row + 1 if outcome.invalid_call else 0
            finalize = finalize or outcome.finalize
            pause = pause or outcome.pause
            asked = outcome.asked or asked
        tool_calls += len(reply.tool_calls)

        if pause:
            return "paused"
        if finalize:
            reason = state.session.confirm(state.spec)
            state.heard = True
            if reason is None:
                now = datetime.now(UTC)
                state.change(state.spec, status="designed", confirmed_at=now)
                return "confirmed"
            declined = conversation_log.REJECTED.format(reason=reason).strip()
            history.append({"role": "user", "content": declined})
            if reason:
                user_messages.append(reason)
        elif asked:
            state.session.offer(asked)
            return None
        elif said:
            return None  # the tool results go out with the user's answer
        if tool_calls >= config.AGENT_MAX_TOOL_CALLS_PER_TURN:
            return "tool_limit"
        if invalid_in_a_row >= config.AGENT_MAX_CONSECUTIVE_TOOL_ERRORS:
            state.session.say(text.tr(text.language(state.spec.request), INVALID_CALLS_NOTICE))
            return None


def _complete(client, state: _State, history: list[dict], user_messages: list[str]):
    """The model's next reply. A reply that mixes in another writing system is not shown
    and is asked for again, at most LLM_OUTPUT_MAX_RETRIES times (D-46)."""
    messages = _messages(state.spec, history)
    reply = client.complete(messages, tools=tools.TOOL_SCHEMAS)
    # The model answers in the user's language, which may differ from a resumed request's.
    written = [state.spec.request, *user_messages]
    lang = "ko" if any(text.language(message) == "ko" for message in written) else "en"
    for _ in range(config.LLM_OUTPUT_MAX_RETRIES):
        foreign = foreign_characters(_shown_text(reply), lang, user_messages)
        if not foreign:
            break
        note = FOREIGN_NOTE.format(characters=" ".join(foreign), language=LANGUAGE_NAMES[lang])
        retry = [*messages, {"role": "system", "content": note}]
        reply = client.complete(retry, tools=tools.TOOL_SCHEMAS)
    return reply


def _offers(reply) -> bool:
    return any(call.name == choices.NAME for call in reply.tool_calls)


def _shown_text(reply) -> str:
    """Everything in a reply that the user would read: its text, the options it offers, and
    what its tools write into the design."""
    written = [reply.text or ""]
    for call in reply.tool_calls:
        try:  # the JSON may hold escapes such as \uac00
            written.append(json.dumps(json.loads(call.arguments), ensure_ascii=False))
        except ValueError:
            pass  # refused as malformed when it is run
    return "\n".join(written)


def foreign_characters(reply: str, lang: str, user_messages: list[str]) -> list[str]:
    """Letters outside the request's writing systems, and CJK symbols, that the user did
    not type themselves (D-46)."""
    typed = set("".join(user_messages))
    found: list[str] = []
    for char in reply:
        if char in typed or char in found:
            continue
        foreign_letter = char.isalpha() and not unicodedata.name(char, "").startswith(SCRIPTS[lang])
        if foreign_letter or "\u3001" <= char <= "\u303f":
            found.append(char)
    return found


def _next_user_message(state: _State) -> str | None:
    """The next message to send, or None when the user quits. /show is answered here."""
    while True:
        try:
            text = state.session.ask().strip()
        except EOFError:
            return None
        if text == QUIT:
            return None
        if text == SHOW:
            state.session.say(summary(state.spec))
        elif text:
            return text


def snapshot(spec: ExperimentSpec) -> dict:
    """The design as the model sees it, without timestamps (also a follow-up's earlier
    experiment, D-77)."""
    return spec.model_dump(
        mode="json", exclude={"schema_version", "created_at", "updated_at", "confirmed_at"}
    )


def _messages(spec: ExperimentSpec, history: list[dict]) -> list[dict]:
    return [
        {"role": "system", "content": prompts.DESIGN_SYSTEM_PROMPT},
        {
            "role": "system",
            "content": prompts.design_context(json.dumps(snapshot(spec), ensure_ascii=False)),
        },
        *history,
    ]


def summary(spec: ExperimentSpec) -> str:
    """A short plain-text view of the design for /show, in the request's language."""
    lang = text.language(spec.request)
    t = text.translator(lang)
    lines = [
        t("{title} ({id}), status: {status}", title=spec.title, id=spec.id, status=t(spec.status))
    ]
    missing = design.missing_inputs(spec.inputs, design.primary_metric(spec))
    if missing:
        names = ", ".join(t(MISSING_LABELS[name]) for name in missing)
        lines.append(t("Missing inputs: {names}", names=names))
    plan = spec.plan
    if plan is not None:
        days = (
            t(", {days} days recommended", days=plan.recommended_days)
            if plan.recommended_days
            else ""
        )
        groups = report.planned_groups(spec, plan.n_control, plan.n_treatment, lang)
        lines.append(t("Plan: {groups}{days}", groups=groups, days=days))
    lines += [f"{i.code} {t(i.severity)}: {i.message}" for i in spec.validation if i.code != "D004"]
    if spec.open_questions:
        lines.append(t("Open questions:"))
        lines += [f"- {question}" for question in spec.open_questions]
    return "\n".join(lines)
