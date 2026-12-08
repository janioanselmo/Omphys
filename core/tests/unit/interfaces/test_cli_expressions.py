"""``omphys validate`` and ``omphys run`` with expressions and tables (ADR 0015, phase 1)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.domain.model import SimulationModel
from omphys.infrastructure.fenicsx.backend import FenicsxSolverBackend
from omphys.interfaces import api
from omphys.interfaces.cli.main import app

runner = CliRunner()

MODEL = """\
schema_version: 1
name: ramp
geometry:
  space: 2d
  regions: [plate]
  boundaries: [hot, cold, top]
  source: {primitive: rectangle, size: [1 m, 1 m], sides: {hot: xmin, cold: xmax, top: ymax}}
materials:
  m:
    regions: plate
    properties: {thermal_conductivity: 1 W/(m*K), density: 1 kg/m^3, heat_capacity: 1 J/(kg*K)}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - type: temperature
        boundaries: hot
        temperature: {expression: "min(20[degC] + 5[K/min]*t, 80[degC])"}
      - type: convection
        boundaries: cold
        heat_transfer_coefficient: {expression: "1[W/(m^2*K^2)] * abs(temperature - 20[degC])"}
        external_temperature: 20 degC
      - type: heat_flux
        boundaries: top
        heat_flux:
          table: {time: [0 s, 1 min], value: [0 W/m^2, 100 W/m^2]}
    initial: {temperature: {expression: "20[degC] + 10[K/m]*y"}}
studies:
  main: {steps: [{type: transient, span: {end: 10 min, step: 10 s}}]}
"""


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "model.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_validate_accepts_expressions_and_tables(tmp_path: Path) -> None:
    result = runner.invoke(app, ["validate", str(_write(tmp_path, MODEL))])
    assert result.exit_code == 0, result.output
    assert "ok" in result.stdout
    assert "warning" not in result.stdout


def test_validate_shows_the_column_and_a_caret(tmp_path: Path) -> None:
    bad = MODEL.replace("5[K/min]*t, 80[degC]", "5[K/min], 80[degC]")
    result = runner.invoke(app, ["validate", str(_write(tmp_path, bad))])
    assert result.exit_code == 1
    lines = result.stderr.splitlines()
    assert lines[0].endswith("1 problem(s)")
    assert lines[1].endswith(
        "model.yaml:18: physics.heat.boundary_conditions[0].temperature: column 14: "
        "cannot add K and K/s"
    )
    assert lines[2] == "      min(20[degC] + 5[K/min], 80[degC])"
    assert lines[3] == "      " + " " * 13 + "^"


def test_validate_rejects_dependences_heat_does_not_allow(tmp_path: Path) -> None:
    bad = MODEL.replace("10[K/m]*y", "10[K/s]*t")
    result = runner.invoke(app, ["validate", str(_write(tmp_path, bad))])
    assert result.exit_code == 1
    assert (
        "physics.heat.initial.temperature: column 20: "
        "initial_temperature cannot vary in time" in (result.stderr)
    )


def test_validate_prints_warnings_with_an_ok_model(tmp_path: Path) -> None:
    text = MODEL.replace("abs(temperature - 20[degC])", "abs(temperature + 5[degC])")
    result = runner.invoke(app, ["validate", str(_write(tmp_path, text))])
    assert result.exit_code == 0, result.output
    out = result.stdout.splitlines()
    assert out[0].startswith("ok")
    assert out[1].startswith("  warning: ")
    assert "heat_transfer_coefficient: column 36: 5[degC] is an absolute temperature" in out[1]
    assert out[3].strip() == "^^^^^^^"


class FakeMesher:
    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        return MeshedGeometry(None, {"plate": 1}, {"hot": 1, "cold": 2, "top": 3}, 1, 3)


def test_run_refuses_a_varying_fixed_temperature_with_a_clear_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(api, "GmshMesher", FakeMesher)
    result = runner.invoke(app, ["run", str(_write(tmp_path, MODEL))])
    assert result.exit_code == 1
    assert (
        "solving: physics heat, boundary condition temperature: temperature is given as an "
        "expression (min(20[degC] + 5[K/min]*t, 80[degC])); the FEniCSx backend needs the "
        "value of an essential condition (temperature) to be constant for now (they come in "
        "phase 3 of ADR 0015"
    ) in " ".join(result.stderr.split())
    assert "Traceback" not in result.output


def _model(tmp_path: Path, text: str) -> SimulationModel:
    report = api.validate(_write(tmp_path, text))
    assert report.model is not None, report.problems
    return report.model


RAMP = '{expression: "min(20[degC] + 5[K/min]*t, 80[degC])"}'


def test_backend_refuses_varying_initial_values(tmp_path: Path) -> None:
    model = _model(tmp_path, MODEL.replace(RAMP, "300 K"))
    with pytest.raises(SimulationError, match="initial value: temperature is given as an expr"):
        FenicsxSolverBackend().solve(model, None, tmp_path)  # type: ignore[arg-type]


def test_backend_names_tables_of_fixed_temperatures(tmp_path: Path) -> None:
    table = "{table: {time: [0 s, 1 h], value: [300 K, 400 K]}}"
    model = _model(tmp_path, MODEL.replace(RAMP, table))
    with pytest.raises(SimulationError, match=r"temperature is given as a table \(table in time"):
        FenicsxSolverBackend().solve(model, None, tmp_path)  # type: ignore[arg-type]


def test_backend_accepts_varying_natural_conditions_and_sources(tmp_path: Path) -> None:
    text = MODEL.replace(RAMP, "300 K").replace(
        '{temperature: {expression: "20[degC] + 10[K/m]*y"}}', "{temperature: 300 K}"
    )
    model = _model(tmp_path, text)
    names = [str(v.name) for v in model.physics[0].varying_values]
    assert names == ["heat_transfer_coefficient", "heat_flux"]
    try:
        import dolfinx  # noqa: F401
    except ImportError:  # past the refusal, the backend looks for the engine
        with pytest.raises(SimulationError, match="the FEM engine is not available"):
            FenicsxSolverBackend().solve(model, None, tmp_path)  # type: ignore[arg-type]
