"""Reading and writing experiment files (docs/IMPLEMENTATION_PLAN.md §3.5)."""

from pathlib import Path

from experiment_copilot.models import ExperimentSpec


def load_spec(path: Path) -> ExperimentSpec:
    """Read spec.json. Raises OSError if unreadable, pydantic.ValidationError if invalid."""
    return ExperimentSpec.model_validate_json(path.read_text(encoding="utf-8"))


def save_spec(spec: ExperimentSpec, path: Path) -> None:
    """Write spec.json with 2-space indentation."""
    save_text(path, spec.model_dump_json(indent=2) + "\n")


def save_text(path: Path, text: str) -> None:
    """Write a file as UTF-8 with LF line endings on every OS."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
