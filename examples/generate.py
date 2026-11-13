"""Build the signup example: a confirmed design, seven results CSVs and their reports.

Run from anywhere with `uv run python examples/generate.py`. The data comes from a fixed
seed, so every run writes the same files. Each scenario must land on its intended
decision, or the script stops with an error.

The outputs are what `expcopilot analyze <csv> --spec examples/signup/spec.json --no-llm`
gives when every question is answered yes. `improvement_totals.csv` is the improvement
scenario as an aggregated CSV (D-53): it must give the same statistics and decision.
"""

import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np

from experiment_copilot import (
    analysis,
    analysis_report,
    checks,
    design_report,
    report_html,
    storage,
)
from experiment_copilot.analysis_models import AnalysisHistory
from experiment_copilot.data import check_quality, group_counts, load_csv
from experiment_copilot.design import recompute
from experiment_copilot.models import ExperimentSpec

HERE = Path(__file__).resolve().parent
SHOWN_ROOT = Path("examples/signup")  # paths as they appear in the outputs
CONFIRMED_AT = datetime(2026, 11, 7, 0, 0, tzinfo=UTC)
SEED = 20261107
# The improvement scenario also says when each visitor was assigned (D-66): 14 days from
# FIRST_DAY, drawn from its own seed so the other scenarios' data stays the same.
TIMED = "improvement"
FIRST_DAY, DAYS = date(2026, 10, 24), 14
YES = {code: "yes" for code, _ in checks.user_questions(None)}
YES_TOTALS = {code: "yes" for code, _ in checks.user_questions(None, aggregated=True)}

SPEC = {
    "id": "20261107-signup-button",
    "title": "Signup button redesign",
    "status": "designed",
    "created_at": "2026-11-07T00:00:00+00:00",
    "updated_at": "2026-11-07T00:00:00+00:00",
    "confirmed_at": "2026-11-07T00:00:00+00:00",
    "request": "Will a new signup button design raise the signup rate?",
    "context": {
        "situation": "About 10% of visitors to the signup page complete signup",
        "decision": "Whether to replace the signup button with the new design",
    },
    "measurement_window": "Signup within 7 days of the first view of the signup page",
    "assignment_source": "The experiment assignment table: visitor id, button, first view time",
    "risks": [
        "Returning visitors could see both buttons; assignment is stored per visitor",
        "A release during the test could change the page; no other signup changes ship",
    ],
    "hypothesis": {
        "change": "Replace the signup button with the new design",
        "population": "Visitors who reach the signup page",
        "exposure_trigger": "First view of the signup page during the experiment",
        "expected_effect": "More visitors complete signup",
        "null_hypothesis": "The signup completion rate is the same for both buttons",
        "alternative_hypothesis": "The signup completion rate differs between the buttons",
    },
    "variants": [
        {"key": "A", "role": "control", "description": "Current button"},
        {"key": "B", "role": "treatment", "description": "New button"},
    ],
    "metrics": [
        {
            "name": "signup",
            "role": "primary",
            "type": "binary",
            "definition": "Share of visitors who complete signup",
            "desired_direction": "increase",
            "data_source": "The signup_completed event in the product analytics log",
        },
        {
            "name": "had_error",
            "role": "guardrail",
            "type": "binary",
            "definition": "Share of visitors who hit an error during signup",
            "desired_direction": "decrease",
            "data_source": "The signup_error event in the product analytics log",
        },
    ],
    "inputs": {
        "baseline_rate": {"value": 0.10, "source": "user", "evidence": "about 10% sign up now"},
        "mde": {"value": 0.20, "source": "user", "evidence": "a 20% relative lift"},
        "mde_type": {"value": "relative", "source": "user", "evidence": "a 20% relative lift"},
        "daily_eligible_users": {
            "value": 1000,
            "source": "user",
            "evidence": "1,000 new visitors a day",
        },
    },
}

# name -> (users A, users B, signup A, signup B, error A, error B, extra rows, decision)
SCENARIOS = {
    "improvement": (4000, 4000, 0.100, 0.125, 0.010, 0.010, 0, "LAUNCH_CANDIDATE"),
    "no_effect": (4000, 4000, 0.100, 0.100, 0.010, 0.010, 0, "NO_CLEAR_BENEFIT"),
    "under_sample": (2000, 2000, 0.100, 0.125, 0.010, 0.010, 0, "HOLD"),
    "srm": (4400, 3600, 0.100, 0.125, 0.010, 0.010, 0, "HOLD"),
    "cross_assigned": (4000, 4000, 0.100, 0.125, 0.010, 0.010, 3, "HOLD"),
    "guardrail_worse": (4000, 4000, 0.100, 0.125, 0.010, 0.025, 0, "DO_NOT_LAUNCH"),
}


def results_csv(
    rng, users_a, users_b, signup_a, signup_b, error_a, error_b, cross, days=None
) -> str:
    """The rows; with `days` (a generator), an assigned_at date for each visitor too."""
    lines = ["user_id,variant,signup,had_error" + (",assigned_at" if days else "")]
    for key, users, signup, error in (
        ("A", users_a, signup_a, error_a),
        ("B", users_b, signup_b, error_b),
    ):
        signed_up = rng.random(users) < signup
        errored = rng.random(users) < error
        when = (
            [f",{FIRST_DAY + timedelta(days=int(d))}" for d in days.integers(0, DAYS, users)]
            if days
            else [""] * users
        )
        lines += [
            f"{key}{i:05d},{key},{int(s)},{int(e)}{w}"
            for i, (s, e, w) in enumerate(zip(signed_up, errored, when, strict=True))
        ]
    lines += [f"A{i:05d},B,0,0" for i in range(cross)]  # the same users again, in group B
    return "\n".join(lines) + "\n"


def main(root: Path = HERE / "signup") -> None:
    spec = recompute(ExperimentSpec.model_validate(SPEC))
    storage.save_spec(spec, root / "spec.json")
    storage.save_text(root / "design.md", design_report.render_design(spec))

    rng = np.random.default_rng(SEED)
    results = {}
    for name, (*shape, cross, expected) in SCENARIOS.items():
        csv_path = root / "data" / f"{name}.csv"
        days = np.random.default_rng(SEED + 1) if name == TIMED else None
        storage.save_text(csv_path, results_csv(rng, *shape, cross, days))
        results[name] = analyze(root, spec, name, YES, expected)

    # The improvement scenario again, as one row per variant with totals (D-53).
    loaded = load_csv(root / "data" / "improvement.csv")
    users, conversions = group_counts(loaded, spec, check_quality(loaded, spec))
    totals = ["variant,users,signup,had_error"] + [
        f"{key},{n},{conversions['signup'][key]},{conversions['had_error'][key]}"
        for key, n in users.items()
    ]
    storage.save_text(root / "data" / "improvement_totals.csv", "\n".join(totals) + "\n")
    same = analyze(root, spec, "improvement_totals", YES_TOTALS, "LAUNCH_CANDIDATE")
    if same.metrics != results["improvement"].metrics:
        sys.exit("improvement_totals: the statistics differ from the rows per user")


def analyze(root: Path, spec: ExperimentSpec, name: str, answers: dict, expected: str):
    """Analyze data/<name>.csv and save output/<name>/; stop if the decision is not expected."""
    shown_csv = SHOWN_ROOT / "data" / f"{name}.csv"
    loaded = load_csv(root / "data" / f"{name}.csv")
    # Each scenario is the experiment's first analysis, as `analyze` would see it (D-64).
    quality = check_quality(loaded, spec)
    result = analysis.analyze(spec, loaded, quality, answers, CONFIRMED_AT, AnalysisHistory())
    result = result.model_copy(
        # "/" on every OS, so the outputs do not depend on where they were generated.
        update={"input": result.input.model_copy(update={"path": shown_csv.as_posix()})}
    )
    if result.decision.code != expected:
        sys.exit(f"{name}: expected {expected}, got {result.decision.code}")

    spec_shown = (SHOWN_ROOT / "spec.json").as_posix()
    command = f"expcopilot analyze {shown_csv.as_posix()} --spec {spec_shown} --no-llm"
    out = root / "output" / name
    storage.save_text(out / "analysis.json", result.model_dump_json(indent=2) + "\n")
    report_md = analysis_report.render_report(result, spec, spec_path=spec_shown, command=command)
    storage.save_text(out / "report.md", report_md)
    storage.save_text(out / "report.html", report_html.document(result, spec, report_md))
    print(f"{name}: {result.decision.code}")
    return result


if __name__ == "__main__":
    main()
