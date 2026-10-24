from typer.testing import CliRunner

from experiment_copilot import __version__
from experiment_copilot.cli import app

runner = CliRunner()


def test_version_prints_package_version():
    result = runner.invoke(app, ["--version"])

    assert result.exit_code == 0
    assert result.output.strip() == f"experiment-copilot {__version__}"


def test_help_lists_version_option():
    result = runner.invoke(app, ["--help"])

    assert result.exit_code == 0
    assert "--version" in result.output
