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
    ASSUMED = "assumed"  # a baseline rate the user said is their assumption (D-49)
    DATA = "data"  # computed by code from past data (`expcopilot baseline`, D-57)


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
    name: str = Field(  # D-59: the design tools take English snake_case only
        description="Short English snake_case identifier such as revenue_7d; the user's "
        "wording goes in definition."
    )
    role: Literal["primary", "secondary", "guardrail"]
    # binary: 0/1 per unit; continuous: a number per unit, means compared; ratio: a numerator
    # and a denominator per unit, sums compared (D-56); unsupported: checked by hand.
    type: Literal["binary", "continuous", "ratio", "unsupported"]
    definition: str
    desired_direction: Literal["increase", "decrease"]
    column: str | None = Field(  # CSV column (a ratio's numerator); None: the same as name
        None,
        description="Only a column name the user gave for their data; leave it out to use "
        "the metric name.",
    )
    denominator_column: str | None = Field(  # D-56
        None, description="Ratio metrics only: the CSV column with each unit's denominator."
    )
    data_source: str | None = Field(  # D-55
        None,
        description="Where this metric's value is recorded, in the user's words (a table, an "
        "event log, a report).",
    )
    note: str | None = None


class ExperimentContext(_Model):
    """Why the experiment is run (D-40)."""

    situation: str  # the business situation, from the user's account
    decision: str  # what the result will be used to decide


class Hypothesis(_Model):
    change: str
    population: str
    exposure_trigger: str
    expected_effect: str
    null_hypothesis: str
    alternative_hypothesis: str  # two-sided in v0.1


def _default(value: float) -> Sourced[float]:
    return Sourced[float](value=value, source=Source.DEFAULT)


# New eligible units per day, week or month, and the days each period covers (D-43).
VOLUME_FIELDS = {
    "daily_eligible_users": 1,
    "weekly_eligible_users": config.DAYS_PER_WEEK,
    "monthly_eligible_users": config.DAYS_PER_MONTH,
}


class GuardrailInputs(_Model):
    """One guardrail's non-inferiority inputs (D-63): the largest worsening the user accepts
    and, to size the test, the guardrail's baseline (a rate, or a mean and an SD)."""

    margin: Sourced[float] | None = None  # > 0, in the margin type's units
    margin_type: Sourced[Literal["relative", "absolute"]] | None = None
    baseline_rate: Sourced[float] | None = None  # binary guardrail
    baseline_mean: Sourced[float] | None = None  # continuous or ratio guardrail
    baseline_sd: Sourced[float] | None = None
    baseline_skewness: Sourced[float] | None = None  # from past data only


class DesignInputs(_Model):
    baseline_rate: Sourced[float] | None = None  # binary primary
    # Continuous or ratio primary (D-56): the baseline mean (or ratio), the standard deviation
    # per unit (for a ratio, of the linearized values) and, from past data, the skewness.
    baseline_mean: Sourced[float] | None = None
    baseline_sd: Sourced[float] | None = None
    baseline_skewness: Sourced[float] | None = None
    mde: Sourced[float] | None = None
    mde_type: Sourced[Literal["relative", "absolute"]] | None = None
    alpha: Sourced[float] = Field(default_factory=lambda: _default(config.DEFAULT_ALPHA))
    power: Sourced[float] = Field(default_factory=lambda: _default(config.DEFAULT_POWER))
    treatment_share: Sourced[float] = Field(
        default_factory=lambda: _default(config.DEFAULT_TREATMENT_SHARE)
    )
    # New eligible units, in the period the user stated; at most one is set (D-43).
    daily_eligible_users: Sourced[int] | None = None
    weekly_eligible_users: Sourced[int] | None = None
    monthly_eligible_users: Sourced[int] | None = None
    traffic_fraction: Sourced[float] = Field(
        default_factory=lambda: _default(config.DEFAULT_TRAFFIC_FRACTION)
    )
    guardrails: dict[str, GuardrailInputs] = {}  # guardrail metric name -> its inputs (D-63)

    def volume_field(self) -> str | None:
        """The one volume field that is set; None when none or more than one is (D018)."""
        given = [name for name in VOLUME_FIELDS if getattr(self, name) is not None]
        return given[0] if len(given) == 1 else None

    def daily_eligible(self) -> float | None:
        """New eligible units per day: the daily figure, or a weekly or monthly one
        divided by the days it covers (D-43). None when no single figure is given."""
        name = self.volume_field()
        if name is None:
            return None
        return getattr(self, name).value / VOLUME_FIELDS[name]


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


class FeasibilityHorizon(_Model):
    """Units each group collects in one horizon of stats.feasibility() (§6.4.1)."""

    days: int
    n_control: int
    n_treatment: int


class FeasibilityRow(_Model):
    """One baseline of stats.feasibility(): a cell per horizon (§6.4.1)."""

    p_control: float
    p_treatment: list[float | None]  # smallest detectable rate; None when none is
    rough: list[bool]  # the normal approximation may not hold at that rate


class Feasibility(_Model):
    """Smallest detectable effect by baseline and horizon (§6.4.1, D-44)."""

    horizons: list[FeasibilityHorizon]
    rows: list[FeasibilityRow]


class MdeOption(_Model):
    """One row of stats.mde_tradeoff() (§6.4)."""

    relative_mde: float
    sample_size: SampleSize
    duration: Duration | None  # None when daily_eligible_users is not known
    exceeds_max_days: bool  # recommended_days > MAX_RECOMMENDED_DAYS


class SampleNeed(_Model):
    """Units per group one test needs: the primary's, or a guardrail's non-inferiority
    test (D-63)."""

    metric: str
    role: Literal["primary", "guardrail"]
    method: str
    n_control: int
    n_treatment: int


class SampleSizePlan(_Model):
    """Derived values. Only design.recompute() writes these. n_control and n_treatment are
    the largest of `needs` (D-63); the target is the primary's."""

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
    # The primary and each guardrail sized for non-inferiority; empty in plans from before
    # D-63, which are the primary's alone.
    needs: list[SampleNeed] = []


class ValidationIssue(_Model):
    code: str  # D001… (§7)
    severity: Literal["error", "warning", "info"]
    message: str
    field: str | None = None


class BaselineData(_Model):
    """The past-data file the baseline inputs were computed from (D-57)."""

    path: str
    sha256: str
    rows: int
    encoding: str


class ExperimentSpec(_Model):
    schema_version: Literal["0.1"] = "0.1"
    id: str
    title: str
    status: Literal["draft", "designed"] = "draft"
    created_at: AwareDatetime
    updated_at: AwareDatetime
    confirmed_at: AwareDatetime | None = None
    request: str  # the user's first request, verbatim
    context: ExperimentContext | None = None
    hypothesis: Hypothesis | None = None
    variants: list[Variant] = []
    # What is randomly assigned and analyzed, one result row each: "user" or e.g. "고객사" (D-38).
    randomization_unit: str = Field("user", min_length=1)
    metrics: list[Metric] = []
    measurement_window: str | None = None  # how long each unit's outcome is counted (D-40)
    assignment_source: str | None = None  # where each unit's variant is recorded (D-55)
    inputs: DesignInputs = Field(default_factory=DesignInputs)
    baseline_data: BaselineData | None = None  # past data behind Source.DATA inputs (D-57)
    plan: SampleSizePlan | None = None  # derived
    validation: list[ValidationIssue] = []  # derived
    risks: list[str] = []  # risks to the experiment and how each is handled (D-40)
    open_questions: list[str] = []
    assumptions: list[str] = []


class GroupStats(_Model):
    """One variant's numbers for one metric (§3.3). `rate` is the metric's value: the
    conversion rate (binary), the mean per unit (continuous) or the ratio of sums (ratio)."""

    variant: str
    users: int
    conversions: int | None  # binary only
    rate: float
    # Continuous: SD and skewness of the values; ratio: of the linearized values (§6.5.2).
    # Skewness is None when totals came without it (D-58).
    sd: float | None = None
    skewness: float | None = None


class MetricResult(_Model):
    """Statistical result for one metric, layer ① of the judgment (§3.3, §6.5, §6.7.1)."""

    metric: str
    role: Literal["primary", "secondary", "guardrail"]
    control: GroupStats
    treatment: GroupStats
    abs_diff: float  # treatment rate - control rate
    abs_ci: tuple[float, float]
    rel_lift: float | None  # None when the control rate is 0
    rel_ci: tuple[float, float] | None  # None when a group has 0 conversions
    z: float | None  # z statistic (binary, ratio); None when not testable
    p_value: float | None
    alpha: float
    outcome: Literal["improvement", "degradation", "not_significant", "not_testable"]
    worst_case_degradation: float | None  # guardrails: worst change the interval allows
    method: str
    type: Literal["binary", "continuous", "ratio"] = "binary"  # D-56
    t: float | None = None  # Welch t statistic (continuous)
    df: float | None = None  # Welch–Satterthwaite degrees of freedom (continuous)
    units_needed: int | None = None  # per group, for the approximation of §6.5.3
    # Guardrails with a margin (D-63): the margin as designed, and whether the harmful end of
    # the interval is inside it; None when that cannot be told (§6.5.4).
    margin: float | None = None
    margin_type: Literal["relative", "absolute"] | None = None
    non_inferior: bool | None = None


class SRMResult(_Model):
    """Sample ratio mismatch check (§3.3, §6.6)."""

    observed: dict[str, int]
    expected_share: dict[str, float]
    chi2: float
    p_value: float
    threshold: float
    detected: bool


class QueryRecord(_Model):
    """How a data file was fetched from the user's database (D-61); saved beside it."""

    query: str
    query_sha256: str
    fetched_at: AwareDatetime
    database: str  # the connection URL with its password hidden
    rows: int


class InputInfo(_Model):
    """The results file an analysis read (§8.2)."""

    path: str
    sha256: str
    format: Literal["user", "aggregated"]  # one row per unit, or per variant with totals (D-53)
    encoding: str
    rows: int
    query: QueryRecord | None = None  # when the file came from `expcopilot fetch` (D-61)


class Check(_Model):
    """One item of experiment validity, layer ② (§6.7.2)."""

    code: str  # Q01…Q07, V01, V02, U01…U04, N01…N06
    kind: Literal["data", "user", "unverifiable"]
    # data: pass / fail / skipped (could not run because of an earlier failure)
    # user: pass (yes) / fail (no) / unknown (don't know) / skipped (not asked)
    # unverifiable: always not_checked
    status: Literal["pass", "fail", "unknown", "skipped", "not_checked"]
    effect: Literal["none", "incomplete", "invalid"]  # what this item did to validity
    message: str


class Validity(_Model):
    status: Literal["valid", "incomplete", "invalid"]
    checks: list[Check]


class Provisional(_Model):
    """Where a result on hold points so far (D-42). Never a decision; the report writes it."""

    direction: Literal["improvement", "degradation", "unclear"]  # the primary's interim outcome
    sample_progress: float  # share of the planned sample reached, the smaller of the two groups


class Decision(_Model):
    """Decision guidance, layer ③ (§6.7.3)."""

    code: Literal["LAUNCH_CANDIDATE", "NO_CLEAR_BENEFIT", "DO_NOT_LAUNCH", "HOLD"]
    reasons: list[str]
    before_launch: list[str]  # only for LAUNCH_CANDIDATE
    next_actions: list[str]  # default next actions (§6.7.5)
    provisional: Provisional | None = None  # only for HOLD with a testable primary (D-42)


class Interpretation(_Model):
    """LLM output, kept only when it passes the checks in §5.6."""

    summary: str
    interpretation: str
    limitations: list[str]
    next_actions: list[str]
    model: str


class AssumedBaseline(_Model):
    """An assumed baseline rate next to what the control group showed (D-50). Never a
    decision; the report writes it."""

    assumed_rate: float  # what the user assumed when designing (D-49)
    observed_rate: float  # the primary metric's control rate
    planned_rate: float  # the design's target rate (plan.p_treatment)
    detectable_rate: float | None  # closest rate these groups could tell apart at the observed


class AnalysisResult(_Model):
    """Contents of analysis.json (§3.3)."""

    schema_version: Literal["0.1"] = "0.1"
    spec_id: str
    analyzed_at: AwareDatetime
    tool_version: str
    input: InputInfo
    planned: dict[str, int]  # {"n_control": …, "n_treatment": …} from the spec
    srm: SRMResult | None  # None when a data quality check failed
    metrics: list[MetricResult]  # empty when a data quality check failed
    validity: Validity
    decision: Decision
    interpretation: Interpretation | None = None
    assumed_baseline: AssumedBaseline | None = None  # only for an assumed rate (D-50)
