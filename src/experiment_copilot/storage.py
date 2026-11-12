"""Reading and writing experiment files (docs/IMPLEMENTATION_PLAN.md §3.5)."""

import hashlib
import re
import tempfile
from collections.abc import Iterable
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


def save_chunks(folder: Path, chunks: Iterable[bytes]) -> tuple[Path, str]:
    """Write bytes as they arrive to a new hidden file in folder, unchanged (the local
    screen's results CSV, D-54). Returns the file and its SHA-256; the caller renames or
    removes it. A partly written file is removed if writing fails."""
    digest = hashlib.sha256()
    with tempfile.NamedTemporaryFile(
        dir=folder, prefix=".upload-", suffix=".part", delete=False
    ) as file:
        path = Path(file.name)
        try:
            for chunk in chunks:
                file.write(chunk)
                digest.update(chunk)
        except BaseException:
            file.close()
            path.unlink(missing_ok=True)
            raise
    return path, digest.hexdigest()


UNSAFE = re.compile(r"[^\w.-]")


def copy_name(name: str, sha256: str) -> str:
    """`<original name>-<first 8 of SHA-256>.csv` for a copy kept in an experiment's data/
    folder: the same content keeps its name, changed content gets a new one, so an earlier
    copy is never overwritten (D-52, D-61). Only letters, digits, `.`, `-` and `_` remain."""
    stem = UNSAFE.sub("_", Path(name).stem).lstrip("._-") or "results"
    return f"{stem}-{sha256[:8]}.csv"


def file_sha256(path: Path) -> str:
    """Hex SHA-256 of a file, read in pieces so a large file is never held whole (D-60)."""
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def sha256(data: bytes) -> str:
    """Hex SHA-256 of a file's bytes, recorded so an analysis can be traced to its input."""
    return hashlib.sha256(data).hexdigest()


def append_text(path: Path, text: str) -> None:
    """Add text to the end of a UTF-8 file with LF line endings, creating it if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as file:
        file.write(text)
