import re

from typer.testing import CliRunner

from experiment_copilot import __version__
from experiment_copilot.cli import app

runner = CliRunner()

# Typer forces colored Rich output when GITHUB_ACTIONS is set, so help text is compared
# with ANSI styles removed.
ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")


def test_version_prints_package_version():
    result = runner.invoke(app, ["--version"])

    assert result.exit_code == 0
    assert result.output.strip() == f"experiment-copilot {__version__}"


def test_help_lists_version_option():
    result = runner.invoke(app, ["--help"])

    assert result.exit_code == 0
    assert "--version" in ANSI_ESCAPE.sub("", result.output)
