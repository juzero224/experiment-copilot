"""Build the examples: the signup design with seven results CSVs and their reports, and
the same experiment with two new buttons (an A/B/n test, D-68) with three.

Run from anywhere with `uv run python examples/generate.py`. The data comes from fixed
seeds, so every run writes the same files. Each scenario must land on its intended
decision (for each treatment), or the script stops with an error.

The outputs are what `expcopilot analyze <csv> --spec examples/<example>/spec.json
--no-llm` gives when every question is answered yes. `improvement_totals.csv` is the
improvement scenario as an aggregated CSV (D-53): it must give the same statistics and
decision.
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


# The same experiment with two new buttons (D-68): every group gets a third of the
# visitors, and each button is compared with the current one at 0.05 / 2.
ABN_ROOT = Path("examples/buttons_abn")
ABN_SEED = 20261114
ABN_SPEC = SPEC | {
    "id": "20261114-signup-buttons",
    "title": "Two new signup buttons",
    "request": "Does either of two new signup button designs raise the signup rate?",
    "context": {
        "situation": "About 10% of visitors to the signup page complete signup",
        "decision": "Whether to replace the signup button, and with which new design",
    },
    "hypothesis": SPEC["hypothesis"]
    | {
        "change": "Replace the signup button with one of two new designs",
        "null_hypothesis": "The signup completion rate is the same for each new button as "
        "for the current one",
        "alternative_hypothesis": "The signup completion rate of a new button differs from "
        "the current one's",
    },
    "variants": [
        {"key": "A", "role": "control", "description": "Current button"},
        {"key": "B", "role": "treatment", "description": "New button design"},
        {"key": "C", "role": "treatment", "description": "Larger current button"},
    ],
    # Registered before the experiment (D-69): the analysis shows signups by platform.
    "segments": [{"column": "platform", "description": "The visitor's device: ios or android"}],
}
# name -> {variant: (users, signup rate, error rate)}, then each treatment's decision
ABN_SCENARIOS = {
    "one_better": (
        {"A": (4700, 0.100, 0.010), "B": (4700, 0.125, 0.010), "C": (4700, 0.100, 0.010)},
        {"B": "LAUNCH_CANDIDATE", "C": "NO_CLEAR_BENEFIT"},
    ),
    "both_better": (
        {"A": (4700, 0.100, 0.010), "B": (4700, 0.125, 0.010), "C": (4700, 0.125, 0.010)},
        {"B": "LAUNCH_CANDIDATE", "C": "LAUNCH_CANDIDATE"},
    ),
    "one_harms": (
        {"A": (4700, 0.100, 0.010), "B": (4700, 0.125, 0.025), "C": (4700, 0.125, 0.010)},
        {"B": "DO_NOT_LAUNCH", "C": "LAUNCH_CANDIDATE"},
    ),
}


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


def main_abn(root: Path = HERE / "buttons_abn") -> None:
    """The A/B/n example (D-68): one control and two new buttons."""
    spec = recompute(ExperimentSpec.model_validate(ABN_SPEC))
    storage.save_spec(spec, root / "spec.json")
    storage.save_text(root / "design.md", design_report.render_design(spec))
    rng = np.random.default_rng(ABN_SEED)
    devices = np.random.default_rng(ABN_SEED + 1)  # its own seed: the metrics stay the same
    for name, (groups, expected) in ABN_SCENARIOS.items():
        lines = ["user_id,variant,signup,had_error,platform"]
        for key, (users, signup, error) in groups.items():
            signed_up = rng.random(users) < signup
            errored = rng.random(users) < error
            ios = devices.random(users) < 0.5
            lines += [
                f"{key}{i:05d},{key},{int(s)},{int(e)},{'ios' if d else 'android'}"
                for i, (s, e, d) in enumerate(zip(signed_up, errored, ios, strict=True))
            ]
        storage.save_text(root / "data" / f"{name}.csv", "\n".join(lines) + "\n")
        analyze(root, spec, name, YES, expected, ABN_ROOT)


def analyze(
    root: Path,
    spec: ExperimentSpec,
    name: str,
    answers: dict,
    expected: str | dict[str, str],
    shown_root: Path = SHOWN_ROOT,
):
    """Analyze data/<name>.csv and save output/<name>/; stop if the decision is not expected
    (with several treatments, each treatment's decision)."""
    shown_csv = shown_root / "data" / f"{name}.csv"
    loaded = load_csv(root / "data" / f"{name}.csv")
    # Each scenario is the experiment's first analysis, as `analyze` would see it (D-64).
    quality = check_quality(loaded, spec)
    result = analysis.analyze(spec, loaded, quality, answers, CONFIRMED_AT, AnalysisHistory())
    result = result.model_copy(
        # "/" on every OS, so the outputs do not depend on where they were generated.
        update={"input": result.input.model_copy(update={"path": shown_csv.as_posix()})}
    )
    got = (
        {d.treatment: d.decision.code for d in result.decisions}
        if result.decisions is not None
        else result.decision.code
    )
    if got != expected:
        sys.exit(f"{name}: expected {expected}, got {got}")

    spec_shown = (shown_root / "spec.json").as_posix()
    command = f"expcopilot analyze {shown_csv.as_posix()} --spec {spec_shown} --no-llm"
    out = root / "output" / name
    storage.save_text(out / "analysis.json", result.model_dump_json(indent=2) + "\n")
    report_md = analysis_report.render_report(result, spec, spec_path=spec_shown, command=command)
    storage.save_text(out / "report.md", report_md)
    storage.save_text(out / "report.html", report_html.document(result, spec, report_md))
    print(f"{name}: {got}")
    return result


if __name__ == "__main__":
    main()
    main_abn()
