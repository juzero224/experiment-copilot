"""The local screen's "From the database" (docs/IMPLEMENTATION_PLAN.md §4.5, D-61): the
server runs the experiment's own SQL file and answers as the data or baseline step does.
A SQLite file stands in for the database."""

import csv
import json
import sqlite3
import sys
from datetime import UTC, datetime, timedelta

import pytest
from csvdata import designed_spec
from test_cli_ui import request
from test_cli_ui_analysis import ALL_YES, NAME, analyze, start_server
from test_fetch import RESULTS, database, query_file

from experiment_copilot import fetch


@pytest.fixture
def served(tmp_path):
    """Start the screen on a spec; stop it after the test."""
    servers = []

    def start(spec):
        server, base, folder = start_server(tmp_path, spec)
        servers.append(server)
        return base, folder

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def post_fetch(base):
    return request(f"{base}/api/experiments/{NAME}/fetch", {})


def test_results_are_fetched_checked_and_analyzed_with_the_query_recorded(
    tmp_path, spec_data, served, monkeypatch
):
    confirmed = datetime.now(UTC) - timedelta(days=2)
    spec = designed_spec(spec_data).model_copy(update={"confirmed_at": confirmed})
    base, folder = served(spec)
    query_file(folder)
    monkeypatch.setenv(fetch.DB_URL_ENV, database(tmp_path / "db.sqlite"))

    shown = request(f"{base}/api/experiments/{NAME}")[1]
    status, data = post_fetch(base)
    analyzed = analyze(base, data["file"], answers=ALL_YES, interpret=False)

    assert shown["query"]["path"] == "queries/results.sql"
    assert shown["query"]["sql"] == RESULTS + "\n"
    assert shown["query"]["database"].startswith("sqlite:///")
    assert status == 200, data
    assert data["fetched"].startswith("Saved 600 rows from sqlite:///")
    assert data["file"].startswith("results-") and (folder / "data" / data["file"]).is_file()
    assert data["passed"] is True and [q["code"] for q in data["questions"]] == list(ALL_YES)
    assert any("confirmed 2 days ago" in w and "peeking" in w for w in data["warnings"])
    assert analyzed[0] == 200, analyzed[1]
    report_md = (folder / "report.md").read_text(encoding="utf-8")
    assert "with a query (SHA-256" in report_md
    saved = json.loads((folder / "analysis.json").read_text(encoding="utf-8"))
    record = saved["input"]["query"]
    assert record["query"] == RESULTS + "\n" and record["rows"] == 600
    # Fetched 2 days after confirmation: on hold whatever the answers say (D-62).
    assert saved["decision"]["code"] == "HOLD"
    assert any(c["code"] == "V03" and c["status"] == "fail" for c in saved["validity"]["checks"])


def test_what_is_missing_is_said_before_anything_runs(tmp_path, spec_data, served, monkeypatch):
    base, folder = served(designed_spec(spec_data))
    monkeypatch.delenv(fetch.DB_URL_ENV, raising=False)

    shown = request(f"{base}/api/experiments/{NAME}")[1]
    no_url = post_fetch(base)
    monkeypatch.setenv(fetch.DB_URL_ENV, database(tmp_path / "db.sqlite"))
    no_sql = post_fetch(base)
    query_file(folder, "SELECT * FROM no_such_table")
    refused = post_fetch(base)

    assert shown["query"] == {"path": "queries/results.sql", "sql": "", "database": ""}
    assert no_url[0] == 400 and "Set EXPCOPILOT_DB_URL" in no_url[1]["error"]
    assert no_sql[0] == 400 and "Cannot read" in no_sql[1]["error"]
    assert refused[0] == 422 and "The database refused the query" in refused[1]["error"]
    assert not (folder / "data").exists() or list((folder / "data").iterdir()) == []


def test_the_screen_never_shows_the_password(spec_data, served, monkeypatch):
    base, _ = served(designed_spec(spec_data))
    monkeypatch.setenv(fetch.DB_URL_ENV, "postgresql+psycopg://analyst:s3cret@db.example.com/shop")

    status, shown = request(f"{base}/api/experiments/{NAME}")

    assert status == 200
    assert shown["query"]["database"] == "postgresql+psycopg://analyst:***@db.example.com/shop"
    assert "s3cret" not in json.dumps(shown)


def test_the_password_is_hidden_even_without_sqlalchemy(monkeypatch):
    monkeypatch.setitem(sys.modules, "sqlalchemy", None)
    monkeypatch.setitem(sys.modules, "sqlalchemy.engine", None)

    assert fetch.redacted("mysql://me:p@ss:w0rd@host/db") == "mysql://me:***@host/db"
    assert fetch.redacted("sqlite:///C:/data/x.db") == "sqlite:///C:/data/x.db"


def test_a_draft_fetches_its_past_data_and_records_the_baseline(
    tmp_path, spec_data, served, monkeypatch
):
    from test_past_data import numeric_draft, past_csv

    base, folder = served(numeric_draft(spec_data))
    with past_csv(tmp_path / "past.csv").open(encoding="utf-8", newline="") as file:
        rows = list(csv.reader(file))
    with sqlite3.connect(tmp_path / "past.sqlite") as db:
        db.execute("CREATE TABLE past (user_id, revenue, clicks, sessions, signup)")
        db.executemany("INSERT INTO past VALUES (?, ?, ?, ?, ?)", rows[1:])
    db.close()
    query_file(folder, "SELECT user_id, revenue FROM past", name="baseline.sql")
    monkeypatch.setenv(fetch.DB_URL_ENV, f"sqlite:///{(tmp_path / 'past.sqlite').as_posix()}")

    shown = request(f"{base}/api/experiments/{NAME}")[1]
    status, data = post_fetch(base)

    assert shown["query"]["path"] == "queries/baseline.sql"
    assert status == 200, data
    assert data["fetched"].startswith("Saved 2,000 rows from sqlite:///")
    assert data["values"][0]["label"] == "Baseline mean (or ratio)"
    assert data["lines"][0].startswith("From 2,000 units of baseline-")
    saved = json.loads((folder / "spec.json").read_text(encoding="utf-8"))
    assert saved["inputs"]["baseline_mean"]["source"] == "data"
    copy = next((folder / "data").glob("baseline-*.csv"))
    assert saved["baseline_data"]["path"] == str(copy)
    assert copy.with_suffix(".fetch.json").is_file()
