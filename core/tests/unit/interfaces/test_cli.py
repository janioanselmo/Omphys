from collections.abc import Callable
from typing import Any

import pytest
import typer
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


def test_modules_command_lists_physics_and_coupling_interfaces() -> None:
    """The workspace installs every module: their interfaces and the coupling's roles show."""
    out = runner.invoke(app, ["modules"]).stdout
    assert "Physics interfaces:" in out
    assert "solves temperature [K]" in out
    assert "solves displacement [m, vector]" in out
    assert "Coupling interfaces:" in out
    assert "joule_heating" in out
    assert "role electric: a physics that solves electric_potential [V]; read: " in out
    assert "role heat: a physics that solves temperature [K]; written: terms in W/m^3" in out


def _write(tmp_path, text):  # type: ignore[no-untyped-def]
    path = tmp_path / "model.yaml"
    path.write_text(text, encoding="utf-8")
    return path


GOOD_MODEL = """\
schema_version: 1
name: slab
geometry: {space: 1d, regions: [bar], boundaries: [left, right]}
materials:
  steel: {regions: bar, properties: {thermal_conductivity: 16 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [left], temperature: 100 degC}
      - {type: temperature, boundaries: [right], temperature: 0 degC}
studies:
  main: {steps: [{type: stationary}]}
"""


def test_validate_ok(tmp_path) -> None:  # type: ignore[no-untyped-def]
    result = runner.invoke(app, ["validate", str(_write(tmp_path, GOOD_MODEL))])
    assert result.exit_code == 0, result.output
    assert "ok" in result.stdout
    assert "model slab with 1 region(s), 1 physics, 1 study(ies)" in result.stdout


def test_validate_reports_problems(tmp_path) -> None:  # type: ignore[no-untyped-def]
    bad = GOOD_MODEL.replace("boundaries: [left]", "boundaries: [lft]")
    result = runner.invoke(app, ["validate", str(_write(tmp_path, bad)), "-m", str(tmp_path)])
    assert result.exit_code == 1
    assert "1 problem(s)" in result.stderr
    assert "unknown boundary lft" in result.stderr


def test_schema_command(tmp_path) -> None:  # type: ignore[no-untyped-def]
    result = runner.invoke(app, ["schema"])
    assert result.exit_code == 0
    assert '"schema_version"' in result.stdout
    out = tmp_path / "schema.json"
    assert runner.invoke(app, ["schema", "-o", str(out)]).exit_code == 0
    assert '"title": "ModelDoc"' in out.read_text(encoding="utf-8")


@pytest.mark.parametrize("events", [[], ["--progress", "jsonl"]])
def test_run_prints_a_warning_at_once_or_leaves_it_to_the_events(
    monkeypatch: pytest.MonkeyPatch, events: list[str]
) -> None:
    def fake_run(*_: Any, on_warning: Callable[[str], None] | None, **__: Any) -> None:
        if on_warning is not None:
            on_warning("very many cells")
        raise typer.Exit(3)

    monkeypatch.setattr("omphys.interfaces.cli.main.run", fake_run)
    result = runner.invoke(app, ["run", "model.yaml", *events])
    assert result.exit_code == 3, result.output
    said = "warning: very many cells (Ctrl+C stops the run)\n"
    assert result.stderr == ("" if events else said)
