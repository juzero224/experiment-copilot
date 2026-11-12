"""Analysis history and looking more than once (docs/IMPLEMENTATION_PLAN.md §3.5, §6.7.6,
§9.5 S23, D-64): every analysis is kept, earlier ones are read back, U02 and the report
show them, and the decision does not change."""

import json
import re
from datetime import timedelta

import pytest
from csvdata import ANALYZED_AT, SCENARIO_B, designed_spec, results_csv
from typer.testing import CliRunner

from experiment_copilot import cli_analyze, history
from experiment_copilot.agent import interpret
from experiment_copilot.analysis import analyze
from experiment_copilot.analysis_models import AnalysisHistory
from experiment_copilot.analysis_report import render_report
from experiment_copilot.cli import app
from experiment_copilot.data import check_quality, load_csv
from experiment_copilot.stats_peeking import repeated_false_positive

YES = {f"U0{i}": "yes" for i in range(1, 5)}
INTERIM = {"A": (9000, 900, 90), "B": (9000, 1000, 90)}  # 61% of the planned 14,749
# More than the plan, and not the same file as SCENARIO_B.
LATER = {"A": (15000, 1500, 150), "B": (14960, 1660, 153)}
TWO_LOOKS = repeated_false_positive([9000 / 14749, 1.0], 0.05)  # 7.9% (§6.7.6)
DUE = ANALYZED_AT + timedelta(days=21)  # confirmed at ANALYZED_AT, 21 days recommended


@pytest.fixture
def spec_path(tmp_path, spec_data):
    folder = tmp_path / "experiment"
    folder.mkdir()
    path = folder / "spec.json"
    path.write_text(designed_spec(spec_data).model_dump_json(indent=2), encoding="utf-8")
    return path


def run(spec_path, spec_data, groups, when, name="results.csv"):
    """Analyze like `analyze` does, with the history, and keep the copy."""
    spec = designed_spec(spec_data)
    loaded = load_csv(results_csv(spec_path.parent.parent / name, groups))
    earlier = history.earlier(spec_path, spec, loaded.info.sha256)
    result = analyze(spec, loaded, check_quality(loaded, spec), YES, when, earlier)
    report = render_report(result, spec, spec_path="spec.json", command="expcopilot analyze")
    history.save(result, report, spec_path)
    return result, report


def u02(result):
    return next(c.message for c in result.validity.checks if c.code == "U02")


def test_s23_an_interim_look_then_the_planned_analysis(spec_path, spec_data):
    interim, interim_report = run(spec_path, spec_data, INTERIM, DUE - timedelta(days=7), "a.csv")
    final, report = run(spec_path, spec_data, SCENARIO_B, DUE, "b.csv")

    # The interim look: no earlier one, and the rate counts the planned final analysis too.
    assert interim.history.earlier == []
    assert interim.history.looks == pytest.approx([9000 / 14749, 1.0])
    assert interim.history.false_positive == pytest.approx(TWO_LOOKS)
    assert "If you look again at the planned sample" in interim_report

    # The planned analysis: one earlier look before the plan, said in U02 and the report.
    [look] = final.history.earlier
    assert (look.folder, look.early) == ("analyses/20261204T090000Z", True)
    assert look.sample_progress == pytest.approx(9000 / 14749)
    assert u02(final).startswith("This experiment was analyzed once before the planned sample")
    # The final look is at the real sample (100.1%), so the rate differs a little.
    assert final.history.false_positive == pytest.approx(TWO_LOOKS, abs=0.001)
    assert (
        f"{TWO_LOOKS:.1%}" == "7.9%"
        and "of the time when the change has no effect, instead of 5%" in report
    )
    assert "## Analysis history" in report
    assert "| 2026-12-04 09:00 UTC | `" in report and "| 61% | yes |" in report
    assert 'If you did not (U02 "yes"), this analysis keeps its significance level of 5%.' in report
    # The record is shown, never used to judge (D-64).
    assert final.decision.code == "LAUNCH_CANDIDATE"
    assert final.validity.status == "valid"


def test_every_analysis_is_kept_even_within_the_same_second(spec_path, spec_data):
    run(spec_path, spec_data, SCENARIO_B, DUE)
    run(spec_path, spec_data, SCENARIO_B, DUE)

    folders = sorted(p.name for p in (spec_path.parent / "analyses").iterdir())
    assert folders == ["20261211T090000Z", "20261211T090000Z-2"]
    for name in folders:
        assert {p.name for p in (spec_path.parent / "analyses" / name).iterdir()} == {
            "analysis.json",
            "report.md",
        }


def test_the_same_input_again_is_not_another_look(spec_path, spec_data):
    run(spec_path, spec_data, SCENARIO_B, DUE)

    again, report = run(spec_path, spec_data, SCENARIO_B, DUE)

    assert again.history.earlier == []
    assert again.history.false_positive is None
    assert "## Analysis history" not in report  # nothing earlier, and this one is on plan


def test_one_look_per_input_file_oldest_first(spec_path, spec_data):
    run(spec_path, spec_data, INTERIM, DUE - timedelta(days=9), "a.csv")
    run(spec_path, spec_data, INTERIM, DUE - timedelta(days=8), "a.csv")  # the same file

    final, _ = run(spec_path, spec_data, SCENARIO_B, DUE, "b.csv")

    assert [look.folder for look in final.history.earlier] == ["analyses/20261202T090000Z"]


@pytest.mark.parametrize(
    ("when", "early"),
    [(DUE, False), (DUE - timedelta(seconds=1), True)],  # run before the duration had passed
)
def test_a_full_sample_analyzed_too_soon_counts_as_before_the_plan(
    spec_path, spec_data, when, early
):
    run(spec_path, spec_data, SCENARIO_B, when, "a.csv")

    later, report = run(spec_path, spec_data, LATER, DUE + timedelta(days=1), "b.csv")

    [look] = later.history.earlier
    assert look.early is early
    assert u02(later).startswith("This experiment was analyzed once") is early
    if not early:  # two looks at the full sample: no plan was broken, the count is shown
        assert "Counting every look at results (2)" in report


def test_a_quality_failure_is_kept_but_is_not_a_look(spec_path, spec_data):
    spec = designed_spec(spec_data)
    loaded = load_csv(
        results_csv(spec_path.parent.parent / "bad.csv", SCENARIO_B, ["A000001,B,0,0"])
    )
    failed = analyze(spec, loaded, check_quality(loaded, spec), {}, DUE, AnalysisHistory())
    history.save(failed, "report", spec_path)

    final, _ = run(spec_path, spec_data, SCENARIO_B, DUE + timedelta(days=1))

    assert failed.history == AnalysisHistory()  # nothing computed, nothing to count
    assert final.history.earlier == []


def test_an_analysis_from_before_the_history_and_an_unreadable_record(spec_path, spec_data):
    old, _ = run(spec_path, spec_data, INTERIM, DUE - timedelta(days=7), "a.csv")
    analyses = spec_path.parent / "analyses"
    kept = next(analyses.iterdir())
    (spec_path.parent / "analysis.json").write_text(
        (kept / "analysis.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    for path in kept.iterdir():
        path.unlink()
    kept.rmdir()  # as if only the newest analysis.json were left, from before D-64
    broken = analyses / "20261201T000000Z"
    broken.mkdir()
    (broken / "analysis.json").write_text("{not json", encoding="utf-8")

    final, report = run(spec_path, spec_data, SCENARIO_B, DUE, "b.csv")

    assert [look.folder for look in final.history.earlier] == ["analysis.json"]
    assert final.history.unreadable == 1
    assert "1 earlier records could not be read and are not counted." in report
    assert old.analyzed_at == final.history.earlier[0].analyzed_at


def test_the_llm_never_sees_the_history(spec_path, spec_data):
    run(spec_path, spec_data, INTERIM, DUE - timedelta(days=7), "a.csv")
    final, _ = run(spec_path, spec_data, SCENARIO_B, DUE, "b.csv")

    sent = interpret.payload(final, designed_spec(spec_data))

    assert "history" not in sent and "false_positive" not in json.dumps(sent)
    assert final.history.earlier  # there was one to leave out


def test_a_korean_design_writes_the_history_in_korean(spec_path, spec_data_ko):
    _, report = run(spec_path, spec_data_ko, INTERIM, DUE - timedelta(days=7), "a.csv")

    assert "## 분석 이력" in report
    assert "계획 표본에서 다시 본다면" in report and "5% 대신 7.9%" in report


class FixedTime:
    @staticmethod
    def now(tz=None):
        return FixedTime.moment


def test_the_command_asks_with_the_record_and_keeps_every_run(tmp_path, spec_path, monkeypatch):
    monkeypatch.setattr(cli_analyze, "datetime", FixedTime)
    runner = CliRunner()

    def invoke(groups, name, when):
        FixedTime.moment = when
        data = results_csv(tmp_path / name, groups)
        args = ["analyze", str(data), "--spec", str(spec_path), "--no-llm"]
        result = runner.invoke(app, args, input="y\ny\ny\ny\n", env={"COLUMNS": "200"})
        return result, re.sub(r"\x1b\[[0-9;]*m", "", result.output)

    invoke(INTERIM, "a.csv", DUE - timedelta(days=7))
    result, out = invoke(SCENARIO_B, "b.csv", DUE)

    assert result.exit_code == 0, out
    assert "U02 This experiment was analyzed once before the planned sample" in out
    assert "Looking more than once: stopping at the first significant look would give a " in out
    assert "A copy is kept in " in out
    assert len(list((spec_path.parent / "analyses").iterdir())) == 2
    saved = json.loads((spec_path.parent / "analysis.json").read_text(encoding="utf-8"))
    assert saved["history"]["earlier"][0]["early"] is True
