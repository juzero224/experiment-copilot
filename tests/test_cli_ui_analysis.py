"""The local screen's analysis (docs/IMPLEMENTATION_PLAN.md §4.5, D-52, D-54).

The server runs on port 0 in a thread and is called through urllib, as in test_cli_ui.py.
The analysis must be the CLI's: the same copy and answers give the same analysis.json and
report.md as `expcopilot analyze`.
"""

import json
import socket
import threading
import urllib.parse

import pytest
from csvdata import ANALYZED_AT, SCENARIO_B, designed_spec, results_csv, totals_csv
from fakes import FakeLLMClient
from test_cli_analyze import YES, interpretation
from test_cli_ui import request
from typer.testing import CliRunner

from experiment_copilot import cli, cli_analyze, cli_ui_analysis, config, storage
from experiment_copilot.agent.client import MissingApiKeyError
from experiment_copilot.cli import app
from experiment_copilot.cli_ui import LocalServer
from experiment_copilot.decision import DECISION_LABELS

NAME = "20261111-signup-button"


class FixedTime:
    """Stands in for datetime in both analyze paths, so their files can be compared."""

    @staticmethod
    def now(tz=None):
        return ANALYZED_AT


def start_server(tmp_path, spec):
    out = tmp_path / "experiments"
    folder = out / NAME
    folder.mkdir(parents=True)
    (folder / "spec.json").write_text(spec.model_dump_json(indent=2), encoding="utf-8")
    server = LocalServer(0, out, None, "en")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}", folder


@pytest.fixture
def screen(tmp_path, spec_data):
    """(base url, experiment folder, results CSV bytes) for a confirmed English design."""
    server, base, folder = start_server(tmp_path, designed_spec(spec_data))
    raw = results_csv(tmp_path / "results.csv", SCENARIO_B).read_bytes()
    yield base, folder, raw
    server.shutdown()
    server.server_close()


def send(base, raw, name="results.csv", headers=None, **options):
    """The file's bytes as the screen sends them (D-54): the body is the file itself."""
    query = urllib.parse.urlencode({"name": name} | options)
    sent = {"Content-Type": "application/octet-stream"} | (headers or {})
    return request(f"{base}/api/experiments/{NAME}/data?{query}", raw=raw, headers=sent)


def analyze(base, file, **body):
    return request(f"{base}/api/experiments/{NAME}/analyze", {"file": file} | body)


ALL_YES = {"U01": "yes", "U02": "yes", "U03": "yes", "U04": "yes"}


def saved(folder):
    analysis = json.loads((folder / "analysis.json").read_text(encoding="utf-8"))
    return analysis, (folder / "report.md").read_text(encoding="utf-8")


def test_the_data_is_copied_checked_and_the_questions_come_after(screen):
    base, folder, raw = screen

    status, data = send(base, raw)

    assert status == 200, data
    assert data["file"] == f"results-{storage.sha256(raw)[:8]}.csv"
    assert (folder / "data" / data["file"]).read_bytes() == raw
    assert data["passed"] is True and data["problems"] == [] and data["warnings"] == []
    assert [q["code"] for q in data["questions"]] == ["U01", "U02", "U03", "U04"]
    assert data["questions"][0]["text"] == (
        "Did the experiment run for at least 21 days, in whole weeks?"
    )
    assert not (folder / "report.md").exists()  # nothing is analyzed before the answers


def test_the_same_file_keeps_its_copy_and_a_changed_one_gets_a_new_name(screen):
    base, folder, raw = screen

    first = send(base, raw)[1]["file"]
    again = send(base, raw)[1]["file"]
    changed = send(base, raw + b"B999999,B,0,0\n")[1]["file"]

    assert first == again != changed
    assert sorted(p.name for p in (folder / "data").iterdir()) == sorted({first, changed})


def test_the_screen_saves_what_the_cli_saves_for_the_same_copy_and_answers(screen, monkeypatch):
    base, folder, raw = screen
    monkeypatch.setattr(cli_analyze, "datetime", FixedTime)
    monkeypatch.setattr(cli_ui_analysis, "datetime", FixedTime)
    copy = send(base, raw)[1]["file"]

    status, data = analyze(base, copy, answers=ALL_YES, interpret=False)

    assert status == 200, data
    label = DECISION_LABELS["LAUNCH_CANDIDATE"]
    assert data["summary"][0] == f"Decision guidance: {label}"
    assert data["summary"][-2].startswith("Saved ")
    assert data["summary"][-1].startswith("A copy is kept in ")  # analyses/ (D-64)
    assert data["notes"] == []
    assert label in data["report_html"]
    screen_files = saved(folder)
    result = CliRunner().invoke(
        app,
        ["analyze", str(folder / "data" / copy), "--spec", str(folder / "spec.json"), "--no-llm"],
        input=YES,
    )
    assert result.exit_code == 0, result.output
    assert saved(folder) == screen_files
    assert "- Your answers: U01 yes, U02 yes, U03 yes, U04 yes" in screen_files[1]


def with_column(raw: bytes, name: str, values: list[str]) -> bytes:
    """The CSV with one more column at the end, its values taken in turn."""
    header, *rows = raw.decode("utf-8").splitlines()
    lines = [f"{header},{name}", *(f"{r},{values[i % len(values)]}" for i, r in enumerate(rows))]
    return ("\n".join(lines) + "\n").encode("utf-8")


def test_the_screen_reads_segments_looked_at_after_the_results_as_the_cli_does(screen, monkeypatch):
    """A column outside the design is a post-hoc segment on the screen too (D-69): the
    analysis step reads the copy again with it, as the data step and the CLI do."""
    base, folder, raw = screen
    monkeypatch.setattr(cli_analyze, "datetime", FixedTime)
    monkeypatch.setattr(cli_ui_analysis, "datetime", FixedTime)
    copy = send(base, with_column(raw, "platform", ["ios", "android", "web"]))[1]["file"]

    status, data = analyze(base, copy, answers=ALL_YES, interpret=False)

    assert status == 200, data
    screen_files = saved(folder)
    segments = screen_files[0]["segments"]
    assert [(c["column"], c["registered"]) for c in segments["columns"]] == [("platform", False)]
    assert segments["not_read"] == []
    result = CliRunner().invoke(
        app,
        ["analyze", str(folder / "data" / copy), "--spec", str(folder / "spec.json"), "--no-llm"],
        input=YES,
    )
    assert result.exit_code == 0, result.output
    cli_files = saved(folder)
    # The only difference: the CLI ran second, so the screen's look is an earlier one.
    assert screen_files[0]["history"].pop("posthoc") == []
    assert cli_files[0]["history"].pop("posthoc") == ["platform"]
    assert cli_files == screen_files


def test_a_quality_failure_asks_nothing_and_its_ids_stay_on_the_screen(screen):
    base, folder, raw = screen

    status, data = send(base, raw + b"A000001,B,0,0\n")

    assert status == 200, data
    assert data["passed"] is False and data["questions"] == []
    assert any(line.startswith("  Q06 1 id appears in both groups") for line in data["problems"])
    assert any("(shown here only, not saved): A000001" in line for line in data["problems"])
    status, result = analyze(base, data["file"], answers=ALL_YES, interpret=False)
    assert status == 200, result
    analysis, report_md = saved(folder)
    assert analysis["decision"]["code"] == "HOLD"
    assert {c["code"]: c["status"] for c in analysis["validity"]["checks"]}["U01"] == "skipped"
    assert "A000001" not in json.dumps(analysis) and "A000001" not in report_md


def test_refused_files_leave_no_copy_and_no_partial_file(screen):
    base, folder, raw = screen
    port = base.rsplit(":", 1)[1]

    empty = send(base, b"")
    not_text = send(base, bytes(range(256)) * 4)
    as_json = send(base, raw, headers={"Content-Type": "application/json"})
    other_host = send(base, raw, headers={"Host": f"evil.example:{port}"})

    assert empty[0] == not_text[0] == 422
    assert as_json[0] == 415 and other_host[0] == 403
    assert not (folder / "data").exists()
    assert sorted(p.name for p in folder.iterdir()) == ["spec.json"]


def test_a_file_cut_off_before_its_length_is_refused(screen):
    base, folder, _ = screen
    host = base.removeprefix("http://")
    head = (
        f"POST /api/experiments/{NAME}/data?name=cut.csv HTTP/1.1\r\nHost: {host}\r\n"
        "Content-Type: application/octet-stream\r\nContent-Length: 1000\r\n\r\n"
    )
    address, port = host.split(":")
    with socket.create_connection((address, int(port)), timeout=10) as connection:
        connection.sendall(head.encode() + b"variant,users\n")
        connection.shutdown(socket.SHUT_WR)
        reply = connection.makefile("rb").read().decode()

    assert reply.split()[1] == "400" and "did not arrive in full" in reply
    assert sorted(p.name for p in folder.iterdir()) == ["spec.json"]


def test_a_large_file_is_written_piece_by_piece(screen, monkeypatch):
    base, folder, raw = screen
    monkeypatch.setattr(config, "UPLOAD_CHUNK_BYTES", 1000)  # the CSV is about 400 KB

    status, data = send(base, raw)

    assert status == 200, data
    assert (folder / "data" / data["file"]).read_bytes() == raw
    assert data["file"] == f"results-{storage.sha256(raw)[:8]}.csv"


def test_totals_are_received_and_ask_u05_too(tmp_path, screen):
    base, folder, _ = screen
    raw = totals_csv(tmp_path / "totals.csv", SCENARIO_B).read_bytes()

    checked = send(base, raw, name="totals.csv")[1]
    status, data = analyze(base, checked["file"], answers=ALL_YES | {"U05": "yes"}, interpret=False)

    assert checked["format"] == "aggregated" and checked["passed"] is True
    assert [q["code"] for q in checked["questions"]][-1] == "U05"
    assert status == 200, data
    analysis, _ = saved(folder)
    assert analysis["input"]["format"] == "aggregated"
    assert analysis["decision"]["code"] == "LAUNCH_CANDIDATE"


def test_a_draft_is_not_analyzable(tmp_path, spec_data):
    draft = designed_spec(spec_data).model_copy(update={"status": "draft"})
    server, base, folder = start_server(tmp_path, draft)
    raw = results_csv(tmp_path / "results.csv", SCENARIO_B).read_bytes()
    try:
        shown = request(f"{base}/api/experiments/{NAME}")[1]
        status, data = send(base, raw)
        analyzed = analyze(base, "results-00000000.csv", answers={})
    finally:
        server.shutdown()
        server.server_close()

    assert shown["analyzable"] is False
    assert status == 409 and "is not confirmed (status: draft)" in data["error"]
    assert analyzed[0] == 409
    assert not (folder / "data").exists()


@pytest.mark.parametrize(
    ("file", "answers", "expected"),
    [
        ("../spec.json", {}, 404),
        ("missing-00000000.csv", {}, 404),
        (None, {"U09": "yes"}, 400),
        (None, {"U01": "maybe"}, 400),
        (None, ["yes"], 400),
    ],
)
def test_wrong_files_and_answers_are_refused(screen, file, answers, expected):
    base, folder, raw = screen
    copy = send(base, raw)[1]["file"]

    status, data = analyze(base, file or copy, answers=answers, interpret=False)

    assert status == expected, data
    assert not (folder / "report.md").exists()


def test_the_interpretation_is_on_unless_turned_off(screen, monkeypatch):
    base, folder, raw = screen
    copy = send(base, raw)[1]["file"]
    monkeypatch.setattr(cli, "_llm_client", lambda model: FakeLLMClient([interpretation()]))

    analyze(base, copy, answers=ALL_YES)
    with_ai, report_md = saved(folder)
    analyze(base, copy, answers=ALL_YES, interpret=False)
    without, plain = saved(folder)

    assert with_ai["interpretation"]["model"] == "fake-model"
    assert "## AI interpretation (review needed)" in report_md
    assert "--no-llm" not in report_md and "--no-llm" in plain
    assert without["interpretation"] is None


def test_without_an_api_key_the_report_is_saved_with_a_note(screen, monkeypatch):
    base, folder, raw = screen
    copy = send(base, raw)[1]["file"]

    def no_key(model):
        raise MissingApiKeyError("OPENAI_API_KEY is not set.")

    monkeypatch.setattr(cli, "_llm_client", no_key)

    status, data = analyze(base, copy, answers=ALL_YES)

    assert status == 200, data
    assert data["notes"][0].startswith("Note: OPENAI_API_KEY is not set")
    assert saved(folder)[0]["interpretation"] is None


def test_other_columns_and_the_report_view(tmp_path, screen):
    base, folder, _ = screen
    header = "account_id,group,signup,had_error"
    raw = results_csv(tmp_path / "accounts.csv", SCENARIO_B, header=header).read_bytes()
    assert request(f"{base}/api/experiments/{NAME}")[1]["report_html"] == ""

    checked = send(base, raw, name="accounts.csv", user_col="account_id", variant_col="group")[1]
    status, _ = analyze(
        base,
        checked["file"],
        answers=ALL_YES,
        interpret=False,
        user_col="account_id",
        variant_col="group",
    )

    assert status == 200
    assert "--user-col account_id --variant-col group" in saved(folder)[1]
    shown = request(f"{base}/api/experiments/{NAME}")[1]
    assert shown["analyzable"] is True and "Decision guidance" in shown["report_html"]


def test_questions_and_summary_follow_the_request_language(tmp_path, spec_data_ko):
    server, base, folder = start_server(tmp_path, designed_spec(spec_data_ko))
    raw = results_csv(tmp_path / "results.csv", SCENARIO_B).read_bytes()
    try:
        checked = send(base, raw)[1]
        data = analyze(base, checked["file"], answers=ALL_YES, interpret=False)[1]
    finally:
        server.shutdown()
        server.server_close()

    assert checked["questions"][0]["text"].startswith("실험을")
    assert data["summary"][0].startswith("의사결정 가이드:")


@pytest.mark.parametrize(
    ("name", "stem"),
    [
        ("results.csv", "results"),
        ("결과 데이터 (최종).csv", "결과_데이터__최종_"),
        (".hidden.csv", "hidden"),
        ("../../x.csv", "x"),
        ("", "results"),
    ],
)
def test_copy_names_keep_only_safe_characters(name, stem):
    sha256 = storage.sha256(b"a")
    assert cli_ui_analysis.copy_name(name, sha256) == f"{stem}-{sha256[:8]}.csv"
    assert cli_ui_analysis.COPY.fullmatch(cli_ui_analysis.copy_name(name, sha256))


# --- baseline from past data (D-57) ----------------------------------------------------


def send_past(base, raw, name="past.csv", **options):
    query = urllib.parse.urlencode({"name": name} | options)
    headers = {"Content-Type": "application/octet-stream"}
    return request(f"{base}/api/experiments/{NAME}/baseline?{query}", raw=raw, headers=headers)


def test_a_draft_takes_its_baseline_from_past_data(tmp_path, spec_data):
    from test_past_data import numeric_draft, past_csv

    server, base, folder = start_server(tmp_path, numeric_draft(spec_data))
    raw = past_csv(tmp_path / "past.csv").read_bytes()
    try:
        shown = request(f"{base}/api/experiments/{NAME}")[1]
        status, data = send_past(base, raw)
        after = request(f"{base}/api/experiments/{NAME}")[1]
    finally:
        server.shutdown()
        server.server_close()

    assert shown["baseline"] is True and shown["analyzable"] is False
    assert status == 200, data
    assert [item["label"] for item in data["values"]] == [
        "Baseline mean (or ratio)",
        "Standard deviation per unit",
        "Skewness of the values",
    ]
    assert data["lines"][0] == "From 2,000 units of past-" + data["lines"][0].split("past-")[1]
    saved = json.loads((folder / "spec.json").read_text(encoding="utf-8"))
    assert saved["inputs"]["baseline_mean"]["source"] == "data"
    copy = folder / "data" / f"past-{storage.sha256(raw)[:8]}.csv"
    assert copy.read_bytes() == raw and saved["baseline_data"]["path"] == str(copy)
    assert "Baseline mean (or ratio)" in after["design_html"]


def test_baseline_is_refused_for_confirmed_designs_and_bad_data(tmp_path, spec_data, screen):
    base, folder, _ = screen  # a confirmed design
    from test_past_data import past_csv

    confirmed = send_past(base, past_csv(tmp_path / "past.csv").read_bytes())
    bad = send_past(base, b"user_id,signup\nu1,1\n")

    assert confirmed[0] == 409 and "is confirmed" in confirmed[1]["error"]
    assert bad[0] == 409  # still the confirmed design: nothing is read
    assert not (folder / "data").exists()


def test_bad_past_data_keeps_nothing(tmp_path, spec_data):
    from test_past_data import numeric_draft

    server, base, folder = start_server(tmp_path, numeric_draft(spec_data))
    try:
        status, data = send_past(base, b"user_id,revenue\nu1,1\n")
    finally:
        server.shutdown()
        server.server_close()

    assert status == 422 and "Only 1 rows" in data["error"]
    assert sorted(p.name for p in folder.iterdir()) == ["spec.json"]


def test_the_screen_asks_no_u01_when_the_dates_show_the_period(tmp_path, screen):
    """D-72: the same questions as the CLI; the dates stand in for U01."""
    from test_period import dated

    base, folder, _ = screen
    raw = dated(tmp_path / "dated.csv", 21).read_bytes()

    checked = send(base, raw, name="dated.csv")[1]
    status, data = analyze(base, checked["file"], answers={"U02": "yes", "U03": "yes"})

    assert [q["code"] for q in checked["questions"]] == ["U02", "U03", "U04"]
    assert status == 200, data
    v04 = next(c for c in saved(folder)[0]["validity"]["checks"] if c["code"] == "V04")
    assert v04["status"] in ("pass", "fail")  # read from the dates, never asked
