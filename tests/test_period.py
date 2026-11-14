"""The experiment's period from the assignment dates (docs/IMPLEMENTATION_PLAN.md §6.7.2,
§9.5 S31–S34, D-72)."""

import json
from datetime import UTC, date, datetime, timedelta

import pytest
from csvdata import ANALYZED_AT, SCENARIO_B, designed_spec, results_csv, totals_csv
from typer.testing import CliRunner

from experiment_copilot import analysis_report, cli_analyze, config, history, period
from experiment_copilot.analysis import analyze
from experiment_copilot.analysis_models import AnalysisHistory
from experiment_copilot.cli import app
from experiment_copilot.data import check_quality, load_csv

YES = {f"U0{i}": "yes" for i in range(1, 5)}
WITHOUT_U01 = {code: "yes" for code in ("U02", "U03", "U04")}
START = date(2026, 11, 2)  # after the fixture design was confirmed


def dated(path, days, start=START, date_of=None):
    """Scenario B with an assigned_at column: row i on day i % days, or `date_of(i)`."""
    lines = results_csv(path, SCENARIO_B).read_text(encoding="utf-8").splitlines()
    rows = [f"{lines[0]},assigned_at"]
    for i, line in enumerate(lines[1:]):
        when = date_of(i) if date_of else (start + timedelta(days=i % days)).isoformat()
        rows.append(f"{line},{when}")
    path.write_text("\n".join(rows) + "\n", encoding="utf-8", newline="\n")
    return path


def run(spec, path, answers):
    loaded = load_csv(path)
    return analyze(spec, loaded, check_quality(loaded, spec), answers, ANALYZED_AT)


def checks_of(result):
    return {c.code: c for c in result.validity.checks}


@pytest.fixture
def spec(spec_data):
    """Scenario B's design: 21 days recommended, confirmed before START."""
    confirmed = datetime(2026, 10, 30, 9, 0, tzinfo=UTC)
    designed = designed_spec(spec_data).model_copy(update={"confirmed_at": confirmed})
    assert designed.plan.recommended_days == 21
    return designed


# --- the period and its notes -------------------------------------------------------


def test_the_period_counts_both_ends_and_finds_days_without_a_new_unit(tmp_path, spec):
    skip = {START + timedelta(days=3), START + timedelta(days=4)}
    days = [d for d in (START + timedelta(days=n) for n in range(21)) if d not in skip]
    path = dated(tmp_path / "r.csv", 0, date_of=lambda i: days[i % len(days)].isoformat())
    loaded = load_csv(path)

    measured = period.measure(loaded, spec, check_quality(loaded, spec), "en")

    assert (measured.days, measured.required_days) == (21, 21)
    assert (measured.first_day, measured.last_day) == (START, START + timedelta(days=20))
    assert measured.empty_days == sorted(skip)
    assert measured.units_per_day == pytest.approx((14800 + 14760) / 21)
    planned = spec.inputs.daily_eligible() * spec.inputs.traffic_fraction.value
    assert measured.planned_per_day == pytest.approx(planned)
    assert not measured.before_confirmation and period.passed(measured)


@pytest.mark.parametrize(
    ("days", "required", "passes"),
    [(21, 21, True), (28, 21, True), (14, 21, False), (22, 21, False), (7, 7, True), (6, 7, False)],
)
def test_it_passes_at_the_recommended_duration_in_whole_weeks(days, required, passes):
    measured = period.AssignmentPeriod(required_days=required, days=days)

    assert period.passed(measured) is passes


@pytest.mark.parametrize(
    ("make", "reason"),
    [
        (lambda p: results_csv(p, SCENARIO_B), "The results CSV has no assigned_at column."),
        (
            lambda p: dated(p, 0, date_of=lambda i: "" if i == 5 else "2026-11-02"),
            "assigned_at has empty values (1).",
        ),
        (lambda p: dated(p, 0, date_of=lambda i: "soon"), "values that are not dates"),
        (
            lambda p: dated(p, 0, date_of=lambda i: "2025-01-01" if i == 0 else "2026-11-02"),
            "Check the dates.",
        ),
        (lambda p: totals_csv(p, SCENARIO_B), "Totals (an aggregated CSV) have no assignment"),
    ],
)
def test_without_usable_dates_v04_says_why_and_u01_asks(tmp_path, spec, make, reason):
    """S33: nothing is filled in; the period comes from the user's statement instead."""
    path = make(tmp_path / "r.csv")
    loaded = load_csv(path)
    quality = check_quality(loaded, spec)
    answers = YES | ({"U05": "yes"} if quality.from_totals else {})

    result = analyze(spec, loaded, quality, answers, ANALYZED_AT)

    v04 = checks_of(result)["V04"]
    assert (v04.status, v04.effect) == ("skipped", "none")
    assert reason in v04.message and v04.message.endswith("Question U01 asks instead.")
    assert checks_of(result)["U01"].status == "pass"
    assert "U01" in [code for code, _ in cli_analyze.questions(spec, "en", quality, None, loaded)]
    assert result.decision.code == "LAUNCH_CANDIDATE"


def test_a_failed_quality_check_runs_no_period_and_asks_nothing(tmp_path, spec):
    path = dated(tmp_path / "r.csv", 21)
    header, first, *rest = path.read_text(encoding="utf-8").splitlines()
    fields = first.split(",")
    fields[2] = ""  # an empty metric value: Q02 fails
    lines = [header, ",".join(fields), *rest]
    path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")

    result = run(spec, path, {})

    v04 = checks_of(result)["V04"]
    assert v04.status == "skipped" and "a data quality check failed" in v04.message
    assert checks_of(result)["U01"].status == "skipped"


# --- the judgment (S31, S32, S34) ---------------------------------------------------


def test_s31_dates_over_the_recommended_weeks_stand_in_for_u01(tmp_path, spec):
    path = dated(tmp_path / "r.csv", 21)
    loaded = load_csv(path)
    quality = check_quality(loaded, spec)

    result = analyze(spec, loaded, quality, WITHOUT_U01, ANALYZED_AT)
    stated = run(spec, results_csv(tmp_path / "plain.csv", SCENARIO_B), YES)

    assert checks_of(result)["V04"].status == "pass"
    assert checks_of(result)["V04"].message.endswith("Assigned over 21 days.")
    assert "U01" not in checks_of(result)
    assert [c for c, _ in cli_analyze.questions(spec, "en", quality, None, loaded)] == [
        "U02",
        "U03",
        "U04",
    ]
    assert result.validity.status == stated.validity.status == "valid"
    assert result.decision == stated.decision
    with pytest.raises(ValueError, match="unexpected answers"):  # U01 is not asked
        analyze(spec, loaded, quality, YES, ANALYZED_AT)


@pytest.mark.parametrize("days", [14, 22])
def test_s32_too_short_or_not_whole_weeks_is_incomplete(tmp_path, spec, days):
    result = run(spec, dated(tmp_path / "r.csv", days), WITHOUT_U01)

    v04 = checks_of(result)["V04"]
    assert (v04.status, v04.effect) == ("fail", "incomplete")
    assert result.validity.status == "incomplete"
    assert result.decision.code == "HOLD"
    assert result.decision.reasons == [
        "The units were assigned over fewer days than the recommended duration, or not in "
        "whole weeks (V04)."
    ]
    assert result.decision.next_actions[0].startswith("Keep assigning units until")
    assert result.decision.provisional is not None  # where it points so far (D-42)


def test_s34_the_notes_never_change_the_judgment(tmp_path, spec):
    early = spec.confirmed_at.date() - timedelta(days=7)  # 7 days before confirmation
    gaps = [early + timedelta(days=n) for n in range(21) if n not in (5, 6, 12)]

    def gapped(i):
        return (early if i < 10 else gaps[i % len(gaps)]).isoformat()

    noted = run(spec, dated(tmp_path / "noted.csv", 0, date_of=gapped), WITHOUT_U01)
    plain = run(spec, dated(tmp_path / "plain.csv", 21), WITHOUT_U01)

    assert noted.period.before_confirmation and len(noted.period.empty_days) == 3
    assert noted.period.days == plain.period.days == 21
    assert noted.validity.status == plain.validity.status
    assert noted.decision == plain.decision


def test_an_analysis_assigned_too_briefly_counts_as_an_early_look(tmp_path, spec):
    """D-64: a V04 failure is a look before the plan, like V03."""
    folder = tmp_path / "exp"
    folder.mkdir()
    (folder / "spec.json").write_text(spec.model_dump_json(), encoding="utf-8")
    first = run(spec, dated(tmp_path / "short.csv", 14), WITHOUT_U01)
    (folder / "analysis.json").write_text(first.model_dump_json(), encoding="utf-8")

    earlier = history.earlier(folder / "spec.json", spec, "another-input")

    assert [look.early for look in earlier.earlier] == [True]


# --- where it shows ---------------------------------------------------------------------


def test_the_report_states_the_period_and_its_notes(tmp_path, spec, monkeypatch):
    monkeypatch.setattr(config, "PERIOD_MAX_EMPTY_DAYS", 2)
    early = spec.confirmed_at.date() - timedelta(days=1)
    skip = (3, 4, 9)
    days = [early + timedelta(days=n) for n in range(21) if n not in skip]
    result = run(
        spec,
        dated(tmp_path / "r.csv", 0, date_of=lambda i: days[i % len(days)].isoformat()),
        WITHOUT_U01,
    )

    report = analysis_report.render_report(result, spec, spec_path="spec.json", command="x")

    assert "### Assignment period" in report
    last = early + timedelta(days=20)
    assert f"- Assigned from {early} to {last}: 21 days." in report
    assert "- Note: New user assignments per day on average: 1,408 (planned " in report
    assert "- Note: Assignment started before the design was confirmed (" in report
    shown = ", ".join(str(early + timedelta(days=n)) for n in skip[:2])
    assert f"- Note: Days with no new assignment: {shown} and 1 more." in report
    assert report.index("### Assignment period") < report.index("### Your statements")


def test_no_period_section_without_dates(tmp_path, spec):
    result = run(spec, results_csv(tmp_path / "r.csv", SCENARIO_B), YES)

    report = analysis_report.render_report(result, spec, spec_path="spec.json", command="x")

    assert "Assignment period" not in report
    assert "| V04 |" in report and "| U01 |" in report


def test_the_cli_asks_three_questions_when_the_dates_show_the_period(tmp_path, spec):
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(spec.model_dump_json(), encoding="utf-8")
    csv = dated(tmp_path / "r.csv", 21)

    result = CliRunner().invoke(
        app,
        ["analyze", str(csv), "--spec", str(spec_path), "--no-llm", "--out", str(tmp_path / "o")],
        input="y\ny\ny\n",
        env={"COLUMNS": "200"},
    )

    assert result.exit_code == 0, result.output
    assert "U01" not in result.output and "U02" in result.output
    saved = json.loads((tmp_path / "o" / "analysis.json").read_text(encoding="utf-8"))
    assert saved["period"]["days"] == 21 and saved["decision"]["code"] == "LAUNCH_CANDIDATE"


def test_old_analysis_json_reads_without_a_period(tmp_path, spec):
    result = run(spec, results_csv(tmp_path / "r.csv", SCENARIO_B), YES)
    old = json.loads(result.model_dump_json())
    del old["period"]  # written before D-72

    again = type(result).model_validate(old)

    assert again.period is None


def test_confirmation_is_compared_by_its_utc_day(tmp_path, spec):
    """The first assignment on the confirmation day itself is not before it."""
    confirmed = datetime.combine(START, datetime.min.time(), UTC) + timedelta(hours=23)
    later = spec.model_copy(update={"confirmed_at": confirmed})
    loaded = load_csv(dated(tmp_path / "r.csv", 21))

    measured = period.measure(loaded, later, check_quality(loaded, later), "en")

    assert measured.first_day == START and not measured.before_confirmation


def test_history_is_untouched_by_the_period_when_none_came_before(tmp_path, spec):
    result = analyze(
        spec,
        (loaded := load_csv(dated(tmp_path / "r.csv", 21))),
        check_quality(loaded, spec),
        WITHOUT_U01,
        ANALYZED_AT,
        AnalysisHistory(),
    )

    assert result.history is None or result.history.earlier == []
