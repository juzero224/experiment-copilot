"""The experiment's assignment period, from the results (docs/IMPLEMENTATION_PLAN.md §6.7.2,
D-72).

When every row of a per-unit results CSV has a date in the optional assigned_at column,
the data shows how long units were assigned: V04 passes when the first to the last day
cover at least the recommended duration, in whole weeks. Then question U01 is not asked.
When the column cannot show it, V04 says why and U01 asks instead; nothing is filled in.
The notes (assignments before the design was confirmed, days without a new unit, the
daily inflow next to the plan) never change the decision.
"""

from __future__ import annotations

from datetime import UTC, timedelta
from typing import TYPE_CHECKING

import numpy as np

from experiment_copilot import config, exploration, text
from experiment_copilot.analysis_models import AssignmentPeriod, Check
from experiment_copilot.checks import assigned_description, data_check, duration_days
from experiment_copilot.models import ExperimentSpec

if TYPE_CHECKING:
    from experiment_copilot import data


def measure(
    loaded: data.LoadedCsv, spec: ExperimentSpec, quality: data.Quality, lang: str
) -> AssignmentPeriod:
    """The assignment period of a results CSV, or why its dates cannot show it."""
    t = text.translator(lang)
    required = duration_days(spec.plan.recommended_days if spec.plan else None)
    instead = t("Question U01 asks instead.")
    if loaded.info.format == "aggregated":
        problem = f"{t('Totals (an aggregated CSV) have no assignment dates.')} {instead}"
        return AssignmentPeriod(required_days=required, days=None, problem=problem)
    if not quality.passed:
        problem = t("Not checked because a data quality check failed.")
        return AssignmentPeriod(required_days=required, days=None, problem=problem)
    column = config.TIME_COLUMN
    if column not in loaded.frame.columns:
        problem = f"{t('The results CSV has no {column} column.', column=column)} {instead}"
        return AssignmentPeriod(required_days=required, days=None, problem=problem)
    day_numbers, first, problem = exploration.read_days(loaded.frame[column], t)
    if problem is not None:
        return AssignmentPeriod(required_days=required, days=None, problem=f"{problem} {instead}")

    days = int(day_numbers.max()) + 1
    counts = np.bincount(day_numbers, minlength=days)
    daily = spec.inputs.daily_eligible()
    confirmed = spec.confirmed_at.astimezone(UTC).date() if spec.confirmed_at else None
    return AssignmentPeriod(
        required_days=required,
        days=days,
        first_day=first,
        last_day=first + timedelta(days=days - 1),
        empty_days=[first + timedelta(days=int(i)) for i in np.flatnonzero(counts == 0)],
        units_per_day=len(day_numbers) / days,
        planned_per_day=daily * spec.inputs.traffic_fraction.value if daily else None,
        before_confirmation=confirmed is not None and first < confirmed,
    )


def passed(period: AssignmentPeriod) -> bool:
    """At least the recommended duration, in whole weeks."""
    return (
        period.days is not None
        and period.days >= period.required_days
        and period.days % config.DAYS_PER_WEEK == 0
    )


def check(period: AssignmentPeriod, lang: str) -> Check:
    """(a) V04. A period the data could not show is skipped, with why."""
    stated = assigned_description(period.required_days, lang)
    if period.days is None:
        return Check(
            code="V04",
            kind="data",
            status="skipped",
            effect="none",
            message=f"{stated} {period.problem}",
        )
    detail = text.tr(lang, "Assigned over {days} days.", days=period.days)
    return data_check("V04", f"{stated} {detail}", passed(period), "incomplete")
