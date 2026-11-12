"""The record_inputs tool (docs/IMPLEMENTATION_PLAN.md §5.2, §5.3): numbers and types the
user stated, each checked against their own words, for the design or for one guardrail
(D-63). Split from tools.py when guardrail inputs took it past 400 lines (§2.3).
"""

from experiment_copilot import validation, validation_guardrails
from experiment_copilot.agent.evidence import evidence_problem
from experiment_copilot.agent.tool_types import InputItem, RecordInputsArgs, ToolOutcome, changed
from experiment_copilot.models import VOLUME_FIELDS, DesignInputs, ExperimentSpec

# What record_inputs takes with `metric`, for that guardrail (D-63).
GUARDRAIL_FIELDS = ("margin", "margin_type", "baseline_rate", "baseline_mean", "baseline_sd")


def record_inputs(spec: ExperimentSpec, args: RecordInputsArgs, messages) -> ToolOutcome:
    values = spec.inputs.model_dump()
    guardrails = validation_guardrails.analyzed_guardrails(spec)
    applied, rejected, replaced = [], [], []
    for item in args.items:
        value, problem = _typed_value(item)
        if problem is None:
            problem = _target_problem(item, guardrails)
        if problem is None and item.assumed and item.field != "baseline_rate":
            problem = "Only baseline_rate can be recorded as an assumption."
        elif problem is None and item.assumed and item.metric is not None:
            problem = "A guardrail's baseline cannot be recorded as an assumption."
        if problem is None:
            problem = evidence_problem(item.field, value, item.evidence, messages)
        if problem is None and item.field == "margin" and not value > 0:
            problem = f"{value:g} is outside the allowed range > 0."
        elif problem is None and item.field not in ("mde_type", "margin_type", "margin"):
            rule = validation.out_of_range(item.field, value)
            if rule is not None:
                problem = f"{value:g} is outside the allowed range {rule}."
        if problem is not None:
            rejected.append(
                {
                    "field": item.field if item.metric is None else f"{item.metric}.{item.field}",
                    "value": item.value,
                    "reason": problem,
                }
            )
            continue
        source = "assumed" if item.assumed else "user"  # D-49
        recorded = {"value": value, "source": source, "evidence": item.evidence}
        if item.metric is not None:  # a guardrail's input (D-63)
            values["guardrails"].setdefault(item.metric, {})[item.field] = recorded
            applied.append(f"{item.metric}.{item.field}")
            continue
        values[item.field] = recorded
        applied.append(item.field)
        if item.field in VOLUME_FIELDS:  # one period at a time (D-43)
            for other in VOLUME_FIELDS:
                if other != item.field and values[other] is not None:
                    values[other] = None
                    replaced.append(other)
    inputs = DesignInputs.model_validate(values)
    return changed(spec, {"inputs": inputs}, applied, rejected, replaced)


def _target_problem(item: InputItem, guardrails: dict) -> str | None:
    """Whether the item belongs where it is aimed: margins only with a guardrail, and a
    guardrail's inputs only for an analyzed guardrail, with the baseline its type uses."""
    if item.metric is None:
        if item.field in ("margin", "margin_type"):
            return f"{item.field} belongs to a guardrail: set metric to the guardrail's name."
        return None
    metric = guardrails.get(item.metric)
    if metric is None:
        return (
            f"'{item.metric}' is not a binary, continuous or ratio guardrail of this design; "
            "add it with set_metrics first."
        )
    if item.field not in GUARDRAIL_FIELDS:
        return f"A guardrail takes only {', '.join(GUARDRAIL_FIELDS)}."
    if metric.type == "binary" and item.field in ("baseline_mean", "baseline_sd"):
        return "A 0/1 guardrail's baseline is baseline_rate."
    if metric.type != "binary" and item.field == "baseline_rate":
        return "A continuous or ratio guardrail's baseline is baseline_mean and baseline_sd."
    return None


def _typed_value(item: InputItem) -> tuple[float | int | str | None, str | None]:
    if item.field in ("mde_type", "margin_type"):
        if item.value in ("relative", "absolute"):
            return item.value, None
        return None, f"{item.field} must be 'relative' or 'absolute'."
    try:
        value = float(item.value)
    except ValueError:
        return None, f"{item.field} must be a number."
    if item.field in VOLUME_FIELDS:
        if not value.is_integer():
            return None, f"{item.field} must be a whole number."
        return int(value), None
    return value, None
