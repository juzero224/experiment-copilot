"""Design agent tools and evidence checks (docs/IMPLEMENTATION_PLAN.md §5.2, §5.3).

Tools are pure: each takes the current spec and returns a recomputed spec plus the
result sent back to the LLM. Saving drafts is the conversation loop's job. Tools that
compute (mde_tradeoff, finalize_design) take no arguments, so the LLM cannot pass
numbers into a calculation.
"""

import math
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from experiment_copilot import design, stats
from experiment_copilot.models import (
    DesignInputs,
    ExperimentContext,
    ExperimentSpec,
    Hypothesis,
    Metric,
    Variant,
)

InputField = Literal[
    "baseline_rate",
    "mde",
    "mde_type",
    "alpha",
    "power",
    "treatment_share",
    "daily_eligible_users",
    "traffic_fraction",
]
RATE_FIELDS = {"baseline_rate", "mde", "alpha", "power", "treatment_share", "traffic_fraction"}
SLUG = re.compile(r"^[a-z0-9-]{3,40}$")

# A number, then an optional unit: Korean multipliers or percent words, or an attached "k".
NUMBER = re.compile(r"(\d+(?:,\d{3})*(?:\.\d+)?)(?:\s*(%p|%|퍼센트|프로|천|만)|(k)(?![a-z]))?")
MULTIPLIERS = {"천": 1_000, "만": 10_000, "k": 1_000}
PERCENT_UNITS = {"%", "%p", "퍼센트", "프로"}


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class HypothesisPatch(_Args):
    change: str | None = None
    population: str | None = None
    exposure_trigger: str | None = None
    expected_effect: str | None = None
    null_hypothesis: str | None = None
    alternative_hypothesis: str | None = None


class ContextPatch(_Args):
    situation: str | None = Field(None, description="The business situation, in brief.")
    decision: str | None = Field(None, description="What the result will be used to decide.")


class UpdateExperimentArgs(_Args):
    title: str | None = None
    slug: str | None = Field(
        None, description="Short English name for files: 3-40 characters of a-z, 0-9 and '-'."
    )
    context: ContextPatch | None = Field(
        None, description="Only the context fields you pass are changed."
    )
    hypothesis: HypothesisPatch | None = Field(
        None, description="Only the hypothesis fields you pass are changed."
    )
    variants: list[Variant] | None = Field(
        None, description="Replaces all variants: exactly one control and one treatment."
    )
    randomization_unit: str | None = Field(
        None,
        description="What is randomly assigned and analyzed, one result row each: 'user' or "
        "a name such as '고객사' (customer account), in the user's language.",
    )
    measurement_window: str | None = Field(
        None,
        description="How long each unit's outcome is counted, e.g. '30 days after assignment'.",
    )
    risks: list[str] | None = Field(
        None, description="Risks to the experiment and how each is handled; replaces the list."
    )
    open_questions: list[str] | None = None
    assumptions: list[str] | None = None


class SetMetricsArgs(_Args):
    metrics: list[Metric]


class InputItem(_Args):
    field: InputField
    value: float | str = Field(
        description="A number (rates as fractions: 0.1 for 10%), or 'relative'/'absolute' "
        "for mde_type."
    )
    evidence: str = Field(
        description="The user's exact words that state this value, copied from their message."
    )


class RecordInputsArgs(_Args):
    items: list[InputItem]


class NoArgs(_Args):
    pass


@dataclass(frozen=True)
class ToolOutcome:
    spec: ExperimentSpec
    result: dict  # sent back to the LLM as JSON
    finalize: bool = False  # finalize_design passed: the CLI now asks the user to confirm
    invalid_call: bool = False  # unknown tool or malformed arguments (§5.5 counts these)


@dataclass(frozen=True)
class _Tool:
    args: type[_Args]
    description: str
    run: Callable[[ExperimentSpec, _Args, list[str]], ToolOutcome]


def execute(
    spec: ExperimentSpec,
    name: str,
    arguments: str,
    user_messages: list[str],
    *,
    slug_locked: bool = False,
) -> ToolOutcome:
    """Run one tool call. Bad calls leave the spec unchanged and say what to fix.

    slug_locked: the experiment folder already exists (or the draft was resumed), so the
    slug, and with it the id, can no longer change.
    """
    tool = _TOOLS.get(name)
    if tool is None:
        return ToolOutcome(spec, _error(f"Unknown tool '{name}'."), invalid_call=True)
    try:
        args = tool.args.model_validate_json(arguments or "{}")
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}"
            for e in error.errors()
        )
        return ToolOutcome(spec, _error(f"Invalid arguments. {problems}"), invalid_call=True)

    if not (slug_locked and getattr(args, "slug", None) is not None):
        return tool.run(spec, args, user_messages)
    outcome = tool.run(spec, args.model_copy(update={"slug": None}), user_messages)
    reason = "The experiment name is fixed now; it cannot change."
    result = {
        **outcome.result,
        "ok": False,
        "rejected": [*outcome.result["rejected"], {"field": "slug", "reason": reason}],
    }
    return ToolOutcome(outcome.spec, result)


def evidence_problem(
    field: str, value: float | str, evidence: str, user_messages: list[str]
) -> str | None:
    """Why a recorded value is not backed by the user's words (§5.3), or None if it is."""
    quote = _normalize(evidence)
    if not quote:
        return "Evidence is empty. Quote the user's own words."
    found = cut = False
    for message in user_messages:
        text = _normalize(message)
        start = text.find(quote)
        while start != -1:
            if _cuts_number(text, start, start + len(quote)):
                cut = True
            else:
                found = True
            start = text.find(quote, start + 1)
    if not found:
        if cut:
            return "The quote cuts a number in the user's words. Quote the whole number."
        return "The evidence is not a quote of the user's words. Ask the user and quote the reply."
    if field == "mde_type":
        return None
    if not _states_number(quote, float(value), field in RATE_FIELDS):
        return "The quote does not state this number. Ask the user to state it in digits."
    return None


def _normalize(text: str) -> str:
    """Full-width to ASCII, case-insensitive, whitespace collapsed."""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


# A number in free text; digits inside identifiers such as "error_v2" are not counted.
TEXT_NUMBER = re.compile(r"(?<![A-Za-z_])\d+(?:[.,]\d+)*(?![A-Za-z_])")


def unsaid_numbers(text: str, user_messages: list[str]) -> list[str]:
    """Numbers in a free-text field that no user message states (CLAUDE.md rule 2).

    Catches a window or a count the model chose itself ("7 days" nobody said). Numbers
    written out in words are not caught.
    """
    said = {number for message in user_messages for number in _text_numbers(message)}
    return sorted(_text_numbers(text) - said)


def _text_numbers(text: str) -> set[str]:
    normalized = unicodedata.normalize("NFKC", text)
    return {match.replace(",", "") for match in TEXT_NUMBER.findall(normalized)}


def _unsaid_reason(texts: list[str], user_messages: list[str]) -> str | None:
    numbers = sorted({n for text in texts for n in unsaid_numbers(text, user_messages)})
    if not numbers:
        return None
    return (
        f"Contains numbers the user did not say: {', '.join(numbers)}. Ask the user, or write "
        "it without those numbers."
    )


def _cuts_number(text: str, start: int, end: int) -> bool:
    before, quote, after = text[:start], text[start:end], text[end:]
    cuts_start = re.search(r"\d[.,]?$", before) and re.match(r"[.,]?\d", quote)
    cuts_end = re.search(r"\d[.,]?$", quote) and re.match(r"[.,]?\d", after)
    return bool(cuts_start or cuts_end)


def _states_number(quote: str, value: float, is_rate: bool) -> bool:
    for match in NUMBER.finditer(quote):
        number = float(match.group(1).replace(",", ""))
        unit = match.group(2) or match.group(3)
        if unit in MULTIPLIERS:
            candidates = [number * MULTIPLIERS[unit]]
        elif unit in PERCENT_UNITS and is_rate:
            candidates = [number, number / 100]
        else:
            candidates = [number]
        if any(math.isclose(value, c, rel_tol=1e-9, abs_tol=1e-12) for c in candidates):
            return True
    return False


def _error(message: str) -> dict:
    return {"ok": False, "error": message}


def _state(spec: ExperimentSpec) -> dict:
    """What the LLM needs to know about the recomputed spec."""
    inputs, plan = spec.inputs, spec.plan
    return {
        "missing_inputs": [
            name
            for name in ("baseline_rate", "mde", "mde_type", "daily_eligible_users")
            if getattr(inputs, name) is None
        ],
        "plan": None
        if plan is None
        else {
            "target_rate": plan.p_treatment,
            "n_control": plan.n_control,
            "n_treatment": plan.n_treatment,
            "n_total": plan.n_total,
            "required_days": plan.required_days,
            "recommended_days": plan.recommended_days,
        },
        "issues": [
            {"code": i.code, "severity": i.severity, "message": i.message} for i in spec.validation
        ],
    }


def _changed(
    spec: ExperimentSpec, updates: dict, applied: list[str], rejected: list[dict]
) -> ToolOutcome:
    new_spec = design.recompute(spec.model_copy(update=updates))
    result = {"ok": not rejected, "applied": applied, "rejected": rejected, **_state(new_spec)}
    return ToolOutcome(new_spec, result)


def _update_experiment(spec: ExperimentSpec, args: UpdateExperimentArgs, messages) -> ToolOutcome:
    updates, applied, rejected = {}, [], []

    def numbers_said(name: str, texts: list[str]) -> bool:
        """Free text may only carry numbers the user stated (CLAUDE.md rule 2)."""
        reason = _unsaid_reason(texts, messages)
        if reason is not None:
            rejected.append({"field": name, "reason": reason})
        return reason is None

    if args.title is not None:
        updates["title"] = args.title
        applied.append("title")
    if args.slug is not None:
        if SLUG.fullmatch(args.slug):
            updates["id"] = f"{spec.created_at:%Y%m%d}-{args.slug}"
            applied.append("slug")
        else:
            rejected.append({"field": "slug", "reason": "Use 3-40 characters of a-z, 0-9, '-'."})
    for name, patch, model, current in (
        ("context", args.context, ExperimentContext, spec.context),
        ("hypothesis", args.hypothesis, Hypothesis, spec.hypothesis),
    ):
        if patch is None:
            continue
        changes = patch.model_dump(exclude_none=True)
        if numbers_said(name, list(changes.values())):
            merged = current.model_dump() if current else dict.fromkeys(model.model_fields, "")
            updates[name] = model(**(merged | changes))
            applied.append(name)
    if args.randomization_unit is not None:
        if args.randomization_unit.strip():
            updates["randomization_unit"] = args.randomization_unit.strip()
            applied.append("randomization_unit")
        else:
            rejected.append({"field": "randomization_unit", "reason": "Give the unit a name."})
    checked = {"measurement_window": [args.measurement_window], "risks": args.risks}
    for name in ("variants", "measurement_window", "risks", "open_questions", "assumptions"):
        value = getattr(args, name)
        if value is not None and (name not in checked or numbers_said(name, checked[name])):
            updates[name] = value
            applied.append(name)
    return _changed(spec, updates, applied, rejected)


def _set_metrics(spec: ExperimentSpec, args: SetMetricsArgs, messages) -> ToolOutcome:
    texts = [text for m in args.metrics for text in (m.definition, m.note or "")]
    reason = _unsaid_reason(texts, messages)
    if reason is not None:
        return _changed(spec, {}, [], [{"field": "metrics", "reason": reason}])
    return _changed(spec, {"metrics": args.metrics}, ["metrics"], [])


def _record_inputs(spec: ExperimentSpec, args: RecordInputsArgs, messages) -> ToolOutcome:
    values = spec.inputs.model_dump()
    applied, rejected = [], []
    for item in args.items:
        value, problem = _typed_value(item)
        if problem is None:
            problem = evidence_problem(item.field, value, item.evidence, messages)
        if problem is None and item.field != "mde_type":
            rule = design.out_of_range(item.field, value)
            if rule is not None:
                problem = f"{value:g} is outside the allowed range {rule}."
        if problem is not None:
            rejected.append({"field": item.field, "value": item.value, "reason": problem})
            continue
        values[item.field] = {"value": value, "source": "user", "evidence": item.evidence}
        applied.append(item.field)
    inputs = DesignInputs.model_validate(values)
    return _changed(spec, {"inputs": inputs}, applied, rejected)


def _typed_value(item: InputItem) -> tuple[float | int | str | None, str | None]:
    if item.field == "mde_type":
        if item.value in ("relative", "absolute"):
            return item.value, None
        return None, "mde_type must be 'relative' or 'absolute'."
    try:
        value = float(item.value)
    except ValueError:
        return None, f"{item.field} must be a number."
    if item.field == "daily_eligible_users":
        if not value.is_integer():
            return None, "daily_eligible_users must be a whole number."
        return int(value), None
    return value, None


def _mde_tradeoff(spec: ExperimentSpec, _args: NoArgs, _messages) -> ToolOutcome:
    inputs, primary = spec.inputs, design.primary_metric(spec)
    if inputs.baseline_rate is None:
        return ToolOutcome(spec, _error("Record baseline_rate first."))
    if primary is None:
        return ToolOutcome(spec, _error("Define exactly one primary metric first."))
    daily = inputs.daily_eligible_users
    try:
        options = stats.mde_tradeoff(
            inputs.baseline_rate.value,
            primary.desired_direction,
            inputs.alpha.value,
            inputs.power.value,
            inputs.treatment_share.value,
            daily.value if daily else None,
            inputs.traffic_fraction.value,
        )
    except ValueError as error:
        return ToolOutcome(spec, _error(f"Cannot compute the table: {error}"))
    rows = [
        {
            "relative_mde": o.relative_mde,
            "target_rate": o.sample_size.p_treatment,
            "n_control": o.sample_size.n_control,
            "n_treatment": o.sample_size.n_treatment,
            "required_days": o.duration.required_days if o.duration else None,
            "recommended_days": o.duration.recommended_days if o.duration else None,
            "exceeds_max_days": o.exceeds_max_days,
        }
        for o in options
    ]
    return ToolOutcome(
        spec,
        {
            "ok": True,
            "direction": primary.desired_direction,
            "rows": rows,
            "note": "Fixed candidates. Show them, then ask the user to state the MDE they "
            "choose in their own words, saying relative or absolute.",
        },
    )


def _finalize_design(spec: ExperimentSpec, _args: NoArgs, _messages) -> ToolOutcome:
    spec = design.recompute(spec)
    if any(issue.severity == "error" for issue in spec.validation):
        return ToolOutcome(
            spec, {"ok": False, "error": "Fix the errors before finalizing.", **_state(spec)}
        )
    result = {"ok": True, "next": "The user is shown the design and asked to confirm it."}
    return ToolOutcome(spec, {**result, **_state(spec)}, finalize=True)


_TOOLS = {
    "update_experiment": _Tool(
        UpdateExperimentArgs,
        "Set or change the title, file-name slug, context (situation and decision), "
        "hypothesis, variants, randomization unit, measurement window, risks, open questions "
        "or assumptions. Only the fields you pass change; lists replace the old list.",
        _update_experiment,
    ),
    "set_metrics": _Tool(
        SetMetricsArgs,
        "Replace the metric list. Exactly one primary metric, binary (0/1 per eligible user). "
        "Metrics v0.1 cannot analyze get type 'unsupported' and a note.",
        _set_metrics,
    ),
    "record_inputs": _Tool(
        RecordInputsArgs,
        "Record numbers or the MDE type the user already stated in an earlier message. Each "
        "item needs the user's exact words as evidence; items without matching evidence are "
        "rejected. Never estimate, and never record an answer to a question you are asking now.",
        _record_inputs,
    ),
    "mde_tradeoff": _Tool(
        NoArgs,
        "Sample size and duration for fixed MDE candidates, for a user who does not know "
        "the MDE. Needs baseline_rate and a primary metric.",
        _mde_tradeoff,
    ),
    "finalize_design": _Tool(
        NoArgs,
        "Check the design. If there are no errors, hand over to the user to confirm it.",
        _finalize_design,
    ),
}

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": name,
            "description": tool.description,
            "parameters": tool.args.model_json_schema(),
        },
    }
    for name, tool in _TOOLS.items()
]
