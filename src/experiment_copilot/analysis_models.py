"""Analysis result models (docs/IMPLEMENTATION_PLAN.md §3.3): the statistical result, the
validity checks, the decision and the analysis history. Split from models.py when the
analysis history (D-64) took it past 400 lines (§2.3).
"""

from datetime import date
from typing import Literal

from pydantic import AwareDatetime

from experiment_copilot.models import _Model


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
    # The id and variant columns read; None in analyses before D-75 (the CLI defaults).
    user_col: str | None = None
    variant_col: str | None = None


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


class TreatmentDecision(_Model):
    """One treatment's decision in an A/B/n test (D-68, §6.7.7)."""

    treatment: str  # the treatment's variant key
    decision: Decision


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


class PastLook(_Model):
    """An earlier analysis of this experiment that computed results (D-64)."""

    folder: str  # "analyses/20261120T090000Z", or "analysis.json" from before the history
    analyzed_at: AwareDatetime
    input_sha256: str
    sample_progress: float  # the smaller group's share of its planned sample
    early: bool  # before the planned sample or duration, or fetched too early (V03)


class AnalysisHistory(_Model):
    """Earlier analyses and what looking more than once does to false positives (D-64,
    §6.7.6). Never a decision; the report writes it."""

    earlier: list[PastLook] = []  # oldest first; one per input file
    unreadable: int = 0  # earlier records that could not be read, not counted
    looks: list[float] = []  # information fractions the false positive rate used
    false_positive: float | None = None  # None with a single look
    posthoc: list[str] = []  # segment columns earlier analyses looked at after the results (D-69)


class Quantiles(_Model):
    """One group's quantiles of one column (D-66, §6.9.1)."""

    n: int
    zero_share: float  # share of units whose value is 0
    minimum: float
    maximum: float
    values: dict[str, float]  # "p10", "p25", "p50", "p75", "p90", "p99"


class Distribution(_Model):
    """One column's values by group, on bins shared by the groups (D-66, §6.9.1)."""

    metric: str
    part: Literal["value", "numerator", "denominator"]
    column: str
    edges: list[float]  # e_0 < … < e_k; bin i is [e_i, e_{i+1})
    counts: dict[str, list[int]]  # variant key -> units per bin
    above: dict[str, int]  # units at e_k or above (the top bin)
    quantiles: dict[str, Quantiles]


class TrendPoint(_Model):
    """One metric on one day: the units assigned by that day (D-66, §6.9.2)."""

    control: float | None  # None when the group has no units (or a ratio no denominator)
    treatment: float | None
    abs_diff: float | None
    abs_ci: tuple[float, float] | None  # None when not testable
    rel_lift: float | None
    rel_ci: tuple[float, float] | None


class MetricTrend(_Model):
    metric: str
    points: list[TrendPoint]  # one per day of Trend.days
    treatment: str | None = None  # A/B/n: the treatment compared with the control (D-68)


class Trend(_Model):
    """Arrivals and cumulative results by day of first assignment (D-66, §6.9.2)."""

    days: list[date]  # every day from the first to the last
    new_units: dict[str, list[int]]  # variant key -> new units per day
    metrics: list[MetricTrend]


class Exploration(_Model):
    """A look at the data for report.html (D-66, §6.9). Never a decision, never sent to the
    LLM; only report.html draws it."""

    distributions: list[Distribution] = []
    time_column: str | None = None  # the time column's name when the CSV had one
    trend: Trend | None = None  # None without a usable time column
    trend_problem: str | None = None  # why the time column could not be used


class SegmentResult(_Model):
    """The primary in one segment, for one treatment (D-69, §6.10)."""

    value: str
    result: MetricResult  # at the corrected level α_P / m


class Heterogeneity(_Model):
    """Whether one treatment's effect differs between a column's segments (§6.10)."""

    treatment: str
    q: float | None  # None when fewer than two segments could be tested
    df: int | None
    p_value: float | None
    segments: int  # segments in Q


class SegmentColumn(_Model):
    """One segment column: registered in the design, or looked at after the results."""

    column: str
    registered: bool
    values: list[str] = []  # in the order they first appear
    alpha: float | None = None  # each segment interval's level
    results: list[SegmentResult] = []  # each value, each treatment
    heterogeneity: list[Heterogeneity] = []  # each treatment
    problem: str | None = None  # why the column was not analyzed (request language)


class SegmentAnalysis(_Model):
    """The primary by segment (D-69). Exploratory: never a decision, never sent to the LLM."""

    metric: str
    columns: list[SegmentColumn]  # registered first, then post-hoc
    not_read: list[str] = []  # post-hoc candidates past SEGMENT_MAX_POSTHOC
    posthoc_seen: list[str] = []  # post-hoc columns of this and earlier analyses


class AssignmentPeriod(_Model):
    """When the units were assigned, from the results' assigned_at column (D-72): V04 and
    notes that never change the decision. `days` is None when the column could not show
    it, and `problem` says why."""

    required_days: int  # the recommended duration (checks.duration_days)
    days: int | None  # first to last assignment day, both included
    problem: str | None = None  # in the request's language
    first_day: date | None = None
    last_day: date | None = None
    empty_days: list[date] = []  # days in between with no new unit
    units_per_day: float | None = None  # rows / days
    planned_per_day: float | None = None  # new eligible units per day × traffic fraction
    before_confirmation: bool = False  # the first day is before the design was confirmed


class AnalysisResult(_Model):
    """Contents of analysis.json (§3.3)."""

    schema_version: Literal["0.1"] = "0.1"
    spec_id: str
    analyzed_at: AwareDatetime
    tool_version: str
    input: InputInfo
    planned: dict[str, int]  # {"n_control": …, "n_treatment": …} from the spec
    srm: SRMResult | None  # None when a data quality check failed
    # One per analyzed metric and treatment, metrics in spec order and each metric's
    # treatments in spec order (D-68); empty when a data quality check failed.
    metrics: list[MetricResult]
    validity: Validity
    decision: Decision | None  # one treatment; None with several (D-68)
    interpretation: Interpretation | None = None
    assumed_baseline: AssumedBaseline | None = None  # only for an assumed rate (D-50)
    history: AnalysisHistory | None = None  # earlier analyses (D-64); None before D-64
    exploration: Exploration | None = None  # rows per unit that passed the checks (D-66)
    decisions: list[TreatmentDecision] | None = None  # several treatments only (D-68)
    segments: SegmentAnalysis | None = None  # the primary by segment, exploratory (D-69)
    period: AssignmentPeriod | None = None  # the assignment period (D-72); None before it
