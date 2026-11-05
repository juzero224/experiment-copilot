"""ExperimentSpec and analysis result models (docs/IMPLEMENTATION_PLAN.md §3.2, §3.3).

Models check types only. Out-of-range values are reported as issues by design
validation (§7) instead of being rejected here, so a hand-written spec with a bad
value can still be loaded and explained.
"""

from enum import StrEnum
from typing import Generic, Literal, TypeVar

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from experiment_copilot import config

T = TypeVar("T")


class _Model(BaseModel):
    # Reject unknown keys so typos in a hand-written spec.json surface as errors.
    model_config = ConfigDict(extra="forbid")


class Source(StrEnum):
    USER = "user"  # the user's words, a CLI option, or a hand-written spec
    DEFAULT = "default"  # system default from config.py


class Sourced(_Model, Generic[T]):
    """An input value together with where it came from."""

    value: T
    source: Source
    evidence: str | None = None  # quote of the user's words, or e.g. "CLI --baseline"


class Variant(_Model):
    key: str  # must match the variant values in the results CSV
    role: Literal["control", "treatment"]
    description: str


class Metric(_Model):
    name: str
    role: Literal["primary", "secondary", "guardrail"]
    type: Literal["binary", "unsupported"]  # binary: 0/1 per eligible user
    definition: str
    desired_direction: Literal["increase", "decrease"]
    column: str | None = None  # CSV column; None means the same as name
    note: str | None = None


class Hypothesis(_Model):
    change: str
    population: str
    exposure_trigger: str
    expected_effect: str
    null_hypothesis: str
    alternative_hypothesis: str  # two-sided in v0.1


def _default(value: float) -> Sourced[float]:
    return Sourced[float](value=value, source=Source.DEFAULT)


class DesignInputs(_Model):
    baseline_rate: Sourced[float] | None = None
    mde: Sourced[float] | None = None
    mde_type: Sourced[Literal["relative", "absolute"]] | None = None
    alpha: Sourced[float] = Field(default_factory=lambda: _default(config.DEFAULT_ALPHA))
    power: Sourced[float] = Field(default_factory=lambda: _default(config.DEFAULT_POWER))
    treatment_share: Sourced[float] = Field(
        default_factory=lambda: _default(config.DEFAULT_TREATMENT_SHARE)
    )
    daily_eligible_users: Sourced[int] | None = None
    traffic_fraction: Sourced[float] = Field(
        default_factory=lambda: _default(config.DEFAULT_TRAFFIC_FRACTION)
    )


class SampleSize(_Model):
    """Result of stats.sample_size() (§6.2)."""

    method: str
    p_control: float
    p_treatment: float
    absolute_effect: float  # p_treatment - p_control; negative for a decrease
    relative_effect: float
    n_control: int
    n_treatment: int
    n_total: int


class Duration(_Model):
    """Result of stats.duration() (§6.3)."""

    daily_in_experiment: float
    required_days: int
    recommended_days: int


class MdeOption(_Model):
    """One row of stats.mde_tradeoff() (§6.4)."""

    relative_mde: float
    sample_size: SampleSize
    duration: Duration | None  # None when daily_eligible_users is not known
    exceeds_max_days: bool  # recommended_days > MAX_RECOMMENDED_DAYS


class SampleSizePlan(_Model):
    """Derived values. Only design.recompute() writes these."""

    method: str
    p_control: float
    p_treatment: float
    absolute_effect: float
    relative_effect: float
    n_control: int
    n_treatment: int
    n_total: int
    required_days: int | None  # None when daily_eligible_users is missing
    recommended_days: int | None
    stopping_rule: str
    assumptions: list[str]
    computed_with: str


class ValidationIssue(_Model):
    code: str  # D001… (§7)
    severity: Literal["error", "warning", "info"]
    message: str
    field: str | None = None


class ExperimentSpec(_Model):
    schema_version: Literal["0.1"] = "0.1"
    id: str
    title: str
    status: Literal["draft", "designed"] = "draft"
    created_at: AwareDatetime
    updated_at: AwareDatetime
    confirmed_at: AwareDatetime | None = None
    request: str  # the user's first request, verbatim
    hypothesis: Hypothesis | None = None
    variants: list[Variant] = []
    randomization_unit: Literal["user"] = "user"
    metrics: list[Metric] = []
    inputs: DesignInputs = Field(default_factory=DesignInputs)
    plan: SampleSizePlan | None = None  # derived
    validation: list[ValidationIssue] = []  # derived
    open_questions: list[str] = []
    assumptions: list[str] = []


class GroupStats(_Model):
    """Users and conversions of one variant for one metric (§3.3)."""

    variant: str
    users: int
    conversions: int
    rate: float


class MetricResult(_Model):
    """Statistical result for one metric, layer ① of the judgment (§3.3, §6.5, §6.7.1)."""

    metric: str
    role: Literal["primary", "secondary", "guardrail"]
    control: GroupStats
    treatment: GroupStats
    abs_diff: float  # treatment rate - control rate
    abs_ci: tuple[float, float]
    rel_lift: float | None  # None when the control rate is 0
    rel_ci: tuple[float, float] | None  # relative-lift interval (§6.5), not computed yet
    z: float | None  # None when not testable
    p_value: float | None
    alpha: float
    outcome: Literal["improvement", "degradation", "not_significant", "not_testable"]
    worst_case_degradation: float | None  # guardrails: worst change the interval allows
    method: str


class SRMResult(_Model):
    """Sample ratio mismatch check (§3.3, §6.6)."""

    observed: dict[str, int]
    expected_share: dict[str, float]
    chi2: float
    p_value: float
    threshold: float
    detected: bool
