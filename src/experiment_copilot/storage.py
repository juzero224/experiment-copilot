"""Reading and writing experiment files (docs/IMPLEMENTATION_PLAN.md §3.5)."""

import hashlib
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


def save_bytes(path: Path, data: bytes) -> None:
    """Write a file's bytes unchanged (the local screen's copy of a results CSV, D-52)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def sha256(data: bytes) -> str:
    """Hex SHA-256 of a file's bytes, recorded so an analysis can be traced to its input."""
    return hashlib.sha256(data).hexdigest()


def append_text(path: Path, text: str) -> None:
    """Add text to the end of a UTF-8 file with LF line endings, creating it if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as file:
        file.write(text)
