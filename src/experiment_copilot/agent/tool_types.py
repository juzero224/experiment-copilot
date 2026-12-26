"""What the design agent tools take and give back (docs/IMPLEMENTATION_PLAN.md §5.2).

The argument models are the source of the JSON Schemas sent to the LLM, and the
arguments it sends are validated with the same models. ToolOutcome is what every tool
returns; `changed` builds it, with `state`, for the tools that change
the spec. Split from tools.py when it passed 400 lines (§2.3).
"""

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from experiment_copilot import config, design
from experiment_copilot.agent import tables
from experiment_copilot.models import ExperimentSpec, Metric, SegmentSpec, Variant

InputField = Literal[
    "baseline_rate",
    "baseline_mean",
    "baseline_sd",
    "mde",
    "mde_type",
    "alpha",
    "power",
    "treatment_share",
    "daily_eligible_users",
    "weekly_eligible_users",
    "monthly_eligible_users",
    "traffic_fraction",
    "unit_value",
    "margin",
    "margin_type",
]


class ToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class HypothesisPatch(ToolArgs):
    change: str | None = None
    population: str | None = None
    exposure_trigger: str | None = None
    expected_effect: str | None = None
    null_hypothesis: str | None = None
    alternative_hypothesis: str | None = None


class ContextPatch(ToolArgs):
    situation: str | None = Field(None, description="The business situation, in brief.")
    decision: str | None = Field(None, description="What the result will be used to decide.")


class UpdateExperimentArgs(ToolArgs):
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
        None,
        description="Replaces all variants: one control and one to four treatments (A/B/n).",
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
    assignment_source: str | None = Field(
        None,
        description="Where it is recorded which unit got which variant, in the user's words "
        "(e.g. the assignment table or the CRM field).",
    )
    risks: list[str] | None = Field(
        None, description="Risks to the experiment and how each is handled; replaces the list."
    )
    open_questions: list[str] | None = None
    assumptions: list[str] | None = None
    segments: list[SegmentSpec] | None = Field(
        None,
        description="Replaces the segments: subgroups to look at after the experiment, each "
        "a results CSV column the user named and what it divides by. Exploratory only.",
    )


class SetMetricsArgs(ToolArgs):
    metrics: list[Metric]


class InputItem(ToolArgs):
    field: InputField
    value: float | str = Field(
        description="A number (rates as fractions: 0.1 for 10%), or 'relative'/'absolute' "
        "for mde_type and margin_type."
    )
    evidence: str = Field(
        description="The user's exact words that state this value, copied from their message."
    )
    assumed: bool = Field(
        False,
        description="Only for baseline_rate: true when the user said the value is their "
        "assumption or guess, not a known rate.",
    )
    metric: str | None = Field(
        None,
        description="Only for a guardrail's inputs: the guardrail metric's name. With it, "
        "field is margin (the largest worsening the user accepts, a positive number), "
        "margin_type ('relative' or 'absolute'), or that guardrail's baseline_rate, "
        "baseline_mean or baseline_sd.",
    )


class RecordInputsArgs(ToolArgs):
    items: list[InputItem]


class NoArgs(ToolArgs):
    pass


class PauseArgs(ToolArgs):
    user_agreed: str = Field(
        description="The user's words agreeing to stop here, copied from their latest message."
    )


class ChoiceOption(ToolArgs):
    label: str = Field(
        description="The answer in a few words, in the user's voice: it is sent as their "
        "reply. Plain text on one line."
    )
    what: str = Field(
        description="What it means in this experiment, in one sentence a beginner understands."
    )
    measures: str = Field(  # required, or the model leaves it out (D-82)
        description="Only when the options are methods of testing: what this method measures, "
        "that is the question its result answers and which groups are compared. In every "
        "other question an empty string."
    )
    random_control: bool = Field(  # not shown: it lets the code refuse other methods (D-82)
        description="True only for a method in which units are split at random into groups "
        "that run at the same time and one of the groups stays as it is today. False for any "
        "other method, and when the options are not methods."
    )
    good: str = Field(
        description="Why it is good; for the one you recommend, why it fits this user."
    )
    catch: str = Field(description="What it costs or risks, honestly, in one sentence.")

    @field_validator("label")
    @classmethod
    def _without_mark(cls, label: str) -> str:
        """The code marks the recommended option; the model sometimes writes it there too."""
        return re.sub(r"\s*\((?:추천|recommended)\)\s*$", "", label, flags=re.IGNORECASE)


class ChoiceQuestion(ToolArgs):
    question: str = Field(description="The full question, with why it matters if not obvious.")
    options: list[ChoiceOption] = Field(
        min_length=config.CHOICES_MIN_OPTIONS,
        max_length=config.CHOICES_MAX_OPTIONS,
        description="Different ways to go, the recommended one first. Never an option that "
        "only says 'something else': the user can always write their own answer.",
    )
    recommended: int = Field(
        description="The number of the option you recommend, counted from 1. 0 only when the "
        "options are values the user has to choose, such as an MDE or a number of days."
    )


class OfferChoicesArgs(ToolArgs):
    message: str = Field(
        description="What you saved or learned since the last message, in one or two "
        "sentences, or whether the user's own method fits and why. Not the questions."
    )
    questions: list[ChoiceQuestion] = Field(min_length=1, max_length=config.CHOICES_MAX_QUESTIONS)


@dataclass(frozen=True)
class ToolOutcome:
    spec: ExperimentSpec
    result: dict  # sent back to the LLM as JSON
    finalize: bool = False  # finalize_design passed: the CLI now asks the user to confirm
    invalid_call: bool = False  # unknown tool or malformed arguments (§5.5 counts these)
    shown: tables.Shown | None = None  # computed by code, shown to the user as is (D-45)
    pause: bool = False  # pause_design: the conversation ends with a draft (D-47)
    asked: OfferChoicesArgs | None = None  # shown to the user as options to pick (D-81)


def error_result(message: str) -> dict:
    return {"ok": False, "error": message}


def invalid_arguments(error: ValidationError) -> str:
    """What to fix in a tool call whose arguments do not fit the tool."""
    problems = "; ".join(
        f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}" for e in error.errors()
    )
    return f"Invalid arguments. {problems}"


def state(spec: ExperimentSpec) -> dict:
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


def changed(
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
    result |= state(new_spec)
    # A new or changed plan is shown to the user as the code computed it (D-45).
    shown = None
    if new_spec.plan is not None and tables.plan_numbers(new_spec) != tables.plan_numbers(spec):
        shown = tables.plan_table(new_spec)
    return ToolOutcome(new_spec, result, shown=shown)
