"""The rule on what the electrostatic superposition may read (ADR 0049), without the engine."""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.interfaces.api import validate
from omphys_electric.domain.electrostatics import provisional_reads

MODEL = """\
schema_version: 1
name: gap
geometry:
  space: 1d
  regions: [gap]
  boundaries: [left, right]
  source: {primitive: interval, size: [1 mm], sides: {left: xmin, right: xmax}}
mesh: {max_size: 0.1 mm}
materials:
  a:
    regions: gap
    properties:
      thermal_conductivity: 1 W/(m*K)
      relative_permittivity: {expression: "1 + temperature/200[K]"}
physics:
  ht:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: left, temperature: 600 K}
  es:
    type: electrostatics
    boundary_conditions:
      - {type: ground, boundaries: right}
      - {type: floating_potential, boundaries: left}
    sources:
      - type: space_charge_density
        regions: gap
        space_charge_density: {expression: "1e-5[C/m^3]*temperature/600[K]"}
studies:
  together: {steps: [{type: stationary}]}
  apart: {steps: [{type: stationary, physics: ht}, {type: stationary, physics: es}]}
"""
PERMITTIVITY = ("materials", "a", "properties", "relative_permittivity")


def _paths(tmp_path: Path, text: str, study: int, step: int) -> list[tuple[str | int, ...]]:
    path = tmp_path / "model.yaml"
    path.write_text(text, encoding="utf-8")
    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    model = report.model
    found = provisional_reads(model, model.physics_setup("es"), model.studies[study].steps[step])
    assert all("solve ht in an earlier step" in f.message for f in found)
    return [f.path for f in found]


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
def test_a_floating_conductor_reads_no_field_of_its_own_step(
    strategy: str, tmp_path: Path
) -> None:
    text = MODEL.replace(
        "[{type: stationary}]}", f"[{{type: stationary}}], coupling_strategy: {strategy}}}"
    )
    charge, permittivity = sorted(_paths(tmp_path, text, 0, 0), key=lambda p: p[0] != "physics")
    assert charge[:4] == ("physics", "es", "sources", 0)
    assert permittivity == PERMITTIVITY
    assert _paths(tmp_path, text, 1, 1) == []


def test_the_capacitance_matrix_reads_the_permittivity_only(tmp_path: Path) -> None:
    grounded = MODEL.replace("floating_potential, boundaries: left", "ground, boundaries: left")
    assert _paths(tmp_path, grounded, 0, 0) == []
    named = grounded.replace("boundaries: right}", "boundaries: right, terminal: b}")
    assert _paths(tmp_path, named, 0, 0) == [PERMITTIVITY]
