"""The `analyze` command (docs/IMPLEMENTATION_PLAN.md §4.2, §6.7, §10.2).

Every judgment comes from analysis.py; this module only reads input, asks the fixed
questions, and writes analysis.json and report.md, in the request's language (D-41).
"""

import shlex
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.text import Text

from experiment_copilot import analysis, analysis_report, checks, cli, interim, storage, text
from experiment_copilot.agent import interpret
from experiment_copilot.agent.client import MissingApiKeyError
from experiment_copilot.models import AnalysisResult, ExperimentSpec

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
        Path, typer.Argument(metavar="DATA", help=HELP("Results CSV with one row per user."))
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
        loaded = data.load_csv(data_path, encoding, user_col, lang)
    except OSError as error:
        cli._fail(t("Cannot read {path}: {error}", path=data_path, error=cli._reason(error)), lang)
    except data.DataError as error:
        cli._fail(str(error), lang)

    console = Console()
    for warning in loaded.warnings:
        console.print(Text(t("Warning: {warning}", warning=warning)))
    quality = data.check_quality(loaded, spec, user_col, variant_col)
    try:
        if not quality.passed:
            _print_quality_failures(console, quality, lang)
            answers = {}
        elif no_input:
            answers = {}
        else:
            unit = text.unit_name(spec.randomization_unit, lang)
            answers = _ask(
                console, checks.user_questions(spec.plan.recommended_days, unit, lang), lang
            )

        result = analysis.analyze(spec, loaded, quality, answers, datetime.now(UTC))
        if not no_llm:
            note, warning = _interpretation(result, spec, lang)
            result = result.model_copy(update={"interpretation": note})
            if warning is not None:
                console.print(Text(t("Note: {warning}", warning=warning)))
    except KeyboardInterrupt:
        console.print(t("\nStopped. Nothing was saved."))
        raise typer.Exit(130) from None

    folder = out if out is not None else spec_path.parent
    command = _command(
        data_path,
        spec_path,
        ("--user-col", user_col, "user_id"),
        ("--variant-col", variant_col, "variant"),
        ("--encoding", encoding, None),
        ("--no-input", no_input, False),
        ("--no-llm", no_llm, False),
        ("--out", out, None),
    )
    report_md = analysis_report.render_report(
        result, spec, spec_path=str(spec_path), command=command
    )
    try:
        storage.save_text(folder / "analysis.json", result.model_dump_json(indent=2) + "\n")
        storage.save_text(folder / "report.md", report_md)
    except OSError as error:
        cli._save_failed(folder, error, lang)
    _print_summary(console, result, folder, lang)


def _ask(console: Console, questions: list[tuple[str, str]], lang: str) -> dict[str, str]:
    """The fixed questions (§6.7.2 (b)). Answers are statements, never checked facts."""
    t = text.translator(lang)
    console.print(
        t(
            "Answer each question with y (yes), n (no) or ? (don't know). Your answers are "
            "recorded as your statements; the data cannot check them."
        )
    )
    answers = {}
    for code, question in questions:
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


def _interpretation(result: AnalysisResult, spec: ExperimentSpec, lang: str):
    try:
        client = cli._llm_client(None)
    except MissingApiKeyError:
        return None, text.tr(
            lang,
            "OPENAI_API_KEY is not set, so the report has no AI interpretation. "
            "Use --no-llm to skip it.",
        )
    return interpret.interpret(client, result, spec)


def _print_quality_failures(console: Console, quality, lang: str) -> None:
    t = text.translator(lang)
    console.print(
        t("Data quality checks failed, so nothing was computed and no questions were asked:")
    )
    for code, problem in quality.failures.items():
        console.print(Text(f"  {code} {problem}"))
    if quality.skipped:
        console.print(
            Text(t("  Not run because Q01 failed: {codes}.", codes=", ".join(quality.skipped)))
        )
    if quality.cross_assigned_examples:
        console.print(
            Text(
                t(
                    "  Example ids in both groups (shown here only, not saved): {ids}",
                    ids=", ".join(quality.cross_assigned_examples),
                )
            )
        )


def _print_summary(console: Console, result: AnalysisResult, folder: Path, lang: str) -> None:
    t = text.translator(lang)
    label = analysis_report.decision_label(result.decision.code, lang)
    console.print(Text(t("Decision guidance: {label}", label=label)))
    console.print(Text(t("Experiment validity: {status}", status=t(result.validity.status))))
    for reason in result.decision.reasons:
        console.print(Text(f"  - {reason}"))
    if result.decision.provisional is not None:
        console.print(Text(interim.terminal_line(result, lang)))
    console.print(
        Text(
            t(
                "Saved {analysis} and {report} (numbers in the report).",
                analysis=folder / "analysis.json",
                report=folder / "report.md",
            )
        )
    )


def _command(data_path: Path, spec_path: Path, *options: tuple[str, object, object]) -> str:
    """The command line as given, for the report's reproducibility section."""
    parts = ["expcopilot", "analyze", str(data_path), "--spec", str(spec_path)]
    for flag, value, default in options:
        if value == default:
            continue
        parts += [flag] if isinstance(value, bool) else [flag, str(value)]
    return shlex.join(parts)
