"""What the design agent tools take and give back (docs/IMPLEMENTATION_PLAN.md §5.2).

The argument models are the source of the JSON Schemas sent to the LLM, and the
arguments it sends are validated with the same models. ToolOutcome is what every tool
returns. Split from tools.py when it passed 400 lines (§2.3).
"""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from experiment_copilot.agent import tables
from experiment_copilot.models import ExperimentSpec, Metric, Variant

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


class SetMetricsArgs(ToolArgs):
    metrics: list[Metric]


class InputItem(ToolArgs):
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


class RecordInputsArgs(ToolArgs):
    items: list[InputItem]


class NoArgs(ToolArgs):
    pass


class PauseArgs(ToolArgs):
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


def error_result(message: str) -> dict:
    return {"ok": False, "error": message}
