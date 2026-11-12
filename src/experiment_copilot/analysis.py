"""Analysis: statistical result -> experiment validity -> decision guidance (§6.7).

Every judgment is made by these rules; an LLM interpretation can never change one (§5.6).
The checks and questions are worded in checks.py. The decision labels and default next
actions here are written in English and translated by text.tr into the request's
language (D-41).
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from experiment_copilot import __version__, stats, stats_means, text
from experiment_copilot.checks import (
    UNVERIFIABLE,
    Answer,
    data_check,
    data_checks,
    fetched_check,
    has_numeric_metrics,
    quality_check,
    user_check,
    user_questions,
    validity_status,
)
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
    "early": "Keep the experiment running until the recommended duration has passed, then "
    "fetch the results again and analyze them. Do not draw conclusions from results seen "
    "earlier (peeking).",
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
    aggregated = loaded.info.format == "aggregated"  # adds U05 (D-53), and U06 (D-58)
    unit = text.unit_name(spec.randomization_unit, lang)
    questions = user_questions(plan.recommended_days, unit, lang, aggregated, quality.skew_unknown)
    unexpected = set(answers) - {code for code, _ in questions}
    if unexpected or not set(answers.values()) <= {"yes", "no", "unknown"}:
        raise ValueError(f"unexpected answers: {answers}")

    numeric = has_numeric_metrics(spec)
    descriptions = dict(data_checks(lang, aggregated, numeric))
    checks = [quality_check(code, descriptions[code], quality, t) for code in data.QUALITY_CODES]
    # V03 reads when a fetched copy was taken, not its rows, so it runs either way (D-62).
    query = loaded.info.query
    fetched = [fetched_check(spec, query.fetched_at, lang)] if query else []
    srm, metrics = None, []
    if quality.passed:
        control, treatment = _roles(spec)
        users, groups = data.metric_groups(loaded, spec, quality)
        share = spec.inputs.treatment_share.value
        srm = stats.srm_check(
            {control: users[control], treatment: users[treatment]},
            {control: 1 - share, treatment: share},
        )
        reached = users[control] >= plan.n_control and users[treatment] >= plan.n_treatment
        checks += [
            data_check("V01", descriptions["V01"], not srm.detected, "invalid"),
            data_check("V02", descriptions["V02"], reached, "incomplete"),
            *fetched,
        ]
        compare = {
            "binary": stats.compare_proportions,
            "continuous": stats_means.compare_means,
            "ratio": stats_means.compare_ratios,
        }
        for metric in spec.metrics:
            if metric.type not in compare:
                continue
            by_variant = groups[metric.name]
            result = compare[metric.type](
                metric.name,
                metric.role,
                metric.desired_direction,
                by_variant[control],
                by_variant[treatment],
                spec.inputs.alpha.value,
            )
            metrics.append(result.model_copy(update={"method": t(result.method)}))
        checks += [user_check(code, text, answers.get(code, "unknown")) for code, text in questions]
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
            for code, description in data_checks(lang, aggregated, numeric)[
                len(data.QUALITY_CODES) :
            ]
        ]
        checks += fetched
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

    validity = Validity(status=validity_status(checks), checks=checks)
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
        # Totals leave some data checks unrun (D-53); never call those passed (CLAUDE.md rule 6).
        from_totals = any(c.kind == "data" and c.status == "skipped" for c in validity.checks)
        reasons = [
            t("The primary metric improved significantly."),
            t(
                "Every data check that totals allow passed (Q02, Q05 and Q06 cannot be checked "
                "from totals), and every question was answered yes."
            )
            if from_totals
            else t("Every data check passed and every question was answered yes."),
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
    if "V03" in failed:
        reasons.append(
            t(
                "The results were fetched before the recommended duration had passed since "
                "the design was confirmed (V03)."
            )
        )
        actions.append(t(NEXT_ACTIONS["early"]))
    if unknown:
        reasons.append(t('You answered "don\'t know" to: {codes}.', codes=", ".join(unknown)))
        actions.append(t(NEXT_ACTIONS["user_unknown"]))
    if primary is not None and primary.outcome == "not_testable":
        reasons.append(
            t(
                "The primary metric could not be tested (too few conversions or "
                "non-conversions in a group)."
            )
            if primary.type == "binary"
            else t(
                "The primary metric could not be tested (too few units in a group for how "
                "skewed its values are: at least {n} needed).",
                n=f"{primary.units_needed or 0:,}",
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
        if result.outcome == "not_testable" and result.type == "binary":
            items.append(
                t(
                    "Guardrail `{name}` could not be tested (too few conversions or "
                    "non-conversions); check it by hand.",
                    name=result.metric,
                )
            )
        elif result.outcome == "not_testable":  # a mean or a ratio (§6.5.3, D-56)
            items.append(
                t(
                    "Guardrail `{name}` could not be tested (too few units for how skewed its "
                    "values are); check it by hand.",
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
