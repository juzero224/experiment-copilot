"""Dependency rules from docs/IMPLEMENTATION_PLAN.md §2.3, checked on the source files."""

import re
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "experiment_copilot"
IMPORT = re.compile(r"^\s*(?:from|import)\s+([\w.]+)", re.MULTILINE)
PROJECT_IMPORT = re.compile(r"^from experiment_copilot(\.\w+)? import (.+)$", re.MULTILINE)


def imports(path: Path) -> set[str]:
    return set(IMPORT.findall(path.read_text(encoding="utf-8")))


def project_modules(path: Path) -> set[str]:
    """Project modules a file uses, e.g. {'config', 'models'}."""
    used = set()
    for submodule, names in PROJECT_IMPORT.findall(path.read_text(encoding="utf-8")):
        if submodule:
            used.add(submodule.lstrip("."))
        else:
            used.update(name.strip() for name in names.split(","))
    return used


def test_only_the_agent_client_imports_openai():
    importers = {
        path.relative_to(PACKAGE).as_posix()
        for path in PACKAGE.rglob("*.py")
        if any(name == "openai" or name.startswith("openai.") for name in imports(path))
    }

    assert importers == {"agent/client.py"}


def test_core_modules_do_not_import_the_agent_layer():
    # The CLI modules (cli.py, cli_design.py, cli_analyze.py) wire the agent in; nothing else may.
    core = [
        p for p in PACKAGE.glob("*.py") if p.stem != "__init__" and not p.stem.startswith("cli")
    ]

    assert {p.stem for p in core} >= {"models", "stats", "analysis", "report", "data"}
    for path in core:
        assert "agent" not in project_modules(path), path.name


def test_stats_uses_only_models_and_config_from_the_project():
    assert project_modules(PACKAGE / "stats.py") <= {"config", "models", "analysis_models"}


def test_stats_means_uses_only_models_config_and_stats():
    """Continuous and ratio statistics (D-56) stay as pure as stats.py."""
    assert project_modules(PACKAGE / "stats_means.py") <= {
        "config",
        "models",
        "analysis_models",
        "stats",
    }


def test_stats_noninferiority_uses_only_models_config_and_stats():
    """Guardrail non-inferiority (D-63) stays as pure as stats.py."""
    assert project_modules(PACKAGE / "stats_noninferiority.py") <= {
        "config",
        "models",
        "analysis_models",
        "stats",
    }


def test_stats_peeking_uses_only_config():
    """The false positive rate of looking more than once (D-64) needs no models."""
    assert project_modules(PACKAGE / "stats_peeking.py") <= {"config"}


def test_stats_multiple_uses_no_project_module():
    """The A/B/n correction (D-68) is plain arithmetic on α."""
    assert project_modules(PACKAGE / "stats_multiple.py") == set()


def test_stats_segments_uses_only_the_result_models():
    """Heterogeneity between segments (D-69) stays as pure as stats.py."""
    assert project_modules(PACKAGE / "stats_segments.py") <= {"analysis_models"}
