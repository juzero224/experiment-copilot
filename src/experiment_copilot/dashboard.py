"""The results dashboard (docs/IMPLEMENTATION_PLAN.md §6.11, D-75): the conditions a user
can pick, the analysis's own computations on the units that meet them, and a record of the
combinations looked at.

Exploratory only. No validity or decision is made here, the saved analysis and report are
never changed, and nothing goes to the LLM (CLAUDE.md rules 1, 4 and 9).
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

from experiment_copilot import analysis, config, exploration, segments, stats, text
from experiment_copilot.analysis_models import AnalysisResult
from experiment_copilot.models import ExperimentSpec

if TYPE_CHECKING:  # data loads pandas, which listing the experiments does not need
    from experiment_copilot import data

LOOKS_FILE = "explorations.jsonl"  # beside spec.json (§3.5)


class Filters(BaseModel):
    """The conditions: an assignment date range, both days included, and per segment
    column the values kept (any of them; every column must match)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    start: date | None = None
    end: date | None = None
    segments: dict[str, list[str]] = {}

    def empty(self) -> bool:
        return self.start is None and self.end is None and not self.segments

    def key(self) -> str:
        """The same conditions written the same way, to count combinations once."""
        return json.dumps(
            {
                "start": self.start.isoformat() if self.start else None,
                "end": self.end.isoformat() if self.end else None,
                "segments": {c: sorted(set(v)) for c, v in sorted(self.segments.items())},
            },
            ensure_ascii=False,
            sort_keys=True,
        )


class Choice(BaseModel):
    column: str
    registered: bool
    values: list[str]


class Options(BaseModel):
    """What can be picked: the assignment days when the dates could be read (D-72), and
    the segment columns the analysis could look at (§6.10)."""

    first_day: date | None = None
    last_day: date | None = None
    columns: list[Choice] = []


class Explored(BaseModel):
    """The units that met the conditions. `result` is the saved analysis with their numbers
    (SRM, metrics, the look at the data, segments) and no interpretation or history; it is
    None when a group has no unit left, and `empty` names those groups."""

    filters: Filters
    units: dict[str, int]
    empty: list[str]
    partial_period: bool  # the dates cover less than the whole assignment period
    below_plan: bool  # a group has fewer units than planned
    result: AnalysisResult | None


def options(saved: AnalysisResult) -> Options:
    period = saved.period
    dated = period is not None and period.days is not None
    columns = [
        Choice(column=c.column, registered=c.registered, values=c.values)
        for c in (saved.segments.columns if saved.segments else [])
        if c.problem is None and c.values
    ]
    return Options(
        first_day=period.first_day if dated else None,
        last_day=period.last_day if dated else None,
        columns=columns,
    )


def problem(filters: Filters, available: Options, lang: str) -> str | None:
    """Why these conditions cannot be used, or None."""
    t = text.translator(lang)
    dates = [day for day in (filters.start, filters.end) if day is not None]
    if dates and available.first_day is None:
        return t("This analysis has no assignment dates to pick from.")
    for day in dates:
        if not available.first_day <= day <= available.last_day:
            return t(
                "Pick days from {first} to {last}.",
                first=available.first_day.isoformat(),
                last=available.last_day.isoformat(),
            )
    if filters.start and filters.end and filters.start > filters.end:
        return t("The first day comes after the last day.")
    columns = {choice.column: choice for choice in available.columns}
    for column, values in filters.segments.items():
        if column not in columns:
            return t("No segment column named `{column}` to pick from.", column=column)
        unknown = [v for v in values if v not in columns[column].values]
        if not values or unknown:
            return t("Pick values that `{column}` has.", column=column)
    return None


def explore(
    spec: ExperimentSpec,
    saved: AnalysisResult,
    loaded: data.LoadedCsv,
    quality: data.Quality,
    filters: Filters,
) -> Explored:
    """The analysis's computations on the units that meet `filters` (§6.11). The file must
    be the analyzed one and pass the quality checks; the caller checks both."""
    import numpy as np

    from experiment_copilot import data

    t = text.translator(text.language(spec.request))
    frame = loaded.frame
    keep = np.ones(len(frame), dtype=bool)
    if filters.start or filters.end:
        days, first, _ = exploration.read_days(frame[config.TIME_COLUMN], t)
        start = (filters.start - first).days if filters.start else 0
        end = (filters.end - first).days if filters.end else int(days.max())
        keep &= (days >= start) & (days <= end)
    for column, values in filters.segments.items():
        keep &= frame[column].isin(values).to_numpy()
    part = replace(loaded, frame=frame[keep].reset_index(drop=True))
    variant = part.frame[quality.variant_col]
    keys = [v.key for v in spec.variants]
    units = {key: int((variant == key).sum()) for key in keys}
    period = saved.period
    whole = period is None or period.first_day is None
    partial = not whole and (
        (filters.start or period.first_day) > period.first_day
        or (filters.end or period.last_day) < period.last_day
    )
    plan = spec.plan
    planned = {spec.control_key(): plan.n_control} | dict.fromkeys(
        spec.treatment_keys(), plan.n_treatment
    )
    below = any(units[key] < n for key, n in planned.items())
    empty = [key for key in keys if units[key] == 0]
    result = None
    if not empty:
        users, groups = data.metric_groups(part, spec, quality)
        result = saved.model_copy(
            update={
                "srm": stats.srm_check(users, analysis.expected_shares(spec)),
                "metrics": analysis.compare_metrics(spec, groups, t),
                "exploration": exploration.explore(part, spec, quality, analysis.COMPARE),
                "segments": segments.analyze(part, spec, quality, analysis.COMPARE),
                "interpretation": None,
                "history": None,
            }
        )
    return Explored(
        filters=filters,
        units=units,
        empty=empty,
        partial_period=partial,
        below_plan=below,
        result=result,
    )


# --- the combinations looked at ----------------------------------------------------------


def looks(folder: Path, sha256: str) -> int:
    """How many different conditions were looked at on this data file."""
    return len(_seen(folder, sha256))


def record_look(folder: Path, sha256: str, filters: Filters) -> int:
    """Write the conditions down unless they were looked at before, and return the count.
    The saved view (no condition) is not a look of its own. Raises OSError."""
    seen = _seen(folder, sha256)
    if filters.empty() or filters.key() in seen:
        return len(seen)
    line = {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "sha256": sha256,
        "filters": json.loads(filters.key()),
    }
    with (folder / LOOKS_FILE).open("a", encoding="utf-8", newline="\n") as out:
        out.write(json.dumps(line, ensure_ascii=False) + "\n")
    return len(seen) + 1


def _seen(folder: Path, sha256: str) -> set[str]:
    path = folder / LOOKS_FILE
    if not path.is_file():
        return set()
    seen = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
            if entry.get("sha256") == sha256:
                seen.add(Filters.model_validate(entry["filters"]).key())
        except (ValueError, TypeError, KeyError, AttributeError):
            continue  # a line that cannot be read is skipped (§6.11)
    return seen
