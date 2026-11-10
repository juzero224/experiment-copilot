"""What an analysis checks (§6.7.2): the wording of each check and question, and the
Check records built from them. Split from analysis.py when it passed 400 lines (§2.3).

The wording here is shared by design.md, which lists the checks before the experiment
runs, and by `analyze`, which runs them, so both always say the same thing. It is
written in English and translated by text.tr into the request's language (D-41).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from experiment_copilot import config, text
from experiment_copilot.models import Check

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


def quality_check(code: str, description: str, quality: data.Quality, t) -> Check:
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
    return data_check(code, message, problem is None, "invalid")


def data_check(
    code: str, message: str, passed: bool, effect: Literal["incomplete", "invalid"]
) -> Check:
    return Check(
        code=code,
        kind="data",
        status="pass" if passed else "fail",
        effect="none" if passed else effect,
        message=message,
    )


def user_check(code: str, question: str, answer: Answer) -> Check:
    status, effect = {
        "yes": ("pass", "none"),
        "no": ("fail", "invalid"),
        "unknown": ("unknown", "incomplete"),
    }[answer]
    return Check(code=code, kind="user", status=status, effect=effect, message=question)


def validity_status(checks: list[Check]) -> Literal["valid", "incomplete", "invalid"]:
    effects = {check.effect for check in checks}
    if "invalid" in effects:
        return "invalid"
    return "incomplete" if "incomplete" in effects else "valid"
