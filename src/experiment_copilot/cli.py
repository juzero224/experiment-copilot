"""Command-line entry point (`expcopilot`)."""

import json
import math
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal, NoReturn

import typer
from pydantic import ValidationError
from rich.console import Console
from rich.table import Table
from rich.text import Text

from experiment_copilot import __version__, config, design, report, stats, storage
from experiment_copilot.agent.client import OpenAIClient
from experiment_copilot.models import (
    DesignInputs,
    Duration,
    ExperimentSpec,
    MdeOption,
    SampleSize,
    SampleSizePlan,
    Sourced,
)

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
    _replace_unencodable_output()


def _replace_unencodable_output() -> None:
    """Redirected output uses the locale encoding on Windows (e.g. CP949), which lacks some
    characters such as '—'. Show those as '?' instead of failing (§4.4)."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="replace")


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
        _fail(str(error))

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
        direction_source = "user (CLI --decrease)" if decrease else "default"
        console.print(
            _inputs_table(f"Sample size: {size.method}", inputs, direction, direction_source, size)
        )
        console.print(
            _result_table(
                size,
                days.required_days if days else None,
                days.recommended_days if days else None,
                "pass --daily-users to estimate the duration",
            )
        )
        if _exceeds_max_days(days):
            console.print(
                f"Warning: the recommended duration is over {config.MAX_RECOMMENDED_DAYS} days. "
                "Consider a larger MDE or more traffic."
            )
    console.print("Assumptions:")
    for assumption in assumptions:
        console.print(f"  - {assumption}")


@app.command("validate")
def validate_command(
    spec_path: Annotated[Path, typer.Argument(help="Path to spec.json.")],
    confirm: Annotated[
        bool,
        typer.Option(
            "--confirm", help="Mark the design as confirmed; save spec.json and design.md."
        ),
    ] = False,
    yes: Annotated[
        bool, typer.Option("--yes", help="Skip the confirmation prompt (with --confirm).")
    ] = False,
) -> None:
    """Check a design and recompute its derived values; --confirm also saves it."""
    if yes and not confirm:
        raise typer.BadParameter("--yes only works together with --confirm.")

    spec = design.recompute(_load_spec(spec_path))
    console = Console()
    _print_design(console, spec)

    if any(issue.severity == "error" for issue in spec.validation):
        if confirm:
            console.print("Cannot confirm: fix the errors above first. No files were changed.")
        raise typer.Exit(1)
    if not confirm:
        return

    console.print(_design_inputs_table(spec))
    if not yes and not typer.confirm("Confirm this design?", default=False):
        console.print("Not confirmed. No files were changed.")
        return

    now = datetime.now(UTC)
    confirmed = spec.model_copy(
        update={"status": "designed", "confirmed_at": now, "updated_at": now}
    )
    design_path = spec_path.with_name("design.md")
    try:
        storage.save_spec(confirmed, spec_path)
        storage.save_text(design_path, report.render_design(confirmed))
    except OSError as error:
        _save_failed(spec_path.parent, error)
    console.print(f"Confirmed. Saved {spec_path} and {design_path}.")


def _llm_client(model: str | None) -> OpenAIClient:
    """The LLM client for `design` and `analyze`; tests replace this with a fake."""
    return OpenAIClient(model)


def _design_inputs_table(spec: ExperimentSpec) -> Table:
    primary = design.primary_metric(spec)
    return _inputs_table(
        "Design inputs",
        spec.inputs,
        primary.desired_direction,
        f"primary metric '{primary.name}'",
        spec.plan,
    )


def _save_failed(folder: Path, error: OSError) -> NoReturn:
    _fail(f"Cannot save to {folder}: {error.strerror or error}")


def _fail(message: str) -> NoReturn:
    typer.echo(f"Error: {message}", err=True)
    raise typer.Exit(1)


def _load_spec(path: Path) -> ExperimentSpec:
    try:
        return storage.load_spec(path)
    except OSError as error:
        _fail(f"Cannot read {path}: {error.strerror or error}")
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in e['loc']) or 'file'}: {e['msg']}"
            for e in error.errors()
        )
        _fail(f"{path} is not a valid spec. {problems}")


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


def _shown(value: Sourced | None, fmt) -> str:
    return "-" if value is None else fmt(value.value)


def _inputs_table(
    title: str,
    inputs: DesignInputs,
    direction: str,
    direction_source: str,
    target: SampleSize | SampleSizePlan | None,
) -> Table:
    mde, mde_type = inputs.mde, inputs.mde_type
    mde_format = report.relative if mde_type and mde_type.value == "relative" else report.points
    table = Table(title=title, title_justify="left")
    table.add_column("Input")
    table.add_column("Value", justify="right")
    table.add_column("Source")
    table.add_row(
        "Baseline rate", _shown(inputs.baseline_rate, report.rate), _source(inputs.baseline_rate)
    )
    table.add_row(
        f"MDE ({mde_type.value if mde_type else '?'})", _shown(mde, mde_format), _source(mde)
    )
    table.add_row("Direction", direction, direction_source)
    if target is not None:
        table.add_row(
            "Target rate",
            f"{report.rate(target.p_treatment)} ({report.points(target.absolute_effect)}, "
            f"{report.relative(target.relative_effect)})",
            "derived",
        )
    table.add_row("Significance level", f"{inputs.alpha.value:g}", _source(inputs.alpha))
    table.add_row("Power", report.rate(inputs.power.value), _source(inputs.power))
    table.add_row(
        "Treatment share",
        report.rate(inputs.treatment_share.value),
        _source(inputs.treatment_share),
    )
    table.add_row(
        "Daily eligible users",
        _shown(inputs.daily_eligible_users, report.count),
        _source(inputs.daily_eligible_users),
    )
    table.add_row(
        "Traffic fraction",
        report.rate(inputs.traffic_fraction.value),
        _source(inputs.traffic_fraction),
    )
    return table


def _result_table(
    size: SampleSize | SampleSizePlan,
    required_days: int | None,
    recommended_days: int | None,
    missing_days_note: str,
    units: str = "users",
) -> Table:
    table = Table(title="Result", title_justify="left")
    table.add_column("Item")
    table.add_column("Value", justify="right")
    table.add_column("Note")
    table.add_row("Control group", f"{report.count(size.n_control)} {units}", "")
    table.add_row("Treatment group", f"{report.count(size.n_treatment)} {units}", "")
    table.add_row("Total", f"{report.count(size.n_total)} {units}", "")
    if required_days is None:
        table.add_row("Duration", "-", missing_days_note)
    else:
        table.add_row("Required duration", f"{required_days} days", "")
        table.add_row(
            "Recommended duration",
            f"{recommended_days} days",
            f"whole weeks, at least {config.MIN_DURATION_DAYS} days",
        )
    return table


def _print_design(console: Console, spec: ExperimentSpec) -> None:
    console.print(f"{spec.title} ({spec.id}), status: {spec.status}")
    # What the user is agreeing to beyond the numbers (D-40), shown as written in the spec.
    if spec.context is not None and spec.context.decision:
        console.print(Text(f"Decision: {spec.context.decision}"))
    console.print(Text(f"Randomization unit: {spec.randomization_unit}"))
    if spec.measurement_window:
        console.print(Text(f"Measurement window: {spec.measurement_window}"))
    for risk in spec.risks:
        console.print(Text(f"Risk: {risk}"))
    plan = spec.plan
    if plan is None:
        console.print("Plan: not computed until the errors below are fixed.")
    else:
        console.print(
            _result_table(
                plan,
                plan.required_days,
                plan.recommended_days,
                "set inputs.daily_eligible_users to estimate the duration",
                report.units(spec),
            )
        )
        console.print(f"Stopping rule: {plan.stopping_rule}")

    if not spec.validation:
        console.print("Validation: no issues.")
        return
    issues = Table(title="Validation", title_justify="left")
    issues.add_column("Code")
    issues.add_column("Severity")
    issues.add_column("Message")
    for issue in sorted(spec.validation, key=lambda i: (report.SEVERITY_ORDER[i.severity], i.code)):
        issues.add_row(issue.code, issue.severity, issue.message)
    console.print(issues)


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


# The design and analyze commands live in their own modules (§2.2); importing them
# registers them on the app.
from experiment_copilot import cli_analyze, cli_design  # noqa: E402, F401
