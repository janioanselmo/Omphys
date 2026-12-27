"""The rule on what the electrostatic superposition may read (ADR 0049), without the engine."""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.interfaces.api import validate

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


def _paths(tmp_path: Path, text: str, study: str) -> list[tuple[str | int, ...]]:
    """Validate the model with one of its studies; return where it is refused."""
    path = tmp_path / "model.yaml"
    other = "  apart:" if study == "together" else "  together:"
    kept = [line for line in text.splitlines() if not line.startswith(other)]
    path.write_text("\n".join(kept), encoding="utf-8")
    report = validate(path)
    assert report.ok is not bool(report.problems)
    for problem in report.problems:
        assert problem.message.startswith("physics es: study together, step 1: ")
        assert "solve ht in an earlier step" in problem.message
        assert problem.line is not None
    return [p.location for p in report.problems]


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
def test_a_floating_conductor_reads_no_field_of_its_own_step(
    strategy: str, tmp_path: Path
) -> None:
    text = MODEL.replace(
        "[{type: stationary}]}", f"[{{type: stationary}}], coupling_strategy: {strategy}}}"
    )
    charge, permittivity = sorted(
        _paths(tmp_path, text, "together"), key=lambda p: p[0] != "physics"
    )
    assert charge[:4] == ("physics", "es", "sources", 0)
    assert permittivity == PERMITTIVITY
    assert _paths(tmp_path, text, "apart") == []


def test_the_capacitance_matrix_reads_the_permittivity_only(tmp_path: Path) -> None:
    grounded = MODEL.replace("floating_potential, boundaries: left", "ground, boundaries: left")
    assert _paths(tmp_path, grounded, "together") == []
    named = grounded.replace("boundaries: right}", "boundaries: right, terminal: b}")
    assert _paths(tmp_path, named, "together") == [PERMITTIVITY]
