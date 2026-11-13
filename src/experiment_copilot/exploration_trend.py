"""The time trend of report.html (docs/IMPLEMENTATION_PLAN.md §6.9.2, D-66).

Each day's values are those of the units assigned by that day, worked out with the same
group functions and comparison as the final analysis, so the last day is the final
result. They are values at the time of the analysis, not what could be seen that day, and
the intervals are not adjusted for looking every day: reference only (§6.7.6).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from typing import TYPE_CHECKING

import numpy as np

from experiment_copilot import design, stats, stats_means
from experiment_copilot.analysis_models import GroupStats, MetricTrend, Trend, TrendPoint
from experiment_copilot.models import ExperimentSpec

if TYPE_CHECKING:
    import pandas as pd


def trend(
    frame: pd.DataFrame,
    spec: ExperimentSpec,
    variant: np.ndarray,
    numbers: dict[str, np.ndarray],
    days: np.ndarray,
    first: date,
    compare: dict[str, Callable],
) -> Trend:
    """New units per day and group, and each analyzed metric's cumulative comparison.

    `variant` is each row's variant, `numbers` each numeric metric column already read,
    and `days` each row's day counted from `first`.
    """
    from experiment_copilot.exploration import roles

    n_days = int(days.max()) + 1
    control, *treatments = (v.key for v in roles(spec))
    groups = {}
    for key in (control, *treatments):
        rows = variant == key
        group_days = days[rows]
        arrivals = np.bincount(group_days, minlength=n_days)
        groups[key] = (rows, group_days, np.cumsum(arrivals), arrivals)
    several = len(treatments) > 1  # D-68: one trend per metric and treatment
    metrics = []
    for m in spec.metrics:
        if m.type not in compare:
            continue
        # The same level as the final result, so the last day is that result (D-68).
        alpha = design.primary_alpha(spec) if m.role == "primary" else spec.inputs.alpha.value
        by_day = {
            key: _cumulative(frame, numbers, spec, m, key, *groups[key][:3]) for key in groups
        }
        for treatment in treatments:
            points: list[TrendPoint] = []
            for d in range(n_days):
                c, t = by_day[control][d], by_day[treatment][d]
                if d and c is by_day[control][d - 1] and t is by_day[treatment][d - 1]:
                    points.append(points[-1])  # nobody new that day: the same comparison
                elif c is None or t is None:
                    points.append(_one_sided(c, t))
                else:
                    result = compare[m.type](m.name, m.role, m.desired_direction, c, t, alpha)
                    points.append(_point(result))
            metrics.append(
                MetricTrend(metric=m.name, points=points, treatment=treatment if several else None)
            )
    return Trend(
        days=[first + timedelta(days=i) for i in range(n_days)],
        new_units={key: [int(n) for n in groups[key][3]] for key in groups},
        metrics=metrics,
    )


def _cumulative(
    frame: pd.DataFrame,
    numbers: dict[str, np.ndarray],
    spec: ExperimentSpec,
    m,
    key: str,
    rows: np.ndarray,
    group_days: np.ndarray,
    ends: np.ndarray,
) -> list[GroupStats | None]:
    """The group's numbers for the units assigned by each day; None with no units yet, or
    for a ratio whose denominators add up to 0 so far. A day with nobody new repeats the
    day before (the same object). The units keep their order in the file, so the last day
    is computed from exactly the arrays of the final analysis."""
    from experiment_copilot import data

    columns = data.value_columns(spec)[m.name]
    n_days = len(ends)
    if m.type == "binary":
        column = frame.loc[rows, columns[0]]
        spellings = [v for v in column.unique() if v.lower() in data.TRUE_VALUES]
        converted = column.isin(spellings).to_numpy()
        conversions = np.cumsum(np.bincount(group_days, weights=converted, minlength=n_days))
    else:
        values = numbers[columns[0]][rows]
    if m.type == "ratio":
        denominators = numbers[columns[1]][rows]
        totals = np.cumsum(np.bincount(group_days, weights=denominators, minlength=n_days))
    found: list[GroupStats | None] = []
    for d, end in enumerate(int(e) for e in ends):
        if d and end == ends[d - 1]:
            found.append(found[-1])
        elif end == 0:
            found.append(None)
        elif m.type == "binary":
            found.append(stats.group_stats(key, end, round(conversions[d])))
        elif m.type == "continuous":
            found.append(stats_means.mean_stats(key, values[group_days <= d]))
        elif totals[d] > 0:
            by_day = group_days <= d
            found.append(stats_means.ratio_stats(key, values[by_day], denominators[by_day]))
        else:
            found.append(None)
    return found


def _point(result) -> TrendPoint:
    """A day's comparison; no interval when it is not testable."""
    testable = result.outcome != "not_testable"
    return TrendPoint(
        control=result.control.rate,
        treatment=result.treatment.rate,
        abs_diff=result.abs_diff,
        abs_ci=result.abs_ci if testable else None,
        rel_lift=result.rel_lift,
        rel_ci=result.rel_ci if testable else None,
    )


def _one_sided(control: GroupStats | None, treatment: GroupStats | None) -> TrendPoint:
    """A day when one group has no value yet: nothing to compare."""
    return TrendPoint(
        control=control.rate if control else None,
        treatment=treatment.rate if treatment else None,
        abs_diff=None,
        abs_ci=None,
        rel_lift=None,
        rel_ci=None,
    )
