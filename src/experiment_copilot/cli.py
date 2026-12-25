"""Command-line entry point (`expcopilot`).

Output about an experiment follows the language of its request; everything else, help
included, follows EXPCOPILOT_LANG (D-41). Help text is read once, when the program starts.
"""

import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, NoReturn

import typer
from pydantic import ValidationError
from rich.console import Console
from rich.table import Table
from rich.text import Text

from experiment_copilot import (
    __version__,
    config,
    design,
    design_report,
    report,
    storage,
    text,
    validation_guardrails,
)
from experiment_copilot.agent.client import USAGE_URL, ChatGPTClient, OpenAIClient, connect
from experiment_copilot.design_guardrails import baseline_fields, margin_text
from experiment_copilot.models import (
    DesignInputs,
    ExperimentSpec,
    GuardrailInputs,
    SampleSize,
    SampleSizePlan,
    Sourced,
)

HELP = text.translator(config.env_language())

app = typer.Typer(
    help=HELP("Design and analyze statistically sound A/B tests."),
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
            help=HELP("Show the version and exit."),
        ),
    ] = False,
) -> None:
    _replace_unencodable_output()


def _replace_unencodable_output() -> None:
    """Redirected output uses the locale encoding on Windows (e.g. CP949), which lacks some
    characters such as '—'. Show those as '?' instead of failing (§4.4)."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="replace")


# sample-size lives in its own module (§2.2); importing it here registers it first, so
# help lists the commands in the order they are used.
from experiment_copilot import cli_sample_size  # noqa: E402, F401


@app.command(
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
) -> None:
    if yes and not confirm:
        raise typer.BadParameter(
            text.tr(config.env_language(), "--yes only works together with --confirm.")
        )

    spec = design.recompute(_load_spec(spec_path))
    lang = text.language(spec.request)
    t = text.translator(lang)
    console = Console()
    _print_design(console, spec)

    if any(issue.severity == "error" for issue in spec.validation):
        if confirm:
            console.print(t("Cannot confirm: fix the errors above first. No files were changed."))
        raise typer.Exit(1)
    if not confirm:
        return

    console.print(_design_inputs_table(spec))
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
        storage.save_text(design_path, design_report.render_design(confirmed))
    except OSError as error:
        _save_failed(spec_path.parent, error, lang)
    console.print(t("Confirmed. Saved {spec} and {design}.", spec=spec_path, design=design_path))


def _llm_client(model: str | None) -> ChatGPTClient | OpenAIClient:
    """The LLM client for `design` and `analyze`; tests replace this with a fake."""
    return connect(model)


def _plan_notice(client: object, lang: str) -> str | None:
    """That a command runs on the ChatGPT plan, said before it does (D-79); None with an
    API key."""
    if not isinstance(client, ChatGPTClient):
        return None
    return text.tr(
        lang,
        "Using your ChatGPT plan ({email}, {model}). Manage usage: {url}",
        email=client.email or "ChatGPT",
        model=client.model,
        url=USAGE_URL,
    )


def _design_inputs_table(spec: ExperimentSpec) -> Table:
    lang = text.language(spec.request)
    t = text.translator(lang)
    primary = design.primary_metric(spec)
    table = _inputs_table(
        t("Design inputs"),
        spec.inputs,
        primary.desired_direction,
        t("primary metric '{name}'", name=primary.name),
        spec.plan,
        lang,
        primary.type,
    )
    # Each guardrail's acceptable worsening and baseline, confirmed with the rest (D-63).
    for name, metric in validation_guardrails.analyzed_guardrails(spec).items():
        entry = spec.inputs.guardrails.get(name, GuardrailInputs())
        kind = t(entry.margin_type.value) if entry.margin_type else "?"
        table.add_row(
            t("`{name}`: acceptable worsening ({type})", name=name, type=kind),
            _shown(entry.margin, lambda v, m=metric, e=entry: margin_text(v, m, e, lang)),
            _source(entry.margin, lang),
        )
        for field, label, fmt in baseline_fields(metric):
            value = getattr(entry, field)
            if value is not None:
                table.add_row(
                    f"`{name}`: {t(label).lower()}", fmt(value.value), _source(value, lang)
                )
    return table


def _save_failed(folder: Path, error: OSError, lang: str) -> NoReturn:
    _fail(
        text.tr(lang, "Cannot save to {folder}: {error}", folder=folder, error=_reason(error)),
        lang,
    )


def _fail(message: str, lang: str) -> NoReturn:
    typer.echo(text.tr(lang, "Error: {message}", message=message), err=True)
    raise typer.Exit(1)


def _reason(error: OSError) -> str:
    return error.strerror or str(error)


def _load_spec(path: Path) -> ExperimentSpec:
    """Read a spec; errors are shown in the EXPCOPILOT_LANG language (no request yet)."""
    lang = config.env_language()
    try:
        return storage.load_spec(path)
    except OSError as error:
        _fail(text.tr(lang, "Cannot read {path}: {error}", path=path, error=_reason(error)), lang)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in e['loc']) or 'file'}: {e['msg']}"
            for e in error.errors()
        )
        _fail(
            text.tr(lang, "{path} is not a valid spec. {problems}", path=path, problems=problems),
            lang,
        )


def _source(value: Sourced | None, lang: str) -> str:
    if value is None:
        return text.tr(lang, "not given")
    source = text.tr(lang, str(value.source))
    return f"{source} ({value.evidence})" if value.evidence else source


def _shown(value: Sourced | None, fmt) -> str:
    return "-" if value is None else fmt(value.value)


def _inputs_table(
    title: str,
    inputs: DesignInputs,
    direction: str,
    direction_source: str,
    target: SampleSize | SampleSizePlan | None,
    lang: str,
    kind: str = "binary",
) -> Table:
    """Inputs with their sources; a continuous or ratio primary (`kind`, D-56) shows its
    baseline mean and standard deviation instead of a rate."""
    t = text.translator(lang)
    mde, mde_type = inputs.mde, inputs.mde_type
    relative_mde = mde_type and mde_type.value == "relative"
    if relative_mde:
        mde_format = report.relative
    else:
        mde_format = (lambda v: report.points(v, lang)) if kind == "binary" else report.number
    table = Table(title=title, title_justify="left")
    table.add_column(t("Input"))
    table.add_column(t("Value"), justify="right")
    table.add_column(t("Source"), overflow="fold")
    if kind == "binary":
        table.add_row(
            t("Baseline rate"),
            _shown(inputs.baseline_rate, report.rate),
            _source(inputs.baseline_rate, lang),
        )
    else:
        for label, value, fmt in (
            ("Baseline mean (or ratio)", inputs.baseline_mean, report.number),
            ("Standard deviation per unit", inputs.baseline_sd, report.number),
            ("Skewness of the values", inputs.baseline_skewness, lambda v: f"{v:.2f}"),
        ):
            if value is not None or label != "Skewness of the values":
                table.add_row(t(label), _shown(value, fmt), _source(value, lang))
    table.add_row(
        t("MDE ({type})", type=t(mde_type.value) if mde_type else "?"),
        _shown(mde, mde_format),
        _source(mde, lang),
    )
    table.add_row(t("Direction"), t(direction), direction_source)
    if target is not None:
        table.add_row(
            t("Target rate") if kind == "binary" else t("Target value"),
            f"{report.metric_value(target.p_treatment, kind)} "
            f"({report.metric_change(target.absolute_effect, kind, lang)}, "
            f"{report.relative(target.relative_effect)})",
            t("derived"),
        )
    table.add_row(t("Significance level"), f"{inputs.alpha.value:g}", _source(inputs.alpha, lang))
    table.add_row(t("Power"), report.rate(inputs.power.value), _source(inputs.power, lang))
    table.add_row(
        t("Treatment share"),
        report.rate(inputs.treatment_share.value),
        _source(inputs.treatment_share, lang),
    )
    for name in report.volume_inputs(inputs):
        value = getattr(inputs, name)
        table.add_row(
            t(report.VOLUME_LABELS[name]), _shown(value, report.count), _source(value, lang)
        )
    average = report.daily_average(inputs, lang)
    if average is not None:
        table.add_row(t("Daily average of new eligible units"), *average)
    table.add_row(
        t("Traffic fraction"),
        report.rate(inputs.traffic_fraction.value),
        _source(inputs.traffic_fraction, lang),
    )
    return table


def _result_table(
    size: SampleSize | SampleSizePlan,
    required_days: int | None,
    recommended_days: int | None,
    missing_days_note: str,
    unit: str,
    lang: str,
    treatments: int = 1,
) -> Table:
    """Group sizes and duration. With several treatments each gets n_treatment (D-68)."""
    t = text.translator(lang)
    table = Table(title=t("Result"), title_justify="left")
    table.add_column(t("Item"))
    table.add_column(t("Value"), justify="right")
    table.add_column(t("Note"), overflow="fold")
    table.add_row(t("Control group"), report.amount(size.n_control, unit, lang), "")
    label = (
        t("Each treatment group ({k} treatments)", k=treatments)
        if treatments > 1
        else t("Treatment group")
    )
    table.add_row(label, report.amount(size.n_treatment, unit, lang), "")
    table.add_row(t("Total"), report.amount(size.n_total, unit, lang), "")
    if required_days is None:
        table.add_row(t("Duration"), "-", missing_days_note)
    else:
        table.add_row(t("Required duration"), t("{days} days", days=required_days), "")
        table.add_row(
            t("Recommended duration"),
            t("{days} days", days=recommended_days),
            t("whole weeks, at least {min_days} days", min_days=config.MIN_DURATION_DAYS),
        )
    return table


def _print_design(console: Console, spec: ExperimentSpec) -> None:
    lang = text.language(spec.request)
    t = text.translator(lang)
    console.print(
        Text(
            t(
                "{title} ({id}), status: {status}",
                title=spec.title,
                id=spec.id,
                status=t(spec.status),
            )
        )
    )
    # What the user is agreeing to beyond the numbers (D-40), shown as written in the spec.
    if spec.context is not None and spec.context.decision:
        console.print(Text(t("Decision: {decision}", decision=spec.context.decision)))
    unit = text.unit_name(spec.randomization_unit, lang)
    console.print(Text(t("Randomization unit: {unit}", unit=unit)))
    if spec.measurement_window:
        console.print(Text(t("Measurement window: {window}", window=spec.measurement_window)))
    for risk in spec.risks:
        console.print(Text(t("Risk: {risk}", risk=risk)))
    plan = spec.plan
    if plan is None:
        console.print(t("Plan: not computed until the errors below are fixed."))
    else:
        console.print(
            _result_table(
                plan,
                plan.required_days,
                plan.recommended_days,
                t("set inputs.daily_eligible_users to estimate the duration"),
                spec.randomization_unit,
                lang,
                len(spec.treatment_keys()),
            )
        )
        console.print(Text(t("Stopping rule: {rule}", rule=plan.stopping_rule)))

    if not spec.validation:
        console.print(t("Validation: no issues."))
        return
    issues = Table(title=t("Validation"), title_justify="left")
    issues.add_column(t("Code"))
    issues.add_column(t("Severity"))
    issues.add_column(t("Message"), overflow="fold")
    for issue in sorted(spec.validation, key=lambda i: (report.SEVERITY_ORDER[i.severity], i.code)):
        issues.add_row(issue.code, t(issue.severity), issue.message)
    console.print(issues)


# The design, analyze and ui commands live in their own modules (§2.2); importing them
# registers them on the app.
from experiment_copilot import (  # noqa: E402, F401
    cli_analyze,
    cli_baseline,
    cli_design,
    cli_fetch,
    cli_login,
    cli_mcp,
    cli_ui,
)
