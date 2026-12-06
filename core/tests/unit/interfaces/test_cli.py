from typer.testing import CliRunner

from omphys import __version__
from omphys.interfaces.cli.main import app

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.stdout


def test_no_arguments_shows_help() -> None:
    result = runner.invoke(app, [])
    assert "modules" in result.stdout


def test_modules_command_runs() -> None:
    result = runner.invoke(app, ["modules"])
    assert result.exit_code in (0, 1)
