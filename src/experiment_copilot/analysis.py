"""Analysis: statistical result -> experiment validity -> decision guidance (§6.7).

The wording here is shared by design.md, which lists the checks before the experiment
runs, and by `analyze`, which runs them, so both always say the same thing. It is
written in English and translated by text.tr into the request's language (D-41). Every
judgment is made by these rules; an LLM interpretation can never change one (§5.6).
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Literal

from experiment_copilot import __version__, config, stats, text
from experiment_copilot.models import (
    AnalysisResult,
    AssumedBaseline,
    Check,
    Decision,
    ExperimentSpec,
    MetricResult,
    Provisional,
    Validity,
)

if TYPE_CHECKING:  # data loads pandas, which every CLI command would otherwise pay for
    from experiment_copilot import data

Answer = Literal["yes", "no", "unknown"]

# (a) Checked from the results CSV and the spec; data_checks() fills in the threshold.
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
        "(sample ratio mismatch if the chi-square p-value is below {threshold}).",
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


def data_checks(lang: str = "en") -> list[tuple[str, str]]:
    """(a) The data checks as shown to the user."""
    threshold = f"{config.SRM_P_THRESHOLD:g}"
    return [(code, text.tr(lang, check, threshold=threshold)) for code, check in DATA_CHECKS]


def user_questions(
    recommended_days: int | None, unit: str = "user", lang: str = "en"
) -> list[tuple[str, str]]:
    """(b) Questions asked at analysis time; "yes" means the condition was kept.

    unit is the randomization unit as written in text (text.unit_name).
    """
    t = text.translator(lang)
    days = recommended_days if recommended_days is not None else config.MIN_DURATION_DAYS
    return [
        ("U01", t("Did the experiment run for at least {days} days, in whole weeks?", days=days)),
        (
            "U02",
            # Only a stop driven by the results biases them; an unavoidable stop is "yes" and
            # leaves the result incomplete through V02 (D-42).
            t(
                "Did you avoid stopping the experiment or drawing conclusions because of "
                "results you saw before both groups reached the planned sample size? (A stop "
                'for a reason unrelated to the results counts as "yes".)'
            ),
        ),
        (
            "U03",
            t(
                "Did the variants, the split between groups, and the eligibility rules stay "
                "the same for the whole experiment?"
            ),
        ),
        (
            "U04",
            t(
                "Were the metric values in the CSV computed as defined in this design "
                "(behavior after exposure, one value per {unit})?",
                unit=unit,
            ),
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
    lang = text.language(spec.request)
    t = text.translator(lang)
    questions = user_questions(
        plan.recommended_days, text.unit_name(spec.randomization_unit, lang), lang
    )
    unexpected = set(answers) - {code for code, _ in questions}
    if unexpected or not set(answers.values()) <= {"yes", "no", "unknown"}:
        raise ValueError(f"unexpected answers: {answers}")

    descriptions = dict(data_checks(lang))
    checks = [_quality_check(code, descriptions[code], quality, t) for code in data.QUALITY_CODES]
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
            result = stats.compare_proportions(
                metric.name,
                metric.role,
                metric.desired_direction,
                stats.group_stats(control, users[control], counts[control]),
                stats.group_stats(treatment, users[treatment], counts[treatment]),
                spec.inputs.alpha.value,
            )
            metrics.append(result.model_copy(update={"method": t(result.method)}))
        checks += [
            _user_check(code, text, answers.get(code, "unknown")) for code, text in questions
        ]
    else:
        not_run = t("Not checked because a data quality check failed.")
        not_asked = t("Not asked because a data quality check failed.")
        checks += [
            Check(
                code=code,
                kind="data",
                status="skipped",
                effect="none",
                message=f"{description} {not_run}",
            )
            for code, description in data_checks(lang)[len(data.QUALITY_CODES) :]
        ]
        checks += [
            Check(
                code=code,
                kind="user",
                status="skipped",
                effect="none",
                message=f"{question} {not_asked}",
            )
            for code, question in questions
        ]
    checks += [
        Check(code=code, kind="unverifiable", status="not_checked", effect="none", message=t(item))
        for code, item in UNVERIFIABLE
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
        assumed_baseline=_assumed_baseline(spec, metrics),
    )


def _assumed_baseline(spec: ExperimentSpec, metrics: list[MetricResult]) -> AssumedBaseline | None:
    """The assumed baseline rate next to the observed control rate (D-50). The closest
    detectable rate is worked out again at the observed rate with the real group sizes."""
    baseline = spec.inputs.baseline_rate
    primary = next((m for m in metrics if m.role == "primary"), None)
    if baseline is None or baseline.source != "assumed" or primary is None:
        return None
    observed = primary.control.rate
    detectable = None
    if 0 < observed < 1:
        inputs = spec.inputs
        detectable = stats.min_detectable_rate(
            observed,
            primary.control.users,
            primary.treatment.users,
            next(m for m in spec.metrics if m.role == "primary").desired_direction,
            inputs.alpha.value,
            inputs.power.value,
            inputs.treatment_share.value,
        )
    return AssumedBaseline(
        assumed_rate=baseline.value,
        observed_rate=observed,
        planned_rate=spec.plan.p_treatment,
        detectable_rate=detectable,
    )


def decide(spec: ExperimentSpec, validity: Validity, metrics: list[MetricResult]) -> Decision:
    """Decision guidance (§6.7.3): the first rule that applies, from the top."""
    t = text.translator(text.language(spec.request))
    primary = next((m for m in metrics if m.role == "primary"), None)
    guardrails = [m for m in metrics if m.role == "guardrail"]
    worse = [m.metric for m in metrics if m.role != "secondary" and m.outcome == "degradation"]

    if validity.status != "valid" or primary is None or primary.outcome == "not_testable":
        hold = _hold(validity, primary, worse, t)
        return hold.model_copy(update={"provisional": _provisional(spec, primary)})

    worse_guardrails = [m.metric for m in guardrails if m.outcome == "degradation"]
    if primary.outcome == "degradation" or worse_guardrails:
        reasons = [
            t("Guardrail `{name}` got significantly worse.", name=name) for name in worse_guardrails
        ]
        if primary.outcome == "degradation":
            reasons.insert(0, t("The primary metric got significantly worse."))
        return _decision("DO_NOT_LAUNCH", reasons, t)

    if primary.outcome == "improvement":
        reasons = [
            t("The primary metric improved significantly."),
            t("Every data check passed and every question was answered yes."),
            t(
                "No guardrail got significantly worse. That is not evidence that the "
                "guardrails are unaffected; review their worst-case changes."
            ),
        ]
        return _decision("LAUNCH_CANDIDATE", reasons, t, _before_launch(spec, guardrails, t))

    mde = abs(spec.plan.absolute_effect) if spec.plan else None
    low, high = primary.abs_ci
    if mde is not None and -mde < low and high < mde:
        bound = t(
            "The whole confidence interval is smaller than the MDE in both directions, so an "
            "effect as large as the MDE is unlikely."
        )
    else:
        bound = t("This is not evidence that there is no effect.")
    return _decision(
        "NO_CLEAR_BENEFIT", [t("The primary metric did not change significantly."), bound], t
    )


def _hold(validity: Validity, primary: MetricResult | None, worse: list[str], t) -> Decision:
    by_status = {
        status: [c for c in validity.checks if c.status == status] for status in ("fail", "unknown")
    }
    failed = {c.code for c in by_status["fail"]}
    quality = sorted(code for code in failed if code.startswith("Q"))
    user_no = sorted(c.code for c in by_status["fail"] if c.kind == "user")
    unknown = [c.code for c in by_status["unknown"]]

    reasons, actions = [], []
    if quality:
        reasons.append(t("Data quality checks failed: {codes}.", codes=", ".join(quality)))
        actions.append(t(NEXT_ACTIONS["quality"]))
    if "V01" in failed:
        reasons.append(
            t("Sample ratio mismatch (V01): the group sizes do not fit the planned split.")
        )
        actions.append(t(NEXT_ACTIONS["srm"]))
    if user_no:
        reasons.append(t('You answered "no" to: {codes}.', codes=", ".join(user_no)))
        actions.append(t(NEXT_ACTIONS["user_no"]))
    if "V02" in failed:
        reasons.append(t("The planned sample size was not reached (V02)."))
        actions.append(t(NEXT_ACTIONS["sample"]))
    if unknown:
        reasons.append(t('You answered "don\'t know" to: {codes}.', codes=", ".join(unknown)))
        actions.append(t(NEXT_ACTIONS["user_unknown"]))
    if primary is not None and primary.outcome == "not_testable":
        reasons.append(
            t(
                "The primary metric could not be tested (too few conversions or "
                "non-conversions in a group)."
            )
        )
        actions.append(t(NEXT_ACTIONS["not_testable"]))
    if worse:
        reasons.append(
            t(
                "Warning: {names} got significantly worse in this result.",
                names=", ".join(f"`{name}`" for name in worse),
            )
        )
        actions.append(t(NEXT_ACTIONS["hold_degradation"]))
    return Decision(code="HOLD", reasons=reasons, before_launch=[], next_actions=actions)


def _provisional(spec: ExperimentSpec, primary: MetricResult | None) -> Provisional | None:
    """Where a result on hold points so far (D-42): the primary's interim outcome and how
    much of the planned sample there is. None when there is no testable primary."""
    if primary is None or primary.outcome == "not_testable":
        return None
    plan = spec.plan
    progress = min(
        primary.control.users / plan.n_control, primary.treatment.users / plan.n_treatment
    )
    direction = "unclear" if primary.outcome == "not_significant" else primary.outcome
    return Provisional(direction=direction, sample_progress=progress)


def _decision(code: str, reasons: list[str], t, before_launch: list[str] | None = None) -> Decision:
    return Decision(
        code=code,
        reasons=reasons,
        before_launch=before_launch or [],
        next_actions=[t(NEXT_ACTIONS[code])],
    )


def _before_launch(spec: ExperimentSpec, guardrails: list[MetricResult], t) -> list[str]:
    items = []
    for result in guardrails:
        if result.outcome == "not_testable":
            items.append(
                t(
                    "Guardrail `{name}` could not be tested (too few conversions or "
                    "non-conversions); check it by hand.",
                    name=result.metric,
                )
            )
        elif result.worst_case_degradation is not None:
            items.append(
                t(
                    "Guardrail `{name}`: a worsening up to its worst-case change cannot be "
                    "ruled out; decide whether you can accept it.",
                    name=result.metric,
                )
            )
    items += [
        t("Guardrail `{name}` is not analyzed in v0.1; check it by hand.", name=m.name)
        for m in spec.metrics
        if m.role == "guardrail" and m.type == "unsupported"
    ]
    items += [
        t("The items this analysis did not check (N01–N06)."),
        t(
            "What the lower end of the primary metric's confidence interval would mean for "
            "your business."
        ),
    ]
    return items


def _roles(spec: ExperimentSpec) -> tuple[str, str]:
    by_role = {variant.role: variant.key for variant in spec.variants}
    return by_role["control"], by_role["treatment"]


def _quality_check(code: str, description: str, quality: data.Quality, t) -> Check:
    if code in quality.skipped:
        return Check(
            code=code,
            kind="data",
            status="skipped",
            effect="none",
            message=f"{description} {t('Not checked because Q01 failed.')}",
        )
    problem = quality.failures.get(code)
    message = description if problem is None else f"{description} {problem}"
    return _data_check(code, message, problem is None, "invalid")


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
