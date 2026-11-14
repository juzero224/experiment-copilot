"""Build the examples: the signup design with seven results CSVs and their reports, the
same experiment with two new buttons (an A/B/n test, D-68) with three, and a Korean
subscription trial experiment from its design to its report.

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
    period,
    report_html,
    storage,
    text,
)
from experiment_copilot.analysis_models import AnalysisHistory
from experiment_copilot.data import check_quality, group_counts, load_csv
from experiment_copilot.design import recompute
from experiment_copilot.models import ExperimentSpec

HERE = Path(__file__).resolve().parent
SHOWN_ROOT = Path("examples/signup")  # paths as they appear in the outputs
CONFIRMED_AT = datetime(2026, 11, 7, 0, 0, tzinfo=UTC)
SEED = 20261107
# The improvement scenario also says when each visitor was assigned (D-66): the
# recommended 14 days from FIRST_DAY, after the design was confirmed, so the period is
# checked from the data (D-72). Drawn from its own seed so the other scenarios' data stays
# the same. The signup results are analyzed after that period.
TIMED = "improvement"
FIRST_DAY, DAYS = date(2026, 11, 9), 14
SIGNUP_ANALYZED_AT = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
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


# A Korean case from start to finish: a subscription service asks whether a 14-day free
# trial converts more users to paid plans than the current 7-day one. The request is in
# Korean, so every document is too. The data is made up from a fixed seed.
TRIAL_ROOT = Path("examples/trial_ko")
TRIAL_SEED = 20261201
TRIAL_START, TRIAL_DAYS, TRIAL_DAILY = date(2026, 11, 16), 14, 1500
# Analyzed once the last user who started a trial has had the 30-day window.
TRIAL_ANALYZED_AT = datetime(2026, 12, 30, 1, 0, tzinfo=UTC)


def said(value, words: str) -> dict:
    """An input the user stated, quoted as said."""
    return {"value": value, "source": "user", "evidence": words}


TRIAL_SPEC = {
    "id": "20261113-free-trial-14d",
    "title": "무료 체험 기간 14일 연장",
    "status": "draft",
    "created_at": "2026-11-12T01:00:00+00:00",
    "updated_at": "2026-11-13T00:00:00+00:00",
    "request": "무료 체험 기간을 7일에서 14일로 늘리면 유료 전환이 늘어날까요?",
    "context": {
        "situation": "체험 사용자 중 일부만 유료로 전환하고, 체험이 짧아 핵심 기능을 다 써 보기 "
        "전에 끝난다는 문의가 많다",
        "decision": "무료 체험 기간을 14일로 바꿀지",
    },
    "hypothesis": {
        "change": "무료 체험 기간을 7일에서 14일로 늘린다",
        "population": "가입 후 무료 체험을 시작한 신규 사용자",
        "exposure_trigger": "무료 체험 시작",
        "expected_effect": "체험 중에 핵심 기능을 충분히 써 보고 유료로 전환하는 사용자가 늘어난다",
        "null_hypothesis": "두 그룹의 체험 시작 후 30일 안 유료 전환율이 같다",
        "alternative_hypothesis": "두 그룹의 체험 시작 후 30일 안 유료 전환율이 다르다",
    },
    "variants": [
        {"key": "A", "role": "control", "description": "지금처럼 7일 무료 체험"},
        {"key": "B", "role": "treatment", "description": "14일 무료 체험"},
    ],
    "metrics": [
        {
            "name": "paid",
            "role": "primary",
            "type": "binary",
            "definition": "무료 체험 시작 후 30일 안에 유료 결제를 한 사용자의 비율",
            "desired_direction": "increase",
            "data_source": "결제 시스템의 첫 결제 기록",
        },
        {
            "name": "refund_request",
            "role": "guardrail",
            "type": "binary",
            "definition": "체험 시작 후 30일 안에 첫 결제의 환불을 요청한 사용자의 비율",
            "desired_direction": "decrease",
            "data_source": "고객센터의 환불 요청 기록",
        },
        {
            "name": "first_month_revenue",
            "role": "secondary",
            "type": "continuous",
            "definition": "체험 시작 후 30일 안에 결제한 금액(원), 결제하지 않았으면 0",
            "desired_direction": "increase",
            "data_source": "결제 시스템의 결제 금액",
        },
    ],
    "segments": [{"column": "channel", "description": "가입 경로(검색, 광고, 추천)"}],
    "randomization_unit": "user",
    "measurement_window": "무료 체험 시작 후 30일",
    "assignment_source": "체험 시작 때 기록되는 실험 배정 테이블(사용자 ID, 그룹, 시작 시각)",
    "risks": [
        "같은 사람이 다른 계정으로 다시 체험할 수 있음: 결제 수단 기준으로 중복 체험을 막는다",
        "실험 중 요금제나 가격이 바뀔 수 있음: 실험 기간에는 요금제를 바꾸지 않는다",
    ],
    "open_questions": [],
    "assumptions": ["체험 기간 말고는 두 그룹의 가입·결제 화면이 같다"],
    "inputs": {
        "baseline_rate": said(0.08, "지금 체험 사용자의 8% 정도가 유료로 전환해요"),
        "mde": said(0.15, "전환율이 상대적으로 15%는 올라야 바꿀 가치가 있어요"),
        "mde_type": said("relative", "전환율이 상대적으로 15%는 올라야 바꿀 가치가 있어요"),
        "daily_eligible_users": said(1500, "하루에 1,500명 정도가 무료 체험을 시작해요"),
        "guardrails": {
            "refund_request": {
                "margin": said(0.01, "환불 요청이 1%p 넘게 늘면 받아들일 수 없어요"),
                "margin_type": said("absolute", "환불 요청이 1%p 넘게 늘면 받아들일 수 없어요"),
                "baseline_rate": said(0.015, "환불 요청은 지금 1.5% 정도예요"),
            }
        },
    },
}
# Signups by channel: (share, paid rate with 7 days, paid rate with 14 days).
TRIAL_CHANNELS = {
    "검색": (0.45, 0.080, 0.090),
    "광고": (0.35, 0.070, 0.100),
    "추천": (0.20, 0.100, 0.105),
}
TRIAL_PLATFORMS = (("ios", 0.40), ("android", 0.45), ("web", 0.15))
TRIAL_REFUND = {"A": 0.19, "B": 0.18}  # share of paying users who ask for a refund
TRIAL_PLANS = ((9900, 0.65), (19900, 0.35))  # monthly plans in won


def trial_csv(rng) -> str:
    """One row per user who started a trial, in the order they started it."""
    names = list(TRIAL_CHANNELS)
    shares = [TRIAL_CHANNELS[n][0] for n in names]
    lines = ["user_id,variant,paid,refund_request,first_month_revenue,channel,platform,assigned_at"]
    users = TRIAL_DAYS * TRIAL_DAILY
    for i in range(users):
        day = TRIAL_START + timedelta(days=i * TRIAL_DAYS // users)
        variant = "A" if rng.random() < 0.5 else "B"
        channel = names[rng.choice(len(names), p=shares)]
        platform = TRIAL_PLATFORMS[rng.choice(3, p=[w for _, w in TRIAL_PLATFORMS])][0]
        rate = TRIAL_CHANNELS[channel][1 if variant == "A" else 2]
        paid = rng.random() < rate
        refund = paid and rng.random() < TRIAL_REFUND[variant]
        plan = TRIAL_PLANS[rng.choice(2, p=[w for _, w in TRIAL_PLANS])][0]
        lines.append(
            f"u{i + 1:06d},{variant},{int(paid)},{int(refund)},{plan if paid else 0},"
            f"{channel},{platform},{day.isoformat()}"
        )
    return "\n".join(lines) + "\n"


def main_trial(root: Path = HERE / "trial_ko") -> None:
    """The Korean case: the draft design confirmed as `validate --confirm` would, then its
    results analyzed once after the measurement window."""
    draft = ExperimentSpec.model_validate(TRIAL_SPEC)
    confirmed_at = datetime(2026, 11, 13, 0, 0, tzinfo=UTC)
    spec = recompute(draft).model_copy(update={"status": "designed", "confirmed_at": confirmed_at})
    if any(issue.severity == "error" for issue in spec.validation):
        sys.exit(f"trial_ko: the design has errors: {spec.validation}")
    storage.save_spec(spec, root / "spec.json")
    storage.save_text(root / "design.md", design_report.render_design(spec))
    storage.save_text(root / "data" / "results.csv", trial_csv(np.random.default_rng(TRIAL_SEED)))
    analyze(root, spec, "results", YES, "LAUNCH_CANDIDATE", TRIAL_ROOT, TRIAL_ANALYZED_AT)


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
        results[name] = analyze(root, spec, name, YES, expected, analyzed_at=SIGNUP_ANALYZED_AT)

    # The improvement scenario again, as one row per variant with totals (D-53).
    loaded = load_csv(root / "data" / "improvement.csv")
    users, conversions = group_counts(loaded, spec, check_quality(loaded, spec))
    totals = ["variant,users,signup,had_error"] + [
        f"{key},{n},{conversions['signup'][key]},{conversions['had_error'][key]}"
        for key, n in users.items()
    ]
    storage.save_text(root / "data" / "improvement_totals.csv", "\n".join(totals) + "\n")
    same = analyze(
        root,
        spec,
        "improvement_totals",
        YES_TOTALS,
        "LAUNCH_CANDIDATE",
        analyzed_at=SIGNUP_ANALYZED_AT,
    )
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
    analyzed_at: datetime = CONFIRMED_AT,
):
    """Analyze data/<name>.csv and save output/<name>/; stop if the decision is not expected
    (with several treatments, each treatment's decision)."""
    shown_csv = shown_root / "data" / f"{name}.csv"
    loaded = load_csv(root / "data" / f"{name}.csv")
    # Each scenario is the experiment's first analysis, as `analyze` would see it (D-64).
    quality = check_quality(loaded, spec)
    if period.measure(loaded, spec, quality, text.language(spec.request)).days is not None:
        answers = {code: a for code, a in answers.items() if code != "U01"}  # V04 (D-72)
    result = analysis.analyze(spec, loaded, quality, answers, analyzed_at, AnalysisHistory())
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
    main_trial()
