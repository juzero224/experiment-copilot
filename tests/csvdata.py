"""Results CSVs and a confirmed design for analysis tests (docs/IMPLEMENTATION_PLAN.md §8.1)."""

import copy
from datetime import UTC, datetime
from pathlib import Path

from experiment_copilot.design import recompute
from experiment_copilot.models import ExperimentSpec

HEADER = "user_id,variant,signup,had_error"
# Scenario B (§6.5): variant -> (users, signups, users who hit an error)
SCENARIO_B = {"A": (14800, 1480, 148), "B": (14760, 1640, 151)}
ANALYZED_AT = datetime(2026, 11, 20, 9, 0, tzinfo=UTC)


def results_csv(path: Path, groups: dict, extra_rows=(), header: str = HEADER) -> Path:
    """One row per user. User ids start with the variant key, so groups never overlap."""
    lines = [header]
    for variant, (users, signups, errors) in groups.items():
        lines += [
            f"{variant}{i:06d},{variant},{int(i < signups)},{int(i < errors)}" for i in range(users)
        ]
    lines += list(extra_rows)
    # LF on every OS, so the file's SHA-256 (and the golden report) is the same everywhere.
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path


TOTALS_HEADER = "variant,users,signup,had_error"


def totals_csv(path: Path, groups: dict, extra_rows=(), header: str = TOTALS_HEADER) -> Path:
    """An aggregated CSV (D-53): one row per variant with the same numbers as results_csv."""
    lines = [header, *(f"{v},{u},{s},{e}" for v, (u, s, e) in groups.items()), *extra_rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path


def designed_spec(spec_data: dict, **changes) -> ExperimentSpec:
    """The signup design from conftest, confirmed: 14,749 users per group, 21 days."""
    data = copy.deepcopy(spec_data) | changes
    spec = recompute(ExperimentSpec.model_validate(data))
    return spec.model_copy(update={"status": "designed", "confirmed_at": ANALYZED_AT})


def asked(answers: dict, spec: ExperimentSpec, loaded, quality) -> dict:
    """The answers to the questions `analyze` asks of this data, as the CLI and the screen
    ask them: without U01 when the assignment dates show the period (V04, D-72)."""
    from experiment_copilot import period, text

    if period.measure(loaded, spec, quality, text.language(spec.request)).days is None:
        return answers
    return {code: answer for code, answer in answers.items() if code != "U01"}
