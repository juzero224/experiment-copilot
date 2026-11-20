"""The local screen's results dashboard (docs/IMPLEMENTATION_PLAN.md §4.5, §6.11, D-75).

The saved analysis first; then, on the conditions the user picks, the same computations on
the file that was analyzed, read again with the same columns and kept in memory while it
is the one in use. A file that changed since (another SHA-256) or does not pass the
quality checks is not used. Nothing here judges, saves into the analysis, or reaches the
LLM; the combinations looked at are written down beside the spec (dashboard.record_look).
"""

import threading
from http import HTTPStatus
from pathlib import Path

from pydantic import ValidationError

from experiment_copilot import cli, config, dashboard, dashboard_html, text
from experiment_copilot.analysis_models import AnalysisResult
from experiment_copilot.cli_ui_design import ApiError
from experiment_copilot.models import ExperimentSpec

_lock = threading.Lock()
_kept: dict = {}  # the last data read: {"key": (path, size, mtime), "data": (loaded, quality)}


def view(spec_path: Path, spec: ExperimentSpec, body: dict | None = None) -> dict:
    """The saved analysis (no body, or no condition), or the units meeting `body`'s
    conditions {start?, end?, segments?}. With what can be picked and how many
    combinations were looked at on this data."""
    lang = text.language(spec.request)
    t = text.translator(lang)
    saved = _saved(spec_path, lang)
    available = dashboard.options(saved)
    folder, sha256 = spec_path.parent, saved.input.sha256
    answer = {
        "options": available.model_dump(mode="json"),
        "unavailable": _unavailable(saved, available, t),
    }
    try:
        filters = dashboard.Filters.model_validate(body or {})
    except ValidationError:
        raise ApiError(HTTPStatus.BAD_REQUEST, t("These conditions cannot be read.")) from None
    if filters.empty():
        looks = dashboard.looks(folder, sha256)
        return answer | {"html": dashboard_html.render(spec, saved, looks=looks), "looks": looks}
    if answer["unavailable"]:
        raise ApiError(HTTPStatus.CONFLICT, answer["unavailable"])
    wrong = dashboard.problem(filters, available, lang)
    if wrong:
        raise ApiError(HTTPStatus.BAD_REQUEST, wrong)
    loaded, quality = _data(saved, spec, lang)
    explored = dashboard.explore(spec, saved, loaded, quality, filters)
    try:
        looks = dashboard.record_look(folder, sha256, filters)
    except OSError as error:
        raise ApiError(
            HTTPStatus.INTERNAL_SERVER_ERROR,
            t("Cannot save to {folder}: {error}", folder=folder, error=cli._reason(error)),
        ) from None
    html = dashboard_html.render(spec, saved, explored, looks)
    return answer | {"html": html, "looks": looks}


def stamp(spec_path: Path) -> int | None:
    """When analysis.json was last written, or None before any analysis: the screen opens
    the dashboard over after another analysis."""
    try:
        return spec_path.with_name("analysis.json").stat().st_mtime_ns
    except OSError:
        return None


def _saved(spec_path: Path, lang: str) -> AnalysisResult:
    path = spec_path.with_name("analysis.json")
    try:
        return AnalysisResult.model_validate_json(path.read_text(encoding="utf-8"))
    except OSError:
        raise ApiError(
            HTTPStatus.NOT_FOUND, text.tr(lang, "This experiment has no analysis yet.")
        ) from None
    except ValueError:
        raise ApiError(
            HTTPStatus.UNPROCESSABLE_ENTITY, text.tr(lang, "The saved analysis cannot be read.")
        ) from None


def _unavailable(saved: AnalysisResult, available: dashboard.Options, t) -> str | None:
    """Why nothing can be computed again, from what is known without reading the file."""
    if saved.input.format != "user":
        return t("A CSV of totals has no units to pick from.")
    if not saved.metrics:
        return t("The analysis stopped at a data quality check.")
    if available.first_day is None and not available.columns:
        return t("This analysis has no assignment dates or segment columns to pick from.")
    if not Path(saved.input.path).is_file():
        return t("The analyzed file {path} is not there any more.", path=saved.input.path)
    return None


def _data(saved: AnalysisResult, spec: ExperimentSpec, lang: str):
    """The analyzed file read as the analysis read it, and its quality checks; kept while
    the file stays the same. A changed file or failing checks are refused (409)."""
    from experiment_copilot import data  # pandas loads only when it is needed

    t = text.translator(lang)
    info = saved.input
    path = Path(info.path)
    user_col, variant_col = info.user_col or "user_id", info.variant_col or "variant"
    try:
        stat = path.stat()
        key = (str(path.resolve()), stat.st_size, stat.st_mtime_ns, user_col, variant_col)
        with _lock:
            if _kept.get("key") == key:
                return _kept["data"]
        loaded = data.load_csv(
            path,
            info.encoding,
            user_col,
            lang,
            columns=data.needed_columns(spec, user_col, variant_col),
            extra_columns=config.SEGMENT_MAX_POSTHOC,  # as the analysis read it (D-69)
        )
    except OSError as error:
        raise ApiError(
            HTTPStatus.CONFLICT,
            t("Cannot read {path}: {error}", path=path, error=cli._reason(error)),
        ) from None
    except data.DataError as error:
        raise ApiError(HTTPStatus.CONFLICT, str(error)) from None
    if loaded.info.sha256 != info.sha256:
        raise ApiError(HTTPStatus.CONFLICT, t("{path} changed after it was analyzed.", path=path))
    quality = data.check_quality(loaded, spec, user_col, variant_col)
    if not quality.passed:
        raise ApiError(HTTPStatus.CONFLICT, t("The analysis stopped at a data quality check."))
    with _lock:
        _kept.clear()
        _kept.update(key=key, data=(loaded, quality))
    return loaded, quality
