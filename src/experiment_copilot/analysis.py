"""Analysis: statistical result -> experiment validity -> decision guidance (§6.7).

The wording here is shared by design.md, which lists the checks before the experiment
runs, and by `analyze`, which runs them, so both always say the same thing. Every
judgment is made by these rules; an LLM interpretation can never change one (§5.6).
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Literal

from experiment_copilot import __version__, config, stats
from experiment_copilot.models import (
    AnalysisResult,
    Check,
    Decision,
    ExperimentSpec,
    MetricResult,
    Validity,
)

if TYPE_CHECKING:  # data loads pandas, which every CLI command would otherwise pay for
    from experiment_copilot import data

Answer = Literal["yes", "no", "unknown"]

# (a) Checked from the results CSV and the spec.
DATA_CHECKS = (
    ("Q01", "The results CSV has the id, variant and metric columns."),
    ("Q02", "No id, variant or metric value is missing."),
    ("Q03", "Every variant value is one defined in this design."),
    ("Q04", "Metric values are 0/1 (or true/false)."),
    ("Q05", "No id appears twice in the same group."),
    ("Q06", "No id appears in both groups."),
    ("Q07", "Every group has at least one row."),
    (
        "V01",
        "The group sizes fit the planned split "
        f"(sample ratio mismatch if the chi-square p-value is below {config.SRM_P_THRESHOLD:g}).",
    ),
    ("V02", "Both groups reached the planned sample size."),
)

# (c) Not checked in v0.1; always listed as not checked.
UNVERIFIABLE = (
    ("N01", "Whether assignment was truly random (the SRM check only tests the split)."),
    (
        "N02",
        "Whether each id is one real person or account (device or login changes can split "
        "one into several ids).",
    ),
    ("N03", "Interference between groups, and overlap with other experiments."),
    ("N04", "Whether exposure logging is accurate (only users who saw a variant are counted)."),
    ("N05", "Whether bots and internal traffic were filtered out."),
    ("N06", "Novelty effects, seasonality and outside events."),
)

# §6.7.3 display wording; nothing stronger may be shown for a decision (§10.4).
DECISION_LABELS = {
    "HOLD": "On hold — do not make a decision from this result",
    "DO_NOT_LAUNCH": "Launch not recommended",
    "LAUNCH_CANDIDATE": "Candidate for launch review — the final decision is yours",
    "NO_CLEAR_BENEFIT": "No evidence of improvement — this does not prove there is no effect",
}

# §6.7.5 default next actions, shown with or without an LLM.
NEXT_ACTIONS = {
    "quality": "Fix the data problems listed under the data checks in the source data, then "
    "analyze again.",
    "srm": "Check the assignment and logging logic. Do not use this result.",
    "user_no": "The experiment did not run as designed. Consider running it again.",
    "sample": "Keep the experiment running until both groups reach the planned sample size. "
    "Do not draw conclusions from interim results (peeking).",
    "user_unknown": 'Check the items you answered "don\'t know", then analyze again.',
    "not_testable": "The sample is too small for the test to be reliable. More data is needed.",
    "hold_degradation": "A metric got significantly worse in this result. It may be a false "
    "alarm, but if you are worried about harm, deciding whether to stop the experiment is "
    "up to you.",
    "DO_NOT_LAUNCH": "Do not launch. Look into the cause. If a guardrail got worse, decide "
    "explicitly whether to accept that trade-off and write the decision down.",
    "LAUNCH_CANDIDATE": 'Review the "Check before launch" list, then make the decision yourself.',
    "NO_CLEAR_BENEFIT": "Look at the confidence interval: effects smaller than the MDE may have "
    "gone undetected. Revisit the hypothesis.",
}


def user_questions(recommended_days: int | None, unit: str = "user") -> list[tuple[str, str]]:
    """(b) Questions asked at analysis time; "yes" means the condition was kept."""
    days = recommended_days if recommended_days is not None else config.MIN_DURATION_DAYS
    return [
        ("U01", f"Did the experiment run for at least {days} days, in whole weeks?"),
        (
            "U02",
            "Did you avoid stopping the experiment or drawing conclusions before both groups "
            "reached the planned sample size?",
        ),
        (
            "U03",
            "Did the variants, the split between groups, and the eligibility rules stay the "
            "same for the whole experiment?",
        ),
        (
            "U04",
            "Were the metric values in the CSV computed as defined in this design "
            f"(behavior after exposure, one value per {unit})?",
        ),
    ]


def analyze(
    spec: ExperimentSpec,
    loaded: data.LoadedCsv,
    quality: data.Quality,
    answers: dict[str, Answer],
    analyzed_at: datetime,
) -> AnalysisResult:
    """The full analysis of a confirmed design. Answers missing from `answers` are unknown.

    When a data quality check fails nothing else is computed and no question counts.
    """
    from experiment_copilot import data

    plan = spec.plan
    if spec.status != "designed" or plan is None:
        raise ValueError("analysis needs a confirmed design (status: designed)")
    questions = user_questions(plan.recommended_days, spec.randomization_unit)
    unexpected = set(answers) - {code for code, _ in questions}
    if unexpected or not set(answers.values()) <= {"yes", "no", "unknown"}:
        raise ValueError(f"unexpected answers: {answers}")

    descriptions = dict(DATA_CHECKS)
    checks = [_quality_check(code, descriptions[code], quality) for code in data.QUALITY_CODES]
    srm, metrics = None, []
    if quality.passed:
        control, treatment = _roles(spec)
        users, conversions = data.group_counts(loaded, spec, quality)
        share = spec.inputs.treatment_share.value
        srm = stats.srm_check(
            {control: users[control], treatment: users[treatment]},
            {control: 1 - share, treatment: share},
        )
        reached = users[control] >= plan.n_control and users[treatment] >= plan.n_treatment
        checks += [
            _data_check("V01", descriptions["V01"], not srm.detected, "invalid"),
            _data_check("V02", descriptions["V02"], reached, "incomplete"),
        ]
        for metric in spec.metrics:
            if metric.type != "binary":
                continue
            counts = conversions[metric.name]
            metrics.append(
                stats.compare_proportions(
                    metric.name,
                    metric.role,
                    metric.desired_direction,
                    stats.group_stats(control, users[control], counts[control]),
                    stats.group_stats(treatment, users[treatment], counts[treatment]),
                    spec.inputs.alpha.value,
                )
            )
        checks += [
            _user_check(code, text, answers.get(code, "unknown")) for code, text in questions
        ]
    else:
        not_run = "Not checked because a data quality check failed."
        checks += [
            Check(
                code=code, kind="data", status="skipped", effect="none", message=f"{text} {not_run}"
            )
            for code, text in DATA_CHECKS[len(data.QUALITY_CODES) :]
        ]
        checks += [
            Check(
                code=code,
                kind="user",
                status="skipped",
                effect="none",
                message=f"{text} Not asked because a data quality check failed.",
            )
            for code, text in questions
        ]
    checks += [
        Check(code=code, kind="unverifiable", status="not_checked", effect="none", message=text)
        for code, text in UNVERIFIABLE
    ]

    validity = Validity(status=_validity_status(checks), checks=checks)
    return AnalysisResult(
        spec_id=spec.id,
        analyzed_at=analyzed_at,
        tool_version=__version__,
        input=loaded.info,
        planned={"n_control": plan.n_control, "n_treatment": plan.n_treatment},
        srm=srm,
        metrics=metrics,
        validity=validity,
        decision=decide(spec, validity, metrics),
    )


def decide(spec: ExperimentSpec, validity: Validity, metrics: list[MetricResult]) -> Decision:
    """Decision guidance (§6.7.3): the first rule that applies, from the top."""
    primary = next((m for m in metrics if m.role == "primary"), None)
    guardrails = [m for m in metrics if m.role == "guardrail"]
    worse = [m.metric for m in metrics if m.role != "secondary" and m.outcome == "degradation"]

    if validity.status != "valid" or primary is None or primary.outcome == "not_testable":
        return _hold(validity, primary, worse)

    worse_guardrails = [m.metric for m in guardrails if m.outcome == "degradation"]
    if primary.outcome == "degradation" or worse_guardrails:
        reasons = [f"Guardrail `{name}` got significantly worse." for name in worse_guardrails]
        if primary.outcome == "degradation":
            reasons.insert(0, "The primary metric got significantly worse.")
        return _decision("DO_NOT_LAUNCH", reasons)

    if primary.outcome == "improvement":
        reasons = [
            "The primary metric improved significantly.",
            "Every data check passed and every question was answered yes.",
            "No guardrail got significantly worse. That is not evidence that the guardrails "
            "are unaffected; review their worst-case changes.",
        ]
        return _decision("LAUNCH_CANDIDATE", reasons, _before_launch(spec, guardrails))

    mde = abs(spec.plan.absolute_effect) if spec.plan else None
    low, high = primary.abs_ci
    if mde is not None and -mde < low and high < mde:
        bound = (
            "The whole confidence interval is smaller than the MDE in both directions, so an "
            "effect as large as the MDE is unlikely."
        )
    else:
        bound = "This is not evidence that there is no effect."
    return _decision(
        "NO_CLEAR_BENEFIT", ["The primary metric did not change significantly.", bound]
    )


def _hold(validity: Validity, primary: MetricResult | None, worse: list[str]) -> Decision:
    by_status = {
        status: [c for c in validity.checks if c.status == status] for status in ("fail", "unknown")
    }
    failed = {c.code for c in by_status["fail"]}
    quality = sorted(code for code in failed if code.startswith("Q"))
    user_no = sorted(c.code for c in by_status["fail"] if c.kind == "user")
    unknown = [c.code for c in by_status["unknown"]]

    reasons, actions = [], []
    if quality:
        reasons.append(f"Data quality checks failed: {', '.join(quality)}.")
        actions.append(NEXT_ACTIONS["quality"])
    if "V01" in failed:
        reasons.append("Sample ratio mismatch (V01): the group sizes do not fit the planned split.")
        actions.append(NEXT_ACTIONS["srm"])
    if user_no:
        reasons.append(f'You answered "no" to: {", ".join(user_no)}.')
        actions.append(NEXT_ACTIONS["user_no"])
    if "V02" in failed:
        reasons.append("The planned sample size was not reached (V02).")
        actions.append(NEXT_ACTIONS["sample"])
    if unknown:
        reasons.append(f'You answered "don\'t know" to: {", ".join(unknown)}.')
        actions.append(NEXT_ACTIONS["user_unknown"])
    if primary is not None and primary.outcome == "not_testable":
        reasons.append(
            "The primary metric could not be tested (too few conversions or non-conversions "
            "in a group)."
        )
        actions.append(NEXT_ACTIONS["not_testable"])
    if worse:
        reasons.append(
            f"Warning: {', '.join(f'`{name}`' for name in worse)} got significantly worse in "
            "this result."
        )
        actions.append(NEXT_ACTIONS["hold_degradation"])
    return Decision(code="HOLD", reasons=reasons, before_launch=[], next_actions=actions)


def _decision(code: str, reasons: list[str], before_launch: list[str] | None = None) -> Decision:
    return Decision(
        code=code,
        reasons=reasons,
        before_launch=before_launch or [],
        next_actions=[NEXT_ACTIONS[code]],
    )


def _before_launch(spec: ExperimentSpec, guardrails: list[MetricResult]) -> list[str]:
    items = []
    for result in guardrails:
        if result.outcome == "not_testable":
            items.append(
                f"Guardrail `{result.metric}` could not be tested (too few conversions or "
                "non-conversions); check it by hand."
            )
        elif result.worst_case_degradation is not None:
            items.append(
                f"Guardrail `{result.metric}`: a worsening up to its worst-case change cannot "
                "be ruled out; decide whether you can accept it."
            )
    items += [
        f"Guardrail `{m.name}` is not analyzed in v0.1; check it by hand."
        for m in spec.metrics
        if m.role == "guardrail" and m.type == "unsupported"
    ]
    items += [
        "The items this analysis did not check (N01–N06).",
        "What the lower end of the primary metric's confidence interval would mean for your "
        "business.",
    ]
    return items


def _roles(spec: ExperimentSpec) -> tuple[str, str]:
    by_role = {variant.role: variant.key for variant in spec.variants}
    return by_role["control"], by_role["treatment"]


def _quality_check(code: str, text: str, quality: data.Quality) -> Check:
    if code in quality.skipped:
        return Check(
            code=code,
            kind="data",
            status="skipped",
            effect="none",
            message=f"{text} Not checked because Q01 failed.",
        )
    problem = quality.failures.get(code)
    return _data_check(
        code, text if problem is None else f"{text} {problem}", problem is None, "invalid"
    )


def _data_check(
    code: str, message: str, passed: bool, effect: Literal["incomplete", "invalid"]
) -> Check:
    return Check(
        code=code,
        kind="data",
        status="pass" if passed else "fail",
        effect="none" if passed else effect,
        message=message,
    )


def _user_check(code: str, question: str, answer: Answer) -> Check:
    status, effect = {
        "yes": ("pass", "none"),
        "no": ("fail", "invalid"),
        "unknown": ("unknown", "incomplete"),
    }[answer]
    return Check(code=code, kind="user", status=status, effect=effect, message=question)


def _validity_status(checks: list[Check]) -> Literal["valid", "incomplete", "invalid"]:
    effects = {check.effect for check in checks}
    if "invalid" in effects:
        return "invalid"
    return "incomplete" if "incomplete" in effects else "valid"
