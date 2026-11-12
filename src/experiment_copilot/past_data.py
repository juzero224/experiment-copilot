"""Baseline inputs from past data (docs/IMPLEMENTATION_PLAN.md §8.4, D-57).

A CSV from before the experiment, one row per unit, gives the primary metric's baseline:
the conversion rate (binary), the mean, standard deviation and skewness (continuous), or
the ratio and the standard deviation and skewness of its linearized values (ratio). The
numbers come from code, never from the LLM (CLAUDE.md rule 2), and the past data is never
sent to it. Problems are reported, never guessed at (CLAUDE.md rule 15).
"""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from experiment_copilot import config, data, design, stats_means, text
from experiment_copilot.models import BaselineData, ExperimentSpec, Metric, Source, Sourced


@dataclass(frozen=True)
class PastSummary:
    """What code computed from the past data for the primary metric."""

    metric: Metric
    rows: int
    values: dict[str, float]  # design input name -> value


def needed_columns(spec: ExperimentSpec, user_col: str = "user_id") -> set[str]:
    """The id and the primary metric's columns: all the past data needs (D-60)."""
    primary = design.primary_metric(spec)
    if primary is None or primary.type == "unsupported":
        return {user_col}
    return {user_col, *data.value_columns(spec)[primary.name]}


def summarize(
    loaded: data.LoadedCsv, spec: ExperimentSpec, user_col: str = "user_id"
) -> PastSummary:
    """The primary metric's baseline from one row per unit. Raises data.DataError listing
    every problem, in the request's language."""
    t = text.translator(text.language(spec.request))
    primary = design.primary_metric(spec)
    if primary is None or primary.type == "unsupported":
        raise data.DataError(
            t("The design needs one binary, continuous or ratio primary metric first.")
        )
    frame = loaded.frame
    columns = [user_col, *data.value_columns(spec)[primary.name]]
    absent = [c for c in columns if c not in frame.columns]
    if absent:
        raise data.DataError(t("Missing columns: {columns}.", columns=", ".join(absent)))

    problems = []
    blanks = {c: int((frame[c] == "").sum()) for c in columns}
    if any(blanks.values()):
        counts = ", ".join(f"{c} {n}" for c, n in blanks.items() if n)
        problems.append(
            t(
                "Empty values: {counts}. They are not treated as 0; fix the source data.",
                counts=counts,
            )
        )
    repeated = int(frame[user_col].duplicated().sum())
    if repeated:
        problems.append(t("{n} ids appear more than once; give one row per unit.", n=repeated))
    values = columns[1:]
    if primary.type == "binary":
        lowered = frame[values[0]].str.lower()
        invalid = sorted(set(lowered[(lowered != "") & ~lowered.isin(data.BINARY_VALUES)]))
        if invalid:
            problems.append(
                t(
                    "Values that are not 0/1 or true/false: {bad}.",
                    bad=f"{values[0]}: {data.example_values(invalid, t)}",
                )
            )
    else:
        for column in values:
            parsed = pd.to_numeric(frame[column], errors="coerce")
            wrong = (frame[column] != "") & ~np.isfinite(parsed)
            invalid = sorted(set(frame.loc[wrong, column]))
            if invalid:
                problems.append(
                    t(
                        "Values that are not numbers: {bad}.",
                        bad=f"{column}: {data.example_values(invalid, t)}",
                    )
                )
        if len(frame) < config.MIN_UNITS_FOR_MEAN:
            problems.append(
                t(
                    "Only {n} rows; a mean or ratio needs at least {minimum}.",
                    n=len(frame),
                    minimum=config.MIN_UNITS_FOR_MEAN,
                )
            )
    if problems:
        raise data.DataError(" ".join(problems))

    if primary.type == "binary":
        rate = float(frame[values[0]].str.lower().isin(data.TRUE_VALUES).mean())
        if not 0 < rate < 1:
            raise data.DataError(
                t(
                    "The past rate is {rate}: a baseline must be above 0% and below 100%.",
                    rate=f"{rate:.0%}",
                )
            )
        return PastSummary(primary, len(frame), {"baseline_rate": rate})

    numbers = [pd.to_numeric(frame[c]).to_numpy(dtype=float) for c in values]
    try:
        group = (
            stats_means.mean_stats("past", numbers[0])
            if primary.type == "continuous"
            else stats_means.ratio_stats("past", numbers[0], numbers[1])
        )
    except ValueError as error:  # e.g. denominators that add up to 0
        raise data.DataError(str(error)) from None
    if not (group.rate > 0 and group.sd > 0):
        raise data.DataError(
            t(
                "The past mean is {mean} and the standard deviation {sd}: both must be above 0 "
                "for a sample size.",
                mean=f"{group.rate:g}",
                sd=f"{group.sd:g}",
            )
        )
    return PastSummary(
        primary,
        len(frame),
        {"baseline_mean": group.rate, "baseline_sd": group.sd, "baseline_skewness": group.skewness},
    )


def record(
    spec: ExperimentSpec, summary: PastSummary, info, now: datetime
) -> tuple[ExperimentSpec, list[str]]:
    """The spec with the summary as Source.DATA inputs and the file recorded, recomputed,
    and the names of inputs whose earlier value it replaced. `info` is the past data's
    InputInfo."""
    t = text.translator(text.language(spec.request))
    evidence = t(
        "{file} (SHA-256 {sha256}), {n} units",
        file=Path(info.path).name,
        sha256=info.sha256[:12],
        n=f"{summary.rows:,}",
    )
    inputs = spec.inputs.model_dump()
    replaced = [
        name
        for name, value in summary.values.items()
        if inputs[name] is not None and inputs[name]["value"] != value
    ]
    for name, value in summary.values.items():
        inputs[name] = Sourced[float](
            value=value, source=Source.DATA, evidence=evidence
        ).model_dump()
    updated = spec.model_copy(
        update={
            "inputs": type(spec.inputs).model_validate(inputs),
            "baseline_data": BaselineData(
                path=info.path, sha256=info.sha256, rows=summary.rows, encoding=info.encoding
            ),
            "updated_at": now,
        }
    )
    return design.recompute(updated), replaced
