"""The `sample-size` command (docs/IMPLEMENTATION_PLAN.md §4.2, §6.2-§6.4).

It needs no experiment, so its output follows EXPCOPILOT_LANG (D-41).
"""

import json
import math
from typing import Annotated, Literal

import typer
from rich.console import Console
from rich.table import Table

from experiment_copilot import (
    cli,
    config,
    design,
    report,
    stats,
    stats_means,
    stats_multiple,
    text,
)
from experiment_copilot.models import DesignInputs, Duration, MdeOption

HELP = cli.HELP


@cli.app.command(
    "sample-size",
    help=HELP(
        "Calculate the sample size and duration of an A/B test on a conversion rate, or on a "
        "mean or ratio (--mean and --sd)."
    ),
)
def sample_size_command(
    baseline: Annotated[
        float | None, typer.Option(help=HELP("Control conversion rate, e.g. 0.10."))
    ] = None,
    mean: Annotated[
        float | None,
        typer.Option(
            "--mean", help=HELP("Baseline mean (or ratio) of a continuous or ratio metric.")
        ),
    ] = None,
    sd: Annotated[
        float | None,
        typer.Option("--sd", help=HELP("Standard deviation per unit of that metric.")),
    ] = None,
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
    treatments: Annotated[
        int,
        typer.Option(
            "--treatments",
            min=1,
            max=config.MAX_TREATMENTS,
            help=HELP(
                "Treatments beside the control (A/B/n): each is compared with the control at "
                "alpha / treatments, and every group gets the same share [default: 1]."
            ),
        ),
    ] = 1,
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
    numeric = mean is not None or sd is not None  # a continuous or ratio metric (D-56)
    if (baseline is not None) == numeric or (numeric and (mean is None or sd is None)):
        raise typer.BadParameter(
            t("Give --baseline for a conversion rate, or both --mean and --sd for a mean.")
        )
    _require_between("--baseline", baseline, 0, 1)
    _require_between("--mean", mean, 0, math.inf)
    _require_between("--sd", sd, 0, math.inf)
    _require_between("--mde-rel", mde_rel, 0, math.inf)
    _require_between("--mde-abs", mde_abs, 0, math.inf)
    _require_between("--alpha", alpha, *config.ALPHA_RANGE, include_high=True)
    _require_between("--treatment-share", treatment_share, 0, 1)
    if treatments > 1 and treatment_share is not None:  # D-68: every group the same share
        raise typer.BadParameter(
            t("With --treatments above 1 every group gets the same share; drop --treatment-share.")
        )
    _require_between("--traffic-fraction", traffic_fraction, 0, 1, include_high=True)

    mde_option = "--mde-rel" if mde_rel is not None else "--mde-abs"
    inputs = _cli_inputs(
        baseline_rate=(baseline, "--baseline"),
        baseline_mean=(mean, "--mean"),
        baseline_sd=(sd, "--sd"),
        mde=(mde_rel if mde_rel is not None else mde_abs, mde_option),
        mde_type=(None if table else "relative" if mde_rel is not None else "absolute", mde_option),
        alpha=(alpha, "--alpha"),
        power=(power, "--power"),
        treatment_share=(treatment_share, "--treatment-share"),
        daily_eligible_users=(daily_users, "--daily-users"),
        traffic_fraction=(traffic_fraction, "--traffic-fraction"),
    )
    direction: Literal["increase", "decrease"] = "decrease" if decrease else "increase"
    # The primary's level for each treatment (§6.2.3, D-68); one treatment keeps alpha.
    level = (
        stats_multiple.bonferroni_alpha(inputs.alpha.value, treatments)
        if treatments > 1
        else inputs.alpha.value
    )
    settings = (level, inputs.power.value, inputs.treatment_share.value)
    groups = treatments + 1

    try:
        if table and numeric:
            options = stats_means.mean_mde_tradeoff(
                mean, sd, direction, *settings, daily_users, inputs.traffic_fraction.value, groups
            )
        elif table:
            options = stats.mde_tradeoff(
                baseline, direction, *settings, daily_users, inputs.traffic_fraction.value, groups
            )
        else:
            if numeric:
                size = stats_means.mean_sample_size(
                    mean, sd, inputs.mde.value, inputs.mde_type.value, direction, *settings
                )
            else:
                size = stats.sample_size(
                    baseline, inputs.mde.value, inputs.mde_type.value, direction, *settings
                )
            size = stats.all_groups(size, groups)
            days = None
            if daily_users is not None:
                days = stats.duration(size.n_total, daily_users, inputs.traffic_fraction.value)
    except ValueError as error:
        cli._fail(str(error), lang)

    base = stats_means.MEAN_SAMPLE_SIZE_ASSUMPTIONS if numeric else stats.SAMPLE_SIZE_ASSUMPTIONS
    assumptions = [
        t(design.SEVERAL_GROUPS.get(a, a) if treatments > 1 else a)
        for a in (*base, stats.DURATION_ASSUMPTION)
    ]
    kind = "continuous" if numeric else "binary"
    several = []
    if treatments > 1:
        several = [
            t(
                "{k} treatments: every group gets the same share, and each treatment is "
                "compared with the control at {alpha} / {k} = {corrected} (Bonferroni).",
                k=treatments,
                alpha=f"{inputs.alpha.value:g}",
                corrected=f"{level:.4g}",
            )
        ]
    if as_json:
        payload = {
            "inputs": inputs.model_dump(mode="json"),
            "direction": direction,
            "assumptions": assumptions,
        }
        if treatments > 1:  # D-68: only then, so the two-group JSON stays as it was
            payload["treatments"] = treatments
            payload["alpha_per_treatment"] = level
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
        _print_tradeoff(console, inputs, direction, options, lang, kind, treatments)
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
                kind,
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
                treatments,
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
    for line in several:
        console.print(line)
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
    console: Console,
    inputs: DesignInputs,
    direction: str,
    options: list[MdeOption],
    lang: str,
    kind: str = "binary",
    treatments: int = 1,
) -> None:
    t = text.translator(lang)
    baseline = (
        report.rate(inputs.baseline_rate.value)
        if kind == "binary"
        else t(
            "mean {mean} (standard deviation {sd})",
            mean=report.number(inputs.baseline_mean.value),
            sd=report.number(inputs.baseline_sd.value),
        )
    )
    title = t(
        "MDE trade-off: baseline {baseline}, alpha {alpha} two-sided, power {power}, "
        "treatment share {share}, {direction}",
        baseline=baseline,
        alpha=f"{inputs.alpha.value:g}",
        power=report.rate(inputs.power.value),
        share=report.rate(inputs.treatment_share.value),
        direction=t(direction),
    )
    grid = Table(title=title, title_justify="left")
    target = t("Target rate") if kind == "binary" else t("Target value")
    treatment = t("Each treatment") if treatments > 1 else t("Treatment")
    for column in (t("Relative MDE"), target, t("Control"), treatment):
        grid.add_column(column, justify="right")
    grid.add_column(t("Required days"), justify="right")
    grid.add_column(t("Recommended days"), justify="right")
    grid.add_column(t("Note"))
    for option in options:
        size, days = option.sample_size, option.duration
        grid.add_row(
            report.relative(size.relative_effect),
            report.metric_value(size.p_treatment, kind),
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
