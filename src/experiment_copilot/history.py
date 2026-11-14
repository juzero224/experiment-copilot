"""Analysis history (docs/IMPLEMENTATION_PLAN.md §3.5, §6.7.6, D-64).

Every analysis of an experiment, from the CLI or the screen, keeps a copy of its
analysis.json and report.md in the design's folder under analyses/<time>/. Before the
next analysis, the earlier ones that computed results are read back: how much of the
planned sample each saw and whether it came before the plan. Nothing here changes a
decision; the U02 question and the report show the record.
"""

from datetime import UTC
from pathlib import Path

from pydantic import ValidationError

from experiment_copilot import checks, storage
from experiment_copilot.analysis_models import AnalysisHistory, AnalysisResult, PastLook
from experiment_copilot.models import ExperimentSpec

FOLDER = "analyses"
LATEST = "analysis.json"  # the newest analysis, also where analyses from before D-64 are


def save(
    result: AnalysisResult, report_md: str, spec_path: Path, report_html: str | None = None
) -> Path:
    """Keep this analysis as analyses/<analyzed_at UTC>/ beside the spec (-2, -3 within the
    same second), with report.html when given (D-65); returns that folder. Raises OSError."""
    base = spec_path.parent / FOLDER
    stamp = f"{result.analyzed_at.astimezone(UTC):%Y%m%dT%H%M%SZ}"
    folder, n = base / stamp, 2
    while folder.exists():
        folder, n = base / f"{stamp}-{n}", n + 1
    folder.mkdir(parents=True)
    storage.save_text(folder / LATEST, result.model_dump_json(indent=2) + "\n")
    storage.save_text(folder / "report.md", report_md)
    if report_html is not None:
        storage.save_text(folder / "report.html", report_html)
    return folder


def earlier(spec_path: Path, spec: ExperimentSpec, input_sha256: str) -> AnalysisHistory:
    """Earlier analyses of this design that computed results, oldest first: one per input
    file, leaving out the file analyzed now. Records that cannot be read are counted."""
    base = spec_path.parent
    paths = sorted((base / FOLDER).glob(f"*/{LATEST}"))
    records, unreadable = [], 0
    for path in [*paths, base / LATEST]:
        if path == base / LATEST and not path.is_file():
            continue
        try:
            result = AnalysisResult.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError, ValidationError):
            unreadable += 1
            continue
        if path == base / LATEST and any(r.analyzed_at == result.analyzed_at for _, r in records):
            continue  # the newest copy of an analysis already in the history
        records.append(
            (path.parent.relative_to(base).as_posix() if path != base / LATEST else LATEST, result)
        )

    looks: dict[str, PastLook] = {}
    posthoc: dict[str, None] = {}  # every earlier post-hoc segment column, first seen first
    for folder, result in sorted(records, key=lambda record: record[1].analyzed_at):
        if result.spec_id == spec.id and result.segments is not None:  # D-69
            posthoc.update(
                dict.fromkeys(c.column for c in result.segments.columns if not c.registered)
            )
        sha256 = result.input.sha256
        if result.spec_id != spec.id or not result.metrics or sha256 == input_sha256:
            continue
        if sha256 in looks:
            continue
        progress = sample_progress(result)
        # Fetched too early (V03), or assigned for too short a period (V04, D-72).
        fetched_early = any(
            c.code in ("V03", "V04") and c.status == "fail" for c in result.validity.checks
        )
        looks[sha256] = PastLook(
            folder=folder,
            analyzed_at=result.analyzed_at,
            input_sha256=sha256,
            sample_progress=progress,
            early=progress < 1 or fetched_early or checks.too_early(spec, result.analyzed_at),
        )
    return AnalysisHistory(
        earlier=list(looks.values()), unreadable=unreadable, posthoc=list(posthoc)
    )


def sample_progress(result: AnalysisResult) -> float:
    """The smallest group's share of its planned sample in an analysis with results; every
    treatment counts in an A/B/n test (D-68)."""
    primaries = [m for m in result.metrics if m.role == "primary"] or result.metrics[:1]
    planned = result.planned
    return min(
        min(m.control.users / planned["n_control"], m.treatment.users / planned["n_treatment"])
        for m in primaries
    )
