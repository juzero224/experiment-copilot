"""Analysis checks (docs/IMPLEMENTATION_PLAN.md §6.7.2).

The wording here is shared by design.md, which lists the checks before the experiment
runs, and by `analyze`, which runs them, so both always say the same thing.
"""

from experiment_copilot import config

# (a) Checked from the results CSV and the spec.
DATA_CHECKS = (
    ("Q01", "The results CSV has the user, variant and metric columns."),
    ("Q02", "No user id, variant or metric value is missing."),
    ("Q03", "Every variant value is one defined in this design."),
    ("Q04", "Metric values are 0/1 (or true/false)."),
    ("Q05", "No user id appears twice in the same group."),
    ("Q06", "No user id appears in both groups."),
    ("Q07", "Every group has at least one user."),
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
    ("N02", "Whether each user id is one real person (device or login changes can split one)."),
    ("N03", "Interference between groups, and overlap with other experiments."),
    ("N04", "Whether exposure logging is accurate (only users who saw a variant are counted)."),
    ("N05", "Whether bots and internal traffic were filtered out."),
    ("N06", "Novelty effects, seasonality and outside events."),
)


def user_questions(recommended_days: int | None) -> list[tuple[str, str]]:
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
            "(behavior after exposure, one value per user)?",
        ),
    ]
