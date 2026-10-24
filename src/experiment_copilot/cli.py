"""Command-line entry point (`expcopilot`)."""

import json
import math
from typing import Annotated, Literal

import typer
from rich.console import Console
from rich.table import Table

from experiment_copilot import __version__, config, report, stats
from experiment_copilot.models import DesignInputs, Duration, MdeOption, SampleSize, Sourced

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


@app.command("sample-size")
def sample_size_command(
    baseline: Annotated[float, typer.Option(help="Control conversion rate, e.g. 0.10.")],
    mde_rel: Annotated[
        float | None, typer.Option("--mde-rel", help="Relative MDE, e.g. 0.10 for 10%.")
    ] = None,
    mde_abs: Annotated[
        float | None, typer.Option("--mde-abs", help="Absolute MDE, e.g. 0.01 for 1 point.")
    ] = None,
    alpha: Annotated[
        float | None,
        typer.Option(help=f"Two-sided significance level [default: {config.DEFAULT_ALPHA}]."),
    ] = None,
    power: Annotated[
        float | None,
        typer.Option(
            min=config.POWER_RANGE[0],
            max=config.POWER_RANGE[1],
            help=f"Statistical power [default: {config.DEFAULT_POWER}].",
        ),
    ] = None,
    treatment_share: Annotated[
        float | None,
        typer.Option(
            help="Share of users assigned to treatment "
            f"[default: {config.DEFAULT_TREATMENT_SHARE}]."
        ),
    ] = None,
    daily_users: Annotated[
        int | None,
        typer.Option(
            "--daily-users",
            min=1,
            help="New unique eligible users per day. Needed to estimate the duration.",
        ),
    ] = None,
    traffic_fraction: Annotated[
        float | None,
        typer.Option(
            help="Share of eligible users that enter the experiment "
            f"[default: {config.DEFAULT_TRAFFIC_FRACTION}]."
        ),
    ] = None,
    decrease: Annotated[
        bool,
        typer.Option("--decrease", help="Apply the MDE as a decrease (lower is better)."),
    ] = False,
    table: Annotated[
        bool, typer.Option("--table", help="Show every MDE candidate instead of one MDE.")
    ] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Print JSON instead of tables.")] = False,
) -> None:
    """Calculate the sample size and duration of an A/B test on a conversion rate."""
    if table and (mde_rel is not None or mde_abs is not None):
        raise typer.BadParameter("--table shows every MDE candidate; drop --mde-rel/--mde-abs.")
    if not table and (mde_rel is None) == (mde_abs is None):
        raise typer.BadParameter("Give exactly one of --mde-rel or --mde-abs, or use --table.")
    _require_between("--baseline", baseline, 0, 1)
    _require_between("--mde-rel", mde_rel, 0, math.inf)
    _require_between("--mde-abs", mde_abs, 0, math.inf)
    _require_between("--alpha", alpha, *config.ALPHA_RANGE, include_high=True)
    _require_between("--treatment-share", treatment_share, 0, 1)
    _require_between("--traffic-fraction", traffic_fraction, 0, 1, include_high=True)

    mde_option = "--mde-rel" if mde_rel is not None else "--mde-abs"
    inputs = _cli_inputs(
        baseline_rate=(baseline, "--baseline"),
        mde=(mde_rel if mde_rel is not None else mde_abs, mde_option),
        mde_type=(None if table else "relative" if mde_rel is not None else "absolute", mde_option),
        alpha=(alpha, "--alpha"),
        power=(power, "--power"),
        treatment_share=(treatment_share, "--treatment-share"),
        daily_eligible_users=(daily_users, "--daily-users"),
        traffic_fraction=(traffic_fraction, "--traffic-fraction"),
    )
    direction: Literal["increase", "decrease"] = "decrease" if decrease else "increase"
    design = (inputs.alpha.value, inputs.power.value, inputs.treatment_share.value)

    try:
        if table:
            options = stats.mde_tradeoff(
                baseline, direction, *design, daily_users, inputs.traffic_fraction.value
            )
        else:
            size = stats.sample_size(
                baseline, inputs.mde.value, inputs.mde_type.value, direction, *design
            )
            days = None
            if daily_users is not None:
                days = stats.duration(size.n_total, daily_users, inputs.traffic_fraction.value)
    except ValueError as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(1) from error

    assumptions = [*stats.SAMPLE_SIZE_ASSUMPTIONS, stats.DURATION_ASSUMPTION]
    if as_json:
        payload = {
            "inputs": inputs.model_dump(mode="json"),
            "direction": direction,
            "assumptions": assumptions,
        }
        if table:
            payload["options"] = [o.model_dump(mode="json") for o in options]
        else:
            payload["sample_size"] = size.model_dump(mode="json")
            payload["duration"] = days.model_dump(mode="json") if days else None
            payload["exceeds_max_days"] = _exceeds_max_days(days)
        typer.echo(json.dumps(payload, indent=2, ensure_ascii=False))
        return

    console = Console()
    if table:
        _print_tradeoff(console, inputs, direction, options)
    else:
        _print_sample_size(console, inputs, direction, size, days)
    console.print("Assumptions:")
    for assumption in assumptions:
        console.print(f"  - {assumption}")


def _require_between(
    option: str, value: float | None, low: float, high: float, *, include_high: bool = False
) -> None:
    """Reject a value outside (low, high), or (low, high] when include_high is set."""
    if value is None or low < value < high or (include_high and value == high):
        return
    bracket = "]" if include_high else ")"
    raise typer.BadParameter(f"{option} must be in ({low:g}, {high:g}{bracket}, got {value:g}.")


def _cli_inputs(**given: tuple[object, str]) -> DesignInputs:
    """DesignInputs with values given on the command line marked as user input."""
    return DesignInputs(
        **{
            field: {"value": value, "source": "user", "evidence": f"CLI {option}"}
            for field, (value, option) in given.items()
            if value is not None
        }
    )


def _exceeds_max_days(days: Duration | None) -> bool:
    return days is not None and days.recommended_days > config.MAX_RECOMMENDED_DAYS


def _source(value: Sourced | None) -> str:
    if value is None:
        return "not given"
    return f"{value.source} ({value.evidence})" if value.evidence else str(value.source)


def _print_sample_size(
    console: Console,
    inputs: DesignInputs,
    direction: str,
    size: SampleSize,
    days: Duration | None,
) -> None:
    mde = inputs.mde.value
    mde_text = report.relative(mde) if inputs.mde_type.value == "relative" else report.points(mde)
    daily = inputs.daily_eligible_users
    target = (
        f"{report.rate(size.p_treatment)} ({report.points(size.absolute_effect)}, "
        f"{report.relative(size.relative_effect)})"
    )

    given = Table(title=f"Sample size: {size.method}", title_justify="left")
    given.add_column("Input")
    given.add_column("Value", justify="right")
    given.add_column("Source")
    given.add_row("Baseline rate", report.rate(size.p_control), _source(inputs.baseline_rate))
    given.add_row(f"MDE ({inputs.mde_type.value})", mde_text, _source(inputs.mde))
    given.add_row(
        "Direction", direction, "user (CLI --decrease)" if direction == "decrease" else "default"
    )
    given.add_row("Target rate", target, "derived")
    given.add_row("Significance level", f"{inputs.alpha.value:g}", _source(inputs.alpha))
    given.add_row("Power", report.rate(inputs.power.value), _source(inputs.power))
    given.add_row(
        "Treatment share",
        report.rate(inputs.treatment_share.value),
        _source(inputs.treatment_share),
    )
    given.add_row(
        "Daily eligible users", report.count(daily.value) if daily else "-", _source(daily)
    )
    given.add_row(
        "Traffic fraction",
        report.rate(inputs.traffic_fraction.value),
        _source(inputs.traffic_fraction),
    )
    console.print(given)

    result = Table(title="Result", title_justify="left")
    result.add_column("Item")
    result.add_column("Value", justify="right")
    result.add_column("Note")
    result.add_row("Control group", f"{report.count(size.n_control)} users", "")
    result.add_row("Treatment group", f"{report.count(size.n_treatment)} users", "")
    result.add_row("Total", f"{report.count(size.n_total)} users", "")
    if days is None:
        result.add_row("Duration", "-", "pass --daily-users to estimate the duration")
    else:
        result.add_row("Required duration", f"{days.required_days} days", "")
        result.add_row(
            "Recommended duration",
            f"{days.recommended_days} days",
            f"whole weeks, at least {config.MIN_DURATION_DAYS} days",
        )
    console.print(result)
    if _exceeds_max_days(days):
        console.print(
            f"Warning: the recommended duration is over {config.MAX_RECOMMENDED_DAYS} days. "
            "Consider a larger MDE or more traffic."
        )


def _print_tradeoff(
    console: Console, inputs: DesignInputs, direction: str, options: list[MdeOption]
) -> None:
    title = (
        f"MDE trade-off: baseline {report.rate(inputs.baseline_rate.value)}, "
        f"alpha {inputs.alpha.value:g} two-sided, power {report.rate(inputs.power.value)}, "
        f"treatment share {report.rate(inputs.treatment_share.value)}, {direction}"
    )
    grid = Table(title=title, title_justify="left")
    for column in ("Relative MDE", "Target rate", "Control", "Treatment"):
        grid.add_column(column, justify="right")
    grid.add_column("Required days", justify="right")
    grid.add_column("Recommended days", justify="right")
    grid.add_column("Note")
    for option in options:
        size, days = option.sample_size, option.duration
        grid.add_row(
            report.relative(size.relative_effect),
            report.rate(size.p_treatment),
            report.count(size.n_control),
            report.count(size.n_treatment),
            str(days.required_days) if days else "-",
            str(days.recommended_days) if days else "-",
            f"over {config.MAX_RECOMMENDED_DAYS} days" if option.exceeds_max_days else "",
        )
    console.print(grid)
    if inputs.daily_eligible_users is None:
        console.print("Pass --daily-users to estimate durations.")
