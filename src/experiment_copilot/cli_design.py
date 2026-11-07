"""The `design` command (docs/IMPLEMENTATION_PLAN.md §4.2, §5.1)."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.text import Text

from experiment_copilot import cli, config, design, report, storage
from experiment_copilot.agent import design_agent
from experiment_copilot.agent.client import LLMError, MissingApiKeyError
from experiment_copilot.models import ExperimentSpec

NO_API_KEY_HELP = (
    "OPENAI_API_KEY is not set, so the design conversation cannot start. Without a key "
    "you can still use `expcopilot sample-size`, `expcopilot validate` on a spec.json "
    "you write yourself, and `expcopilot analyze --no-llm`."
)


@cli.app.command("design")
def design_command(
    request: Annotated[
        str | None, typer.Argument(help="What you want to test, in your own words.")
    ] = None,
    spec_path: Annotated[
        Path | None, typer.Option("--spec", help="Continue a saved draft spec.json.")
    ] = None,
    out: Annotated[Path, typer.Option("--out", help="Folder for new experiments.")] = Path(
        "experiments"
    ),
    model: Annotated[
        str | None,
        typer.Option(help=f"LLM model (default: EXPCOPILOT_MODEL or {config.DEFAULT_MODEL})."),
    ] = None,
) -> None:
    """Design an experiment in conversation; saves spec.json, design.md and the
    conversation as it goes."""
    try:
        client = cli._llm_client(model)
    except MissingApiKeyError:
        cli._fail(NO_API_KEY_HELP)

    console = Console()
    if spec_path is not None:
        spec = design.recompute(cli._load_spec(spec_path))
        first_message = request
    else:
        first_message = request or input("What would you like to test? > ").strip()
        if not first_message:
            cli._fail('Describe what you want to test, for example: expcopilot design "..."')
        now = datetime.now(UTC)
        spec = design.recompute(
            ExperimentSpec(
                id=f"{now:%Y%m%d}-experiment",  # the model proposes the slug (D-35)
                title="Untitled experiment",
                created_at=now,
                updated_at=now,
                request=first_message,
            )
        )
    saved_to: list[Path] = [spec_path] if spec_path is not None else []
    transcript = [f"\n## {datetime.now(UTC):%Y-%m-%d %H:%M} UTC\n"]

    def record(entry: str = "") -> None:
        """Add to conversation.md (D-37); entries wait until the experiment folder exists."""
        transcript.append(entry)
        if saved_to:
            path = saved_to[0].with_name("conversation.md")
            heading = "" if path.exists() else f"# Design conversation: {path.parent.name}\n"
            storage.append_text(path, heading + "".join(transcript))
            transcript.clear()

    def save(updated: ExperimentSpec) -> ExperimentSpec:
        if not saved_to:
            folder = _new_folder(out, updated.id)
            updated = updated.model_copy(update={"id": folder.name})
            saved_to.append(folder / "spec.json")
        storage.save_spec(updated, saved_to[0])
        storage.save_text(saved_to[0].with_name("design.md"), report.render_design(updated))
        record()  # the folder may be new: write what the conversation held so far
        return updated

    def ask() -> str:
        message = input("You > ")
        if message.strip():
            record(f"\n**You:** {message.strip()}\n")
        return message

    def say(text: str) -> None:
        console.print(Text(f"Copilot > {text}"))
        record(f"\n**Copilot:** {text}\n")

    def confirm(proposed: ExperimentSpec) -> str | None:
        cli._print_design(console, proposed)
        console.print(cli._design_inputs_table(proposed))
        try:
            confirmed = typer.confirm("Confirm this design?", default=False)
        except typer.Abort:  # Ctrl+C or end of input; the draft is already saved
            raise KeyboardInterrupt from None
        if confirmed:
            record("\n*Confirm this design?* yes\n")
            return None
        reason = input("What should change? (optional) > ").strip()
        record(f"\n*Confirm this design?* no. {reason}".rstrip() + "\n")
        return reason

    if first_message:
        record(f"\n**You:** {first_message}\n")
    session = design_agent.Session(ask=ask, say=say, confirm=confirm, save=save)
    console.print("Type /show to see the design so far, or /quit to save and stop.")
    try:
        result = design_agent.run(
            client, spec, first_message, session, slug_locked=spec_path is not None
        )
    except LLMError as error:
        record(f"\n*Ended: error. {error}*\n")
        resume = (
            f" Your draft is saved; continue with: expcopilot design --spec {saved_to[0]}"
            if saved_to
            else ""
        )
        cli._fail(f"{error}{resume}")
    except OSError as error:  # saving the draft failed; the transcript cannot be written either
        cli._save_failed(saved_to[0].parent if saved_to else out, error)

    record(f"\n*Ended: {result.ended}.*\n")
    if result.ended == "confirmed":
        console.print(f"Confirmed. Saved {saved_to[0]} and {saved_to[0].with_name('design.md')}.")
        return
    reasons = {
        "interrupted": "Stopped.",
        "turn_limit": f"The conversation reached {config.AGENT_MAX_TURNS} turns.",
        "tool_limit": "The assistant made too many tool calls in one turn.",
    }
    if result.ended in reasons:
        console.print(reasons[result.ended])
    if saved_to:
        console.print(
            f"Draft saved at {saved_to[0]}. Continue with: expcopilot design --spec {saved_to[0]}"
        )
    else:
        console.print("Nothing was saved.")


def _new_folder(out: Path, experiment_id: str) -> Path:
    """out/<id>, or out/<id>-2, -3 ... if that folder already exists (§3.5)."""
    folder, suffix = out / experiment_id, 2
    while folder.exists():
        folder, suffix = out / f"{experiment_id}-{suffix}", suffix + 1
    return folder
