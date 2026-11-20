"""The results dashboard: its conditions, the analysis's computations on the units that meet
them, the combinations looked at, its HTML and the screen's answers (docs/IMPLEMENTATION_PLAN.md
§4.5, §6.11, D-75)."""

import json
from datetime import UTC, date, datetime, timedelta
from http import HTTPStatus

import pytest
from csvdata import ANALYZED_AT, SCENARIO_B, asked, designed_spec, results_csv

from experiment_copilot import cli_ui_dashboard, dashboard, dashboard_html
from experiment_copilot.analysis import analyze
from experiment_copilot.cli_ui_design import ApiError
from experiment_copilot.data import check_quality, load_csv, needed_columns
from experiment_copilot.decision import DECISION_LABELS

YES = {f"U0{i}": "yes" for i in range(1, 5)}
START = date(2026, 11, 2)
DAYS = 21
PLATFORMS = ("ios", "android", "web")


def write_data(path, tablet_in_a: int = 0):
    """Scenario B with assigned_at (21 days, row i on day i % 21) and a platform column
    (row i on PLATFORMS[i % 3]); `tablet_in_a` more control rows only on "tablet"."""
    lines = results_csv(path, SCENARIO_B).read_text(encoding="utf-8").splitlines()
    rows = [f"{lines[0]},assigned_at,platform"]
    for i, line in enumerate(lines[1:]):
        day = (START + timedelta(days=i % DAYS)).isoformat()
        rows.append(f"{line},{day},{PLATFORMS[i % 3]}")
    rows += [f"T{i:06d},A,0,0,{START.isoformat()},tablet" for i in range(tablet_in_a)]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8", newline="\n")
    return path


@pytest.fixture
def spec(spec_data):
    confirmed = datetime(2026, 10, 30, 9, 0, tzinfo=UTC)
    return designed_spec(spec_data).model_copy(update={"confirmed_at": confirmed})


def analyzed(spec, path):
    loaded = load_csv(path, columns=needed_columns(spec), extra_columns=10)
    quality = check_quality(loaded, spec)
    answers = asked(YES, spec, loaded, quality)
    return analyze(spec, loaded, quality, answers, ANALYZED_AT), loaded, quality


@pytest.fixture
def setup(tmp_path, spec):
    path = write_data(tmp_path / "results.csv")
    saved, loaded, quality = analyzed(spec, path)
    return spec, saved, loaded, quality


# --- what can be picked --------------------------------------------------------------------


def test_the_options_are_the_assignment_days_and_the_segment_columns(setup):
    _, saved, _, _ = setup
    found = dashboard.options(saved)

    assert (found.first_day, found.last_day) == (START, START + timedelta(days=DAYS - 1))
    assert [(c.column, c.registered, c.values) for c in found.columns] == [
        ("platform", False, list(PLATFORMS))
    ]


@pytest.mark.parametrize(
    ("filters", "message"),
    [
        ({"start": "2026-10-01"}, "Pick days from 2026-11-02 to 2026-11-22."),
        ({"start": "2026-11-10", "end": "2026-11-05"}, "The first day comes after the last day."),
        ({"segments": {"country": ["kr"]}}, "No segment column named `country` to pick from."),
        ({"segments": {"platform": ["tablet"]}}, "Pick values that `platform` has."),
        ({"segments": {"platform": []}}, "Pick values that `platform` has."),
    ],
)
def test_conditions_outside_the_options_are_refused(setup, filters, message):
    _, saved, _, _ = setup
    picked = dashboard.Filters.model_validate(filters)

    assert dashboard.problem(picked, dashboard.options(saved), "en") == message


# --- computing again -----------------------------------------------------------------------


def test_no_condition_gives_the_saved_numbers(setup):
    spec, saved, loaded, quality = setup
    found = dashboard.explore(spec, saved, loaded, quality, dashboard.Filters())

    assert found.result.metrics == saved.metrics
    assert found.result.srm == saved.srm
    assert found.result.exploration == saved.exploration
    assert not found.partial_period and not found.empty


def test_one_segment_value_gives_the_segment_analysis_difference(setup):
    # The segment analysis's interval is corrected over the column's values (§6.10); the
    # dashboard's condition is not, so only the difference and the counts must agree.
    spec, saved, loaded, quality = setup
    picked = dashboard.Filters(segments={"platform": ["web"]})
    found = dashboard.explore(spec, saved, loaded, quality, picked)

    column = next(c for c in saved.segments.columns if c.column == "platform")
    expected = next(r.result for r in column.results if r.value == "web")
    primary = next(m for m in found.result.metrics if m.role == "primary")
    assert primary.abs_diff == pytest.approx(expected.abs_diff, abs=1e-15)
    assert primary.control == expected.control and primary.treatment == expected.treatment
    assert found.units == {"A": expected.control.users, "B": expected.treatment.users}
    assert found.below_plan


def test_a_date_range_keeps_the_units_of_those_days(setup):
    spec, saved, loaded, quality = setup
    picked = dashboard.Filters(start=START + timedelta(days=3), end=START + timedelta(days=9))
    found = dashboard.explore(spec, saved, loaded, quality, picked)

    days = range(3, 10)  # row i is on day i % 21, counted over A's rows and then B's
    a_rows, b_rows = range(14800), range(14800, 14800 + 14760)
    expected = {
        "A": sum(1 for i in a_rows if i % DAYS in days),
        "B": sum(1 for i in b_rows if i % DAYS in days),
    }
    assert found.units == expected
    assert found.partial_period


def test_a_group_with_no_unit_left_is_not_computed(tmp_path, spec):
    saved, loaded, quality = analyzed(spec, write_data(tmp_path / "r.csv", tablet_in_a=40))
    picked = dashboard.Filters(segments={"platform": ["tablet"]})
    found = dashboard.explore(spec, saved, loaded, quality, picked)

    assert found.empty == ["B"] and found.result is None
    html = dashboard_html.render(spec, saved, found)
    assert "No unit of group B meets these conditions, so nothing was computed." in html


def test_the_analysis_records_the_columns_it_read(setup):
    _, saved, _, _ = setup

    assert (saved.input.user_col, saved.input.variant_col) == ("user_id", "variant")


# --- the combinations looked at ------------------------------------------------------------


def test_each_combination_counts_once_per_data_file(tmp_path):
    web = dashboard.Filters(segments={"platform": ["web", "ios"]})
    same = dashboard.Filters(segments={"platform": ["ios", "web"]})
    dated = dashboard.Filters(start=START)

    assert dashboard.record_look(tmp_path, "aaa", dashboard.Filters()) == 0
    assert dashboard.record_look(tmp_path, "aaa", web) == 1
    assert dashboard.record_look(tmp_path, "aaa", same) == 1
    assert dashboard.record_look(tmp_path, "aaa", dated) == 2
    assert dashboard.record_look(tmp_path, "bbb", web) == 1
    assert dashboard.looks(tmp_path, "aaa") == 2
    lines = (tmp_path / dashboard.LOOKS_FILE).read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3 and json.loads(lines[0])["filters"]["segments"] == {
        "platform": ["ios", "web"]
    }


def test_a_line_that_cannot_be_read_is_skipped(tmp_path):
    (tmp_path / dashboard.LOOKS_FILE).write_text('not json\n{"sha256": "aaa"}\n', encoding="utf-8")
    dashboard.record_look(tmp_path, "aaa", dashboard.Filters(start=START))

    assert dashboard.looks(tmp_path, "aaa") == 1


# --- the HTML ------------------------------------------------------------------------------


def test_the_saved_view_shows_the_decision_and_an_explored_one_never_does(setup):
    spec, saved, loaded, quality = setup
    picked = dashboard.Filters(segments={"platform": ["web"]})
    explored = dashboard.explore(spec, saved, loaded, quality, picked)
    label = DECISION_LABELS[saved.decision.code]

    saved_html = dashboard_html.render(spec, saved)
    explored_html = dashboard_html.render(spec, saved, explored, looks=3)

    assert label in saved_html and dashboard_html.EXPLORED not in saved_html
    assert not any(words in explored_html for words in DECISION_LABELS.values())
    assert explored_html.count(dashboard_html.EXPLORED) >= 3  # on top and on the figures
    assert "Below the planned sample" in explored_html
    assert "Conditions: platform: web" in explored_html
    assert "You have looked at 3 combinations" in explored_html


# --- the screen's answers ------------------------------------------------------------------


@pytest.fixture
def folder(tmp_path, spec):
    """An experiment folder with spec.json and analysis.json, analyzed from data/."""
    experiment = tmp_path / spec.id
    (experiment / "data").mkdir(parents=True)
    path = write_data(experiment / "data" / "results.csv")
    saved, _, _ = analyzed(spec, path)
    (experiment / "spec.json").write_text(spec.model_dump_json(), encoding="utf-8")
    (experiment / "analysis.json").write_text(saved.model_dump_json(), encoding="utf-8")
    (experiment / "report.md").write_text("# Report\n", encoding="utf-8")
    return experiment


def test_the_screen_computes_again_without_changing_the_saved_analysis(folder, spec):
    spec_path = folder / "spec.json"
    before = {name: (folder / name).read_bytes() for name in ("analysis.json", "report.md")}

    first = cli_ui_dashboard.view(spec_path, spec)
    picked = cli_ui_dashboard.view(spec_path, spec, {"segments": {"platform": ["web"]}})

    assert first["unavailable"] is None and first["looks"] == 0
    assert picked["looks"] == 1 and dashboard_html.EXPLORED in picked["html"]
    assert cli_ui_dashboard.view(spec_path, spec)["looks"] == 1
    assert {name: (folder / name).read_bytes() for name in before} == before


def test_the_screen_refuses_a_file_changed_since_the_analysis(folder, spec):
    data = folder / "data" / "results.csv"
    data.write_text(data.read_text(encoding="utf-8") + "Z000001,A,0,0,2026-11-02,web\n")

    with pytest.raises(ApiError) as refused:
        cli_ui_dashboard.view(folder / "spec.json", spec, {"segments": {"platform": ["web"]}})
    assert refused.value.status == HTTPStatus.CONFLICT
    assert "changed after it was analyzed" in str(refused.value)


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"segments": {"platform": ["mac"]}}, HTTPStatus.BAD_REQUEST),
        ({"x": 1}, HTTPStatus.BAD_REQUEST),
    ],
)
def test_the_screen_refuses_conditions_it_cannot_use(folder, spec, body, status):
    with pytest.raises(ApiError) as refused:
        cli_ui_dashboard.view(folder / "spec.json", spec, body)
    assert refused.value.status == status


def test_without_an_analysis_there_is_no_dashboard(tmp_path, spec):
    (tmp_path / "spec.json").write_text(spec.model_dump_json(), encoding="utf-8")

    with pytest.raises(ApiError) as refused:
        cli_ui_dashboard.view(tmp_path / "spec.json", spec)
    assert refused.value.status == HTTPStatus.NOT_FOUND
    assert cli_ui_dashboard.stamp(tmp_path / "spec.json") is None


def test_totals_cannot_be_computed_again(folder, spec):
    saved = json.loads((folder / "analysis.json").read_text(encoding="utf-8"))
    saved["input"]["format"] = "aggregated"
    (folder / "analysis.json").write_text(json.dumps(saved), encoding="utf-8")

    found = cli_ui_dashboard.view(folder / "spec.json", spec)
    assert found["unavailable"] == "A CSV of totals has no units to pick from."
    with pytest.raises(ApiError) as refused:
        cli_ui_dashboard.view(folder / "spec.json", spec, {"start": "2026-11-03"})
    assert refused.value.status == HTTPStatus.CONFLICT


def test_the_screen_routes_from_analysis_to_dashboard(tmp_path, spec):
    # Through the server: the screen's analysis records the columns it read, the experiment
    # says a dashboard exists, and the dashboard answers GET and POST (§4.5).
    from test_cli_ui import request
    from test_cli_ui_analysis import NAME, analyze, send, start_server

    server, base, folder = start_server(tmp_path, spec)
    try:
        raw = write_data(tmp_path / "upload.csv").read_bytes()
        checked = send(base, raw)[1]
        answers = {q["code"]: "yes" for q in checked["questions"]}
        assert analyze(base, checked["file"], answers=answers, interpret=False)[0] == 200
        _, experiment = request(f"{base}/api/experiments/{NAME}")
        status, saved = request(f"{base}/api/experiments/{NAME}/dashboard")
        picked = {"segments": {"platform": ["ios"]}, "start": "2026-11-05"}
        status_picked, explored = request(f"{base}/api/experiments/{NAME}/dashboard", picked)
        status_bad, refused = request(f"{base}/api/experiments/{NAME}/dashboard", {"start": "x"})
    finally:
        server.shutdown()
        server.server_close()

    assert isinstance(experiment["dashboard"], int)
    assert status == 200 and saved["unavailable"] is None and saved["looks"] == 0
    assert status_picked == 200 and explored["looks"] == 1
    assert "Part of the period" in explored["html"]
    assert status_bad == 400 and "error" in refused
    assert (folder / dashboard.LOOKS_FILE).is_file()
