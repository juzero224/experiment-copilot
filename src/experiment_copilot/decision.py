"""Decision guidance, layer ③ of the judgment (docs/IMPLEMENTATION_PLAN.md §6.7.3-§6.7.5).

The first rule that applies, from the top, decides; an LLM interpretation can never
change it (§5.6). The labels and default next actions here are the canonical wording,
written in English and translated by text.tr into the request's language (D-41). Moved
out of analysis.py when Guardrail non-inferiority (D-63) took it past 400 lines (§2.3).
"""

from experiment_copilot import text
from experiment_copilot.analysis_models import (
    AnalysisResult,
    Decision,
    MetricResult,
    Provisional,
    TreatmentDecision,
    Validity,
)
from experiment_copilot.models import ExperimentSpec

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
    "sample_several": "Keep the experiment running until every group reaches the planned "
    "sample size. Do not draw conclusions from interim results (peeking).",  # D-68
    "period": "Keep assigning units until the recommended duration is covered in whole "
    "weeks, then analyze again. Do not draw conclusions from results seen earlier (peeking).",
    "early": "Keep the experiment running until the recommended duration has passed, then "
    "fetch the results again and analyze them. Do not draw conclusions from results seen "
    "earlier (peeking).",
    "user_unknown": 'Check the items you answered "don\'t know", then analyze again.',
    "not_testable": "The sample is too small for the test to be reliable. More data is needed.",
    "not_non_inferior": "This result cannot say that the guardrail stays within its acceptable "
    "worsening. Do not widen the limit after seeing the results; consider running the "
    "experiment again with a plan sized from that guardrail's baseline.",
    "hold_degradation": "A metric got significantly worse in this result. It may be a false "
    "alarm, but if you are worried about harm, deciding whether to stop the experiment is "
    "up to you.",
    "DO_NOT_LAUNCH": "Do not launch. Look into the cause. If a guardrail got worse, decide "
    "explicitly whether to accept that trade-off and write the decision down.",
    "LAUNCH_CANDIDATE": 'Review the "Check before launch" list, then make the decision yourself.',
    "NO_CLEAR_BENEFIT": "Look at the confidence interval: effects smaller than the MDE may have "
    "gone undetected. Revisit the hypothesis.",
}


def decide_all(
    spec: ExperimentSpec, validity: Validity, metrics: list[MetricResult]
) -> tuple[Decision | None, list[TreatmentDecision] | None]:
    """The decision of a design with one treatment, or each treatment's decision with
    several (D-68, §6.7.7): the same rules, the experiment's validity, and that treatment's
    results alone. Treatments are never compared or ranked."""
    treatments = spec.treatment_keys()
    if len(treatments) < 2:
        return decide(spec, validity, metrics), None
    return None, [
        TreatmentDecision(
            treatment=key,
            decision=decide(spec, validity, [m for m in metrics if m.treatment.variant == key]),
        )
        for key in treatments
    ]


def by_treatment(result: AnalysisResult) -> list[tuple[str | None, Decision]]:
    """Each decision with its treatment's key; a single decision has no key (D-68)."""
    if result.decisions is None:
        return [(None, result.decision)]
    return [(d.treatment, d.decision) for d in result.decisions]


def summary(result: AnalysisResult, lang: str) -> list[str]:
    """With several treatments, each one's label and, when several are candidates, that
    they were not compared with each other (§6.7.7). Empty with one treatment."""
    if result.decisions is None:
        return []
    t = text.translator(lang)
    lines = [f"`{d.treatment}`: {t(DECISION_LABELS[d.decision.code])}" for d in result.decisions]
    note = candidates_note(result, lang)
    return lines + ([note] if note else [])


def candidates_note(result: AnalysisResult, lang: str) -> str | None:
    """When several treatments are candidates: they were not compared, the choice is the
    user's (§6.7.7). The code never picks the best one."""
    candidates = [
        d.treatment for d in result.decisions or [] if d.decision.code == "LAUNCH_CANDIDATE"
    ]
    if len(candidates) < 2:
        return None
    return text.tr(
        lang,
        "Several treatments are candidates for launch review ({names}). They were not "
        "compared with each other, so this result cannot say which is better; choosing one "
        "is your decision.",
        names=", ".join(f"`{key}`" for key in candidates),
    )


def decide(spec: ExperimentSpec, validity: Validity, metrics: list[MetricResult]) -> Decision:
    """Decision guidance (§6.7.3): the first rule that applies, from the top. With several
    treatments, `metrics` are one treatment's results (D-68)."""
    t = text.translator(text.language(spec.request))
    primary = next((m for m in metrics if m.role == "primary"), None)
    guardrails = [m for m in metrics if m.role == "guardrail"]
    worse = [m.metric for m in metrics if m.role != "secondary" and m.outcome == "degradation"]

    if validity.status != "valid" or primary is None or primary.outcome == "not_testable":
        hold = _hold(validity, primary, worse, t, spec.several_treatments())
        return hold.model_copy(update={"provisional": _provisional(spec, primary)})

    # D-67: a significant worsening shown inside its acceptable worsening is not rule 2;
    # every decision below still names it.
    accepted = [
        t(
            "Guardrail `{name}` got significantly worse, but within its acceptable worsening "
            "(non-inferiority shown).",
            name=m.metric,
        )
        for m in guardrails
        if _accepted(m)
    ]
    worse_guardrails = [
        m.metric for m in guardrails if m.outcome == "degradation" and not _accepted(m)
    ]
    if primary.outcome == "degradation" or worse_guardrails:
        reasons = [
            t("Guardrail `{name}` got significantly worse.", name=name) for name in worse_guardrails
        ]
        if primary.outcome == "degradation":
            reasons.insert(0, t("The primary metric got significantly worse."))
        return _decision("DO_NOT_LAUNCH", [*reasons, *accepted], t)

    # D-63: a guardrail with a margin must be shown to stay inside it.
    unshown = [m.metric for m in guardrails if m.margin is not None and m.non_inferior is not True]
    if primary.outcome == "improvement" and unshown:
        reasons = [
            t("The primary metric improved significantly."),
            *(
                t(
                    "Guardrail `{name}` was not shown to stay within its acceptable worsening "
                    "(non-inferiority).",
                    name=name,
                )
                for name in unshown
            ),
            *accepted,
        ]
        hold = Decision(
            code="HOLD",
            reasons=reasons,
            before_launch=[],
            next_actions=[t(NEXT_ACTIONS["not_non_inferior"])],
        )
        return hold.model_copy(update={"provisional": _provisional(spec, primary)})

    if primary.outcome == "improvement":
        # Totals leave some data checks unrun (D-53); never call those passed (CLAUDE.md rule 6).
        # Only the quality checks totals cannot run (D-53); V04 skips without dates (D-72).
        from_totals = any(
            c.kind == "data" and c.status == "skipped" and c.code.startswith("Q")
            for c in validity.checks
        )
        reasons = [
            t("The primary metric improved significantly."),
            t(
                "Every data check that totals allow passed (Q02, Q05 and Q06 cannot be checked "
                "from totals), and every question was answered yes."
            )
            if from_totals
            else t("Every data check passed and every question was answered yes."),
        ]
        shown = [
            m.metric for m in guardrails if m.margin is not None and m.outcome != "degradation"
        ]
        if shown:
            reasons.append(
                t(
                    "Within their acceptable worsening (non-inferiority shown): {names}. That "
                    "does not mean they are unaffected.",
                    names=", ".join(f"`{name}`" for name in shown),
                )
            )
        reasons += accepted
        if any(m.margin is None for m in guardrails) or not guardrails:
            reasons.append(
                t(
                    "No other guardrail got significantly worse. That is not evidence that the "
                    "guardrails are unaffected; review their worst-case changes."
                )
                if accepted
                else t(
                    "No guardrail got significantly worse. That is not evidence that the "
                    "guardrails are unaffected; review their worst-case changes."
                )
            )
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
        "NO_CLEAR_BENEFIT",
        [t("The primary metric did not change significantly."), bound, *accepted],
        t,
    )


def _accepted(m: MetricResult) -> bool:
    """D-67: significantly worse, but shown to stay inside its acceptable worsening."""
    return m.outcome == "degradation" and m.margin is not None and m.non_inferior is True


def _hold(
    validity: Validity,
    primary: MetricResult | None,
    worse: list[str],
    t,
    several: bool = False,
) -> Decision:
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
        actions.append(t(NEXT_ACTIONS["sample_several" if several else "sample"]))
    if "V03" in failed:
        reasons.append(
            t(
                "The results were fetched before the recommended duration had passed since "
                "the design was confirmed (V03)."
            )
        )
        actions.append(t(NEXT_ACTIONS["early"]))
    if "V04" in failed:  # D-72
        reasons.append(
            t(
                "The units were assigned over fewer days than the recommended duration, or "
                "not in whole weeks (V04)."
            )
        )
        actions.append(t(NEXT_ACTIONS["period"]))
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
        elif result.outcome == "degradation":  # inside its margin, or no candidate (D-67)
            items.append(
                t(
                    "Guardrail `{name}` got significantly worse within its acceptable worsening; "
                    "decide whether you accept this worsening.",
                    name=result.metric,
                )
            )
        elif result.worst_case_degradation is not None and not result.non_inferior:
            items.append(
                t(
                    "Guardrail `{name}`: a worsening up to its worst-case change cannot be "
                    "ruled out; decide whether you can accept it.",
                    name=result.metric,
                )
            )
    items += [
        t("Guardrail `{name}` is not analyzed by this tool; check it by hand.", name=m.name)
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
