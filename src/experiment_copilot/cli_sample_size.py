"""The `sample-size` command (docs/IMPLEMENTATION_PLAN.md §4.2, §6.2-§6.4).

It needs no experiment, so its output follows EXPCOPILOT_LANG (D-41).
"""

import json
import math
from typing import Annotated, Literal

import typer
from rich.console import Console
from rich.table import Table

from experiment_copilot import cli, config, report, stats, text
from experiment_copilot.models import DesignInputs, Duration, MdeOption

HELP = cli.HELP


@cli.app.command(
    "sample-size",
    help=HELP("Calculate the sample size and duration of an A/B test on a conversion rate."),
)
def sample_size_command(
    baseline: Annotated[float, typer.Option(help=HELP("Control conversion rate, e.g. 0.10."))],
    mde_rel: Annotated[
        float | None, typer.Option("--mde-rel", help=HELP("Relative MDE, e.g. 0.10 for 10%."))
    ] = None,
    mde_abs: Annotated[
        float | None,
        typer.Option("--mde-abs", help=HELP("Absolute MDE, e.g. 0.01 for 1 point.")),
    ] = None,
    alpha: Annotated[
        float | None,
        typer.Option(
            help=HELP(
                "Two-sided significance level [default: {value}].", value=config.DEFAULT_ALPHA
            )
        ),
    ] = None,
    power: Annotated[
        float | None,
        typer.Option(
            min=config.POWER_RANGE[0],
            max=config.POWER_RANGE[1],
            help=HELP("Statistical power [default: {value}].", value=config.DEFAULT_POWER),
        ),
    ] = None,
    treatment_share: Annotated[
        float | None,
        typer.Option(
            help=HELP(
                "Share of users assigned to treatment [default: {value}].",
                value=config.DEFAULT_TREATMENT_SHARE,
            )
        ),
    ] = None,
    daily_users: Annotated[
        int | None,
        typer.Option(
            "--daily-users",
            min=1,
            help=HELP("New unique eligible users per day. Needed to estimate the duration."),
        ),
    ] = None,
    traffic_fraction: Annotated[
        float | None,
        typer.Option(
            help=HELP(
                "Share of eligible users that enter the experiment [default: {value}].",
                value=config.DEFAULT_TRAFFIC_FRACTION,
            )
        ),
    ] = None,
    decrease: Annotated[
        bool,
        typer.Option("--decrease", help=HELP("Apply the MDE as a decrease (lower is better).")),
    ] = False,
    table: Annotated[
        bool, typer.Option("--table", help=HELP("Show every MDE candidate instead of one MDE."))
    ] = False,
    as_json: Annotated[
        bool, typer.Option("--json", help=HELP("Print JSON instead of tables."))
    ] = False,
) -> None:
    lang = config.env_language()
    t = text.translator(lang)
    if table and (mde_rel is not None or mde_abs is not None):
        raise typer.BadParameter(t("--table shows every MDE candidate; drop --mde-rel/--mde-abs."))
    if not table and (mde_rel is None) == (mde_abs is None):
        raise typer.BadParameter(t("Give exactly one of --mde-rel or --mde-abs, or use --table."))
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
    settings = (inputs.alpha.value, inputs.power.value, inputs.treatment_share.value)

    try:
        if table:
            options = stats.mde_tradeoff(
                baseline, direction, *settings, daily_users, inputs.traffic_fraction.value
            )
        else:
            size = stats.sample_size(
                baseline, inputs.mde.value, inputs.mde_type.value, direction, *settings
            )
            days = None
            if daily_users is not None:
                days = stats.duration(size.n_total, daily_users, inputs.traffic_fraction.value)
    except ValueError as error:
        cli._fail(str(error), lang)

    assumptions = [t(a) for a in (*stats.SAMPLE_SIZE_ASSUMPTIONS, stats.DURATION_ASSUMPTION)]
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
        _print_tradeoff(console, inputs, direction, options, lang)
    else:
        direction_source = t("user (CLI --decrease)") if decrease else t("default")
        console.print(
            cli._inputs_table(
                t("Sample size: {method}", method=t(size.method)),
                inputs,
                direction,
                direction_source,
                size,
                lang,
            )
        )
        console.print(
            cli._result_table(
                size,
                days.required_days if days else None,
                days.recommended_days if days else None,
                t("pass --daily-users to estimate the duration"),
                "user",
                lang,
            )
        )
        if _exceeds_max_days(days):
            console.print(
                t(
                    "Warning: the recommended duration is over {max_days} days. Consider a "
                    "larger MDE or more traffic.",
                    max_days=config.MAX_RECOMMENDED_DAYS,
                )
            )
    console.print(t("Assumptions:"))
    for assumption in assumptions:
        console.print(f"  - {assumption}")


def _require_between(
    option: str, value: float | None, low: float, high: float, *, include_high: bool = False
) -> None:
    """Reject a value outside (low, high), or (low, high] when include_high is set."""
    if value is None or low < value < high or (include_high and value == high):
        return
    bracket = "]" if include_high else ")"
    raise typer.BadParameter(
        text.tr(
            config.env_language(),
            "{option} must be in ({low}, {high}{bracket}, got {value}.",
            option=option,
            low=f"{low:g}",
            high=f"{high:g}",
            bracket=bracket,
            value=f"{value:g}",
        )
    )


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


def _print_tradeoff(
    console: Console, inputs: DesignInputs, direction: str, options: list[MdeOption], lang: str
) -> None:
    t = text.translator(lang)
    title = t(
        "MDE trade-off: baseline {baseline}, alpha {alpha} two-sided, power {power}, "
        "treatment share {share}, {direction}",
        baseline=report.rate(inputs.baseline_rate.value),
        alpha=f"{inputs.alpha.value:g}",
        power=report.rate(inputs.power.value),
        share=report.rate(inputs.treatment_share.value),
        direction=t(direction),
    )
    grid = Table(title=title, title_justify="left")
    for column in (t("Relative MDE"), t("Target rate"), t("Control"), t("Treatment")):
        grid.add_column(column, justify="right")
    grid.add_column(t("Required days"), justify="right")
    grid.add_column(t("Recommended days"), justify="right")
    grid.add_column(t("Note"))
    for option in options:
        size, days = option.sample_size, option.duration
        grid.add_row(
            report.relative(size.relative_effect),
            report.rate(size.p_treatment),
            report.count(size.n_control),
            report.count(size.n_treatment),
            str(days.required_days) if days else "-",
            str(days.recommended_days) if days else "-",
            t("over {max_days} days", max_days=config.MAX_RECOMMENDED_DAYS)
            if option.exceeds_max_days
            else "",
        )
    console.print(grid)
    if inputs.daily_eligible_users is None:
        console.print(t("Pass --daily-users to estimate durations."))
