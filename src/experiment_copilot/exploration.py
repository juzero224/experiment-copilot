"""A look at the data for report.html (docs/IMPLEMENTATION_PLAN.md §6.9, D-66).

Reference only: nothing here feeds a decision, and the LLM never sees it. It runs on rows
per unit that passed the quality checks: each continuous metric's values and each ratio
metric's numerators and denominators by group, on bins the groups share, with quantiles;
and, when the CSV has the time column, arrivals and cumulative results by day
(exploration_trend.py). A time column with an empty or unreadable value is not guessed
at: the trend is left out and the reason is given (CLAUDE.md rule 15).

Only numpy is imported here; the data module (pandas) is loaded by explore() when it runs.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from datetime import date
from typing import TYPE_CHECKING

import numpy as np

from experiment_copilot import config, text
from experiment_copilot.analysis_models import Distribution, Exploration, Quantiles
from experiment_copilot.models import ExperimentSpec

if TYPE_CHECKING:
    from experiment_copilot import data

# YYYY-MM-DD, then optionally a time, then optionally a zone; the day is the date as written.
TIME_VALUE = re.compile(
    r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?"
)
STEPS = (1, 2, 2.5, 5, 10)


def explore(
    loaded: data.LoadedCsv,
    spec: ExperimentSpec,
    quality: data.Quality,
    compare: dict[str, Callable],
) -> Exploration | None:
    """The look at the data, or None for totals, failed checks, or nothing to show.

    `compare` is the analysis's own comparison per metric type, so each day of the trend
    uses the same functions as the final result.
    """
    from experiment_copilot import data, exploration_trend

    if loaded.info.format != "user" or not quality.passed:
        return None
    frame = loaded.frame
    variant = frame[quality.variant_col].to_numpy()
    numbers = {}  # each numeric column read once, for the distributions and the trend
    distributions = []
    for m in spec.metrics:
        if m.type not in ("continuous", "ratio"):
            continue
        parts = ("value",) if m.type == "continuous" else ("numerator", "denominator")
        for part, column in zip(parts, data.value_columns(spec)[m.name], strict=True):
            if column not in numbers:
                numbers[column] = data.numbers(frame[column])
            values = {v.key: numbers[column][variant == v.key] for v in roles(spec)}
            distributions.append(distribution(m.name, part, column, values))
    has_time = config.TIME_COLUMN in frame.columns
    if not distributions and not has_time:
        return None
    trend, problem = None, None
    if has_time:
        t = text.translator(text.language(spec.request))
        days, first, problem = day_numbers(frame[config.TIME_COLUMN], t)
        if days is not None:
            trend = exploration_trend.trend(frame, spec, variant, numbers, days, first, compare)
    return Exploration(
        distributions=distributions,
        time_column=config.TIME_COLUMN if has_time else None,
        trend=trend,
        trend_problem=problem,
    )


def roles(spec: ExperimentSpec):
    """The control variant, then each treatment in spec order (several with A/B/n, D-68)."""
    control = [v for v in spec.variants if v.role == "control"]
    return [*control, *(v for v in spec.variants if v.role == "treatment")]


# --- distributions (§6.9.1) ---------------------------------------------------------------


def distribution(
    metric: str, part: str, column: str, values: dict[str, np.ndarray]
) -> Distribution:
    """One column's units per bin and quantiles, by group, on bins the groups share."""
    edges = bin_edges(np.concatenate(list(values.values())))
    counts, above = {}, {}
    for key, group in values.items():
        counts[key], above[key] = bin_counts(group, edges)
    return Distribution(
        metric=metric,
        part=part,
        column=column,
        edges=edges,
        counts=counts,
        above=above,
        quantiles={key: quantiles(group) for key, group in values.items()},
    )


def nice_step(raw: float) -> float:
    """The smallest 1, 2, 2.5 or 5 × 10ⁿ at least `raw` (> 0)."""
    power = 10 ** math.floor(math.log10(raw))
    return next(m * power for m in STEPS if m * power >= raw * (1 - 1e-12))


def bin_edges(values: np.ndarray) -> list[float]:
    """e_0 < … < e_k (§6.9.1): from the smallest value, DIST_BINS round steps or fewer, the
    last edge the first one above the DIST_TAIL_QUANTILE quantile (the largest value when
    that quantile is the smallest). Whole numbers get steps of at least 1."""
    low = float(values.min())
    high = float(np.quantile(values, config.DIST_TAIL_QUANTILE))
    if not high > low:
        high = float(values.max())
    if not high > low:
        return [low, low + 1.0]
    step = nice_step((high - low) / config.DIST_BINS)
    if np.array_equal(values, np.round(values)):
        step = max(step, 1.0)
    start = _round(math.floor(low / step + 1e-9) * step)
    if start > low:
        start = _round(start - step)
    count = max(1, math.floor((high - start) / step + 1e-9) + 1)
    return [_round(start + i * step) for i in range(count + 1)]


def bin_counts(values: np.ndarray, edges: list[float]) -> tuple[list[int], int]:
    """Units in each [e_i, e_{i+1}), and units at the last edge or above."""
    index = np.searchsorted(np.asarray(edges), values, side="right") - 1
    bins = len(edges) - 1
    inside = np.bincount(index[index < bins], minlength=bins)
    return [int(n) for n in inside], int(np.count_nonzero(index >= bins))


def quantiles(values: np.ndarray) -> Quantiles:
    """DIST_QUANTILES (linear interpolation), the extremes and the share of zeros."""
    found = np.quantile(values, config.DIST_QUANTILES)
    return Quantiles(
        n=int(values.size),
        zero_share=float(np.count_nonzero(values == 0) / values.size),
        minimum=float(values.min()),
        maximum=float(values.max()),
        values={
            quantile_name(q): float(v) for q, v in zip(config.DIST_QUANTILES, found, strict=True)
        },
    )


def quantile_name(q: float) -> str:
    """0.1 -> 'p10', 0.5 -> 'p50'"""
    return f"p{round(q * 100):d}"


def _round(value: float) -> float:
    """An edge to 12 significant digits, so 0.1 × 3 is 0.3."""
    return float(f"{value:.12g}")


# --- the time column (§6.9.2) -------------------------------------------------------------


def day_numbers(column, t) -> tuple[np.ndarray | None, date | None, str | None]:
    """Each row's day as days since the first day, and the first day; or why the time
    trend is left out. Nothing is filled in or dropped (CLAUDE.md rule 15)."""
    days, first, reason = read_days(column, t)
    if reason is None:
        return days, first, None
    left_out = t("The time trend is left out. {reason} Nothing is filled in.", reason=reason)
    return None, None, left_out


def read_days(column, t) -> tuple[np.ndarray | None, date | None, str | None]:
    """Each row's day as days since the first day, and the first day; or what is wrong
    with the column: empty values, values that are not dates, or a span too long to
    trust. The time trend (D-66) and the assignment period (D-72) both read it so."""
    from experiment_copilot import data

    name = config.TIME_COLUMN
    codes, uniques = column.factorize()  # each distinct value is checked once
    ordinals = np.full(len(uniques), -1, dtype=np.int64)
    empty, not_dates, day_of = 0, [], {}
    for i, value in enumerate(uniques):
        if value == "":
            empty = int(np.count_nonzero(codes == i))
            continue
        day = value[:10]
        if day not in day_of:
            try:  # 2026-02-30 has the right shape but is not a day
                day_of[day] = date.fromisoformat(day).toordinal()
            except ValueError:
                day_of[day] = None
        if day_of[day] is None or not TIME_VALUE.fullmatch(value):
            not_dates.append(value)
        else:
            ordinals[i] = day_of[day]
    not_dates.sort()
    problems = []
    if empty:
        problems.append(t("{column} has empty values ({n}).", column=name, n=empty))
    if not_dates:
        problems.append(
            t(
                "{column} has values that are not dates: {values}. Write YYYY-MM-DD, "
                "optionally followed by a time.",
                column=name,
                values=data.example_values(not_dates, t),
            )
        )
    if problems:
        return None, None, " ".join(problems)
    first = int(ordinals.min())
    days = ordinals[codes] - first
    span = int(days.max()) + 1
    if span > config.TREND_MAX_DAYS:
        reason = t(
            "{column} spans {days} days, more than {limit}. Check the dates.",
            column=name,
            days=span,
            limit=config.TREND_MAX_DAYS,
        )
        return None, None, reason
    return days, date.fromordinal(first), None
