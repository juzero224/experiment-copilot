"""The assignment period in report.md (docs/IMPLEMENTATION_PLAN.md §10.2, D-72): the days
behind V04, and notes that never change the decision. Split from analysis_report.py when
it passed 400 lines (§2.3 rule 5).
"""

from experiment_copilot import config, text
from experiment_copilot.analysis_models import AnalysisResult
from experiment_copilot.models import ExperimentSpec
from experiment_copilot.report import timestamp


def section(result: AnalysisResult, spec: ExperimentSpec, lang: str) -> list[str]:
    """The assignment period behind V04 and its notes, which never change the decision
    (D-72). Nothing when the dates could not show it: V04 says why."""
    period = result.period
    if period is None or period.days is None:
        return []
    t = text.translator(lang)
    lines = [
        f"### {t('Assignment period')}",
        "",
        t("From {column}. The notes do not change the decision.", column=config.TIME_COLUMN),
        "",
        "- "
        + t(
            "Assigned from {first} to {last}: {days} days.",
            first=period.first_day.isoformat(),
            last=period.last_day.isoformat(),
            days=period.days,
        ),
    ]
    note = t("Note:")
    if period.units_per_day is not None:
        per_day = _per_day(period.units_per_day)
        unit = text.unit_name(spec.randomization_unit, lang)
        lines.append(
            f"- {note} "
            + (
                t(
                    "New {unit} assignments per day on average: {n} (planned {planned}).",
                    unit=unit,
                    n=per_day,
                    planned=_per_day(period.planned_per_day),
                )
                if period.planned_per_day
                else t("New {unit} assignments per day on average: {n}.", unit=unit, n=per_day)
            )
        )
    if period.before_confirmation and spec.confirmed_at is not None:
        confirmed = timestamp(spec.confirmed_at, lang)
        lines.append(
            f"- {note} "
            + t(
                "Assignment started before the design was confirmed ({confirmed}): the design "
                "may have been set while the experiment ran.",
                confirmed=confirmed,
            )
        )
    if period.empty_days:
        shown = period.empty_days[: config.PERIOD_MAX_EMPTY_DAYS]
        days = ", ".join(day.isoformat() for day in shown)
        rest = len(period.empty_days) - len(shown)
        more = t(" and {n} more", n=rest) if rest else ""
        lines.append(
            f"- {note} "
            + t(
                "Days with no new assignment: {days}{more}. The experiment may have paused.",
                days=days,
                more=more,
            )
        )
    return [*lines, ""]


def _per_day(value: float) -> str:
    """Units a day: whole from 10 on (1,500), one decimal below (2.5)."""
    return f"{value:,.0f}" if value >= 10 else f"{value:.1f}"
