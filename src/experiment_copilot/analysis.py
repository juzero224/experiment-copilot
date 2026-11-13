"""Analysis: statistical result -> experiment validity -> decision guidance (§6.7).

Every judgment is made by rules; an LLM interpretation can never change one (§5.6). The
checks and questions are worded in checks.py, and the decision rules, labels and default
next actions are in decision.py (D-63). A guardrail with a margin gets its non-inferiority
here, from its interval (§6.5.4).
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from experiment_copilot import (
    __version__,
    exploration,
    stats,
    stats_means,
    stats_noninferiority,
    stats_peeking,
    text,
)
from experiment_copilot.analysis_models import (
    AnalysisHistory,
    AnalysisResult,
    AssumedBaseline,
    Check,
    MetricResult,
    Validity,
)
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
from experiment_copilot.decision import decide
from experiment_copilot.models import ExperimentSpec

if TYPE_CHECKING:  # data loads pandas, which every CLI command would otherwise pay for
    from experiment_copilot import data

# Each metric type's comparison; the time trend uses the same ones (D-66).
COMPARE = {
    "binary": stats.compare_proportions,
    "continuous": stats_means.compare_means,
    "ratio": stats_means.compare_ratios,
}


def analyze(
    spec: ExperimentSpec,
    loaded: data.LoadedCsv,
    quality: data.Quality,
    answers: dict[str, Answer],
    analyzed_at: datetime,
    history: AnalysisHistory | None = None,
) -> AnalysisResult:
    """The full analysis of a confirmed design. Answers missing from `answers` are unknown.

    When a data quality check fails nothing else is computed and no question counts.
    `history` is history.earlier() for this input: U02 says how often the results were
    looked at before the plan, and the result gets the looks' false positive rate (D-64).
    Rows per unit that pass the checks also get a look at the data for report.html (D-66),
    computed apart from every judgment.
    """
    from experiment_copilot import data

    plan = spec.plan
    if spec.status != "designed" or plan is None:
        raise ValueError("analysis needs a confirmed design (status: designed)")
    lang = text.language(spec.request)
    t = text.translator(lang)
    aggregated = loaded.info.format == "aggregated"  # adds U05 (D-53), and U06 (D-58)
    unit = text.unit_name(spec.randomization_unit, lang)
    early = sum(look.early for look in history.earlier) if history else 0
    questions = user_questions(
        plan.recommended_days, unit, lang, aggregated, quality.skew_unknown, early
    )
    unexpected = set(answers) - {code for code, _ in questions}
    if unexpected or not set(answers.values()) <= {"yes", "no", "unknown"}:
        raise ValueError(f"unexpected answers: {answers}")

    numeric = has_numeric_metrics(spec)
    descriptions = dict(data_checks(lang, aggregated, numeric))
    checks = [quality_check(code, descriptions[code], quality, t) for code in data.QUALITY_CODES]
    # V03 reads when a fetched copy was taken, not its rows, so it runs either way (D-62).
    query = loaded.info.query
    fetched = [fetched_check(spec, query.fetched_at, lang)] if query else []
    srm, metrics, progress = None, [], None
    if quality.passed:
        control, treatment = _roles(spec)
        users, groups = data.metric_groups(loaded, spec, quality)
        share = spec.inputs.treatment_share.value
        srm = stats.srm_check(
            {control: users[control], treatment: users[treatment]},
            {control: 1 - share, treatment: share},
        )
        reached = users[control] >= plan.n_control and users[treatment] >= plan.n_treatment
        progress = min(users[control] / plan.n_control, users[treatment] / plan.n_treatment)
        checks += [
            data_check("V01", descriptions["V01"], not srm.detected, "invalid"),
            data_check("V02", descriptions["V02"], reached, "incomplete"),
            *fetched,
        ]
        for metric in spec.metrics:
            if metric.type not in COMPARE:
                continue
            by_variant = groups[metric.name]
            result = COMPARE[metric.type](
                metric.name,
                metric.role,
                metric.desired_direction,
                by_variant[control],
                by_variant[treatment],
                spec.inputs.alpha.value,
            )
            metrics.append(
                result.model_copy(
                    update={"method": t(result.method), **_margin(spec, metric, result)}
                )
            )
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
        history=_looks(history, progress, spec.inputs.alpha.value),
        exploration=exploration.explore(loaded, spec, quality, COMPARE),
    )


def _looks(
    history: AnalysisHistory | None, progress: float | None, alpha: float
) -> AnalysisHistory | None:
    """The history with the looks at results and their false positive rate (§6.7.6): the
    earlier ones, this one, and the planned final analysis if this one comes before it."""
    if history is None or progress is None:
        return history
    fractions = [look.sample_progress for look in history.earlier] + [progress]
    if progress < 1:
        fractions.append(1.0)
    looks = stats_peeking.looks(fractions)
    rate = stats_peeking.repeated_false_positive(looks, alpha) if len(looks) > 1 else None
    return history.model_copy(update={"looks": looks, "false_positive": rate})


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


def _margin(spec: ExperimentSpec, metric, result: MetricResult) -> dict:
    """A guardrail's margin as designed and whether it was shown (§6.5.4, D-63)."""
    entry = spec.inputs.guardrails.get(metric.name)
    if metric.role != "guardrail" or entry is None or entry.margin is None:
        return {}
    if entry.margin_type is None:
        return {}
    margin, kind = entry.margin.value, entry.margin_type.value
    return {
        "margin": margin,
        "margin_type": kind,
        "non_inferior": stats_noninferiority.non_inferior(
            result, margin, kind, metric.desired_direction
        ),
    }


def _roles(spec: ExperimentSpec) -> tuple[str, str]:
    by_role = {variant.role: variant.key for variant in spec.variants}
    return by_role["control"], by_role["treatment"]
