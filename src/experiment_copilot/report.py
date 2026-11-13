"""Number formats and Markdown helpers shared by design.md and report.md
(docs/IMPLEMENTATION_PLAN.md §10).

Number formats are defined here and nowhere else (§10.3). design.md is rendered by
design_report.py and report.md by analysis_report.py, each a pure function of its input
in the language of the request (D-41).
"""

from collections.abc import Callable
from datetime import UTC, datetime

from experiment_copilot import text
from experiment_copilot.models import VOLUME_FIELDS, DesignInputs, ExperimentSpec, Sourced

SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}


def rate(value: float) -> str:
    """0.1 -> '10.00%'"""
    return f"{value:.2%}"


def points(value: float, lang: str = "en") -> str:
    """0.01 -> '+1.00 pp' (percentage points), '+1.00%p' in Korean"""
    return f"{value * 100:+.2f}{'%p' if lang == 'ko' else ' pp'}"


def level(alpha: float) -> str:
    """The confidence level of a (1 − α) interval: 0.05 -> '95%', 0.025 -> '97.5%' (D-68)."""
    return f"{(1 - alpha) * 100:.4g}%"


def relative(value: float) -> str:
    """0.1 -> '+10.0%'"""
    return f"{value:+.1%}"


def count(value: int) -> str:
    """14749 -> '14,749'"""
    return f"{value:,}"


def number(value: float) -> str:
    """A metric value that is not a rate (D-56): 12,345.68, 2.35, 0.01234; 0 -> '0'."""
    if value == 0:
        return "0"
    return f"{value:,.2f}" if abs(value) >= 1 else f"{value:.4g}"


def signed(value: float) -> str:
    """A difference in a metric's own units: '+1,234.50', '-0.0123'."""
    return ("-" if value < 0 else "+") + number(abs(value))


def metric_value(value: float, kind: str) -> str:
    """A group's value: a percentage for 0/1 metrics, the number itself otherwise."""
    return rate(value) if kind == "binary" else number(value)


def metric_change(value: float, kind: str, lang: str = "en") -> str:
    """A difference: percentage points for 0/1 metrics, the metric's units otherwise."""
    return points(value, lang) if kind == "binary" else signed(value)


def p_value(value: float) -> str:
    """Two significant digits; below 0.0001 -> '< 0.0001'"""
    return "< 0.0001" if value < 0.0001 else f"{value:.2g}"


def p_phrase(value: float) -> str:
    """'p = 0.0019', or 'p < 0.0001' below the display floor"""
    text_ = p_value(value)
    return f"p {text_}" if text_.startswith("<") else f"p = {text_}"


def units(spec: ExperimentSpec) -> str:
    """The word for counted units: 'users' by default, else the unit as named (D-38)."""
    return "users" if spec.randomization_unit == "user" else spec.randomization_unit


def amount(n: int, unit: str, lang: str) -> str:
    """A number of units: '14,749 users', '160 accounts'; in Korean '14,749명', '고객사 160'.

    Korean puts a named unit before the number instead of guessing its counter word.
    """
    if lang == "ko":
        return f"{count(n)}명" if unit in ("user", text.tr("ko", "user")) else f"{unit} {count(n)}"
    return f"{count(n)} {'users' if unit == 'user' else unit}"


def treatment_label(spec: ExperimentSpec, lang: str) -> str:
    """'Treatment group', or 'Each treatment group (3 treatments)' in an A/B/n plan (D-68)."""
    k = len(spec.treatment_keys())
    if k > 1:
        return text.tr(lang, "Each treatment group ({k} treatments)", k=k)
    return text.tr(lang, "Treatment group")


def planned_groups(spec: ExperimentSpec, n_control: int, n_treatment: int, lang: str) -> str:
    """'14,749 control and 14,749 treatment users' (the stopping rule, both reports). With
    several treatments, each has n_treatment and the total counts every group (D-68)."""
    unit = spec.randomization_unit
    k = len(spec.treatment_keys())
    if k > 1:
        total = n_control + k * n_treatment
        return text.tr(
            lang,
            "{control} control {units} and {treatment} in each of the {k} treatments "
            "({total} in total)",
            control=count(n_control),
            treatment=count(n_treatment),
            k=k,
            total=count(total),
            units=units(spec),
            control_amount=amount(n_control, unit, lang),
            treatment_amount=amount(n_treatment, unit, lang),
            total_amount=amount(total, unit, lang),
        )
    return text.tr(
        lang,
        "{control} control and {treatment} treatment {units}",
        control=count(n_control),
        treatment=count(n_treatment),
        units=units(spec),
        control_amount=amount(n_control, unit, lang),
        treatment_amount=amount(n_treatment, unit, lang),
    )


VOLUME_LABELS = {
    "daily_eligible_users": "Daily eligible users",
    "weekly_eligible_users": "Weekly eligible users",
    "monthly_eligible_users": "Monthly eligible users",
}


def volume_inputs(inputs: DesignInputs) -> list[str]:
    """The volume fields to list: those given, or the daily one when none is (D-43)."""
    given = [name for name in VOLUME_FIELDS if getattr(inputs, name) is not None]
    return given or ["daily_eligible_users"]


def daily_average(inputs: DesignInputs, lang: str) -> tuple[str, str] | None:
    """The daily average a weekly or monthly figure gives, and how (D-43); else None."""
    name = inputs.volume_field()
    if name in (None, "daily_eligible_users"):
        return None
    t = text.translator(lang)
    how = t(
        "{value} ÷ {days} days", value=count(getattr(inputs, name).value), days=VOLUME_FIELDS[name]
    )
    return f"{inputs.daily_eligible():,.2f}", f"{t('derived')} ({how})"


def cell(text_: str) -> str:
    """Keep user text from breaking a Markdown table row."""
    return text_.replace("|", "\\|").replace("\r\n", " ").replace("\n", " ")


def bullets(items: list[str], lang: str = "en") -> list[str]:
    return [f"- {item}" for item in items] if items else [text.tr(lang, "None.")]


def timestamp(moment: datetime | None, lang: str = "en") -> str:
    if moment is None:
        return text.tr(lang, "not confirmed")
    return f"{moment.astimezone(UTC):%Y-%m-%d %H:%M} UTC"


def input_row(label: str, value: Sourced | None, fmt: Callable, lang: str) -> str:
    """A design input as a table row: label, value, and where it came from."""
    if value is None:
        return f"| {label} | - | {text.tr(lang, 'not given')} |"
    source = text.tr(lang, str(value.source))
    if value.evidence:
        source += f': "{cell(value.evidence)}"'
    return f"| {label} | {fmt(value.value)} | {source} |"
