"""The direction so far for a result on hold (docs/IMPLEMENTATION_PLAN.md D-42, §6.7.3),
and the analysis history with what looking more than once does (D-64, §6.7.6).

analysis.decide records where the primary points and how much of the planned sample
there is, without numbers; this module writes that as sentences for report.md and the
terminal. Nothing here changes the decision, and nothing here is called a conclusion
(§10.4).
"""

from experiment_copilot import text
from experiment_copilot.analysis_models import AnalysisResult
from experiment_copilot.report import cell, metric_change, timestamp

INVALID_WARNING = (
    "This result is invalid (see Experiment validity): the data may be biased, so this "
    "direction may be wrong."
)


def report_items(result: AnalysisResult, lang: str) -> list[str]:
    """The bullets under "Direction so far (not a conclusion)" in report.md."""
    t = text.translator(lang)
    provisional = result.decision.provisional
    invalid = result.validity.status == "invalid"
    short = provisional.sample_progress < 1
    items = [t(INVALID_WARNING)] if invalid else []
    items.append(sentence(result, lang))
    if invalid:
        items.append(t("To decide, fix the cause and run the experiment again."))
    elif short:
        if provisional.direction != "unclear":
            items.append(
                t(
                    "Results checked before the planned sample look significant by chance "
                    "more often than the significance level."
                )
            )
        items.append(
            t(
                "To decide, keep running to the planned sample; if you cannot, plan a re-run "
                "to confirm this direction."
            )
        )
    return items


def summary(result: AnalysisResult, lang: str) -> str:
    """One line for the report summary, with the warning first when the result is invalid."""
    line = sentence(result, lang)
    if result.validity.status == "invalid":
        line = f"{text.tr(lang, INVALID_WARNING)} {line}"
    return line


def sentence(result: AnalysisResult, lang: str) -> str:
    """Where the primary points, with its interval and the share of the planned sample."""
    t = text.translator(lang)
    provisional = result.decision.provisional
    primary = next(m for m in result.metrics if m.role == "primary")
    low, high = primary.abs_ci
    interval = t(
        "{level} CI {low} to {high}",
        level=f"{1 - primary.alpha:.0%}",
        low=metric_change(low, primary.type, lang),
        high=metric_change(high, primary.type, lang),
    )
    progress = f"{provisional.sample_progress:.0%}"
    if provisional.direction == "improvement":
        return t(
            "The primary metric points toward improvement ({interval}), with {progress} of "
            "the planned sample.",
            interval=interval,
            progress=progress,
        )
    if provisional.direction == "degradation":
        return t(
            "The primary metric points toward getting worse ({interval}), with {progress} of "
            "the planned sample.",
            interval=interval,
            progress=progress,
        )
    return t(
        "The data so far cannot tell improvement from harm ({interval}), with {progress} of "
        "the planned sample. This does not show that the change makes no difference.",
        interval=interval,
        progress=progress,
    )


def terminal_line(result: AnalysisResult, lang: str) -> str:
    """The direction in a few words for the terminal summary; numbers stay in the report."""
    t = text.translator(lang)
    provisional = result.decision.provisional
    if provisional.direction == "improvement":
        direction = t("toward improvement")
    elif provisional.direction == "degradation":
        direction = t("toward getting worse")
    else:
        direction = t("cannot tell yet")
    invalid = result.validity.status == "invalid"
    return t(
        "Direction so far (not a conclusion): {direction}, with {progress} of the planned "
        "sample.{note}",
        direction=direction,
        progress=f"{provisional.sample_progress:.0%}",
        note=t(" The result is invalid, so this may be wrong.") if invalid else "",
    )


def history_section(result: AnalysisResult, lang: str) -> list[str]:
    """The "Analysis history" section of report.md (D-64), or nothing when there is no
    earlier analysis and this one is not before the plan."""
    history = result.history
    if history is None or not (
        history.earlier or history.unreadable or history.false_positive is not None
    ):
        return []
    t = text.translator(lang)
    early = sum(look.early for look in history.earlier)
    lines = [f"## {t('Analysis history')}", ""]
    if history.earlier:
        lines += [
            t(
                "Earlier analyses of this experiment that computed results, one per input "
                "file: {n}, of which {early} came before the planned sample or duration. "
                "Every analysis is kept in `analyses/`.",
                n=len(history.earlier),
                early=early,
            ),
            "",
            f"| {t('Analyzed at')} | {t('Input (SHA-256)')} | {t('Planned sample reached')} "
            f"| {t('Before the plan')} |",
            "|---|---|---|---|",
            *(
                f"| {timestamp(look.analyzed_at, lang)} | `{cell(look.input_sha256[:12])}` "
                f"| {look.sample_progress:.0%} | {t('yes') if look.early else t('no')} |"
                for look in history.earlier
            ),
            "",
        ]
    else:
        lines += [t("No earlier analysis of this experiment computed results."), ""]
    if history.unreadable:
        lines += [
            t(
                "{n} earlier records could not be read and are not counted.",
                n=history.unreadable,
            ),
            "",
        ]
    if history.false_positive is not None:
        lines += [_false_positive(result, early, lang), ""]
    return lines


def _false_positive(result: AnalysisResult, early: int, lang: str) -> str:
    """What stopping at the first significant look would do to false positives (§6.7.6)."""
    t = text.translator(lang)
    history = result.history
    values = {
        "rate": f"{history.false_positive:.1%}",
        "alpha": f"{result.metrics[0].alpha * 100:g}%",
    }
    primary = next(m for m in result.metrics if m.role == "primary")
    short = min(
        primary.control.users / result.planned["n_control"],
        primary.treatment.users / result.planned["n_treatment"],
    )
    if short < 1 and len(history.looks) == 2:  # this look and the planned final one
        return t(
            "If you look again at the planned sample, stopping at whichever of the two looks "
            "is significant first would give a false positive {rate} of the time when the "
            "change has no effect, instead of {alpha}. Keep running to the planned sample "
            "and decide only from that analysis.",
            **values,
        )
    if short < 1:
        return t(
            "Counting the {looks} looks at results so far and the final analysis at the planned "
            "sample, stopping at the first look that is significant would give a false "
            "positive {rate} of the time when the change has no effect, instead of {alpha}. "
            "Keep running to the planned sample and decide only from that analysis.",
            looks=len(history.looks) - 1,
            **values,
        )
    if early:
        return t(
            "If you stopped or drew conclusions because of the analyses before the plan, a "
            "false positive would occur {rate} of the time when the change has no effect, "
            'instead of {alpha}. If you did not (U02 "yes"), this analysis keeps its '
            "significance level of {alpha}.",
            **values,
        )
    return t(
        "Counting every look at results ({looks}), stopping at the first one that is "
        "significant would give a false positive {rate} of the time when the change has no "
        "effect, instead of {alpha}.",
        looks=len(history.looks),
        **values,
    )
