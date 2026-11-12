"""Results and past data fetched from the user's database (docs/IMPLEMENTATION_PLAN.md
D-61). A SQLite file stands in for the database, so nothing goes over the network."""

import csv
import json
import sqlite3
import sys
from datetime import UTC, datetime, timedelta

import pytest
from csvdata import ANALYZED_AT, designed_spec
from typer.testing import CliRunner

from experiment_copilot import analysis_report, fetch, storage
from experiment_copilot.analysis import analyze
from experiment_copilot.cli import app
from experiment_copilot.data import check_quality, load_csv
from experiment_copilot.models import ExperimentSpec

RESULTS = "SELECT user_id, variant, signup, had_error FROM results ORDER BY user_id"
# variant -> (users, signups, users who hit an error), as in csvdata.SCENARIO_B but small
GROUPS = {"A": (300, 30, 3), "B": (300, 45, 3)}


def database(path, groups=GROUPS, extra=()):
    """A SQLite file with one row per user, and its SQLAlchemy URL."""
    rows = [
        (f"{v}{i:06d}", v, int(i < signups), int(i < errors))
        for v, (users, signups, errors) in groups.items()
        for i in range(users)
    ]
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE results (user_id TEXT, variant TEXT, signup, had_error)")
        db.executemany("INSERT INTO results VALUES (?, ?, ?, ?)", [*rows, *extra])
    db.close()
    return f"sqlite:///{path.as_posix()}"


def query_file(folder, sql=RESULTS, name="results.sql"):
    path = folder / fetch.QUERIES_FOLDER / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(sql + "\n", encoding="utf-8")
    return path


def test_rows_are_kept_as_a_csv_copy_with_a_record_of_the_query(tmp_path):
    url = database(tmp_path / "db.sqlite")
    sql = query_file(tmp_path)

    fetched = fetch.fetch(url, sql, tmp_path / "data", ANALYZED_AT)

    with fetched.path.open(encoding="utf-8", newline="") as file:
        rows = list(csv.reader(file))
    assert rows[0] == ["user_id", "variant", "signup", "had_error"]
    assert rows[1] == ["A000000", "A", "1", "1"]
    assert len(rows) == 1 + 600
    assert fetched.path.parent == tmp_path / "data"
    assert fetched.path.name == storage.copy_name("results.sql", storage.file_sha256(fetched.path))
    record = json.loads(fetched.path.with_suffix(".fetch.json").read_text(encoding="utf-8"))
    assert record["query"] == RESULTS + "\n"
    assert record["rows"] == 600
    assert record["database"] == url  # no password to hide, and C: is not shown as C%3A
    assert record["fetched_at"].startswith("2026-11-20T09:00:00")
    assert [p.name for p in (tmp_path / "data").iterdir() if p.suffix == ".part"] == []


def test_the_same_rows_keep_their_name_and_new_rows_get_a_new_one(tmp_path):
    url = database(tmp_path / "db.sqlite")
    sql = query_file(tmp_path)
    first = fetch.fetch(url, sql, tmp_path / "data", ANALYZED_AT)
    again = fetch.fetch(url, sql, tmp_path / "data", ANALYZED_AT)
    with sqlite3.connect(tmp_path / "db.sqlite") as db:
        db.execute("INSERT INTO results VALUES ('C000001', 'A', 0, 0)")
    db.close()
    changed = fetch.fetch(url, sql, tmp_path / "data", ANALYZED_AT)

    assert again.path == first.path
    assert changed.path != first.path
    assert first.path.is_file()  # an earlier copy is never overwritten


def test_an_analysis_of_a_fetched_copy_records_the_query(tmp_path, spec_data):
    spec = designed_spec(spec_data)  # confirmed at ANALYZED_AT
    n = spec.plan.n_control
    url = database(tmp_path / "db.sqlite", {"A": (n, n // 10, 50), "B": (n, n // 8, 50)})
    due = ANALYZED_AT + timedelta(days=spec.plan.recommended_days)
    fetched = fetch.fetch(url, query_file(tmp_path), tmp_path / "data", due)
    loaded = load_csv(fetched.path)

    result = analyze(
        spec,
        loaded,
        check_quality(loaded, spec),
        {f"U0{i}": "yes" for i in range(1, 5)},
        ANALYZED_AT,
    )
    report_md = analysis_report.render_report(result, spec, spec_path="spec.json", command="x")

    assert result.input.query == fetched.record
    assert next(c.status for c in result.validity.checks if c.code == "V03") == "pass"
    assert result.decision.code == "LAUNCH_CANDIDATE"
    assert "V03" in report_md
    assert f"with a query (SHA-256 {fetched.record.query_sha256[:12]})" in report_md


def test_null_stays_empty_so_the_missing_value_check_reports_it(tmp_path, spec_data):
    url = database(tmp_path / "db.sqlite", extra=[("A999999", "A", None, 0)])
    fetched = fetch.fetch(url, query_file(tmp_path), tmp_path / "data", ANALYZED_AT)
    spec = designed_spec(spec_data)
    loaded = load_csv(fetched.path)

    quality = check_quality(loaded, spec)

    assert "A999999,A,,0" in fetched.path.read_text(encoding="utf-8").splitlines()
    assert "Q02" in quality.failures


@pytest.mark.parametrize(
    ("value", "cell"),
    [(None, ""), (True, "true"), (False, "false"), (1, "1"), (2.5, "2.5"), ("a,b", "a,b")],
)
def test_cells_keep_their_own_text(value, cell):
    assert fetch._cell(value) == cell


def test_sql_is_sent_as_written_so_colons_in_literals_are_not_parameters(tmp_path):
    url = database(tmp_path / "db.sqlite")
    sql = query_file(tmp_path, "SELECT 'a:b' AS note, 'x::date' AS cast_text, '50%' AS share")

    fetched = fetch.fetch(url, sql, tmp_path / "data", ANALYZED_AT)

    assert fetched.path.read_text(encoding="utf-8").splitlines() == [
        "note,cast_text,share",
        "a:b,x::date,50%",
    ]


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        ("SELECT * FROM no_such_table", "The database refused the query: no such table"),
        ("CREATE TABLE made (a INTEGER)", "it must be a SELECT"),
        ("   \n", "is empty: write the query first"),
    ],
)
def test_a_query_that_cannot_give_rows_leaves_no_file(tmp_path, sql, message):
    url = database(tmp_path / "db.sqlite")

    with pytest.raises(fetch.FetchError, match=message):
        fetch.fetch(url, query_file(tmp_path, sql), tmp_path / "data", ANALYZED_AT)

    assert not (tmp_path / "data").exists() or list((tmp_path / "data").iterdir()) == []


def test_a_missing_sql_file_or_database_says_what_to_do(tmp_path, monkeypatch):
    with pytest.raises(fetch.FetchError, match="Cannot read"):
        fetch.fetch("sqlite://", tmp_path / "none.sql", tmp_path / "data", ANALYZED_AT)
    with pytest.raises(fetch.FetchError, match="Cannot connect with nosuchdb://host/db"):
        fetch.fetch("nosuchdb://host/db", query_file(tmp_path), tmp_path / "data", ANALYZED_AT)
    folder = tmp_path / "missing" / "db.sqlite"
    with pytest.raises(fetch.FetchError, match="Cannot connect with sqlite:///"):
        fetch.fetch(
            f"sqlite:///{folder.as_posix()}", query_file(tmp_path), tmp_path / "d", ANALYZED_AT
        )

    monkeypatch.delenv(fetch.DB_URL_ENV, raising=False)
    with pytest.raises(fetch.FetchError, match="Set EXPCOPILOT_DB_URL"):
        fetch.database_url()
    monkeypatch.setitem(sys.modules, "sqlalchemy", None)
    with pytest.raises(fetch.FetchError, match=r"install experiment-copilot\[db\]"):
        fetch.fetch("sqlite://", query_file(tmp_path), tmp_path / "data", ANALYZED_AT)


def test_the_password_is_never_saved_or_shown():
    url = "postgresql+psycopg://analyst:s3cret@db.example.com:5432/shop"

    assert fetch.redacted(url) == "postgresql+psycopg://analyst:***@db.example.com:5432/shop"
    assert fetch.redacted("not a url") == "(unreadable URL)"
    error = Exception('connection to "db" failed: password "s3cret" rejected\nmore')
    assert fetch._scrub(error, url) == 'connection to "db" failed: password "***" rejected'
    assert fetch._scrub(Exception(), url) == "Exception"
    echoed = Exception("cannot reach postgresql://analyst:other@db/shop")
    assert fetch._scrub(echoed, url) == "cannot reach postgresql://analyst:***@db/shop"


def test_a_url_sqlalchemy_cannot_read_shows_no_part_of_its_password(tmp_path):
    url = "mysql://me:p@ss:w0rd@host/db"  # an @ in a password must be written %40

    with pytest.raises(fetch.FetchError) as raised:
        fetch.fetch(url, query_file(tmp_path), tmp_path / "data", ANALYZED_AT)

    assert str(raised.value) == "Cannot connect with (unreadable URL): ValueError"


def test_the_default_query_follows_the_design_status(tmp_path, spec_data):
    draft = ExperimentSpec.model_validate(spec_data)
    designed = designed_spec(spec_data)

    assert fetch.default_sql(tmp_path / "spec.json", designed) == tmp_path / "queries/results.sql"
    assert fetch.default_sql(tmp_path / "spec.json", draft) == tmp_path / "queries/baseline.sql"


def test_results_fetched_before_the_planned_end_warn_of_peeking(spec_data):
    designed = designed_spec(spec_data)  # confirmed at ANALYZED_AT, 21 days recommended
    days = designed.plan.recommended_days

    warning = fetch.early_warning(designed, ANALYZED_AT + timedelta(days=3))

    assert "confirmed 3 days ago" in warning and "peeking" in warning
    assert "put on hold (V03)" in warning
    assert fetch.early_warning(designed, ANALYZED_AT + timedelta(days=days)) is None
    assert fetch.early_warning(ExperimentSpec.model_validate(spec_data), ANALYZED_AT) is None


def test_without_a_recommended_duration_the_minimum_is_used_as_u01_does(spec_data):
    designed = designed_spec(spec_data)
    plan = designed.plan.model_copy(update={"recommended_days": None})
    spec = designed.model_copy(update={"plan": plan})

    warning = fetch.early_warning(spec, ANALYZED_AT + timedelta(days=3))

    assert "recommended duration is 7 days" in warning
    assert fetch.early_warning(spec, ANALYZED_AT + timedelta(days=7)) is None


def test_cli_fetches_results_and_names_the_next_step(tmp_path, spec_data, monkeypatch):
    spec_path = tmp_path / "spec.json"
    confirmed = designed_spec(spec_data).model_copy(update={"confirmed_at": datetime.now(UTC)})
    storage.save_spec(confirmed, spec_path)
    query_file(tmp_path)
    monkeypatch.setenv(fetch.DB_URL_ENV, database(tmp_path / "db.sqlite"))

    result = CliRunner().invoke(app, ["fetch", "--spec", str(spec_path)], env={"COLUMNS": "400"})

    assert result.exit_code == 0, result.output
    copies = list((tmp_path / "data").glob("results-*.csv"))
    assert len(copies) == 1
    assert "Saved 600 rows from sqlite:///" in result.output
    assert "Warning: The design was confirmed 0 days ago" in result.output  # peeking
    assert f"Next: expcopilot analyze {copies[0]} --spec {spec_path}" in result.output


def test_cli_fetches_past_data_for_a_draft_in_korean(tmp_path, spec_data_ko, monkeypatch):
    spec_path = tmp_path / "spec.json"
    storage.save_spec(ExperimentSpec.model_validate(spec_data_ko), spec_path)
    sql = query_file(tmp_path, RESULTS, name="past.sql")
    monkeypatch.setenv(fetch.DB_URL_ENV, database(tmp_path / "db.sqlite"))

    result = CliRunner().invoke(
        app, ["fetch", "--spec", str(spec_path), "--sql", str(sql)], env={"COLUMNS": "400"}
    )

    assert result.exit_code == 0, result.output
    assert "600행을 받아" in result.output
    assert "다음: expcopilot baseline" in result.output
    assert list((tmp_path / "data").glob("past-*.csv"))


def test_cli_without_a_database_url_fails_with_what_to_set(tmp_path, spec_data, monkeypatch):
    spec_path = tmp_path / "spec.json"
    storage.save_spec(designed_spec(spec_data), spec_path)
    query_file(tmp_path)
    monkeypatch.delenv(fetch.DB_URL_ENV, raising=False)

    result = CliRunner().invoke(app, ["fetch", "--spec", str(spec_path)], env={"COLUMNS": "400"})

    assert result.exit_code == 1
    assert "Set EXPCOPILOT_DB_URL" in result.output
    assert not (tmp_path / "data").exists()
