"""The `fetch` command (docs/IMPLEMENTATION_PLAN.md §4.2, D-61): run a SQL file on the
user's database and keep the rows as a CSV copy in the experiment's data/ folder.

For a confirmed design that is the experiment's results, for a draft its past data; the
next step is `analyze` or `baseline` on the copy, as with a CSV the user exported. The
work is in fetch.py; this module reads the options and prints what happened, in the
request's language (D-41).
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.text import Text

from experiment_copilot import cli, fetch, report, text

HELP = cli.HELP


@cli.app.command(
    "fetch",
    help=HELP(
        "Run a SQL file on the database in EXPCOPILOT_DB_URL and keep the rows as a CSV copy "
        "in the experiment's data folder: the results of a confirmed design, or past data "
        "for a draft."
    ),
)
def fetch_command(
    spec_path: Annotated[Path, typer.Option("--spec", help=HELP("The design (spec.json)."))],
    sql: Annotated[
        Path | None,
        typer.Option(
            "--sql",
            help=HELP(
                "SQL file to run (default: queries/results.sql for a confirmed design, "
                "queries/baseline.sql for a draft)."
            ),
        ),
    ] = None,
) -> None:
    spec = cli._load_spec(spec_path)
    lang = text.language(spec.request)
    t = text.translator(lang)
    sql_path = sql or fetch.default_sql(spec_path, spec)
    now = datetime.now(UTC)
    try:
        url = fetch.database_url(lang)
        fetched = fetch.fetch(url, sql_path, spec_path.parent / fetch.DATA_FOLDER, now, lang)
    except fetch.FetchError as error:
        cli._fail(str(error), lang)

    console = Console()
    console.print(
        Text(
            t(
                "Saved {rows} rows from {database} to {path}.",
                rows=report.count(fetched.record.rows),
                database=fetched.record.database,
                path=fetched.path,
            )
        )
    )
    warning = fetch.early_warning(spec, now, lang)
    if warning:
        console.print(Text(t("Warning: {warning}", warning=warning)))
    step = "analyze" if spec.status == "designed" else "baseline"
    console.print(
        Text(
            t(
                "Next: expcopilot {step} {path} --spec {spec}",
                step=step,
                path=fetched.path,
                spec=spec_path,
            )
        )
    )
