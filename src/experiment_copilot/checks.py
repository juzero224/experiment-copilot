"""What an analysis checks (§6.7.2): the wording of each check and question, and the
Check records built from them. Split from analysis.py when it passed 400 lines (§2.3).

The wording here is shared by design.md, which lists the checks before the experiment
runs, and by `analyze`, which runs them, so both always say the same thing. It is
written in English and translated by text.tr into the request's language (D-41).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Literal

from experiment_copilot import config, report, text
from experiment_copilot.analysis_models import Check
from experiment_copilot.models import ExperimentSpec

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
# The same checks when the design has several treatments (A/B/n, D-68).
SEVERAL_CHECKS = {
    "Q06": "No id appears in more than one group.",
    "V02": "Every group reached the planned sample size.",
}

# (c) Not checked by this tool; always listed as not checked.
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


# The same checks on an aggregated CSV, one row per variant with totals (D-53). Q02, Q05
# and Q06 keep their wording and are recorded as not checkable; U05 asks instead.
TOTALS_CHECKS = {
    "Q01": "The results CSV has the variant, users and metric columns.",
    "Q03": "Every variant value is one defined in this design, in one row each.",
    "Q04": "Users and metric values are whole numbers of 0 or more, and no metric count is "
    "above its group's users.",
    "Q07": "Every group has a row with more than 0 users.",
}
# Q04 when the design has continuous or ratio metrics (D-56, D-58).
NUMERIC_CHECKS = {
    False: "Metric values are 0/1 (or true/false) for 0/1 metrics and numbers for the others; "
    "ratio denominators are not negative and do not add up to 0 in a group.",
    True: "Users and 0/1 metric counts are whole numbers of 0 or more with no count above its "
    "group's users, and means, standard deviations and skewness are numbers (a standard "
    "deviation is not negative).",
}


def has_numeric_metrics(spec: ExperimentSpec) -> bool:
    """Whether the design has continuous or ratio metrics, whose checks read differently."""
    return any(m.type in ("continuous", "ratio") for m in spec.metrics)


def data_checks(
    lang: str = "en", aggregated: bool = False, numeric: bool = False, several: bool = False
) -> list[tuple[str, str]]:
    """(a) The data checks as shown to the user, for one row per unit or for totals, for
    0/1 metrics only or with continuous and ratio metrics too, and for one treatment or
    several (D-68)."""
    threshold = f"{config.SRM_P_THRESHOLD:g}"
    wording = {
        **dict(DATA_CHECKS),
        **(SEVERAL_CHECKS if several else {}),
        **(TOTALS_CHECKS if aggregated else {}),
    }
    if numeric:
        wording["Q04"] = NUMERIC_CHECKS[aggregated]
    return [(code, text.tr(lang, wording[code], threshold=threshold)) for code, _ in DATA_CHECKS]


def skew_question(metrics: list[str], lang: str = "en") -> tuple[str, str]:
    """(b) U06, asked when totals came without a skewness column for a continuous metric:
    whether a few extreme values could decide the mean (§6.5.3, D-58)."""
    return (
        "U06",
        text.tr(
            lang,
            "For {metrics}: before totaling, did you check in the source data that each group "
            "has at least {factor} × the values' skewness squared units (and at least "
            "{minimum}), so a few extreme values do not decide the mean?",
            metrics=", ".join(metrics),
            factor=config.SKEW_SAMPLE_FACTOR,
            minimum=config.MIN_UNITS_FOR_MEAN,
        ),
    )


def totals_question(unit: str = "user", lang: str = "en", several: bool = False) -> tuple[str, str]:
    """(b) U05, asked only for an aggregated CSV: what its totals cannot show (D-53)."""
    if several:  # D-68
        return (
            "U05",
            text.tr(
                lang,
                "Before totaling, did you check in the source data that no value was missing, "
                "and that no {unit} appeared twice in a group or in more than one group?",
                unit=unit,
            ),
        )
    return (
        "U05",
        text.tr(
            lang,
            "Before totaling, did you check in the source data that no value was missing, "
            "and that no {unit} appeared twice in a group or in both groups?",
            unit=unit,
        ),
    )


def user_questions(
    recommended_days: int | None,
    unit: str = "user",
    lang: str = "en",
    aggregated: bool = False,
    skew_unknown: tuple[str, ...] = (),
    early_looks: int = 0,
    several: bool = False,
    period_checked: bool = False,
) -> list[tuple[str, str]]:
    """(b) Questions asked at analysis time; "yes" means the condition was kept. U05 is
    added for an aggregated CSV, and U06 for its continuous metrics without skewness.
    U02 starts with the number of analyses before the plan, when there were any (D-64).
    `several`: the design has several treatments (D-68). `period_checked`: the
    assignment dates showed the period (V04), so U01 is not asked (D-72).

    unit is the randomization unit as written in text (text.unit_name).
    """
    t = text.translator(lang)
    days = duration_days(recommended_days)
    if early_looks == 1:
        looked = t(
            "This experiment was analyzed once before the planned sample or duration (see "
            "the analysis history). "
        )
    elif early_looks:
        looked = t(
            "This experiment was analyzed {n} times before the planned sample or duration "
            "(see the analysis history). ",
            n=early_looks,
        )
    else:
        looked = ""
    asked = [
        ("U01", t("Did the experiment run for at least {days} days, in whole weeks?", days=days)),
        (
            "U02",
            # Only a stop driven by the results biases them; an unavoidable stop is "yes" and
            # leaves the result incomplete through V02 (D-42).
            looked
            + (
                t(
                    "Did you avoid stopping the experiment or drawing conclusions because of "
                    "results you saw before every group reached the planned sample size? (A "
                    'stop for a reason unrelated to the results counts as "yes".)'
                )
                if several
                else t(
                    "Did you avoid stopping the experiment or drawing conclusions because of "
                    "results you saw before both groups reached the planned sample size? (A "
                    'stop for a reason unrelated to the results counts as "yes".)'
                )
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
        *([totals_question(unit, lang, several)] if aggregated else []),
        *([skew_question(list(skew_unknown), lang)] if skew_unknown else []),
    ]
    return asked[1:] if period_checked else asked


def duration_days(recommended_days: int | None) -> int:
    """How long the experiment should run: the plan's recommended duration, or the minimum
    when there is none (U01 and V03 use the same)."""
    return recommended_days if recommended_days is not None else config.MIN_DURATION_DAYS


def too_early(spec: ExperimentSpec, when: datetime) -> bool:
    """Whether data taken at `when` came before the confirmed design could have run its
    recommended duration. The experiment starts no earlier than its confirmation, so this
    is certain, not a guess (D-62)."""
    plan = spec.plan
    if spec.status != "designed" or spec.confirmed_at is None or plan is None:
        return False
    return when < spec.confirmed_at + timedelta(days=duration_days(plan.recommended_days))


def fetched_check(spec: ExperimentSpec, fetched_at: datetime, lang: str = "en") -> Check:
    """(a) V03, only for results fetched from a database: when they were fetched shows
    whether the experiment can have run its recommended duration (D-62)."""
    days = duration_days(spec.plan.recommended_days if spec.plan else None)
    description = fetched_description(days, lang)
    if spec.confirmed_at is None:
        return Check(
            code="V03",
            kind="data",
            status="skipped",
            effect="none",
            message=f"{description} "
            f"{text.tr(lang, 'Not checked because the design has no confirmation time.')}",
        )
    if not too_early(spec, fetched_at):
        return data_check("V03", description, True, "incomplete")
    detail = text.tr(
        lang,
        "Confirmed {confirmed}, fetched {fetched}: the experiment cannot have run that long.",
        confirmed=report.timestamp(spec.confirmed_at, lang),
        fetched=report.timestamp(fetched_at, lang),
    )
    return data_check("V03", f"{description} {detail}", False, "incomplete")


def assigned_description(days: int, lang: str = "en") -> str:
    """V04 as design.md and the report state it (D-72); period.py runs it."""
    return text.tr(
        lang,
        "The units were assigned over at least {days} days (the recommended duration), in "
        "whole weeks: from the first to the last day in {column}.",
        days=days,
        column=config.TIME_COLUMN,
    )


def fetched_description(days: int, lang: str = "en") -> str:
    return text.tr(
        lang,
        "The results were fetched at least {days} days (the recommended duration) after the "
        "design was confirmed.",
        days=days,
    )


def quality_check(code: str, description: str, quality: data.Quality, t) -> Check:
    if code in quality.not_checkable:
        return Check(
            code=code,
            kind="data",
            status="skipped",
            effect="none",
            message=f"{description} "
            f"{t('Not checkable from totals (an aggregated CSV); question U05 asks instead.')}",
        )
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
