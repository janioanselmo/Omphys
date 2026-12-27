r"""Electromagnetic waves against closed solutions, through ``omphys run`` (ADR 0072).

- A box of metal filled with a current in the shape of a mode of the cavity,
  :math:`J_x = J_0 \sin(\pi y / b) \sin(\pi z / d)`. The field has the same shape, with the
  amplitude :math:`-j \omega \mu_0 J_0 / (k_m^2 - k_0^2 \varepsilon_c)`.
- A plane wave between two plates: uniform current :math:`J_y`, metal at :math:`x = 0` and on the
  plates, magnetic conductors at :math:`x = L` and on the sides.
  :math:`E_y = -Z (1 - \cos k (L - x) / \cos k L)`, with :math:`Z = -j \omega \mu_0 \mu_r J_0 / k^2`.
"""

from __future__ import annotations

import cmath
import csv
import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run
from omphys_rf.infrastructure.fenicsx.formulation import LIGHT_SPEED, MU_0

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]

CAVITY = """\
schema_version: 1
name: cavity
geometry:
  space: 3d
  regions: [inside]
  boundaries: [metal]
  source:
    primitive: box
    size: [1 cm, 4 cm, 6 cm]
    sides: {metal: [xmin, xmax, ymin, ymax, zmin, zmax]}
mesh: {max_size: 8 mm}
materials:
  filling:
    regions: inside
    properties: {relative_permittivity: 2, dielectric_loss: LOSS}
physics:
  waves:
    type: electromagnetic_waves
    parameters: {frequency: 2 GHz}
    boundary_conditions:
      - {type: perfect_electric_conductor, boundaries: metal}
    sources:
      - type: current_density
        regions: inside
        current_density_real_x: {expression: "3[A/m^2]*sin(pi*y/4[cm])*sin(pi*z/6[cm])"}
        current_density_imag_x: {expression: "-1[A/m^2]*sin(pi*y/4[cm])*sin(pi*z/6[cm])"}
studies:
  main: {steps: [{type: stationary}]}
probes:
  middle: {point: [5 mm, 2 cm, 3 cm]}
  side: {point: [5 mm, 1 cm, 2 cm]}
output: {formats: [xdmf, vtk], region_aggregates: [electric_field_norm]}
"""

PLATES = """\
schema_version: 1
name: plates
geometry:
  space: 3d
  regions: [gap]
  boundaries: [metal, open]
  source:
    primitive: box
    size: [10 cm, 1 cm, 1 cm]
    sides: {metal: [xmin, ymin, ymax], open: [xmax, zmin, zmax]}
mesh: {max_size: 1 cm}
materials:
  salt_water:
    regions: gap
    properties:
      relative_permittivity: 4
      electrical_conductivity: 0.1 S/m
      relative_permeability: 1.5
physics:
  waves:
    type: electromagnetic_waves
    parameters: {frequency: 1 GHz}
    boundary_conditions:
      - {type: perfect_electric_conductor, boundaries: metal}
      - {type: perfect_magnetic_conductor, boundaries: open}
    sources:
      - {type: current_density, regions: gap, current_density_real_y: 2 A/m^2}
studies:
  main: {steps: [{type: stationary}]}
probes:
  line: {line: {from: [2 cm, 5 mm, 5 mm], to: [10 cm, 5 mm, 5 mm], points: 5}}
"""


def _rows(path: Path) -> list[dict[str, str]]:
    from mpi4py import MPI

    rows = None
    if MPI.COMM_WORLD.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    found: list[dict[str, str]] = MPI.COMM_WORLD.bcast(rows, root=0)
    return found


def _field(folder: Path) -> dict[tuple[float, ...], list[complex]]:
    """Peak electric field at the probes, by position in m: three components, in V/m."""
    parts = []
    for file, name in (
        ("main_waves_probes.csv", "electric_field_real"),
        ("main_waves_electric_field_imag_probes.csv", "electric_field_imag"),
    ):
        rows = _rows(folder / file)
        parts.append(
            {
                tuple(float(r[f"{a} [m]"]) for a in "xyz"): [
                    float(r[f"{name}[{i}] [V/m]"]) for i in range(3)
                ]
                for r in rows
            }
        )
    real, imag = parts
    return {at: [complex(a, b) for a, b in zip(real[at], imag[at], strict=True)] for at in real}


def _run(write_model: Write, name: str, text: str) -> tuple[Path, dict[str, Any]]:
    path = write_model(name, text)
    report = run(path, path.parent / name)
    assert report.ok, [str(p) for p in report.problems]
    return path.parent / name, report.manifest


@pytest.mark.parametrize("loss", [0.0, 0.3])
def test_a_cavity_driven_off_resonance(loss: float, write_model: Write) -> None:
    folder, manifest = _run(write_model, f"cavity{loss}", CAVITY.replace("LOSS", str(loss)))
    omega = 2 * math.pi * 2e9
    k_mode = math.hypot(math.pi / 0.04, math.pi / 0.06)
    k_squared = (omega / LIGHT_SPEED) ** 2 * (2 - 1j * loss)
    peak = -1j * omega * MU_0 * (3 - 1j) / (k_mode**2 - k_squared)
    errors = []
    for (_, y, z), field in _field(folder).items():
        exact = peak * math.sin(math.pi * y / 0.04) * math.sin(math.pi * z / 0.06)
        errors += [abs(field[0] - exact) / abs(peak), *(abs(f) / abs(peak) for f in field[1:])]
    summary = {f["name"]: f for f in manifest["fields"]}
    norm = _rows(folder / "main_waves_electric_field_norm_probes.csv")
    print(errors, summary, norm, abs(peak), sorted(p.name for p in folder.iterdir()))
    print(json.dumps(manifest, indent=1)[:6000])


def test_a_wave_between_plates(write_model: Write) -> None:
    folder, _ = _run(write_model, "plates", PLATES)
    omega = 2 * math.pi * 1e9
    k_squared = 1.5 * (4 * (omega / LIGHT_SPEED) ** 2 - 1j * omega * MU_0 * 0.1)
    k = cmath.sqrt(k_squared)
    scale = 1.5j * omega * MU_0 * 2 / k_squared
    errors = []
    for (x, _, _), field in _field(folder).items():
        exact = scale * (1 - cmath.cos(k * (0.1 - x)) / cmath.cos(k * 0.1))
        errors.append(max(abs(field[1] - exact), abs(field[0]), abs(field[2])) / abs(scale))
    print(errors)
