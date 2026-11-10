"""Build the signup example: a confirmed design, six results CSVs and their reports.

Run from anywhere with `uv run python examples/generate.py`. The data comes from a fixed
seed, so every run writes the same files. Each scenario must land on its intended
decision, or the script stops with an error.

The outputs are what `expcopilot analyze <csv> --spec examples/signup/spec.json --no-llm`
gives when every question is answered yes.
"""

import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from experiment_copilot import analysis, analysis_report, checks, report, storage
from experiment_copilot.data import check_quality, load_csv
from experiment_copilot.design import recompute
from experiment_copilot.models import ExperimentSpec

HERE = Path(__file__).resolve().parent
SHOWN_ROOT = Path("examples/signup")  # paths as they appear in the outputs
CONFIRMED_AT = datetime(2026, 11, 7, 0, 0, tzinfo=UTC)
SEED = 20261107
YES = {code: "yes" for code, _ in checks.user_questions(None)}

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
        },
        {
            "name": "had_error",
            "role": "guardrail",
            "type": "binary",
            "definition": "Share of visitors who hit an error during signup",
            "desired_direction": "decrease",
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


def results_csv(rng, users_a, users_b, signup_a, signup_b, error_a, error_b, cross) -> str:
    lines = ["user_id,variant,signup,had_error"]
    for key, users, signup, error in (
        ("A", users_a, signup_a, error_a),
        ("B", users_b, signup_b, error_b),
    ):
        signed_up = rng.random(users) < signup
        errored = rng.random(users) < error
        lines += [
            f"{key}{i:05d},{key},{int(s)},{int(e)}"
            for i, (s, e) in enumerate(zip(signed_up, errored, strict=True))
        ]
    lines += [f"A{i:05d},B,0,0" for i in range(cross)]  # the same users again, in group B
    return "\n".join(lines) + "\n"


def main(root: Path = HERE / "signup") -> None:
    spec = recompute(ExperimentSpec.model_validate(SPEC))
    storage.save_spec(spec, root / "spec.json")
    storage.save_text(root / "design.md", report.render_design(spec))

    rng = np.random.default_rng(SEED)
    for name, (*shape, cross, expected) in SCENARIOS.items():
        csv_path = root / "data" / f"{name}.csv"
        storage.save_text(csv_path, results_csv(rng, *shape, cross))
        shown_csv = SHOWN_ROOT / "data" / f"{name}.csv"

        loaded = load_csv(csv_path)
        result = analysis.analyze(spec, loaded, check_quality(loaded, spec), YES, CONFIRMED_AT)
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
        storage.save_text(
            out / "report.md",
            analysis_report.render_report(result, spec, spec_path=spec_shown, command=command),
        )
        print(f"{name}: {result.decision.code}")


if __name__ == "__main__":
    main()
