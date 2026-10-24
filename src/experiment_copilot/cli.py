"""Command-line entry point (`expcopilot`)."""

from typing import Annotated

import typer

from experiment_copilot import __version__

app = typer.Typer(
    help="Design and analyze statistically sound A/B tests.",
    add_completion=False,
    no_args_is_help=True,
)


def _show_version(value: bool) -> None:
    if value:
        typer.echo(f"experiment-copilot {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_show_version,
            is_eager=True,
            help="Show the version and exit.",
        ),
    ] = False,
) -> None:
    """Design and analyze statistically sound A/B tests."""
