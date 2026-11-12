"""Guardrail margins in the design (docs/IMPLEMENTATION_PLAN.md §6.2.2, §7 D025-D030, §10.1,
D-63): the plan sized for each guardrail's non-inferiority test, the input rules, and how
design.md, the plan table and the confirm screen show them."""

import copy
import re

import pytest
from typer.testing import CliRunner

from experiment_copilot.agent import tables
from experiment_copilot.cli import app
from experiment_copilot.design import recompute, validate_design
from experiment_copilot.design_report import render_design
from experiment_copilot.models import ExperimentSpec


def user_input(value, evidence="the user said so"):
    return {"value": value, "source": "user", "evidence": evidence}


def with_guardrail(spec_data, **inputs) -> dict:
    data = copy.deepcopy(spec_data)
    data["inputs"]["guardrails"] = {"had_error": {k: user_input(v) for k, v in inputs.items()}}
    return data


def designed(data) -> ExperimentSpec:
    return recompute(ExperimentSpec.model_validate(data))


def codes(data) -> list[str]:
    return [issue.code for issue in validate_design(ExperimentSpec.model_validate(data))]


def test_a_guardrail_that_needs_more_sets_the_plan(spec_data):
    spec = designed(
        with_guardrail(spec_data, margin=0.002, margin_type="absolute", baseline_rate=0.01)
    )
    plan = spec.plan

    assert [(n.metric, n.role, n.n_control, n.n_treatment) for n in plan.needs] == [
        ("signup", "primary", 14749, 14749),
        ("had_error", "guardrail", 38852, 38852),
    ]
    assert (plan.n_control, plan.n_treatment, plan.n_total) == (38852, 38852, 77704)
    assert (plan.required_days, plan.recommended_days) == (39, 42)
    assert plan.p_treatment == pytest.approx(0.11)  # the target is still the primary's
    assert "38,852 control and 38,852 treatment users" in plan.stopping_rule
    assert any("chance that all pass together is lower" in a for a in plan.assumptions)
    [d030] = [i for i in spec.validation if i.code == "D030"]
    assert d030.severity == "info"
    assert "`had_error`" in d030.message and "14,749 control" in d030.message


def test_a_guardrail_that_needs_less_leaves_the_plan_as_it_was(spec_data):
    spec = designed(
        with_guardrail(spec_data, margin=0.005, margin_type="absolute", baseline_rate=0.01)
    )

    assert [n.n_control for n in spec.plan.needs] == [14749, 6217]
    assert (spec.plan.n_control, spec.plan.recommended_days) == (14749, 21)
    assert spec.validation == []  # a margin and a baseline: nothing left to say


def test_without_a_sized_guardrail_the_plan_has_no_needs(spec_data):
    spec = designed(spec_data)

    assert spec.plan.needs == []
    assert [i.code for i in spec.validation] == ["D028"]
    assert "`had_error`" in spec.validation[0].message


def test_a_relative_margin_on_a_continuous_guardrail(spec_data):
    data = copy.deepcopy(spec_data)
    data["metrics"].append(
        {
            "name": "revenue",
            "role": "guardrail",
            "type": "continuous",
            "definition": "Revenue per visitor",
            "data_source": "orders table",
            "desired_direction": "increase",
        }
    )
    data["inputs"]["guardrails"] = {
        "had_error": {"margin": user_input(0.005), "margin_type": user_input("absolute")},
        "revenue": {
            "margin": user_input(0.05),
            "margin_type": user_input("relative"),
            "baseline_mean": user_input(50),
            "baseline_sd": user_input(100),
        },
    }

    spec = designed(data)

    assert [(n.metric, n.n_control) for n in spec.plan.needs] == [
        ("signup", 14749),
        ("revenue", 23866),
    ]
    assert spec.plan.n_control == 23866
    assert sorted(i.code for i in spec.validation) == ["D029", "D030"]  # had_error: no baseline


@pytest.mark.parametrize(
    ("inputs", "code", "words"),
    [
        ({"margin": 0.005}, "D026", "both the acceptable worsening"),
        ({"margin_type": "absolute"}, "D026", "relative or absolute"),
        ({"margin": 0, "margin_type": "absolute"}, "D027", "above 0"),
        ({"margin": 1.0, "margin_type": "absolute"}, "D027", "below 100 pp"),
        ({"margin": 0.01, "margin_type": "absolute", "baseline_rate": 1.2}, "D027", "between 0"),
        (
            {"margin": 0.01, "margin_type": "absolute", "baseline_mean": 3.0},
            "D027",
            "does not take baseline_mean",
        ),
        ({"margin": 0.01, "margin_type": "relative"}, "D029", "no baseline"),
    ],
)
def test_guardrail_input_rules(spec_data, inputs, code, words):
    spec = designed(with_guardrail(spec_data, **inputs))

    [issue] = [i for i in spec.validation if i.code == code]
    assert words in issue.message
    assert issue.field == "inputs.guardrails.had_error"
    assert spec.plan.needs == []  # an unusable or unsized guardrail is not in the plan
    assert spec.plan.n_control == 14749


def test_a_relative_worsening_of_100_percent_or_more(spec_data):
    data = copy.deepcopy(spec_data)
    data["metrics"][1]["desired_direction"] = "increase"  # e.g. a retention guardrail
    data["inputs"]["guardrails"] = {
        "had_error": {"margin": user_input(1.0), "margin_type": user_input("relative")}
    }

    assert "D027" in codes(data)
    data["metrics"][1]["desired_direction"] = "decrease"  # an error rate may double
    assert "D027" not in codes(data)


def test_inputs_for_a_metric_that_is_not_an_analyzed_guardrail(spec_data):
    data = copy.deepcopy(spec_data)
    data["inputs"]["guardrails"] = {
        "signup": {"margin": user_input(0.01), "margin_type": user_input("absolute")},
        "nothing": {"baseline_rate": user_input(0.1)},
    }

    [issue] = [i for i in designed(data).validation if i.code == "D025"]

    assert issue.severity == "error"
    assert "`signup`, `nothing`" in issue.message


def test_errors_block_confirming_but_not_the_primary_plan(spec_data):
    spec = designed(with_guardrail(spec_data, margin=-1, margin_type="absolute"))

    assert any(i.severity == "error" for i in spec.validation)
    assert spec.plan is not None and spec.plan.n_control == 14749


def test_design_md_shows_the_margin_baseline_and_each_test(spec_data):
    data = with_guardrail(spec_data, margin=0.002, margin_type="absolute", baseline_rate=0.01)
    data["inputs"]["guardrails"]["had_error"]["margin"]["evidence"] = "errors may rise 0.2 pp"

    rendered = render_design(designed(data))

    row = (
        '| `had_error`: acceptable worsening (absolute) | +0.20 pp | user: "errors may rise '
        '0.2 pp" |'
    )
    assert row in rendered
    assert "| `had_error`: baseline rate | 1.00% | user:" in rendered
    assert "Sample each test needs; the plan uses the largest:" in rendered
    assert "| Primary `signup` | 14,749 users | 14,749 users |" in rendered
    assert "| Guardrail `had_error` (non-inferiority) | 38,852 users | 38,852 users |" in rendered


def test_design_md_signs_the_margin_the_way_the_metric_worsens(spec_data):
    data = copy.deepcopy(spec_data)
    data["metrics"][1]["desired_direction"] = "increase"
    data["inputs"]["guardrails"] = {
        "had_error": {"margin": user_input(0.03), "margin_type": user_input("relative")}
    }

    rendered = render_design(designed(data))

    assert "| `had_error`: acceptable worsening (relative) | -3.0% |" in rendered


def test_design_md_says_when_a_guardrail_has_no_margin(spec_data):
    rendered = render_design(designed(spec_data))

    assert "| `had_error`: acceptable worsening (type not given) | - | not given |" in rendered
    assert "Sample each test needs" not in rendered


def test_the_plan_table_lists_each_test(spec_data):
    spec = designed(
        with_guardrail(spec_data, margin=0.002, margin_type="absolute", baseline_rate=0.01)
    )

    shown = tables.plan_table(spec)

    assert ("Control group", "38,852 users") in shown.rows
    assert shown.notes == (
        "The plan uses the largest sample any test needs:",
        "Primary `signup`: 14,749 users / 14,749 users",
        "Guardrail `had_error` (non-inferiority): 38,852 users / 38,852 users",
    )
    assert tables.plan_table(designed(spec_data)).notes == ()


def test_a_korean_design_writes_the_guardrail_parts_in_korean(spec_data_ko):
    data = with_guardrail(spec_data_ko, margin=0.002, margin_type="absolute", baseline_rate=0.01)

    spec = designed(data)
    rendered = render_design(spec)

    assert "| `had_error`: 허용 한도 (절대) | +0.20%p |" in rendered
    assert "| Guardrail `had_error` (비열등) | 38,852명 | 38,852명 |" in rendered
    [d030] = [i for i in spec.validation if i.code == "D030"]
    assert "비열등 검정 때문에 계획 표본이 정해졌습니다" in d030.message


def test_the_confirm_screen_shows_the_margin_and_baseline(tmp_path, spec_data):
    data = with_guardrail(spec_data, margin=0.005, margin_type="absolute", baseline_rate=0.01)
    path = tmp_path / "spec.json"
    path.write_text(designed(data).model_dump_json(indent=2), encoding="utf-8")

    result = CliRunner().invoke(
        app, ["validate", str(path), "--confirm", "--yes"], env={"COLUMNS": "200"}
    )
    out = re.sub(r"\x1b\[[0-9;]*m", "", result.output)

    assert result.exit_code == 0, out
    assert re.search(r"`had_error`: acceptable worsening \(absolute\)\s+│\s+\+0\.50 pp", out)
    assert re.search(r"`had_error`: baseline rate\s+│\s+1\.00%", out)
