"""The impact estimate (docs/IMPLEMENTATION_PLAN.md §6.12, D-76): how much the primary
would change over DAYS_PER_MONTH days after a launch, at the MDE in the design and from the
result's interval after the analysis, and what that is worth when the user said so.

It rests on assumptions (everyone eligible gets the change, the effect lasts, the volume
is the user's statement) and is never used for a decision. It is computed when a document
is drawn, from the spec and the analysis, so it is not saved and never reaches the LLM.
"""

from typing import Literal

from pydantic import BaseModel

from experiment_copilot import config, design
from experiment_copilot.analysis_models import AnalysisResult
from experiment_copilot.models import ExperimentSpec

NO_PLAN = "Not computed until the sample size is computed."
NO_VOLUME = "Not computed: the design has no number of new eligible units."
RATIO = "Not computed for a ratio metric: the volume of its denominator is not known."
# Interim reports never mention a launch (§10.4), so the reason names the decision itself.
NOT_CANDIDATE = 'Not computed while the decision is "{label}".'
NO_CANDIDATE = "No treatment is a candidate for review, so nothing is computed."


class Impact(BaseModel):
    """The primary's change over `days` days for `units` eligible units: one value at the
    MDE (low = middle = high), or the interval and its middle after an analysis."""

    metric: str
    kind: Literal["binary", "continuous"]
    days: int
    units: float
    low: float
    middle: float
    high: float
    treatment: str | None = None  # with several treatments (D-68)
    alpha: float | None = None  # the interval's level; None at the MDE
    unit_value: float | None = None  # what one conversion (one unit) is worth

    def worth(self, amount: float) -> float | None:
        return None if self.unit_value is None else amount * self.unit_value


def eligible_units(spec: ExperimentSpec) -> float | None:
    """New eligible units over DAYS_PER_MONTH days; everyone eligible gets the change after
    a launch, so the traffic fraction is not applied."""
    daily = spec.inputs.daily_eligible()
    return None if daily is None else daily * config.DAYS_PER_MONTH


def planned(spec: ExperimentSpec) -> Impact | str:
    """At the MDE in the design, or why it is not computed."""
    primary = design.primary_metric(spec)
    if primary is not None and primary.type == "ratio":
        return RATIO
    if spec.plan is None or primary is None or primary.type not in ("binary", "continuous"):
        return NO_PLAN
    units = eligible_units(spec)
    if units is None:
        return NO_VOLUME
    change = units * spec.plan.absolute_effect
    return Impact(
        metric=primary.name,
        kind=primary.type,
        days=config.DAYS_PER_MONTH,
        units=units,
        low=change,
        middle=change,
        high=change,
        unit_value=_value(spec),
    )


def estimated(spec: ExperimentSpec, result: AnalysisResult) -> list[Impact] | str:
    """From each launch candidate's primary interval, or why it is not computed."""
    primary = design.primary_metric(spec)
    if primary is not None and primary.type == "ratio":
        return RATIO
    if result.decisions is not None:
        candidates = [
            d.treatment for d in result.decisions if d.decision.code == "LAUNCH_CANDIDATE"
        ]
    elif result.decision is not None and result.decision.code == "LAUNCH_CANDIDATE":
        candidates = spec.treatment_keys()
    else:
        candidates = []
    if not candidates:
        return NO_CANDIDATE if result.decisions is not None else NOT_CANDIDATE
    units = eligible_units(spec)
    if units is None:
        return NO_VOLUME
    several = result.decisions is not None
    return [
        Impact(
            metric=m.metric,
            kind=m.type,
            days=config.DAYS_PER_MONTH,
            units=units,
            low=units * m.abs_ci[0],
            middle=units * m.abs_diff,
            high=units * m.abs_ci[1],
            treatment=m.treatment.variant if several else None,
            alpha=m.alpha,
            unit_value=_value(spec),
        )
        for m in result.metrics
        if m.role == "primary" and m.treatment.variant in candidates
    ]


def _value(spec: ExperimentSpec) -> float | None:
    return spec.inputs.unit_value.value if spec.inputs.unit_value else None
