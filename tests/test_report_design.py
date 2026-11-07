"""Tests for report.render_design (docs/IMPLEMENTATION_PLAN.md §10.1).

The golden file is the reviewed reference output. After an intended change, regenerate
it with UPDATE_GOLDEN=1, review the diff, and commit it together with the change.
"""

import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from experiment_copilot import analysis
from experiment_copilot.design import recompute
from experiment_copilot.models import ExperimentSpec
from experiment_copilot.report import render_design

GOLDEN = Path(__file__).parent / "golden" / "design_signup.md"
CONFIRMED = datetime(2026, 10, 24, 11, 30, tzinfo=UTC)
SECTIONS = [
    "# Experiment design: ",
    "## Request",
    "## Context",
    "## Hypothesis",
    "## Variants",
    "- **Randomization unit:**",
    "- **Measurement window:**",
    "## Metrics",
    "## Design inputs",
    "## Sample size and duration",
    "## Stopping rule",
    "## Checks at analysis time",
    "### Checked from the data",
    "### Questions you will be asked",
    "### Not checked in v0.1",
    "## Validation",
    "## Risks and how they are handled",
    "## Open questions",
    "## Assumptions",
    "## Reproducibility",
]


def designed_spec(spec_data) -> ExperimentSpec:
    spec_data["metrics"].append(
        {
            "name": "page_load_time",
            "role": "guardrail",
            "type": "unsupported",
            "definition": "Signup page load time",
            "desired_direction": "decrease",
            "note": "continuous metric",
        }
    )
    spec_data["open_questions"] = ["Does the mobile app share the signup page?"]
    spec = recompute(ExperimentSpec.model_validate(spec_data))
    # Pin the tool version so the golden file does not change on every release.
    plan = spec.plan.model_copy(update={"computed_with": "experiment-copilot TEST"})
    return spec.model_copy(update={"plan": plan, "status": "designed", "confirmed_at": CONFIRMED})


def test_matches_the_reviewed_golden_file(spec_data):
    rendered = render_design(designed_spec(spec_data))

    if os.environ.get("UPDATE_GOLDEN") == "1":
        GOLDEN.parent.mkdir(exist_ok=True)
        GOLDEN.write_text(rendered, encoding="utf-8", newline="\n")
        pytest.skip("golden file updated; review the diff before committing")
    assert rendered == GOLDEN.read_text(encoding="utf-8")


def test_has_every_section_in_order(spec_data):
    rendered = render_design(designed_spec(spec_data))

    positions = [rendered.index(section) for section in SECTIONS]
    assert positions == sorted(positions)


def test_lists_every_analysis_check(spec_data):
    rendered = render_design(designed_spec(spec_data))

    for code, text in [*analysis.DATA_CHECKS, *analysis.user_questions(21), *analysis.UNVERIFIABLE]:
        assert f"**{code}** {text}" in rendered


def test_draft_with_errors_explains_what_is_missing(spec_data):
    del spec_data["inputs"]["baseline_rate"]

    rendered = render_design(recompute(ExperimentSpec.model_validate(spec_data)))

    assert "| Status | draft |" in rendered
    assert "| Confirmed at | not confirmed |" in rendered
    assert "Not computed yet: fix the errors under Validation first." in rendered
    assert "| D004 | error | Missing input: baseline_rate. |" in rendered
    assert "| Baseline rate | - | not given |" in rendered
    assert "at least 7 days, in whole weeks" in rendered  # U01 falls back to the minimum


def test_without_daily_users_the_duration_is_marked_not_estimated(spec_data):
    del spec_data["inputs"]["daily_eligible_users"]

    rendered = render_design(recompute(ExperimentSpec.model_validate(spec_data)))

    assert "| Required duration | - |" in rendered
    assert "not estimated (daily eligible users missing)" in rendered


def test_user_text_cannot_break_a_table(spec_data):
    spec_data["variants"][0]["description"] = "Old | grey\nbutton"

    rendered = render_design(recompute(ExperimentSpec.model_validate(spec_data)))

    assert "| `A` | control | Old \\| grey button |" in rendered


def test_a_named_unit_is_used_for_counts_and_questions(spec_data):
    """D-38: an experiment on customer accounts counts accounts, not users."""
    spec_data |= {
        "randomization_unit": "고객사",
        "risks": ["입점 담당자가 대조군에도 전화할 수 있음: 대조군 목록을 주지 않는다"],
    }

    rendered = render_design(recompute(ExperimentSpec.model_validate(spec_data)))

    assert "| Control group | 14,749 고객사 |" in rendered
    assert "- **Randomization unit:** 고객사 (" in rendered
    assert "one value per 고객사)?" in rendered
    assert "- 입점 담당자가 대조군에도 전화할 수 있음" in rendered


def test_missing_context_and_window_are_shown_and_warned(spec_data):
    for name in ("context", "measurement_window"):
        spec_data.pop(name)

    rendered = render_design(recompute(ExperimentSpec.model_validate(spec_data)))

    assert "## Context\n\nNot written yet." in rendered
    assert "- **Measurement window:** not written yet" in rendered
    assert "| D016 | warning |" in rendered and "| D017 | warning |" in rendered


def test_rendering_is_deterministic(spec_data):
    spec = designed_spec(spec_data)

    assert render_design(spec) == render_design(spec)
