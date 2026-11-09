"""Design agent tools (docs/IMPLEMENTATION_PLAN.md §5.2); evidence checks are in
agent/evidence.py (§5.3).

Tools are pure: each takes the current spec and returns a recomputed spec plus the
result sent back to the LLM, and sometimes a table the user is shown as it is (D-45).
Saving drafts is the conversation loop's job. Tools that compute (mde_tradeoff,
feasibility, finalize_design) take no arguments, so the LLM cannot pass numbers into a
calculation.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from experiment_copilot import config, design, stats
from experiment_copilot.agent import tables
from experiment_copilot.agent.evidence import evidence_problem, quotes, unsaid_reason
from experiment_copilot.models import (
    VOLUME_FIELDS,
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
    "weekly_eligible_users",
    "monthly_eligible_users",
    "traffic_fraction",
]
SLUG = re.compile(r"^[a-z0-9-]{3,40}$")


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
    assumed: bool = Field(
        False,
        description="Only for baseline_rate: true when the user said the value is their "
        "assumption or guess, not a known rate.",
    )


class RecordInputsArgs(_Args):
    items: list[InputItem]


class NoArgs(_Args):
    pass


class PauseArgs(_Args):
    user_agreed: str = Field(
        description="The user's words agreeing to stop here, copied from their latest message."
    )


@dataclass(frozen=True)
class ToolOutcome:
    spec: ExperimentSpec
    result: dict  # sent back to the LLM as JSON
    finalize: bool = False  # finalize_design passed: the CLI now asks the user to confirm
    invalid_call: bool = False  # unknown tool or malformed arguments (§5.5 counts these)
    shown: tables.Shown | None = None  # computed by code, shown to the user as is (D-45)
    pause: bool = False  # pause_design: the conversation ends with a draft (D-47)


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


def _error(message: str) -> dict:
    return {"ok": False, "error": message}


def _state(spec: ExperimentSpec) -> dict:
    """What the LLM needs to know about the recomputed spec."""
    inputs, plan = spec.inputs, spec.plan
    return {
        "missing_inputs": design.missing_inputs(inputs),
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
    spec: ExperimentSpec,
    updates: dict,
    applied: list[str],
    rejected: list[dict],
    replaced: list[str] | None = None,
) -> ToolOutcome:
    new_spec = design.recompute(spec.model_copy(update=updates))
    result = {"ok": not rejected, "applied": applied, "rejected": rejected}
    if replaced:
        result["replaced"] = replaced
    result |= _state(new_spec)
    # A new or changed plan is shown to the user as the code computed it (D-45).
    shown = None
    if new_spec.plan is not None and tables.plan_numbers(new_spec) != tables.plan_numbers(spec):
        shown = tables.plan_table(new_spec)
    return ToolOutcome(new_spec, result, shown=shown)


def _update_experiment(spec: ExperimentSpec, args: UpdateExperimentArgs, messages) -> ToolOutcome:
    updates, applied, rejected = {}, [], []

    def numbers_said(name: str, texts: list[str]) -> bool:
        """Free text may only carry numbers the user stated (CLAUDE.md rule 2)."""
        reason = unsaid_reason(texts, messages)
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
    reason = unsaid_reason(texts, messages)
    if reason is not None:
        return _changed(spec, {}, [], [{"field": "metrics", "reason": reason}])
    return _changed(spec, {"metrics": args.metrics}, ["metrics"], [])


def _record_inputs(spec: ExperimentSpec, args: RecordInputsArgs, messages) -> ToolOutcome:
    values = spec.inputs.model_dump()
    applied, rejected, replaced = [], [], []
    for item in args.items:
        value, problem = _typed_value(item)
        if problem is None and item.assumed and item.field != "baseline_rate":
            problem = "Only baseline_rate can be recorded as an assumption."
        if problem is None:
            problem = evidence_problem(item.field, value, item.evidence, messages)
        if problem is None and item.field != "mde_type":
            rule = design.out_of_range(item.field, value)
            if rule is not None:
                problem = f"{value:g} is outside the allowed range {rule}."
        if problem is not None:
            rejected.append({"field": item.field, "value": item.value, "reason": problem})
            continue
        source = "assumed" if item.assumed else "user"  # D-49
        values[item.field] = {"value": value, "source": source, "evidence": item.evidence}
        applied.append(item.field)
        if item.field in VOLUME_FIELDS:  # one period at a time (D-43)
            for other in VOLUME_FIELDS:
                if other != item.field and values[other] is not None:
                    values[other] = None
                    replaced.append(other)
    inputs = DesignInputs.model_validate(values)
    return _changed(spec, {"inputs": inputs}, applied, rejected, replaced)


def _typed_value(item: InputItem) -> tuple[float | int | str | None, str | None]:
    if item.field == "mde_type":
        if item.value in ("relative", "absolute"):
            return item.value, None
        return None, "mde_type must be 'relative' or 'absolute'."
    try:
        value = float(item.value)
    except ValueError:
        return None, f"{item.field} must be a number."
    if item.field in VOLUME_FIELDS:
        if not value.is_integer():
            return None, f"{item.field} must be a whole number."
        return int(value), None
    return value, None


def _mde_tradeoff(spec: ExperimentSpec, _args: NoArgs, _messages) -> ToolOutcome:
    inputs, primary = spec.inputs, design.primary_metric(spec)
    if inputs.baseline_rate is None:
        return ToolOutcome(spec, _error("Record baseline_rate first."))
    if primary is None:
        return ToolOutcome(spec, _error("Define exactly one primary metric first."))
    try:
        options = stats.mde_tradeoff(
            inputs.baseline_rate.value,
            primary.desired_direction,
            inputs.alpha.value,
            inputs.power.value,
            inputs.treatment_share.value,
            inputs.daily_eligible(),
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
            "note": "Fixed candidates, already shown to the user as a table. Do not restate "
            "or add up its numbers; point to a row, then ask the user to state the MDE they "
            "choose in their own words, saying relative or absolute.",
        },
        shown=tables.tradeoff_table(spec, options),
    )


def _feasibility(spec: ExperimentSpec, _args: NoArgs, _messages) -> ToolOutcome:
    inputs, primary = spec.inputs, design.primary_metric(spec)
    if primary is None:
        return ToolOutcome(spec, _error("Define exactly one primary metric first."))
    daily = inputs.daily_eligible()
    if daily is None:
        return ToolOutcome(
            spec,
            _error("Record the number of new eligible units (per day, week or month) first."),
        )
    known = inputs.baseline_rate is not None
    baselines = [inputs.baseline_rate.value] if known else list(config.BASELINE_GRID)
    try:
        result = stats.feasibility(
            baselines,
            daily,
            inputs.traffic_fraction.value,
            primary.desired_direction,
            inputs.alpha.value,
            inputs.power.value,
            inputs.treatment_share.value,
        )
    except ValueError as error:
        return ToolOutcome(spec, _error(f"Cannot compute the table: {error}"))
    return ToolOutcome(
        spec,
        {
            "ok": True,
            "direction": primary.desired_direction,
            "baseline_known": known,
            "periods": [
                {
                    "days": h.days,
                    "name": tables.period_name(h.days, "en"),
                    "n_control": h.n_control,
                    "n_treatment": h.n_treatment,
                    "n_total": h.n_control + h.n_treatment,
                }
                for h in result.horizons
            ],
            "rows": [
                {
                    "baseline_rate": row.p_control,
                    "by_period": [
                        {"days": h.days, "smallest_detectable_rate": rate, "rough": rough}
                        for h, rate, rough in zip(
                            result.horizons, row.p_treatment, row.rough, strict=True
                        )
                    ],
                }
                for row in result.rows
            ],
            "note": "The user already sees this table: for each baseline and period, the "
            "closest rate the experiment could tell apart (null: nothing detectable). Do not "
            "restate or add up its numbers; point to a row and column and explain what it "
            "means for the decision and the options.",
        },
        shown=tables.feasibility_table(spec, result),
    )


def _finalize_design(spec: ExperimentSpec, _args: NoArgs, _messages) -> ToolOutcome:
    spec = design.recompute(spec)
    if any(issue.severity == "error" for issue in spec.validation):
        return ToolOutcome(
            spec, {"ok": False, "error": "Fix the errors before finalizing.", **_state(spec)}
        )
    result = {"ok": True, "next": "The user is shown the design and asked to confirm it."}
    return ToolOutcome(spec, {**result, **_state(spec)}, finalize=True)


def _pause_design(spec: ExperimentSpec, args: PauseArgs, messages) -> ToolOutcome:
    """Ends the conversation only on the user's own agreement in their latest message (D-47)."""
    if not messages or not quotes(messages[-1], args.user_agreed):
        return ToolOutcome(
            spec,
            _error(
                "user_agreed is not in the user's latest message. Ask the user whether to "
                "stop here, and call pause_design after they agree, quoting their words."
            ),
        )
    result = {"ok": True, "next": "The conversation ends; the user is shown how to continue."}
    return ToolOutcome(spec, result, pause=True)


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
        "rejected. Never estimate, and never record an answer to a question you are asking now. "
        "Set assumed=true on baseline_rate when the user chose the value as an assumption. "
        "Record new eligible units in the period the user used (daily_eligible_users, "
        "weekly_eligible_users or monthly_eligible_users); recording one clears the others.",
        _record_inputs,
    ),
    "mde_tradeoff": _Tool(
        NoArgs,
        "Sample size and duration for fixed MDE candidates, for a user who does not know "
        "the MDE. Needs baseline_rate and a primary metric.",
        _mde_tradeoff,
    ),
    "feasibility": _Tool(
        NoArgs,
        "The smallest change the experiment could detect, by baseline rate and by period, "
        "from the recorded number of new eligible units. Use it when the baseline rate is "
        "unknown, or to show whether this volume can support the experiment at all. Needs a "
        "primary metric and the number of new eligible units.",
        _feasibility,
    ),
    "finalize_design": _Tool(
        NoArgs,
        "Check the design. If there are no errors, hand over to the user to confirm it.",
        _finalize_design,
    ),
    "pause_design": _Tool(
        PauseArgs,
        "End the conversation with the design saved as a draft. First ask the user, in a "
        "message, whether to stop here because something must be found out first; call this "
        "only after they agree, quoting their agreement from their latest message. The user "
        "is shown what is missing and how to continue.",
        _pause_design,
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
