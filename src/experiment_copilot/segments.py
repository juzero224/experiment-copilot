"""Segment analysis (docs/IMPLEMENTATION_PLAN.md §6.10, D-69): the primary metric by the
values of a column, for the columns registered in the design and, marked as looked at
after the results, the other columns of the results CSV.

Exploratory only: nothing here is read by the decision rules (§6.7.3) or sent to the LLM.
A column with a blank value, a single value or too many values is not analyzed, and the
reason is written down; values are never filled in, dropped or merged (CLAUDE.md rule 15).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from experiment_copilot import config, stats_segments, text
from experiment_copilot.analysis_models import (
    AnalysisHistory,
    Heterogeneity,
    SegmentAnalysis,
    SegmentColumn,
    SegmentResult,
)
from experiment_copilot.models import ExperimentSpec, ValidationIssue

if TYPE_CHECKING:  # data loads pandas, which design validation does not need
    from experiment_copilot import data

USERS_COLUMN = "users"  # data.USERS_COLUMN, without importing pandas
TOTALS_SUFFIXES = ("_mean", "_sd", "_skew")  # data.TOTALS_SUFFIXES


def reserved_columns(
    spec: ExperimentSpec, user_col: str = "user_id", variant_col: str = "variant"
) -> set[str]:
    """Columns that are never segments: the id, the variant, `users`, the time column, and
    every metric's columns (a ratio's denominator and a continuous metric's totals too)."""
    columns = {user_col, variant_col, USERS_COLUMN, config.TIME_COLUMN}
    for m in spec.metrics:
        column = m.column or m.name
        columns.update({m.name, column, *(column + suffix for suffix in TOTALS_SUFFIXES)})
        if m.denominator_column:
            columns.add(m.denominator_column)
    return columns


def spec_issues(spec: ExperimentSpec, t) -> list[ValidationIssue]:
    """D033 (a registered segment is a reserved column or registered twice) and D034 (what
    registered segments are for)."""
    if not spec.segments:
        return []
    reserved = reserved_columns(spec)
    names = [s.column for s in spec.segments]
    bad = sorted({n for n in names if n in reserved or names.count(n) > 1})
    issues = []
    if bad:
        issues.append(
            ValidationIssue(
                code="D033",
                severity="error",
                message=t(
                    "Segment columns must be other columns of the results CSV than the id, the "
                    "variant, the time and the metrics, each registered once: {names}.",
                    names=", ".join(bad),
                ),
                field="segments",
            )
        )
    issues.append(
        ValidationIssue(
            code="D034",
            severity="info",
            message=t(
                "Segments {names}: the analysis shows the primary metric for each value, "
                "exploratory only. They never change the decision, and their intervals are "
                "corrected for the number of values.",
                names=", ".join(names),
            ),
            field="segments",
        )
    )
    return issues


def analyze(
    loaded: data.LoadedCsv,
    spec: ExperimentSpec,
    quality: data.Quality,
    compare: dict[str, Callable],
    history: AnalysisHistory | None = None,
) -> SegmentAnalysis | None:
    """The primary by segment, or None for totals, failed checks, an unanalyzed primary,
    or no column to look at."""
    from experiment_copilot import design  # design imports this module for D033

    primary = design.primary_metric(spec)
    if loaded.info.format != "user" or not quality.passed or primary is None:
        return None
    if primary.type not in compare:
        return None
    t = text.translator(text.language(spec.request))
    frame = loaded.frame
    reserved = reserved_columns(spec, quality.user_col, quality.variant_col)
    registered = [s.column for s in spec.segments]
    header = loaded.header or tuple(frame.columns)
    candidates = [c for c in header if c not in reserved and c not in registered]
    posthoc = [c for c in candidates if c in frame.columns][: config.SEGMENT_MAX_POSTHOC]
    not_read = [c for c in candidates if c not in posthoc]
    if not registered and not posthoc:
        return None

    variant = frame[quality.variant_col]
    control, treatments = spec.control_key(), spec.treatment_keys()
    level = design.primary_alpha(spec)
    columns = []
    for name, is_registered in [*((c, True) for c in registered), *((c, False) for c in posthoc)]:
        column = SegmentColumn(column=name, registered=is_registered)
        problem = _problem(frame, name, t)
        if problem is not None:
            columns.append(column.model_copy(update={"problem": problem}))
            continue
        values = list(dict.fromkeys(frame[name]))
        alpha = level / len(values)  # Bonferroni over this column's segments (§6.10)
        results = []
        for value in values:
            rows = frame[name] == value
            groups = _groups(loaded, spec, quality, primary, rows)
            for treatment in treatments:
                if groups.get(control) is None or groups.get(treatment) is None:
                    continue  # a group with no unit in this segment cannot be compared
                result = compare[primary.type](
                    primary.name,
                    primary.role,
                    primary.desired_direction,
                    groups[control],
                    groups[treatment],
                    alpha,
                )
                results.append(
                    SegmentResult(
                        value=value, result=result.model_copy(update={"method": t(result.method)})
                    )
                )
        columns.append(
            column.model_copy(
                update={
                    "values": values,
                    "alpha": alpha,
                    "results": results,
                    "heterogeneity": [
                        _heterogeneity(treatment, [r.result for r in results], variant)
                        for treatment in treatments
                    ],
                }
            )
        )
    seen = dict.fromkeys([*(history.posthoc if history else []), *posthoc])
    return SegmentAnalysis(
        metric=primary.name, columns=columns, not_read=not_read, posthoc_seen=list(seen)
    )


def _problem(frame, name: str, t) -> str | None:
    """Why a column cannot be a segment, or None."""
    if name not in frame.columns:
        return t("The results CSV has no column `{column}`.", column=name)
    blank = int((frame[name] == "").sum())
    if blank:
        return t(
            "{n} rows have no value in this column. Values are not filled in or guessed; "
            "fix the source data to analyze it.",
            n=f"{blank:,}",
        )
    distinct = frame[name].nunique()
    if distinct < 2:
        return t("Every row has the same value, so there is nothing to compare.")
    if distinct > config.SEGMENT_MAX_VALUES:
        return t(
            "It has {n} values, more than {max} (an id or a number rather than a segment).",
            n=f"{distinct:,}",
            max=config.SEGMENT_MAX_VALUES,
        )
    return None


def _heterogeneity(treatment: str, results, variant) -> Heterogeneity:
    mine = [r for r in results if r.treatment.variant == treatment]
    found = stats_segments.heterogeneity(mine)
    if found is None:
        return Heterogeneity(treatment=treatment, q=None, df=None, p_value=None, segments=0)
    q, df, p_value, segments = found
    return Heterogeneity(treatment=treatment, q=q, df=df, p_value=p_value, segments=segments)


def _groups(loaded, spec: ExperimentSpec, quality, metric, segment) -> dict:
    """The metric's numbers per variant among one segment's rows, with the same group
    functions as data.metric_groups; None for a variant with no unit there, or a ratio
    whose denominators add up to 0 there."""
    from experiment_copilot import data, stats, stats_means

    frame = loaded.frame
    variant = frame[quality.variant_col]
    columns = data.value_columns(spec)[metric.name]
    groups = {}
    for v in spec.variants:
        rows = segment & (variant == v.key)
        values = frame.loc[rows, columns[0]]
        if values.empty:
            groups[v.key] = None
        elif metric.type == "binary":  # Q04 passed: 0/1 or true/false in any case
            converted = int(values.str.lower().isin(data.TRUE_VALUES).sum())
            groups[v.key] = stats.group_stats(v.key, len(values), converted)
        elif metric.type == "continuous":
            groups[v.key] = stats_means.mean_stats(v.key, data.numbers(values))
        else:
            denominators = data.numbers(frame.loc[rows, columns[1]])
            groups[v.key] = (
                stats_means.ratio_stats(v.key, data.numbers(values), denominators)
                if denominators.sum() > 0
                else None
            )
    return groups
