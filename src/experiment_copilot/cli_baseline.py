"""The `baseline` command (docs/IMPLEMENTATION_PLAN.md §4.2, §8.4, D-57): compute a draft
design's baseline from past data and record it with the source "data".

Every number comes from past_data.py; this module reads the files, prints what was
computed, and saves spec.json and design.md, in the request's language (D-41).
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table
from rich.text import Text

from experiment_copilot import cli, design_report, report, storage, text

HELP = cli.HELP
LABELS = {
    "baseline_rate": "Baseline rate",
    "baseline_mean": "Baseline mean (or ratio)",
    "baseline_sd": "Standard deviation per unit",
    "baseline_skewness": "Skewness of the values",
}


@cli.app.command(
    "baseline",
    help=HELP(
        "Compute a draft design's baseline (rate, or mean and standard deviation) from past "
        "data, one row per unit; saves spec.json and design.md."
    ),
)
def baseline_command(
    data_path: Annotated[
        Path,
        typer.Argument(
            metavar="PAST_DATA",
            help=HELP(
                "CSV from before the experiment: one row per unit with the id and the "
                "primary metric's columns."
            ),
        ),
    ],
    spec_path: Annotated[Path, typer.Option("--spec", help=HELP("The draft design (spec.json)."))],
    user_col: Annotated[
        str,
        typer.Option(
            "--user-col", help=HELP("Id column of the randomized unit (user, account...).")
        ),
    ] = "user_id",
    encoding: Annotated[
        str | None,
        typer.Option(help=HELP("CSV encoding (default: UTF-8, then CP949 with a warning).")),
    ] = None,
) -> None:
    from experiment_copilot import data, past_data  # pandas loads only for this command

    spec = cli._load_spec(spec_path)
    lang = text.language(spec.request)
    t = text.translator(lang)
    if spec.status == "designed":
        cli._fail(
            t(
                "{path} is confirmed; its inputs are not changed. Start a new design to use "
                "other numbers.",
                path=spec_path,
            ),
            lang,
        )
    try:
        columns = past_data.needed_columns(spec, user_col)
        loaded = data.load_csv(data_path, encoding, user_col, lang, "user", columns)
        summary = past_data.summarize(loaded, spec, user_col)
    except OSError as error:
        cli._fail(t("Cannot read {path}: {error}", path=data_path, error=cli._reason(error)), lang)
    except data.DataError as error:
        cli._fail(t("Nothing was recorded. {problem}", problem=str(error)), lang)

    updated, replaced = past_data.record(spec, summary, loaded.info, datetime.now(UTC))
    try:
        storage.save_spec(updated, spec_path)
        storage.save_text(spec_path.with_name("design.md"), design_report.render_design(updated))
    except OSError as error:
        cli._save_failed(spec_path.parent, error, lang)

    console = Console()
    for warning in loaded.warnings:
        console.print(Text(t("Warning: {warning}", warning=warning)))
    console.print(Text(t("Computed by code: baseline from past data")))
    table = Table()
    table.add_column(t("Input"))
    table.add_column(t("Value"), justify="right")
    for key, value in computed(summary):
        table.add_row(label(key, t), shown(key, value))
    console.print(table)
    for line in summary_lines(summary, data_path.name, t):
        console.print(Text(line))
    if replaced:
        names = ", ".join(label(key, t) for key in replaced)
        console.print(Text(t("Replaced the earlier values of: {names}.", names=names)))
    for issue in updated.validation:
        if issue.code == "D023":
            console.print(Text(f"{issue.code} {issue.message}"))
    console.print(
        Text(
            t(
                "Saved {spec} and design.md. Continue the design with: expcopilot design --spec "
                "{spec}",
                spec=spec_path,
            )
        )
    )


def computed(summary) -> list[tuple[str, float]]:
    """Every computed input: the primary's by name, then each guardrail's as
    "metric.name" (D-63)."""
    return [
        *summary.values.items(),
        *(
            (f"{metric}.{name}", value)
            for metric, values in summary.guardrails.items()
            for name, value in values.items()
        ),
    ]


def label(key: str, t) -> str:
    """'Baseline rate', or '`had_error`: Baseline rate' for a guardrail's input."""
    metric, _, name = key.rpartition(".")
    return f"`{metric}`: {t(LABELS[name])}" if metric else t(LABELS[name])


def summary_lines(summary, file: str, t) -> list[str]:
    """What the values were computed from, and the guardrails left out and why."""
    lines = [
        t(
            "From {rows} units of {file}, for the primary metric `{metric}`.",
            rows=report.count(summary.rows),
            file=file,
            metric=summary.metric.name,
        )
    ]
    if summary.guardrails:
        names = ", ".join(f"`{name}`" for name in summary.guardrails)
        lines.append(t("Also for the guardrails {names}.", names=names))
    lines += [
        t("Guardrail `{name}` was not computed: {reason}", name=name, reason=reason)
        for name, reason in summary.skipped.items()
    ]
    return lines


def shown(key: str, value: float) -> str:
    """A computed baseline as the terminal and the screen show it."""
    name = key.rpartition(".")[2]
    if name == "baseline_rate":
        return report.rate(value)
    return f"{value:.2f}" if name == "baseline_skewness" else report.number(value)
