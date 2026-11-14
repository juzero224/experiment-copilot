"""Interpretation of an analysis by the LLM (docs/IMPLEMENTATION_PLAN.md §5.6).

The model gets aggregates and design text only. Its output is kept only if it echoes the
decision and validity the code set, and contains no digits (D-26): it may explain the
judgment, never change it or add numbers of its own. Any failure leaves the report
without an interpretation; the analysis itself still stands.
"""

import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from experiment_copilot import config, decision, text
from experiment_copilot.agent import prompts
from experiment_copilot.agent.client import LLMError
from experiment_copilot.analysis_models import AnalysisResult, Interpretation
from experiment_copilot.models import ExperimentSpec

TOOL_NAME = "write_interpretation"
DIGIT = re.compile(r"\d")
Code = Literal["LAUNCH_CANDIDATE", "NO_CLEAR_BENEFIT", "DO_NOT_LAUNCH", "HOLD"]


class InterpretationArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision_echo: Code
    validity_echo: Literal["valid", "incomplete", "invalid"]
    summary: str
    interpretation: str
    limitations: list[str]
    next_actions: list[str]


class SeveralArgs(InterpretationArgs):
    """With several treatments (D-68): each treatment's decision code, in order."""

    decision_echo: list[Code]


def _tool(args: type[BaseModel]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": TOOL_NAME,
            "description": "Record the interpretation of the analysis.",
            "parameters": args.model_json_schema(),
        },
    }


TOOL = _tool(InterpretationArgs)
SEVERAL_TOOL = _tool(SeveralArgs)
TOOL_CHOICE = {"type": "function", "function": {"name": TOOL_NAME}}


def payload(result: AnalysisResult, spec: ExperimentSpec) -> dict:
    """What the model sees: the three layers with aggregate counts, and the design text.

    No raw rows, user ids, or input file details (§5.6, CLAUDE.md rule 9). With several
    treatments, each treatment's decision instead of one (D-68).
    """
    lang = text.language(spec.request)
    shown = {
        "request": spec.request,
        "context": spec.context.model_dump() if spec.context else None,
        "hypothesis": spec.hypothesis.model_dump() if spec.hypothesis else None,
        "variants": [v.model_dump() for v in spec.variants],
        "randomization_unit": spec.randomization_unit,
        "metrics": [m.model_dump(exclude={"column", "denominator_column"}) for m in spec.metrics],
        "measurement_window": spec.measurement_window,
        "risks": spec.risks,
        "planned": result.planned,
        "srm": result.srm.model_dump() if result.srm else None,
        "results": [m.model_dump(exclude={"method"}) for m in result.metrics],
        "validity": result.validity.model_dump(),
    }
    if result.decisions is not None:
        shown["decisions"] = [
            {
                "treatment": d.treatment,
                **d.decision.model_dump(exclude={"provisional"}),
                "label": text.tr(lang, decision.DECISION_LABELS[d.decision.code]),
            }
            for d in result.decisions
        ]
        return shown
    shown["decision"] = {
        # The direction so far stays out, so the model cannot strengthen it (D-42).
        **result.decision.model_dump(exclude={"provisional"}),
        "label": text.tr(lang, decision.DECISION_LABELS[result.decision.code]),
    }
    return shown


def interpret(
    client, result: AnalysisResult, spec: ExperimentSpec
) -> tuple[Interpretation | None, str | None]:
    """The checked interpretation, or None and a warning saying why it was left out.

    The warning is in the request's language (D-41).
    """
    t = text.translator(text.language(spec.request))
    several = result.decisions is not None  # D-68
    system = prompts.INTERPRET_SYSTEM_PROMPT + (prompts.INTERPRET_SEVERAL if several else "")
    args_model, tool = (SeveralArgs, SEVERAL_TOOL) if several else (InterpretationArgs, TOOL)
    expected = (
        [d.decision.code for d in result.decisions] if several else result.decision.code,
        result.validity.status,
    )
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(payload(result, spec), ensure_ascii=False)},
    ]
    allowed = [m.name for m in spec.metrics] + [v.key for v in spec.variants]
    problem = ""
    for _ in range(1 + config.LLM_OUTPUT_MAX_RETRIES):
        try:
            reply = client.complete(messages, tools=[tool], tool_choice=TOOL_CHOICE)
        except LLMError as error:
            reason = t(error.template, **error.values)
            return None, t("The AI interpretation was left out: {reason}", reason=reason)
        messages.append(reply.as_message())
        call = next((c for c in reply.tool_calls if c.name == TOOL_NAME), None)
        if call is None:
            problem = t("the model did not return an interpretation")
            messages.append({"role": "user", "content": f"Call {TOOL_NAME}."})
            continue
        try:
            args = args_model.model_validate_json(call.arguments)
        except ValidationError as error:
            problem = t("its output did not match the expected format")
            _retry(messages, call.id, f"Invalid arguments: {error.errors(include_url=False)}")
            continue
        if (args.decision_echo, args.validity_echo) != expected:
            # A model that reads the judgment differently is not asked to just copy it.
            return None, t(
                "The AI interpretation was left out: it did not match the decision guidance "
                "or the experiment validity."
            )
        if _has_digits(args, allowed):
            problem = t("it contained numbers")
            _retry(
                messages,
                call.id,
                "Rejected: the text contains digits. Rewrite it with no digits at all; refer "
                "to metrics by name and to variants by key, never by their description.",
            )
            continue
        return Interpretation(
            summary=args.summary,
            interpretation=args.interpretation,
            limitations=args.limitations,
            next_actions=args.next_actions,
            model=client.model,
        ), None
    return None, t("The AI interpretation was left out: {reason}.", reason=problem)


def _has_digits(args: InterpretationArgs, allowed: list[str]) -> bool:
    """Digits anywhere in the text, except inside metric names and variant keys."""
    text = "\n".join([args.summary, args.interpretation, *args.limitations, *args.next_actions])
    for name in sorted(allowed, key=len, reverse=True):  # longest first: "m10" before "m1"
        text = text.replace(name, " ")
    return bool(DIGIT.search(text))


def _retry(messages: list[dict], call_id: str, reason: str) -> None:
    messages.append({"role": "tool", "tool_call_id": call_id, "content": reason})
