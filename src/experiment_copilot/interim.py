"""The direction so far for a result on hold (docs/IMPLEMENTATION_PLAN.md D-42, §6.7.3).

analysis.decide records where the primary points and how much of the planned sample
there is, without numbers; this module writes that as sentences for report.md and the
terminal. Nothing here changes the decision, which stays HOLD, and nothing here is
called a conclusion (§10.4).
"""

from experiment_copilot import text
from experiment_copilot.models import AnalysisResult
from experiment_copilot.report import metric_change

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
