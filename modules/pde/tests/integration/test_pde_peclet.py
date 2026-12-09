"""The run notes the largest cell Péclet number above 1 (ADR 0026, consequences).

A 1D convection-diffusion bar, ``beta = 1 m/s`` and ``c = 0.01 m^2/s``: on
cells of length ``h`` the cell Péclet number is ``beta h / (2 c) = 50 h/m``.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: peclet_{name}
geometry:
  space: 1d
  regions: [bar]
  boundaries: [inlet, outlet]
  source: {{primitive: interval, size: [1 m], sides: {{inlet: xmin, outlet: xmax}}}}
mesh: {{max_size: {size} m}}
materials: {{}}
physics:
  u:
    type: pde
    equation:
      form: coefficient
      field: u
      unit: 1
      source_unit: 1/s
      coefficients:
        diffusion: {diffusion}
        convection: [1 m/s]
    boundary_conditions:
      - {{type: dirichlet, boundaries: inlet, u: 1}}
      - {{type: dirichlet, boundaries: outlet, u: 0}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _notes(
    shared_dir: Path, write_model: Callable[[str, str], Path], name: str, **values: object
) -> list[str]:
    path = write_model(name, MODEL.format(name=name, **values))
    report = run(path, shared_dir / name)
    assert report.ok, report.problems
    notes: list[str] = list(report.result.info.get("notes", ()))  # type: ignore[union-attr]
    assert report.manifest["engine"].get("notes", []) == notes
    return notes


def test_coarse_cells_are_noted_with_their_peclet_number(
    shared_dir: Path, write_model: Callable[[str, str], Path]
) -> None:
    notes = _notes(shared_dir, write_model, "coarse", size=0.05, diffusion="0.01 m^2/s")
    [note] = [n for n in notes if "Péclet" in n]
    found = re.search(r"cell Péclet number ([0-9.]+) > 1", note)
    assert found is not None, note
    assert float(found.group(1)) == pytest.approx(2.5, rel=1e-2)
    assert note.startswith("physics u:")


@pytest.mark.parametrize(
    ("size", "diffusion"),
    [
        (0.01, "0.01 m^2/s"),  # Pe_h = 0.5
        (0.05, '{expression: "0.01[m^2/s]*(1 + u^2)"}'),  # nonlinear: not measured
    ],
)
def test_fine_cells_and_nonlinear_diffusion_give_no_note(
    size: float, diffusion: str, shared_dir: Path, write_model: Callable[[str, str], Path]
) -> None:
    notes = _notes(shared_dir, write_model, f"fine_{size}", size=size, diffusion=diffusion)
    assert not [n for n in notes if "Péclet" in n]
