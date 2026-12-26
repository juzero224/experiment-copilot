"""The `validate` command (docs/IMPLEMENTATION_PLAN.md §4.2): check a design, confirm it, and
save it as one file to print or share (D-84). Split from cli.py, which was at 400 lines
(§2.3 rule 5).
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from experiment_copilot import cli, config, design, design_html, storage, text

HELP = cli.HELP


@cli.app.command(
    "validate",
    help=HELP("Check a design and recompute its derived values; --confirm also saves it."),
)
def validate_command(
    spec_path: Annotated[Path, typer.Argument(help=HELP("Path to spec.json."))],
    confirm: Annotated[
        bool,
        typer.Option(
            "--confirm", help=HELP("Mark the design as confirmed; save spec.json and design.md.")
        ),
    ] = False,
    yes: Annotated[
        bool, typer.Option("--yes", help=HELP("Skip the confirmation prompt (with --confirm)."))
    ] = False,
    html: Annotated[
        bool,
        typer.Option(
            "--html",
            help=HELP("Also save the design document as design.html, one file to print or share."),
        ),
    ] = False,
) -> None:
    if yes and not confirm:
        raise typer.BadParameter(
            text.tr(config.env_language(), "--yes only works together with --confirm.")
        )

    spec = design.recompute(cli._load_spec(spec_path))
    lang = text.language(spec.request)
    t = text.translator(lang)
    console = Console()
    cli._print_design(console, spec)

    if html and not confirm:  # a draft too: the document says that it is one
        try:
            page = design_html.save_page(spec, spec_path)
        except OSError as error:
            cli._save_failed(spec_path.parent, error, lang)
        console.print(t("Saved {page}. Open it in a browser to print it.", page=page))
    if any(issue.severity == "error" for issue in spec.validation):
        if confirm:
            console.print(t("Cannot confirm: fix the errors above first. No files were changed."))
        raise typer.Exit(1)
    if not confirm:
        return

    console.print(cli._design_inputs_table(spec))
    if not yes and not typer.confirm(t("Confirm this design?"), default=False):
        console.print(t("Not confirmed. No files were changed."))
        return

    now = datetime.now(UTC)
    confirmed = spec.model_copy(
        update={"status": "designed", "confirmed_at": now, "updated_at": now}
    )
    design_path = spec_path.with_name("design.md")
    try:
        storage.save_spec(confirmed, spec_path)
        design_html.save(confirmed, spec_path, page=html)
    except OSError as error:
        cli._save_failed(spec_path.parent, error, lang)
    console.print(t("Confirmed. Saved {spec} and {design}.", spec=spec_path, design=design_path))
    if html:
        page = spec_path.with_name(design_html.FILE)
        console.print(t("Saved {page}. Open it in a browser to print it.", page=page))
    else:
        console.print(t(design_html.HINT, spec=spec_path))
