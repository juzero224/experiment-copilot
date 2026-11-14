"""The local screen's analysis (docs/IMPLEMENTATION_PLAN.md §4.5, D-52, D-54).

The screen sends the chosen CSV's bytes as they are, and they are written to disk as they
arrive. A copy is saved in the experiment's data/ folder, so the report's file, SHA-256
and command point at a file that exists. From there it is the CLI's order: quality checks,
the fixed questions only when they pass, analysis.analyze, the optional interpretation,
and the same analysis.json and report.md (cli_analyze). Every check and judgment still
comes from that code; this module only receives and returns. Data can also come from the
user's database by the experiment's own SQL file (D-61); the browser never sends SQL.
"""

import os
import re
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path
from typing import BinaryIO

from experiment_copilot import (
    analysis,
    cli,
    cli_analyze,
    cli_baseline,
    config,
    design_report,
    fetch,
    history,
    markdown_html,
    report,
    report_html,
    storage,
    text,
)
from experiment_copilot.analysis_models import AnalysisResult
from experiment_copilot.cli_ui_design import ApiError
from experiment_copilot.models import ExperimentSpec

DATA_FOLDER = fetch.DATA_FOLDER
COPY = re.compile(r"\w[\w.-]*\.csv")  # a copy's name: no folders, no leading dot
copy_name = storage.copy_name  # the naming rule the copies share (D-52)


class Body:
    """A request body of known length, read UPLOAD_CHUNK_BYTES at a time (D-54)."""

    def __init__(self, stream: BinaryIO, length: int) -> None:
        self.stream, self.left = stream, length

    def chunks(self) -> Iterator[bytes]:
        while self.left > 0:
            chunk = self.stream.read(min(config.UPLOAD_CHUNK_BYTES, self.left))
            if not chunk:  # the connection ended early; self.left says how much is missing
                return
            self.left -= len(chunk)
            yield chunk

    def drain(self) -> None:
        """Read what is left, so a refusal reaches the browser (§4.5)."""
        for _ in self.chunks():
            pass


def receive(spec_path: Path, spec: ExperimentSpec, options: Mapping[str, str], body: Body) -> dict:
    """Check a sent CSV like `analyze` does before asking anything; keep its copy if it
    reads as a CSV. `options` are the file's name and the column and encoding choices.
    Returns the copy's name, its format, warnings, the quality result and, when the checks
    pass, the questions."""
    from experiment_copilot import data  # pandas loads only when data arrives

    lang = _require_confirmed(spec_path, spec)
    user_col, variant_col, encoding = _columns(options)

    def read(partial: Path, path: Path):
        columns = data.needed_columns(spec, user_col, variant_col)
        return data.load_csv(
            partial,
            encoding,
            user_col,
            lang,
            columns=columns,
            shown_path=path,
            extra_columns=config.SEGMENT_MAX_POSTHOC,  # D-69
        )

    path, loaded = _keep_copy(spec_path, options, body, lang, read)
    quality = data.check_quality(loaded, spec, user_col, variant_col)
    return _checked(spec_path, spec, path, loaded, quality)


def _checked(spec_path: Path, spec: ExperimentSpec, path: Path, loaded, quality) -> dict:
    """The data step's answer for a kept copy: its name and format, warnings, the quality
    result and, when the checks pass, the questions (U02 counts earlier looks, D-64)."""
    lang = text.language(spec.request)
    t = text.translator(lang)
    earlier = history.earlier(spec_path, spec, loaded.info.sha256)
    return {
        "file": path.name,
        "format": loaded.info.format,
        "warnings": [t("Warning: {warning}", warning=w) for w in loaded.warnings],
        "passed": quality.passed,
        "problems": (
            []
            if quality.passed
            else cli_analyze.quality_lines(quality, lang, spec.several_treatments())
        ),
        "questions": (
            [
                {"code": code, "text": question}
                for code, question in cli_analyze.questions(spec, lang, quality, earlier, loaded)
            ]
            if quality.passed
            else []
        ),
    }


def baseline(spec_path: Path, spec: ExperimentSpec, options: Mapping[str, str], body: Body) -> dict:
    """A draft's baseline from past data sent by the screen (D-57), as `expcopilot
    baseline` computes it. The file's copy is kept in data/ so the recorded path exists;
    nothing is kept or recorded when the data has problems."""
    from experiment_copilot import data, past_data  # pandas loads only when data arrives

    lang = text.language(spec.request)
    if spec.status == "designed":
        raise ApiError(
            HTTPStatus.CONFLICT,
            text.tr(
                lang,
                "{path} is confirmed; its inputs are not changed. Start a new design to use "
                "other numbers.",
                path=spec_path,
            ),
        )
    user_col, _, encoding = _columns(options)

    def read(partial: Path, path: Path):
        columns = past_data.needed_columns(spec, user_col)
        loaded = data.load_csv(
            partial, encoding, user_col, lang, "user", columns=columns, shown_path=path
        )
        return loaded, past_data.summarize(loaded, spec, user_col)

    _, (loaded, summary) = _keep_copy(spec_path, options, body, lang, read)
    return _recorded(spec_path, spec, loaded, summary)


def _recorded(spec_path: Path, spec: ExperimentSpec, loaded, summary) -> dict:
    """Record a baseline from past data in spec.json and design.md, and say what was
    recorded: the values, and lines on the data, replaced inputs and D023."""
    from experiment_copilot import past_data

    lang = text.language(spec.request)
    t = text.translator(lang)
    updated, replaced = past_data.record(spec, summary, loaded.info, datetime.now(UTC))
    try:
        storage.save_spec(updated, spec_path)
        storage.save_text(spec_path.with_name("design.md"), design_report.render_design(updated))
    except OSError as error:
        raise _save_failed(spec_path.parent, error, lang) from None
    lines = cli_baseline.summary_lines(summary, Path(loaded.info.path).name, t)
    if replaced:
        names = ", ".join(cli_baseline.label(key, t) for key in replaced)
        lines.append(t("Replaced the earlier values of: {names}.", names=names))
    lines += [f"{i.code} {i.message}" for i in updated.validation if i.code == "D023"]
    return {
        "values": [
            {"label": cli_baseline.label(key, t), "value": cli_baseline.shown(key, value)}
            for key, value in cli_baseline.computed(summary)
        ],
        "lines": [t("Warning: {warning}", warning=w) for w in loaded.warnings] + lines,
    }


def query_view(spec_path: Path, spec: ExperimentSpec) -> dict:
    """What the screen's fetch would run (D-61): the SQL file's place and text ("" when
    there is none yet), and the database with its password hidden ("" when not set)."""
    path = fetch.default_sql(spec_path, spec)
    try:
        sql = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        sql = ""
    url = os.environ.get(fetch.DB_URL_ENV, "").strip()
    return {
        "path": path.relative_to(spec_path.parent).as_posix(),
        "sql": sql,
        "database": fetch.redacted(url) if url else "",
    }


def fetched(spec_path: Path, spec: ExperimentSpec) -> dict:
    """Run the experiment's own SQL file on the database in EXPCOPILOT_DB_URL (D-61) and
    answer for the copy as the data step (a confirmed design) or the baseline step (a
    draft) does, with a line on what was fetched. The columns are the defaults (user_id,
    variant), so the query names them."""
    from experiment_copilot import data, past_data  # pandas loads only when data arrives

    lang = text.language(spec.request)
    if spec.status == "designed":
        _require_confirmed(spec_path, spec)
    t = text.translator(lang)
    now = datetime.now(UTC)
    folder = spec_path.parent / DATA_FOLDER
    try:
        url = fetch.database_url(lang)
        got = fetch.fetch(url, fetch.default_sql(spec_path, spec), folder, now, lang)
    except fetch.FetchError as error:
        status = HTTPStatus.BAD_REQUEST if error.setup else HTTPStatus.UNPROCESSABLE_ENTITY
        raise ApiError(status, str(error)) from None
    saved = t(
        "Saved {rows} rows from {database} to {path}.",
        rows=report.count(got.record.rows),
        database=got.record.database,
        path=f"{DATA_FOLDER}/{got.path.name}",
    )
    try:
        if spec.status == "designed":
            columns = data.needed_columns(spec, "user_id", "variant")
            loaded = data.load_csv(got.path, None, "user_id", lang, columns=columns)
            answer = _checked(spec_path, spec, got.path, loaded, data.check_quality(loaded, spec))
            warning = fetch.early_warning(spec, now, lang)
            if warning:
                answer["warnings"].append(t("Warning: {warning}", warning=warning))
        else:
            columns = past_data.needed_columns(spec, "user_id")
            loaded = data.load_csv(got.path, None, "user_id", lang, "user", columns=columns)
            summary = past_data.summarize(loaded, spec, "user_id")
            answer = _recorded(spec_path, spec, loaded, summary)
    except data.DataError as error:  # the copy stays: it is what the query returned
        raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, f"{saved} {error}") from None
    return answer | {"fetched": saved}


def run(spec_path: Path, spec: ExperimentSpec, body: dict, model: str | None) -> dict:
    """Analyze a saved copy with the user's answers, interpret unless turned off, and save
    analysis.json and report.md beside the spec, as `analyze` does."""
    from experiment_copilot import data  # pandas loads only when data arrives

    lang = _require_confirmed(spec_path, spec)
    t = text.translator(lang)
    name = str(body.get("file") or "")
    path = spec_path.parent / DATA_FOLDER / name
    if not COPY.fullmatch(name) or not path.is_file():
        raise ApiError(HTTPStatus.NOT_FOUND, t("No data file named {name}.", name=name))
    answers = body.get("answers") or {}
    if not isinstance(answers, dict):
        raise ApiError(HTTPStatus.BAD_REQUEST, "Answers must be an object.")
    use_llm = body.get("interpret", True) is not False
    user_col, variant_col, encoding = _columns(body)
    try:
        columns = data.needed_columns(spec, user_col, variant_col)
        loaded = data.load_csv(
            path,
            encoding,
            user_col,
            lang,
            columns=columns,
            extra_columns=config.SEGMENT_MAX_POSTHOC,  # as `analyze` reads it (D-69)
        )
    except OSError as error:
        raise ApiError(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            t("Cannot read {path}: {error}", path=path, error=cli._reason(error)),
        ) from None
    except data.DataError as error:
        raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, str(error)) from None
    quality = data.check_quality(loaded, spec, user_col, variant_col)
    given = {str(code): str(answer) for code, answer in answers.items()} if quality.passed else {}
    earlier = history.earlier(spec_path, spec, loaded.info.sha256)  # D-64
    try:
        result = analysis.analyze(spec, loaded, quality, given, datetime.now(UTC), earlier)
    except ValueError as error:  # an unknown question code or answer
        raise ApiError(HTTPStatus.BAD_REQUEST, str(error)) from None
    notes = []
    if use_llm:
        result, warning = cli_analyze.interpreted(result, spec, lang, model)
        if warning is not None:
            notes.append(t("Note: {warning}", warning=warning))
    line = cli_analyze.command(
        path,
        spec_path,
        ("--user-col", user_col, "user_id"),
        ("--variant-col", variant_col, "variant"),
        ("--encoding", encoding, None),
        ("--no-llm", not use_llm, False),
    )
    folder = spec_path.parent
    try:
        report_md, kept = cli_analyze.save(result, spec, spec_path, folder, line)
    except OSError as error:
        raise _save_failed(folder, error, lang) from None
    return {
        "summary": cli_analyze.summary_lines(result, folder, lang, kept),
        "notes": notes,
        "report_html": report_html.fragment(result, spec, report_md),  # with charts (D-65)
    }


def _keep_copy(spec_path: Path, options: Mapping[str, str], body: Body, lang: str, read):
    """Write the sent bytes to a hidden file, read it with `read(file, final_path)`, and
    keep them as data/<name>-<sha256[:8]>.csv only if that works (D-52, D-54). Returns the
    copy's path and what `read` gave; a data.DataError becomes a 422 with nothing kept."""
    from experiment_copilot import data

    try:
        partial, sha256 = storage.save_chunks(spec_path.parent, body.chunks())
    except OSError as error:
        raise _save_failed(spec_path.parent, error, lang) from None
    try:
        if body.left:
            raise ApiError(HTTPStatus.BAD_REQUEST, "The file did not arrive in full.")
        path = spec_path.parent / DATA_FOLDER / copy_name(options.get("name", ""), sha256)
        try:
            result = read(partial, path)
        except data.DataError as error:
            raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, str(error)) from None
        try:
            path.parent.mkdir(exist_ok=True)
            partial.replace(path)
        except OSError as error:
            raise _save_failed(path.parent, error, lang) from None
    finally:
        partial.unlink(missing_ok=True)
    return path, result


def _require_confirmed(spec_path: Path, spec: ExperimentSpec) -> str:
    """The request's language; a draft is refused with the CLI's sentence."""
    lang = text.language(spec.request)
    if spec.status != "designed" or spec.plan is None:
        raise ApiError(
            HTTPStatus.CONFLICT,
            text.tr(
                lang,
                "{path} is not confirmed (status: {status}). Confirm it first: "
                "expcopilot validate {path} --confirm",
                path=spec_path,
                status=text.tr(lang, spec.status),
            ),
        )
    return lang


def _columns(body: dict) -> tuple[str, str, str | None]:
    """The id and variant columns and the encoding, with the CLI's defaults when blank."""
    user_col = str(body.get("user_col") or "").strip() or "user_id"
    variant_col = str(body.get("variant_col") or "").strip() or "variant"
    encoding = str(body.get("encoding") or "").strip() or None
    return user_col, variant_col, encoding


def _save_failed(folder: Path, error: OSError, lang: str) -> ApiError:
    return ApiError(
        HTTPStatus.INTERNAL_SERVER_ERROR,
        text.tr(lang, "Cannot save to {folder}: {error}", folder=folder, error=cli._reason(error)),
    )


def saved_report(spec_path: Path, spec: ExperimentSpec) -> str:
    """The saved report as the experiment view shows it: with charts from analysis.json,
    or the text alone when that cannot be read (D-65). "" before any analysis."""
    report_md = spec_path.with_name("report.md")
    if not report_md.is_file():
        return ""
    written = report_md.read_text(encoding="utf-8")
    try:
        result = AnalysisResult.model_validate_json(
            spec_path.with_name("analysis.json").read_text(encoding="utf-8")
        )
    except (OSError, UnicodeDecodeError, ValueError):
        return markdown_html.render(written)
    return report_html.fragment(result, spec, written)
