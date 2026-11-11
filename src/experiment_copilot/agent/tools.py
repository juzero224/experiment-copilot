"""Design agent tools (docs/IMPLEMENTATION_PLAN.md §5.2): the tool list, execute(), and the
tools that change the spec or end the conversation. Argument models and ToolOutcome are
in agent/tool_types.py, the tools that compute a table in agent/compute_tools.py, and
evidence checks in agent/evidence.py (§5.3).

Tools are pure: each takes the current spec and returns a recomputed spec plus the
result sent back to the LLM, and sometimes a table the user is shown as it is (D-45).
Saving drafts is the conversation loop's job. Tools that compute (mde_tradeoff,
feasibility, finalize_design) take no arguments, so the LLM cannot pass numbers into a
calculation.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import ValidationError

from experiment_copilot import design, validation
from experiment_copilot.agent import compute_tools, tables
from experiment_copilot.agent.evidence import evidence_problem, quotes, unsaid_reason
from experiment_copilot.agent.tool_types import (
    InputItem,
    NoArgs,
    PauseArgs,
    RecordInputsArgs,
    SetMetricsArgs,
    ToolArgs,
    ToolOutcome,
    UpdateExperimentArgs,
    error_result,
)
from experiment_copilot.models import (
    VOLUME_FIELDS,
    DesignInputs,
    ExperimentContext,
    ExperimentSpec,
    Hypothesis,
)

SLUG = re.compile(r"^[a-z0-9-]{3,40}$")
# D-59: metric names are short English snake_case; a CSV column the user did not name has
# no spaces or symbols.
METRIC_NAME = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
PLAIN_COLUMN = re.compile(r"^\w+$")
UNSAID_SOURCE = (
    "Write where the data is recorded only in the user's own words, copied from their "
    "message. If they have not said it, leave it out and ask them."
)


@dataclass(frozen=True)
class _Tool:
    args: type[ToolArgs]
    description: str
    run: Callable[[ExperimentSpec, ToolArgs, list[str]], ToolOutcome]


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
        return ToolOutcome(spec, error_result(f"Unknown tool '{name}'."), invalid_call=True)
    try:
        args = tool.args.model_validate_json(arguments or "{}")
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}"
            for e in error.errors()
        )
        return ToolOutcome(spec, error_result(f"Invalid arguments. {problems}"), invalid_call=True)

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


def _state(spec: ExperimentSpec) -> dict:
    """What the LLM needs to know about the recomputed spec."""
    inputs, plan = spec.inputs, spec.plan
    primary = design.primary_metric(spec)
    # A 0/1 primary has a target rate; a continuous or ratio one a target value (D-56).
    target = "target_rate" if primary is None or primary.type == "binary" else "target_value"
    return {
        "missing_inputs": design.missing_inputs(inputs, primary),
        "plan": None
        if plan is None
        else {
            target: plan.p_treatment,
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
    checked = {
        "measurement_window": [args.measurement_window],
        "assignment_source": [args.assignment_source],
        "risks": args.risks,
    }
    skip = set()
    source = args.assignment_source
    if source is not None and source.strip() and not _said(source, messages):  # D-59
        rejected.append({"field": "assignment_source", "reason": UNSAID_SOURCE})
        skip.add("assignment_source")
    for name in (
        "variants",
        "measurement_window",
        "assignment_source",
        "risks",
        "open_questions",
        "assumptions",
    ):
        value = getattr(args, name)
        if name in skip:
            continue
        if value is not None and (name not in checked or numbers_said(name, checked[name])):
            updates[name] = value
            applied.append(name)
    return _changed(spec, updates, applied, rejected)


def _set_metrics(spec: ExperimentSpec, args: SetMetricsArgs, messages) -> ToolOutcome:
    problems = [problem for m in args.metrics for problem in _metric_problems(m, messages)]
    texts = [
        text for m in args.metrics for text in (m.definition, m.data_source or "", m.note or "")
    ]
    reason = unsaid_reason(texts, messages)
    if reason is not None:
        problems.append(reason)
    if problems:
        return _changed(spec, {}, [], [{"field": "metrics", "reason": " ".join(problems)}])
    return _changed(spec, {"metrics": args.metrics}, ["metrics"], [])


def _metric_problems(metric, messages) -> list[str]:
    """D-59: an English snake_case name, a data source in the user's words, and CSV columns
    the user named or plain names without spaces or symbols."""
    problems = []
    if not METRIC_NAME.fullmatch(metric.name):
        problems.append(
            f"Metric name '{metric.name}': use a short English snake_case name such as "
            "revenue_7d, and keep the user's wording in definition."
        )
    if metric.data_source and not _said(metric.data_source, messages):
        problems.append(f"Metric '{metric.name}' data_source: {UNSAID_SOURCE}")
    for field in ("column", "denominator_column"):
        value = getattr(metric, field)
        if value and not (PLAIN_COLUMN.fullmatch(value) or _said(value, messages)):
            problems.append(
                f"Metric '{metric.name}' {field} '{value}': use the column name the user "
                "gave, or a name of letters, digits and _ only; leave column out to use "
                "the metric name."
            )
    return problems


def _said(text: str, messages) -> bool:
    """The text is in one of the user's messages, after the evidence normalization."""
    return any(quotes(message, text) for message in messages)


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
            rule = validation.out_of_range(item.field, value)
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
            error_result(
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
        "hypothesis, variants, randomization unit, measurement window, where the assignment "
        "is recorded, risks, open questions or assumptions. Only the fields you pass change; "
        "lists replace the old list.",
        _update_experiment,
    ),
    "set_metrics": _Tool(
        SetMetricsArgs,
        "Replace the metric list. Exactly one primary metric. Types: binary (0/1 per unit), "
        "continuous (one number per unit such as revenue; means are compared) or ratio (a "
        "numerator and a denominator per unit such as clicks and sessions; set "
        "denominator_column). Metrics that are checked by hand get type 'unsupported' and a "
        "note.",
        _set_metrics,
    ),
    "record_inputs": _Tool(
        RecordInputsArgs,
        "Record numbers or the MDE type the user already stated in an earlier message. Each "
        "item needs the user's exact words as evidence; items without matching evidence are "
        "rejected. Never estimate, and never record an answer to a question you are asking now. "
        "Set assumed=true on baseline_rate when the user chose the value as an assumption. "
        "A continuous or ratio primary needs baseline_mean and baseline_sd instead of "
        "baseline_rate. "
        "Record new eligible units in the period the user used (daily_eligible_users, "
        "weekly_eligible_users or monthly_eligible_users); recording one clears the others.",
        _record_inputs,
    ),
    "mde_tradeoff": _Tool(
        NoArgs,
        "Sample size and duration for fixed MDE candidates, for a user who does not know "
        "the MDE. Needs a primary metric and its baseline (baseline_rate, or baseline_mean "
        "and baseline_sd for a continuous or ratio primary).",
        compute_tools.mde_tradeoff,
    ),
    "feasibility": _Tool(
        NoArgs,
        "The smallest change the experiment could detect, by baseline rate and by period, "
        "from the recorded number of new eligible units. Use it when the baseline rate is "
        "unknown, or to show whether this volume can support the experiment at all. Needs a "
        "primary metric and the number of new eligible units.",
        compute_tools.feasibility,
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
