"""Checks and group numbers for an aggregated results CSV: one row per variant with totals
(docs/IMPLEMENTATION_PLAN.md §8.3, D-53, D-58). Split from data.py when continuous totals
(D-58) would have taken it past 400 lines (§2.3).

0/1 metrics come as whole counts next to `users`. Continuous metrics come as
`<column>_mean`, `<column>_sd` and, optionally, `<column>_skew`. Ratio metrics need one row
per unit to estimate their variance, so they are refused here. Rows of the same group are
never added up (CLAUDE.md rule 15).
"""

import numpy as np
import pandas as pd

from experiment_copilot import stats, stats_means
from experiment_copilot.analysis_models import GroupStats
from experiment_copilot.data import (
    NOT_CHECKABLE_FROM_TOTALS,
    QUALITY_CODES,
    TOTALS_SUFFIXES,
    USERS_COLUMN,
    Quality,
    example_values,
    metric_columns,
)
from experiment_copilot.models import ExperimentSpec

MEAN, SD, SKEW = TOTALS_SUFFIXES


def check_totals(
    frame: pd.DataFrame, spec: ExperimentSpec, user_col: str, variant_col: str, t
) -> Quality:
    """The checks an aggregated CSV allows (§8.3): Q01 columns, Q03 one row per design
    variant, Q04 whole counts no larger than the group's users and finite means, standard
    deviations and skewness, Q07 no empty group."""
    counts = [USERS_COLUMN, *dict.fromkeys(metric_columns(spec).values())]
    continuous = _continuous_columns(spec)
    needed = [*counts, *(c + suffix for c in continuous for suffix in (MEAN, SD))]
    absent = [column for column in (variant_col, *needed) if column not in frame.columns]
    ratios = [m.name for m in spec.metrics if m.type == "ratio"]
    if absent or ratios:
        problems = []
        if absent:
            problems.append(t("Missing columns: {columns}.", columns=", ".join(absent)))
        if ratios:
            problems.append(
                t(
                    "Ratio metrics need one row per unit, not totals: {names}.",
                    names=", ".join(ratios),
                )
            )
        skipped = tuple(c for c in QUALITY_CODES[1:] if c not in NOT_CHECKABLE_FROM_TOTALS)
        return Quality(
            user_col,
            variant_col,
            {"Q01": " ".join(problems)},
            skipped,
            (),
            NOT_CHECKABLE_FROM_TOTALS,
        )

    failures: dict[str, str] = {}
    keys = [variant.key for variant in spec.variants]
    variants = frame[variant_col]
    groups = []
    unknown = sorted(set(variants) - set(keys))
    if unknown:
        groups.append(
            t(
                "Values not in this design: {values}. Expected one of: {keys}.",
                values=example_values(unknown, t),
                keys=", ".join(keys),
            )
        )
    repeated = [key for key in keys if (variants == key).sum() > 1]
    if repeated:
        groups.append(
            t(
                "More than one row for group {groups}; rows are not added up.",
                groups=", ".join(repeated),
            )
        )
    if groups:
        failures["Q03"] = " ".join(groups)

    whole = {column: frame[column].str.fullmatch(r"\d+") for column in counts}
    users = frame[USERS_COLUMN].where(whole[USERS_COLUMN], "-1").astype("int64")  # -1: not whole
    bad = []
    for column in counts:
        invalid = sorted(set(frame.loc[~whole[column], column]))
        if invalid:
            bad.append(f"{column}: {example_values(invalid, t)}")
    over = []
    for column in counts[1:]:
        valid = whole[USERS_COLUMN] & whole[column]
        above = valid & (frame[column].where(valid, "0").astype("int64") > users)
        if above.any():
            over.append(f"{column}: {', '.join(sorted(set(variants[above])))}")
    problems = []
    if bad:
        problems.append(
            t("Values that are not whole numbers of 0 or more: {bad}.", bad="; ".join(bad))
        )
    if over:
        problems.append(t("More converted than users in the group: {over}.", over="; ".join(over)))
    numbers = _number_problems(frame, continuous, t)
    if numbers:
        problems.append(numbers)
    if problems:
        failures["Q04"] = " ".join(problems)

    empty = [key for key in keys if not ((variants == key) & (users != 0)).any()]
    if empty:
        failures["Q07"] = t("No row, or 0 users, for group {groups}.", groups=", ".join(empty))

    skew_unknown = tuple(
        m.name
        for m in spec.metrics
        if m.type == "continuous" and (m.column or m.name) + SKEW not in frame.columns
    )
    return Quality(user_col, variant_col, failures, (), (), NOT_CHECKABLE_FROM_TOTALS, skew_unknown)


def totals_groups(
    frame: pd.DataFrame,
    spec: ExperimentSpec,
    quality: Quality,
    users: dict[str, int],
    conversions: dict[str, dict[str, int]],
) -> dict[str, dict[str, GroupStats]]:
    """Each analyzed metric's numbers per variant from checked totals."""
    rows = frame.set_index(quality.variant_col)
    groups: dict[str, dict[str, GroupStats]] = {}
    for m in spec.metrics:
        if m.type == "binary":
            groups[m.name] = {
                v.key: stats.group_stats(v.key, users[v.key], conversions[m.name][v.key])
                for v in spec.variants
            }
        elif m.type == "continuous":
            column = m.column or m.name
            groups[m.name] = {
                v.key: stats_means.mean_stats_from_totals(
                    v.key,
                    users[v.key],
                    float(rows.at[v.key, column + MEAN]),
                    float(rows.at[v.key, column + SD]),
                    float(rows.at[v.key, column + SKEW]) if column + SKEW in rows.columns else None,
                )
                for v in spec.variants
            }
    return groups


def _continuous_columns(spec: ExperimentSpec) -> list[str]:
    return list(dict.fromkeys(m.column or m.name for m in spec.metrics if m.type == "continuous"))


def _number_problems(frame: pd.DataFrame, continuous: list[str], t) -> str | None:
    """Means and skewness must be finite numbers, standard deviations finite and not
    negative (D-58)."""
    bad = []
    for base in continuous:
        for suffix in (MEAN, SD, SKEW):
            column = base + suffix
            if column not in frame.columns:
                continue
            parsed = pd.to_numeric(frame[column], errors="coerce")
            wrong = ~np.isfinite(parsed) | ((parsed < 0) if suffix == SD else False)
            invalid = sorted(set(frame.loc[wrong, column]))
            if invalid:
                bad.append(f"{column}: {example_values(invalid, t)}")
    if not bad:
        return None
    return t(
        "Means, standard deviations and skewness that are not usable numbers (a standard "
        "deviation cannot be negative): {bad}.",
        bad="; ".join(bad),
    )
