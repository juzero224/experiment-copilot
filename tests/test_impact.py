"""The impact estimate (docs/IMPLEMENTATION_PLAN.md §6.12, D-76): the reference values of the
free trial example, when it is not computed, A/B/n, the sign of a decrease, the money, and
that it stays out of the conclusion and the AI's payload."""

import copy
import json
from pathlib import Path

import pytest
from test_agent_tools import record

from experiment_copilot import (
    dashboard_html,
    design,
    design_report,
    impact,
    report_impact,
    text,
)
from experiment_copilot.agent.interpret import payload
from experiment_copilot.analysis_models import AnalysisResult
from experiment_copilot.analysis_report import render_report
from experiment_copilot.decision import DECISION_LABELS
from experiment_copilot.design import validate_design
from experiment_copilot.models import ExperimentSpec

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
QUOTE = "유료 전환 1건이 9,900원이에요"


def load(spec_path: Path, analysis_path: Path) -> tuple[ExperimentSpec, AnalysisResult]:
    spec = ExperimentSpec.model_validate_json(spec_path.read_text(encoding="utf-8"))
    result = AnalysisResult.model_validate_json(analysis_path.read_text(encoding="utf-8"))
    return spec, result


@pytest.fixture
def trial():
    """The free trial example (Korean): 1,500 a day, MDE +1.2 pp, a launch candidate."""
    folder = EXAMPLES / "trial_ko"
    return load(folder / "spec.json", folder / "output" / "results" / "analysis.json")


def with_inputs(spec: ExperimentSpec, **changes) -> ExperimentSpec:
    data = spec.model_dump()
    data["inputs"] |= changes
    return design.recompute(ExperimentSpec.model_validate(data))


def valued(spec: ExperimentSpec) -> ExperimentSpec:
    return with_inputs(spec, unit_value={"value": 9900, "source": "user", "evidence": QUOTE})


# --- the reference values (§6.12) ----------------------------------------------------------


def test_the_reference_values_of_the_free_trial_example(trial):
    spec, result = trial
    at_mde = impact.planned(spec)
    (found,) = impact.estimated(spec, result)

    assert impact.eligible_units(spec) == 45_000
    assert at_mde.middle == pytest.approx(540)
    assert (round(found.low), round(found.middle), round(found.high)) == (141, 486, 830)
    assert found.alpha == 0.05 and found.treatment is None


def test_the_value_turns_the_change_into_money(trial):
    spec, result = trial
    (found,) = impact.estimated(valued(spec), result)

    assert round(found.worth(found.low)) == 1_399_989
    assert round(found.worth(found.high)) == 8_215_632
    assert impact.planned(valued(spec)).worth(540) == 5_346_000


def test_the_traffic_fraction_is_not_applied(trial):
    # After a launch everyone eligible gets the change, not the experiment's share.
    spec, _ = trial
    halved = with_inputs(spec, traffic_fraction={"value": 0.5, "source": "user", "evidence": "x"})

    assert impact.eligible_units(halved) == impact.eligible_units(spec)


# --- when it is not computed ---------------------------------------------------------------


@pytest.mark.parametrize("code", [c for c in DECISION_LABELS if c != "LAUNCH_CANDIDATE"])
def test_only_a_launch_candidate_gets_an_estimate(trial, code):
    spec, result = trial
    other = result.model_copy(
        update={"decision": result.decision.model_copy(update={"code": code})}
    )

    assert impact.estimated(spec, other) == impact.NOT_CANDIDATE
    assert report_impact.tiles(spec, other, "ko") == []
    label = text.tr("ko", DECISION_LABELS[code])
    reason = f'판단이 "{label}"인 동안은 계산하지 않습니다.'
    assert reason in report_impact.section(spec, other, "ko")
    assert "launch" not in "\n".join(report_impact.section(spec, other, "en")).lower() or (
        code == "DO_NOT_LAUNCH"  # its own label says "Launch not recommended"
    )


def test_without_new_eligible_units_nothing_is_computed(trial):
    spec, result = trial
    data = spec.model_dump()
    data["inputs"]["daily_eligible_users"] = None
    bare = ExperimentSpec.model_validate(data)

    assert impact.planned(bare) == impact.NO_VOLUME
    assert impact.estimated(bare, result) == impact.NO_VOLUME


def test_a_ratio_primary_is_not_computed(spec_data):
    data = copy.deepcopy(spec_data)
    data["metrics"][0] |= {"type": "ratio", "denominator_column": "sessions"}
    ratio = ExperimentSpec.model_validate(data)

    assert impact.planned(ratio) == impact.RATIO


def test_a_failed_quality_check_has_no_section(trial):
    spec, result = trial
    stopped = result.model_copy(update={"metrics": []})

    assert report_impact.section(spec, stopped, "ko") == []


# --- several treatments and a decrease -----------------------------------------------------


def test_with_several_treatments_only_the_candidates_get_one():
    folder = EXAMPLES / "buttons_abn"
    spec, result = load(folder / "spec.json", folder / "output" / "one_harms" / "analysis.json")
    codes = {d.treatment: d.decision.code for d in result.decisions}
    assert codes == {"B": "DO_NOT_LAUNCH", "C": "LAUNCH_CANDIDATE"}

    found = impact.estimated(spec, result)
    section = "\n".join(report_impact.section(spec, result, "en"))

    assert [one.treatment for one in found] == ["C"]
    held = [
        d.model_copy(update={"decision": d.decision.model_copy(update={"code": "HOLD"})})
        for d in result.decisions
    ]
    assert impact.estimated(spec, result.model_copy(update={"decisions": held})) == (
        impact.NO_CANDIDATE
    )
    assert found[0].alpha == pytest.approx(0.025)  # the primary's level with two (D-68)
    assert "### Variant `C`" in section and "`B`" not in section


def test_a_metric_meant_to_decrease_has_a_negative_change(spec_data):
    data = copy.deepcopy(spec_data)
    data["metrics"][0]["desired_direction"] = "decrease"
    spec = design.recompute(ExperimentSpec.model_validate(data))

    found = impact.planned(spec)
    assert found.middle < 0
    assert "conversions" in design_report.render_design(spec)


# --- where it is shown, and where not ------------------------------------------------------


def test_the_design_shows_the_preview_after_the_sample_size(trial):
    spec, _ = trial
    written = design_report.render_design(valued(spec))

    sample = written.index("## 표본 크기와 기간")
    preview = written.index("## 효용 미리 보기 (가정, 판단에 쓰지 않음)")
    assert sample < preview < written.index("## 종료 기준")
    assert "**`paid` 전환 +540건**" in written
    assert "금액으로 +5,346,000. 전환 1건의 가치 9,900 (사용자:" in written
    assert f'| 전환 1건의 가치 | 9,900 | 사용자: "{QUOTE}" |' in written


def test_the_report_puts_the_estimate_after_the_results_and_never_in_the_conclusion(trial):
    spec, result = trial
    written = render_report(result, spec, spec_path="spec.json", command="expcopilot analyze")

    conclusion = written.split("## 실험\n")[0]
    heading = "## 효용 추정 (가정, 판단에 쓰지 않음)"
    assert "효용" not in conclusion
    assert written.index("## 분석 결과") < written.index(heading)
    assert written.index(heading) < written.index("## 실험 타당성")
    assert "**`paid` 전환 +141 ~ +830건** (가운데 +486)" in written


def test_the_dashboard_tile_is_on_the_saved_view_only(trial):
    from experiment_copilot import dashboard

    spec, result = trial
    saved = dashboard_html.render(spec, result)
    explored = dashboard.Explored(
        filters=dashboard.Filters(start="2026-11-16"),
        units={"A": 1, "B": 1},
        empty=[],
        partial_period=True,
        below_plan=True,
        result=result,
    )

    assert "효용 추정 · 30일 (가정)" in saved and "+141 ~ +830" in saved
    assert "효용 추정" not in dashboard_html.render(spec, result, explored)


def test_neither_the_value_nor_the_estimate_reaches_the_ai(trial):
    spec, result = trial
    shown = json.dumps(payload(result, valued(spec)), ensure_ascii=False)

    assert "unit_value" not in shown and "9900" not in shown and "9,900" not in shown
    assert "효용" not in shown and "830" not in shown


# --- the input -----------------------------------------------------------------------------


def test_the_value_is_recorded_only_from_the_users_words(spec_data):
    spec = ExperimentSpec.model_validate(spec_data)
    said = ["유료 전환 1건이 9,900원이에요"]

    accepted = record(spec, ("unit_value", 9900, QUOTE), messages=said)
    unsaid = record(spec, ("unit_value", 12000, QUOTE), messages=said)
    negative = record(spec, ("unit_value", 0, "0원"), messages=["전환 가치는 0원이에요"])

    assert accepted.spec.inputs.unit_value.value == 9900
    assert unsaid.spec.inputs.unit_value is None and unsaid.result["rejected"]
    assert "outside the allowed range > 0" in negative.result["rejected"][0]["reason"]


def test_a_hand_written_value_below_zero_is_a_range_error(spec_data):
    data = copy.deepcopy(spec_data)
    data["inputs"]["unit_value"] = {"value": 0, "source": "user", "evidence": "0"}
    issues = validate_design(design.recompute(ExperimentSpec.model_validate(data)))

    assert any(i.code == "D005" and i.field == "inputs.unit_value" for i in issues)
