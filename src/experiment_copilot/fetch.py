"""Results or past data from the user's database (docs/IMPLEMENTATION_PLAN.md D-61).

The user writes the SQL. This module runs it once through SQLAlchemy on the database in
EXPCOPILOT_DB_URL and writes the rows, a piece at a time, to a CSV copy in the experiment's
data/ folder, with a record of the query beside it. From there it is the same as a CSV the
user exported. The connection is closed without a commit, the URL is never saved or shown
with its password, and nothing here goes to the LLM.
"""

import csv
import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

from experiment_copilot import checks, config, storage, text
from experiment_copilot.analysis_models import QueryRecord
from experiment_copilot.models import ExperimentSpec

DB_URL_ENV = "EXPCOPILOT_DB_URL"
QUERIES_FOLDER = "queries"
DATA_FOLDER = "data"
# user:password@ in a URL. The password runs to the last @ before ?, # or the end, so an
# unescaped @ in it hides more rather than less.
PASSWORD = re.compile(r"(://[^:/@]*:)[^?#]*@")


class FetchError(Exception):
    """The data could not be fetched. The message says what to do; `setup` is True when
    something was missing before the database was reached (the URL, SQLAlchemy, the SQL)."""

    def __init__(self, message: str, setup: bool = False) -> None:
        super().__init__(message)
        self.setup = setup


@dataclass(frozen=True)
class Fetched:
    path: Path  # the CSV copy in data/
    record: QueryRecord


def default_sql(spec_path: Path, spec: ExperimentSpec) -> Path:
    """queries/results.sql for a confirmed design, queries/baseline.sql for a draft."""
    name = "results.sql" if spec.status == "designed" else "baseline.sql"
    return spec_path.parent / QUERIES_FOLDER / name


def database_url(lang: str = "en") -> str:
    """The connection URL from EXPCOPILOT_DB_URL, or FetchError saying how to set it."""
    url = os.environ.get(DB_URL_ENV, "").strip()
    if not url:
        raise FetchError(
            text.tr(
                lang,
                "Set {env} to your database's SQLAlchemy URL, for example "
                "postgresql+psycopg://user:password@host/db.",
                env=DB_URL_ENV,
            ),
            setup=True,
        )
    return url


def redacted(url: str) -> str:
    """The URL with its password hidden, as it may be saved and shown. It is for reading,
    so SQLAlchemy's escapes (C%3A for C:) are undone; the password is *** by then."""
    try:
        from sqlalchemy.engine import make_url
    except ImportError:  # the screen shows the URL before SQLAlchemy is needed
        return PASSWORD.sub(r"\g<1>***@", url)
    try:
        return unquote(make_url(url).render_as_string(hide_password=True))
    except Exception:  # an unreadable URL is not shown at all
        return "(unreadable URL)"


def fetch(url: str, sql_path: Path, folder: Path, now: datetime, lang: str = "en") -> Fetched:
    """Run the SQL file once and keep its rows as `<folder>/<sql name>-<sha256[:8]>.csv`
    with `.fetch.json` beside it. Raises FetchError."""
    t = text.translator(lang)
    try:
        import sqlalchemy
    except ImportError:
        raise FetchError(
            t(
                "Fetching needs SQLAlchemy: install experiment-copilot[db] and your "
                "database's driver."
            ),
            setup=True,
        ) from None
    try:
        query = sql_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:  # the SQL file is read as UTF-8
        reason = getattr(error, "strerror", None) or error
        raise FetchError(
            t("Cannot read {path}: {error}", path=sql_path, error=reason),
            setup=True,
        ) from None
    if not query.strip():
        raise FetchError(t("{path} is empty: write the query first.", path=sql_path), setup=True)

    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w",
        dir=folder,
        prefix=".fetch-",
        suffix=".part",
        delete=False,
        newline="",
        encoding="utf-8",
    ) as file:
        partial = Path(file.name)
        try:
            rows = _write_rows(sqlalchemy, url, query, file, t)
        except BaseException:
            file.close()
            partial.unlink(missing_ok=True)
            raise
    try:
        path = folder / storage.copy_name(sql_path.name, storage.file_sha256(partial))
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)
    record = QueryRecord(
        query=query,
        query_sha256=hashlib.sha256(query.encode("utf-8")).hexdigest(),
        fetched_at=now,
        database=redacted(url),
        rows=rows,
    )
    storage.save_text(path.with_suffix(".fetch.json"), record.model_dump_json(indent=2) + "\n")
    return Fetched(path, record)


def early_warning(spec: ExperimentSpec, now: datetime, lang: str = "en") -> str | None:
    """For results fetched before the confirmed design could have ended: looking is
    peeking (§6.3), and an analysis of the copy is put on hold through V03 (D-62)."""
    if not checks.too_early(spec, now):
        return None
    return text.tr(
        lang,
        "The design was confirmed {days} days ago and the recommended duration is "
        "{recommended} days, so the experiment cannot have ended yet. Looking at results "
        "before the planned end is peeking, and an analysis of this copy is put on hold "
        "(V03).",
        days=(now - spec.confirmed_at).days,
        recommended=checks.duration_days(spec.plan.recommended_days),
    )


def _write_rows(sqlalchemy, url: str, query: str, file, t) -> int:
    """Run the query and write its header and rows; the transaction is rolled back."""
    rows = 0

    def cannot_connect(error: Exception) -> FetchError:
        return FetchError(
            t("Cannot connect with {url}: {error}", url=redacted(url), error=_scrub(error, url))
        )

    try:
        engine = sqlalchemy.create_engine(url)
    except Exception as error:  # a malformed URL or a missing driver
        raise cannot_connect(error) from None
    try:
        try:
            connection = engine.connect()
        except sqlalchemy.exc.SQLAlchemyError as error:
            raise cannot_connect(error) from None
        with connection:
            # The driver gets the SQL as written: text() would read ":name" (and "::date")
            # as bind parameters.
            result = connection.execution_options(stream_results=True).exec_driver_sql(query)
            if not result.returns_rows:
                connection.rollback()
                raise FetchError(t("The query returned no rows to save; it must be a SELECT."))
            writer = csv.writer(file)
            writer.writerow([str(column) for column in result.keys()])
            for chunk in result.partitions(config.FETCH_CHUNK_ROWS):
                writer.writerows([_cell(value) for value in row] for row in chunk)
                rows += len(chunk)
            connection.rollback()  # never commit: the query only reads
    except sqlalchemy.exc.SQLAlchemyError as error:
        raise FetchError(
            t("The database refused the query: {error}", error=_scrub(error, url))
        ) from None
    finally:
        engine.dispose()
    return rows


def _cell(value) -> str:
    """A value as CSV text: NULL stays empty (the data checks report it), booleans become
    true/false, everything else keeps its own text."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _scrub(error: Exception, url: str) -> str:
    """The error's first line with the password removed, in case the driver repeats it or
    the URL. For a URL SQLAlchemy cannot read, only the error's kind: the parse error can
    quote part of the password."""
    lines = str(getattr(error, "orig", None) or error).splitlines()
    message = lines[0] if lines else type(error).__name__
    try:
        from sqlalchemy.engine import make_url

        password = make_url(url).password
    except Exception:
        return type(error).__name__
    message = PASSWORD.sub(r"\g<1>***@", message)
    return message.replace(password, "***") if password else message
