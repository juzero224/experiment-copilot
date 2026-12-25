"""The `analyze` command (docs/IMPLEMENTATION_PLAN.md §4.2, §6.7, §10.2).

Every judgment comes from analysis.py; this module only reads input, asks the fixed
questions, and writes analysis.json and report.md, in the request's language (D-41).
"""

import shlex
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

import typer
from rich.console import Console
from rich.text import Text

from experiment_copilot import (
    analysis,
    analysis_report,
    checks,
    cli,
    config,
    decision,
    history,
    interim,
    period,
    report_html,
    storage,
    text,
)
from experiment_copilot.agent import interpret
from experiment_copilot.agent.client import LLMError, MissingApiKeyError
from experiment_copilot.analysis_models import AnalysisHistory, AnalysisResult
from experiment_copilot.models import ExperimentSpec

ANSWERS = {
    "y": "yes",
    "yes": "yes",
    "n": "no",
    "no": "no",
    "?": "unknown",
    "don't know": "unknown",
    "dont know": "unknown",
    "예": "yes",
    "네": "yes",
    "아니요": "no",
    "아니오": "no",
    "모름": "unknown",
}
HELP = cli.HELP


@cli.app.command(
    "analyze",
    help=HELP("Analyze results against a confirmed design; saves analysis.json and report.md."),
)
def analyze_command(
    data_path: Annotated[
        Path,
        typer.Argument(
            metavar="DATA",
            help=HELP("Results CSV: one row per unit, or one row per variant with totals."),
        ),
    ],
    spec_path: Annotated[
        Path, typer.Option("--spec", help=HELP("The confirmed design (spec.json)."))
    ],
    user_col: Annotated[
        str,
        typer.Option(
            "--user-col", help=HELP("Id column of the randomized unit (user, account...).")
        ),
    ] = "user_id",
    variant_col: Annotated[
        str, typer.Option("--variant-col", help=HELP("Variant column."))
    ] = "variant",
    encoding: Annotated[
        str | None,
        typer.Option(help=HELP("CSV encoding (default: UTF-8, then CP949 with a warning).")),
    ] = None,
    data_format: Annotated[
        Literal["auto", "user", "aggregated"],
        typer.Option(
            "--format",
            help=HELP(
                "user: one row per unit. aggregated: one row per variant with a users column "
                "and metric totals. auto: aggregated when there is a users column and no id "
                "column."
            ),
        ),
    ] = "auto",
    no_input: Annotated[
        bool,
        typer.Option(
            "--no-input", help=HELP("Do not ask the questions; record them as don't know.")
        ),
    ] = False,
    no_llm: Annotated[
        bool, typer.Option("--no-llm", help=HELP("Skip the AI interpretation."))
    ] = False,
    out: Annotated[
        Path | None,
        typer.Option(
            "--out", help=HELP("Folder for analysis.json and report.md (default: the spec's).")
        ),
    ] = None,
) -> None:
    from experiment_copilot import data  # pandas loads only for this command

    spec = cli._load_spec(spec_path)
    lang = text.language(spec.request)
    t = text.translator(lang)
    if spec.status != "designed" or spec.plan is None:
        cli._fail(
            t(
                "{path} is not confirmed (status: {status}). Confirm it first: "
                "expcopilot validate {path} --confirm",
                path=spec_path,
                status=t(spec.status),
            ),
            lang,
        )
    try:
        columns = data.needed_columns(spec, user_col, variant_col)
        loaded = data.load_csv(
            data_path,
            encoding,
            user_col,
            lang,
            data_format,
            columns,
            extra_columns=config.SEGMENT_MAX_POSTHOC,  # segments after the results (D-69)
        )
    except OSError as error:
        cli._fail(t("Cannot read {path}: {error}", path=data_path, error=cli._reason(error)), lang)
    except data.DataError as error:
        cli._fail(str(error), lang)

    console = Console()
    for warning in loaded.warnings:
        console.print(Text(t("Warning: {warning}", warning=warning)))
    quality = data.check_quality(loaded, spec, user_col, variant_col)
    earlier = history.earlier(spec_path, spec, loaded.info.sha256)  # D-64
    try:
        if not quality.passed:
            for line in quality_lines(quality, lang, spec.several_treatments()):
                console.print(Text(line))
            answers = {}
        elif no_input:
            answers = {}
        else:
            answers = _ask(console, questions(spec, lang, quality, earlier, loaded), lang)

        result = analysis.analyze(spec, loaded, quality, answers, datetime.now(UTC), earlier)
        if not no_llm:
            result, warning = interpreted(
                result, spec, lang, say=lambda line: console.print(Text(line))
            )
            if warning is not None:
                console.print(Text(t("Note: {warning}", warning=warning)))
    except KeyboardInterrupt:
        console.print(t("\nStopped. Nothing was saved."))
        raise typer.Exit(130) from None

    folder = out if out is not None else spec_path.parent
    line = command(
        data_path,
        spec_path,
        ("--user-col", user_col, "user_id"),
        ("--variant-col", variant_col, "variant"),
        ("--encoding", encoding, None),
        ("--format", data_format, "auto"),
        ("--no-input", no_input, False),
        ("--no-llm", no_llm, False),
        ("--out", out, None),
    )
    try:
        _, kept = save(result, spec, spec_path, folder, line)
    except OSError as error:
        cli._save_failed(folder, error, lang)
    for line in summary_lines(result, folder, lang, kept):
        console.print(Text(line))


# --- shared with the local screen's analysis (cli_ui_analysis, D-52) -----------------------


def questions(
    spec: ExperimentSpec,
    lang: str,
    quality,
    earlier: AnalysisHistory | None = None,
    loaded=None,
) -> list[tuple[str, str]]:
    """The fixed questions U01~U04, U05 for totals and U06 for totals without skewness
    (§6.7.2 (b)), in the spec's language; U02 counts the analyses before the plan in
    `earlier` (D-64). `quality` is data.Quality. U01 is left out when the assignment
    dates in `loaded` show the period (D-72), as analysis.analyze decides it."""
    unit = text.unit_name(spec.randomization_unit, lang)
    early = sum(look.early for look in earlier.earlier) if earlier else 0
    checked = loaded is not None and period.measure(loaded, spec, quality, lang).days is not None
    return checks.user_questions(
        spec.plan.recommended_days,
        unit,
        lang,
        quality.from_totals,
        quality.skew_unknown,
        early,
        spec.several_treatments(),
        period_checked=checked,
    )


def interpreted(
    result: AnalysisResult,
    spec: ExperimentSpec,
    lang: str,
    model: str | None = None,
    say: Callable[[str], None] | None = None,
) -> tuple[AnalysisResult, str | None]:
    """The result with the checked interpretation, or without one and the reason (§5.6).
    `say` shows that the ChatGPT plan is used; the local screen shows it all the time."""
    try:
        client = cli._llm_client(model)
    except MissingApiKeyError:
        return result, text.tr(
            lang,
            "OPENAI_API_KEY is not set, so the report has no AI interpretation. Sign in with "
            "your ChatGPT plan (`expcopilot login`) to get one, or use --no-llm to skip it.",
        )
    except LLMError as error:  # the connected ChatGPT account cannot be used
        reason = text.tr(lang, error.template, **error.values)
        return result, text.tr(lang, "The AI interpretation was left out: {reason}", reason=reason)
    using_plan = cli._plan_notice(client, lang)
    if say is not None and using_plan:
        say(using_plan)
    note, warning = interpret.interpret(client, result, spec)
    return result.model_copy(update={"interpretation": note}), warning


def save(
    result: AnalysisResult, spec: ExperimentSpec, spec_path: Path, folder: Path, line: str
) -> tuple[str, Path]:
    """Write analysis.json, report.md and report.html (D-65) into folder, and keep a copy
    in the spec's analyses/ (D-64). Returns report.md's text and the copy's folder; raises
    OSError."""
    report_md = analysis_report.render_report(result, spec, spec_path=str(spec_path), command=line)
    page = report_html.document(result, spec, report_md)
    storage.save_text(folder / "analysis.json", result.model_dump_json(indent=2) + "\n")
    storage.save_text(folder / "report.md", report_md)
    storage.save_text(folder / "report.html", page)
    return report_md, history.save(result, report_md, spec_path, page)


def _ask(console: Console, asked: list[tuple[str, str]], lang: str) -> dict[str, str]:
    """The fixed questions (§6.7.2 (b)). Answers are statements, never checked facts."""
    t = text.translator(lang)
    console.print(
        t(
            "Answer each question with y (yes), n (no) or ? (don't know). Your answers are "
            "recorded as your statements; the data cannot check them."
        )
    )
    answers = {}
    for code, question in asked:
        while True:
            try:
                raw = input(f"{code} {question} [y/n/?] > ")
            except EOFError:
                console.print(
                    t("No more input: the remaining questions are recorded as don't know.")
                )
                return answers
            # PowerShell puts a byte order mark in front of text piped into a program.
            answer = ANSWERS.get(raw.replace("﻿", "").strip().lower())
            if answer is not None:
                answers[code] = answer
                break
            console.print(t("Please answer y, n or ?."))
    return answers


def quality_lines(quality, lang: str, several: bool = False) -> list[str]:
    """What failed in the quality checks, as the terminal shows it. The Q06 example ids are
    shown, never saved. `several`: the design has several treatments (D-68)."""
    t = text.translator(lang)
    lines = [t("Data quality checks failed, so nothing was computed and no questions were asked:")]
    lines += [f"  {code} {problem}" for code, problem in quality.failures.items()]
    if quality.skipped:
        lines.append(t("  Not run because Q01 failed: {codes}.", codes=", ".join(quality.skipped)))
    if quality.cross_assigned_examples and several:
        lines.append(
            t(
                "  Example ids in more than one group (shown here only, not saved): {ids}",
                ids=", ".join(quality.cross_assigned_examples),
            )
        )
    elif quality.cross_assigned_examples:
        lines.append(
            t(
                "  Example ids in both groups (shown here only, not saved): {ids}",
                ids=", ".join(quality.cross_assigned_examples),
            )
        )
    return lines


def summary_lines(
    result: AnalysisResult, folder: Path, lang: str, kept: Path | None = None
) -> list[str]:
    """The closing summary: decision, validity, reasons, direction so far, the false
    positive rate of looking more than once (D-64), saved files and the kept copy."""
    t = text.translator(lang)
    if result.decisions is None:
        label = analysis_report.decision_label(result.decision.code, lang)
        lines = [
            t("Decision guidance: {label}", label=label),
            t("Experiment validity: {status}", status=t(result.validity.status)),
        ]
        lines += [f"  - {reason}" for reason in result.decision.reasons]
        if result.decision.provisional is not None:
            lines.append(interim.terminal_line(result, lang))
    else:  # D-68: each treatment's decision; treatments are never ranked
        lines = [
            t("Decision guidance for each treatment, each compared with the control:"),
        ]
        for key, guidance in decision.by_treatment(result):
            label = analysis_report.decision_label(guidance.code, lang)
            lines.append(f"  `{key}`: {label}")
            lines += [f"    - {reason}" for reason in guidance.reasons]
            if guidance.provisional is not None:
                lines.append(f"    {interim.terminal_line(result, lang, key)}")
        note = decision.candidates_note(result, lang)
        lines += [note] if note else []
        lines.append(t("Experiment validity: {status}", status=t(result.validity.status)))
    looked = result.history
    if looked is not None and looked.false_positive is not None:
        lines.append(
            t(
                "Looking more than once: stopping at the first significant look would give a "
                "false positive {rate} of the time instead of {alpha} (see Analysis history).",
                rate=f"{looked.false_positive:.1%}",
                alpha=f"{interim.primary_of(result).alpha * 100:g}%",
            )
        )
    lines.append(
        t(
            "Saved {analysis} and {report} (numbers in the report), and {page} (the report "
            "with charts, opens in a browser).",
            analysis=folder / "analysis.json",
            report=folder / "report.md",
            page=folder / "report.html",
        )
    )
    if kept is not None:
        lines.append(t("A copy is kept in {folder}.", folder=kept))
    return lines


def command(data_path: Path, spec_path: Path, *options: tuple[str, object, object]) -> str:
    """The command line as given, for the report's reproducibility section."""
    parts = ["expcopilot", "analyze", str(data_path), "--spec", str(spec_path)]
    for flag, value, default in options:
        if value == default:
            continue
        parts += [flag] if isinstance(value, bool) else [flag, str(value)]
    return shlex.join(parts)
