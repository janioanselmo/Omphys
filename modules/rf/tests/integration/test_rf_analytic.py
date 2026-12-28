r"""Electromagnetic waves against closed solutions, through ``omphys run`` (ADR 0072).

- A box of metal filled with a current in the shape of a mode of the cavity,
  :math:`J_x = J_0 \sin(\pi y / b) \sin(\pi z / d)`. The field has the same shape, with the
  amplitude :math:`-j \omega \mu_0 J_0 / (k_m^2 - k_0^2 \varepsilon_c)`.
- A plane wave between two plates, through air (:math:`0 < x < d`), where a uniform current
  :math:`J_y` flows, and a lossy, magnetic block (:math:`d < x < L`): metal at :math:`x = 0` and
  on the plates, magnetic conductors at :math:`x = L` and on the sides. :math:`E_y` is
  :math:`Z (1 - \cos k_1 x) + A \sin k_1 x` in the air, :math:`Z = j \omega \mu_0 J_0 / k_1^2`, and
  :math:`B \cos k_2 (L - x)` in the block; :math:`E_y` and :math:`E_y' / \mu_r` are continuous.
- The same box far smaller than the wavelength, on both sides of the limit of the run's note.
  All of it a conductor, its wavelength is :math:`2 \pi` skin depths, and the field is still right.
"""

from __future__ import annotations

import cmath
import csv
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run
from omphys_rf.domain.constants import LIGHT_SPEED, MU_0
from omphys_rf.infrastructure.fenicsx.resolution import SMALLEST_MODEL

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
  regions: [air, block]
  boundaries: [metal, open]
  source:
    shapes:
      first: {primitive: box, size: [4 cm, 1 cm, 1 cm]}
      second: {primitive: box, size: [6 cm, 1 cm, 1 cm], origin: [4 cm, 0 cm, 0 cm]}
    regions: {air: first, block: second}
    boundaries:
      metal: [first.xmin, first.ymin, first.ymax, second.ymin, second.ymax]
      open: [second.xmax, first.zmin, first.zmax, second.zmin, second.zmax]
mesh: {max_size: 1 cm}
materials:
  air: {regions: air, properties: {relative_permittivity: 1}}
  lossy:
    regions: block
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
      - {type: current_density, regions: air, current_density_real_y: 2 A/m^2}
studies:
  main: {steps: [{type: stationary}]}
probes:
  line: {line: {from: [1 cm, 5 mm, 5 mm], to: [9 cm, 5 mm, 5 mm], points: 9}}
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
    norms = [
        float(row["electric_field_norm [V/m]"])
        for row in _rows(folder / "main_waves_electric_field_norm_probes.csv")
    ]
    [mean] = [
        q["value"] / abs(peak)
        for q in manifest["region_quantities"]
        if q["name"] == "electric_field_norm_mean" and q["region"] == "inside"
    ]
    print(f"cavity, loss {loss}: errors {errors}, mean of the norm {mean}")
    assert max(errors) < 2e-2
    assert norms == pytest.approx(
        [math.hypot(*map(abs, field)) for field in _field(folder).values()], rel=5e-3
    )
    assert mean == pytest.approx((2 / math.pi) ** 2, rel=3e-3)


def test_a_wave_between_plates(write_model: Write) -> None:
    """What the air's material leaves out takes its default, in that region only."""
    folder, manifest = _run(write_model, "plates", PLATES)
    omega = 2 * math.pi * 1e9
    d, end, mu = 0.04, 0.1, 1.5
    k1 = omega / LIGHT_SPEED
    k2 = cmath.sqrt(mu * (4 * k1**2 - 1j * omega * MU_0 * 0.1))
    z = 1j * omega * MU_0 * 2 / k1**2
    ratio = k2 * cmath.tan(k2 * (end - d)) / mu
    sin, cos = math.sin(k1 * d), math.cos(k1 * d)
    a = z * (ratio * (1 - cos) - k1 * sin) / (k1 * cos - ratio * sin)
    b = (z * (1 - cos) + a * sin) / cmath.cos(k2 * (end - d))

    def exact(x: float) -> complex:
        if x < d:
            return z * (1 - math.cos(k1 * x)) + a * math.sin(k1 * x)
        return b * cmath.cos(k2 * (end - x))

    found = _field(folder)
    size = max(abs(exact(x)) for x, _, _ in found)
    errors = [
        max(abs(f[1] - exact(x)), abs(f[0]), abs(f[2])) / size for (x, _, _), f in found.items()
    ]
    print(f"plates: errors {errors}")
    assert max(errors) < 1e-2

    [note] = manifest["engine"]["notes"]
    wavelength = f"{2 * math.pi / k2.real:.3g} m in its material"
    assert "cells per wavelength in region block" in note and wavelength in note
    assert "too coarse" not in note


def test_a_mesh_too_coarse_for_the_wave_is_noted(write_model: Write) -> None:
    text = PLATES.replace("1 GHz", "8 GHz")
    _, manifest = _run(write_model, "coarse", text)
    [note] = manifest["engine"]["notes"]
    print(note)
    # the longest edge of a cell is between 1 and 2 times the size asked for, 1 cm
    wavelength = LIGHT_SPEED / 8e9 / math.sqrt(1.5 * 4)
    assert wavelength / 0.02 < float(note.split()[2]) < wavelength / 0.01
    assert "the mesh is too coarse for the wave; with fewer than 3.3" in note


def test_a_face_that_no_boundary_names_is_refused(write_model: Write) -> None:
    path = write_model("bare", CAVITY.replace("LOSS", "0").replace(", zmax]", "]"))
    report = run(path, path.parent / "bare")
    assert not report.ok
    [problem] = report.problems
    assert "no boundary condition on outer faces that no boundary or interface names" in str(
        problem
    )


def test_waves_on_part_of_the_regions(write_model: Write) -> None:
    """The interface with the other region is an outer face; a bare one is named by the run."""
    text = CAVITY.replace("LOSS", "0").replace("regions: [inside]", "regions: [inside, block]")
    i, j = text.index("  boundaries: [metal]"), text.index("mesh:")
    text = (
        text[:i]
        + """  boundaries: [walls, rest]
  interfaces: {skin: {between: [inside, block]}}
  source:
    shapes:
      a: {primitive: box, size: [1 cm, 4 cm, 6 cm]}
      b: {primitive: box, size: [1 cm, 4 cm, 6 cm], origin: [1 cm, 0 cm, 0 cm]}
    regions: {inside: a, block: b}
    boundaries:
      walls: [a.xmin, a.ymin, a.ymax, a.zmin, a.zmax]
      rest: [b.xmax, b.ymin, b.ymax, b.zmin, b.zmax]
"""
        + text[j:]
    )
    text = text.replace(
        "physics:\n", "  steel: {regions: block, properties: {density: 7800 kg/m^3}}\nphysics:\n"
    )
    text = text.replace(
        "electromagnetic_waves\n", "electromagnetic_waves\n    regions: [inside]\n"
    )
    bare = write_model("bare_walls", text.replace("boundaries: metal", "boundaries: skin"))
    report = run(bare, bare.parent / "bare_walls")
    assert "no boundary condition on walls: give" in " ".join(map(str, report.problems))

    folder, _ = _run(
        write_model, "part", text.replace("boundaries: metal", "boundaries: [walls, skin]")
    )
    omega = 2 * math.pi * 2e9
    k_mode = math.hypot(math.pi / 0.04, math.pi / 0.06)
    peak = -1j * omega * MU_0 * (3 - 1j) / (k_mode**2 - 2 * (omega / LIGHT_SPEED) ** 2)
    assert abs(_field(folder)[(0.005, 0.02, 0.03)][0] / peak - 1) < 2e-2


def _small_box(
    write_model: Write, name: str, frequency: float, sigma: float = 0.0
) -> tuple[float, list[str]]:
    """Error at the probes over the peak of the exact field, and the notes on the size."""
    text = CAVITY.replace("2 GHz", f"{frequency!r} Hz").replace(
        "relative_permittivity: 2, dielectric_loss: LOSS",
        f"relative_permittivity: 1, electrical_conductivity: {sigma} S/m",
    )
    folder, manifest = _run(write_model, name, text)
    omega = 2 * math.pi * frequency
    k_mode = math.hypot(math.pi / 0.04, math.pi / 0.06)
    k_squared = (omega / LIGHT_SPEED) ** 2 - 1j * omega * MU_0 * sigma
    peak = -1j * omega * MU_0 * (3 - 1j) / (k_mode**2 - k_squared)
    error = max(
        abs(field[0] / peak - math.sin(math.pi * y / 0.04) * math.sin(math.pi * z / 0.06))
        for (_, y, z), field in _field(folder).items()
    )
    notes = [n for n in manifest["engine"]["notes"] if "too small for the wave" in n]
    print(name, frequency, error, notes)
    return error, notes


@pytest.mark.parametrize("over", [1.1, 0.9])
def test_the_note_on_both_sides_of_its_limit(over: float, write_model: Write) -> None:
    ratio = over * SMALLEST_MODEL
    error, notes = _small_box(
        write_model, f"small{over}", ratio * LIGHT_SPEED / math.hypot(0.01, 0.04, 0.06)
    )
    # 2.9e-3 on both sides, the error of the mesh: at the limit the field is still right.
    assert error < 6e-3
    if over > 1:
        assert notes == []
        return
    [note] = notes
    assert "its diagonal, 0.0728 m, is 9.0e-05 of the wavelength in region inside" in note
    assert "Use electrostatics or electric_currents, of omphys-electric" in note


def test_a_conductor_is_measured_in_its_own_wavelength(write_model: Write) -> None:
    """At 1 kHz the vacuum wavelength is 4e6 models; in the conductor, 1400, and it is right."""
    error, notes = _small_box(write_model, "conductor", 1e3, sigma=1.0)
    assert notes == []
    assert error < 6e-3  # 2.9e-3 too
