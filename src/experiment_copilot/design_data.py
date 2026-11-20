"""The "Results data to collect" section of design.md (docs/IMPLEMENTATION_PLAN.md §10.1,
D-55): what to record while the experiment runs and the CSV to export afterwards, built
from the spec alone. Split from design_report.py when continuous and ratio metrics (D-56)
would have taken it past 400 lines (§2.3).
"""

from experiment_copilot import checks, config, report, text
from experiment_copilot.models import ExperimentSpec, Metric


def results_data(spec: ExperimentSpec, lang: str) -> list[str]:
    """The section's lines: records to keep, the per-unit CSV, and the totals alternative."""
    t = text.translator(lang)
    unit = text.unit_name(spec.randomization_unit, lang)
    missing = t("not written yet")
    keys = ", ".join(f"`{report.cell(v.key)}`" for v in spec.variants) or missing
    trigger = (spec.hypothesis.exposure_trigger if spec.hypothesis else "") or missing
    window = report.cell(spec.measurement_window or missing)
    lines = [
        f"## {t('Results data to collect')}",
        "",
        t(
            "Set up these records before the experiment starts. Export the data once, after "
            "the stopping rule is met: looking at results earlier is peeking."
        ),
        "",
        f"### {t('Records to keep')}",
        "",
        f"| {t('Record')} | {t('What')} | {t('Where it is recorded')} |",
        "|---|---|---|",
        f"| {t('Assignment')} | "
        + t(
            "Each {unit} that enters the experiment (when: {trigger}): its id and the variant "
            "it got ({keys})",
            unit=unit,
            trigger=report.cell(trigger),
            keys=keys,
        )
        + f" | {report.cell(spec.assignment_source or missing)} |",
    ]
    for m in spec.metrics:
        what = report.cell(m.definition)
        if m.type == "unsupported":
            what += " " + t("(not analyzed by this tool: check by hand)")
        lines.append(
            f"| `{report.cell(m.name)}` ({t(m.role)}) | {what} "
            f"| {report.cell(m.data_source or missing)} |"
        )
    rows = _csv_rows(spec, unit, window, t)
    columns = list(rows)
    lines += [
        "",
        f"### {t('Results CSV')}",
        "",
        t(
            "One row per {unit}, for every {unit} assigned, including those that did nothing. "
            "A value you do not know is left empty, not 0: the analysis reports it.",
            unit=unit,
        ),
        "",
        f"| {t('Column')} | {t('What goes in it')} |",
        "|---|---|",
        "| `user_id` | "
        + t("The {unit}'s id. Each {unit} appears in one row and one group.", unit=unit)
        + " |",
        "| `variant` | " + t("The variant it was assigned: {keys}.", keys=keys) + " |",
        *(f"| `{report.cell(column)}` | {what} |" for column, what in rows.items()),
        f"| `{config.TIME_COLUMN}` | "
        + t(
            "(Optional) The day it was first assigned, as YYYY-MM-DD (a time may follow). "
            "With it the analysis checks the experiment's duration from the data (V04) and "
            "draws the trend over time."
        )
        + " |",
        "",
        t("Other id or variant column names work with `--user-col` and `--variant-col`."),
        "",
        t("The first line of the file:"),
        "",
        "```csv",
        ",".join(["user_id", "variant", *columns]),
        "```",
        "",
        t(
            "To fetch it from your database with `expcopilot fetch`, write a query that "
            "returns these columns in `queries/results.sql` beside spec.json, and run it once, "
            "after the stopping rule is met."
        ),
        "",
        f"### {t('If you can only export totals')}",
        "",
    ]
    return lines + _totals(spec, unit, t)


def totals_questions(spec: ExperimentSpec, lang: str) -> list[str]:
    """U05, and U06 when there are continuous metrics, as design.md lists them: asked only
    when the results come as totals (D-53, D-58)."""
    unit = text.unit_name(spec.randomization_unit, lang)
    code, question = checks.totals_question(unit, lang, spec.several_treatments())
    lines = [f"- **{code}** {text.tr(lang, '(Only with an aggregated CSV)')} {question}"]
    continuous = [m.name for m in spec.metrics if m.type == "continuous"]
    if continuous:
        code, question = checks.skew_question(continuous, lang)
        only = text.tr(lang, "(Only with an aggregated CSV that has no skewness column)")
        lines.append(f"- **{code}** {only} {question}")
    return lines


def _csv_rows(spec: ExperimentSpec, unit: str, window: str, t) -> dict[str, str]:
    """Column -> what goes in it, in metric order; a column shared by metrics is listed once."""
    rows: dict[str, str] = {}
    by_column: dict[str, list[Metric]] = {}
    for m in spec.metrics:
        if m.type != "unsupported":
            by_column.setdefault(m.column or m.name, []).append(m)
    for column, metrics in by_column.items():
        definition = report.cell("; ".join(m.definition for m in metrics))
        m = metrics[0]
        if m.type == "binary":
            rows[column] = t(
                "1 if the {unit} counts toward this metric within the measurement window "
                "({window}), else 0. Metric: {definition}",
                unit=unit,
                window=window,
                definition=definition,
            )
        elif m.type == "continuous":
            rows[column] = t(
                "A number: the {unit}'s value within the measurement window ({window}). "
                "Metric: {definition}",
                unit=unit,
                window=window,
                definition=definition,
            )
        else:
            rows[column] = t(
                "A number: the {unit}'s numerator within the measurement window ({window}). "
                "Metric: {definition}",
                unit=unit,
                window=window,
                definition=definition,
            )
            if m.denominator_column:
                rows[m.denominator_column] = t(
                    "A number: the {unit}'s denominator for `{name}` within the same window.",
                    unit=unit,
                    name=report.cell(m.name),
                )
    return rows


def _totals(spec: ExperimentSpec, unit: str, t) -> list[str]:
    """The totals alternative (D-53, D-58); ratio metrics need rows per unit."""
    ratios = [m.name for m in spec.metrics if m.type == "ratio"]
    if ratios:
        return [
            t(
                "This design has ratio metrics ({names}), so the data must be one row per "
                "unit: their variance needs each unit's numerator and denominator.",
                names=", ".join(f"`{report.cell(name)}`" for name in ratios),
            ),
            "",
        ]
    counts = list(dict.fromkeys(m.column or m.name for m in spec.metrics if m.type == "binary"))
    means = list(dict.fromkeys(m.column or m.name for m in spec.metrics if m.type == "continuous"))
    header = ["variant", "users", *counts, *(f"{c}{s}" for c in means for s in SUFFIXES)]
    lines = [
        t(
            "One row per variant works too: `users` is how many were assigned to the group, "
            "and each metric column is how many of them have 1."
        ),
    ]
    if means:
        lines += [
            "",
            t(
                "For a continuous metric give its mean and standard deviation per group, and "
                "its skewness if you can; without the skewness, question U06 is asked "
                "(at least {minimum} units per group are needed either way).",
                minimum=config.MIN_UNITS_FOR_MEAN,
            ),
        ]
    return [
        *lines,
        "",
        "```csv",
        ",".join(header),
        "```",
        "",
        t(
            "Totals cannot show missing values, or a {unit} that appears twice or in both "
            "groups, so Q02, Q05 and Q06 are not checked and question U05 is asked instead.",
            unit=unit,
        ),
        "",
    ]


SUFFIXES = ("_mean", "_sd", "_skew")
