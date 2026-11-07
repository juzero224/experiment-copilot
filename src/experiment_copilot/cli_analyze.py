"""The `analyze` command (docs/IMPLEMENTATION_PLAN.md §4.2, §6.7, §10.2).

Every judgment comes from analysis.py; this module only reads input, asks the fixed
questions, and writes analysis.json and report.md.
"""

import shlex
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.text import Text

from experiment_copilot import analysis, analysis_report, cli, storage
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
}


@cli.app.command("analyze")
def analyze_command(
    data_path: Annotated[
        Path, typer.Argument(metavar="DATA", help="Results CSV with one row per user.")
    ],
    spec_path: Annotated[Path, typer.Option("--spec", help="The confirmed design (spec.json).")],
    user_col: Annotated[
        str, typer.Option("--user-col", help="Id column of the randomized unit (user, account...).")
    ] = "user_id",
    variant_col: Annotated[str, typer.Option("--variant-col", help="Variant column.")] = "variant",
    encoding: Annotated[
        str | None,
        typer.Option(help="CSV encoding (default: UTF-8, then CP949 with a warning)."),
    ] = None,
    no_input: Annotated[
        bool,
        typer.Option("--no-input", help="Do not ask the questions; record them as don't know."),
    ] = False,
    no_llm: Annotated[bool, typer.Option("--no-llm", help="Skip the AI interpretation.")] = False,
    out: Annotated[
        Path | None,
        typer.Option("--out", help="Folder for analysis.json and report.md (default: the spec's)."),
    ] = None,
) -> None:
    """Analyze results against a confirmed design; saves analysis.json and report.md."""
    from experiment_copilot import data  # pandas loads only for this command

    spec = cli._load_spec(spec_path)
    if spec.status != "designed" or spec.plan is None:
        cli._fail(
            f"{spec_path} is not confirmed (status: {spec.status}). Confirm it first: "
            f"expcopilot validate {spec_path} --confirm"
        )
    try:
        loaded = data.load_csv(data_path, encoding, user_col)
    except OSError as error:
        cli._fail(f"Cannot read {data_path}: {error.strerror or error}")
    except data.DataError as error:
        cli._fail(str(error))

    console = Console()
    for warning in loaded.warnings:
        console.print(Text(f"Warning: {warning}"))
    quality = data.check_quality(loaded, spec, user_col, variant_col)
    try:
        if not quality.passed:
            _print_quality_failures(console, quality)
            answers = {}
        elif no_input:
            answers = {}
        else:
            answers = _ask(
                console,
                analysis.user_questions(spec.plan.recommended_days, spec.randomization_unit),
            )

        result = analysis.analyze(spec, loaded, quality, answers, datetime.now(UTC))
        if not no_llm:
            note, warning = _interpretation(result, spec)
            result = result.model_copy(update={"interpretation": note})
            if warning is not None:
                console.print(Text(f"Note: {warning}"))
    except KeyboardInterrupt:
        console.print("\nStopped. Nothing was saved.")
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
        cli._save_failed(folder, error)
    _print_summary(console, result, folder)


def _ask(console: Console, questions: list[tuple[str, str]]) -> dict[str, str]:
    """The fixed questions (§6.7.2 (b)). Answers are statements, never checked facts."""
    console.print(
        "Answer each question with y (yes), n (no) or ? (don't know). Your answers are "
        "recorded as your statements; the data cannot check them."
    )
    answers = {}
    for code, question in questions:
        while True:
            try:
                raw = input(f"{code} {question} [y/n/?] > ")
            except EOFError:
                console.print("No more input: the remaining questions are recorded as don't know.")
                return answers
            # PowerShell puts a byte order mark in front of text piped into a program.
            answer = ANSWERS.get(raw.replace("﻿", "").strip().lower())
            if answer is not None:
                answers[code] = answer
                break
            console.print("Please answer y, n or ?.")
    return answers


def _interpretation(result: AnalysisResult, spec: ExperimentSpec):
    try:
        client = cli._llm_client(None)
    except MissingApiKeyError:
        return None, (
            "OPENAI_API_KEY is not set, so the report has no AI interpretation. "
            "Use --no-llm to skip it."
        )
    return interpret.interpret(client, result, spec)


def _print_quality_failures(console: Console, quality) -> None:
    console.print(
        "Data quality checks failed, so nothing was computed and no questions were asked:"
    )
    for code, problem in quality.failures.items():
        console.print(Text(f"  {code} {problem}"))
    if quality.skipped:
        console.print(Text(f"  Not run because Q01 failed: {', '.join(quality.skipped)}."))
    if quality.cross_assigned_examples:
        console.print(
            Text(
                "  Example ids in both groups (shown here only, not saved): "
                f"{', '.join(quality.cross_assigned_examples)}"
            )
        )


def _print_summary(console: Console, result: AnalysisResult, folder: Path) -> None:
    console.print(Text(f"Decision guidance: {analysis.DECISION_LABELS[result.decision.code]}"))
    console.print(Text(f"Experiment validity: {result.validity.status}"))
    for reason in result.decision.reasons:
        console.print(Text(f"  - {reason}"))
    console.print(
        Text(
            f"Saved {folder / 'analysis.json'} and {folder / 'report.md'} (numbers in the report)."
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
