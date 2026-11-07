"""Design conversation loop (docs/IMPLEMENTATION_PLAN.md §5.1, §5.5).

The spec is the state: the conversation itself is not saved, and a resumed session
starts from the saved spec. Input, output, confirmation and saving are passed in as a
Session, so the loop runs the same way from the CLI and from tests.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from experiment_copilot import config, report, text
from experiment_copilot.agent import prompts, tools
from experiment_copilot.models import ExperimentSpec

QUIT, SHOW = "/quit", "/show"
RESUME_NOTE = (
    "The user reopened this saved draft. Briefly say what is still missing and ask for it."
)
INVALID_CALLS_NOTICE = (
    "The assistant made several invalid tool calls in a row. "
    "Please rephrase your last message or add detail."
)

Ending = Literal["confirmed", "quit", "interrupted", "turn_limit", "tool_limit"]


@dataclass(frozen=True)
class Session:
    ask: Callable[[], str]  # next user message; raises EOFError when input ends
    say: Callable[[str], None]  # show text to the user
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

    def change(self, spec: ExperimentSpec, **updates) -> None:
        """Save a changed spec. A confirmed design that changes goes back to draft."""
        if spec.status == "designed" and "status" not in updates:
            updates |= {"status": "draft", "confirmed_at": None}
        updates["updated_at"] = datetime.now(UTC)
        self.spec = self.session.save(spec.model_copy(update=updates))
        self.slug_locked = True  # the folder now exists, so its name is fixed


def run(
    client,
    spec: ExperimentSpec,
    first_message: str | None,
    session: Session,
    *,
    slug_locked: bool = False,
) -> DesignResult:
    """Talk with the user until the design is confirmed, they quit, or a limit is hit.

    LLM errors propagate; every change made before them is already saved.
    """
    state = _State(spec, session, slug_locked)
    history: list[dict] = []
    user_messages: list[str] = []
    if first_message:
        history.append({"role": "user", "content": first_message})
        user_messages.append(first_message)
    else:
        history.append({"role": "system", "content": RESUME_NOTE})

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
        return DesignResult(state.spec, "turn_limit")
    except KeyboardInterrupt:
        return DesignResult(state.spec, "interrupted")


def _agent_turn(client, state: _State, history: list[dict], user_messages: list[str]):
    """Let the model work until it speaks to the user. Returns an Ending or None.

    Text that comes with tool calls is shown too, and still ends the turn once the tools
    have run: the model has asked the user something and must not go on without an answer.
    """
    tool_calls = invalid_in_a_row = 0
    while True:
        reply = client.complete(_messages(state.spec, history), tools=tools.TOOL_SCHEMAS)
        history.append(reply.as_message())
        if reply.text:
            state.session.say(reply.text)
        if not reply.tool_calls:
            return None

        finalize = False
        for call in reply.tool_calls:
            outcome = tools.execute(
                state.spec, call.name, call.arguments, user_messages, slug_locked=state.slug_locked
            )
            history.append(
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": json.dumps(outcome.result, ensure_ascii=False),
                }
            )
            if outcome.spec != state.spec:
                state.change(outcome.spec)
            invalid_in_a_row = invalid_in_a_row + 1 if outcome.invalid_call else 0
            finalize = finalize or outcome.finalize
        tool_calls += len(reply.tool_calls)

        if finalize:
            reason = state.session.confirm(state.spec)
            if reason is None:
                now = datetime.now(UTC)
                state.change(state.spec, status="designed", confirmed_at=now)
                return "confirmed"
            history.append(
                {"role": "user", "content": f"I am not confirming the design yet. {reason}".strip()}
            )
            if reason:
                user_messages.append(reason)
        elif reply.text:
            return None  # the tool results go out with the user's answer
        if tool_calls >= config.AGENT_MAX_TOOL_CALLS_PER_TURN:
            return "tool_limit"
        if invalid_in_a_row >= config.AGENT_MAX_CONSECUTIVE_TOOL_ERRORS:
            state.session.say(text.tr(text.language(state.spec.request), INVALID_CALLS_NOTICE))
            return None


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


def _messages(spec: ExperimentSpec, history: list[dict]) -> list[dict]:
    snapshot = spec.model_dump(
        mode="json", exclude={"schema_version", "created_at", "updated_at", "confirmed_at"}
    )
    return [
        {"role": "system", "content": prompts.DESIGN_SYSTEM_PROMPT},
        {
            "role": "system",
            "content": prompts.design_context(json.dumps(snapshot, ensure_ascii=False)),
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
    missing = [
        name
        for name in ("baseline_rate", "mde", "mde_type", "daily_eligible_users")
        if getattr(spec.inputs, name) is None
    ]
    if missing:
        lines.append(t("Missing inputs: {names}", names=", ".join(missing)))
    plan = spec.plan
    if plan is not None:
        days = (
            t(", {days} days recommended", days=plan.recommended_days)
            if plan.recommended_days
            else ""
        )
        groups = report.planned_groups(spec, plan.n_control, plan.n_treatment, lang)
        lines.append(t("Plan: {groups}{days}", groups=groups, days=days))
    lines += [f"{i.code} {t(i.severity)}: {i.message}" for i in spec.validation]
    return "\n".join(lines)
