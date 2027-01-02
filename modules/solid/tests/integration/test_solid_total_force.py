"""A total force over outer faces, ``total_force`` (ADR 0092); serial and ``mpirun -n 2``.

- A bar pulled by F: it grows by F L / (E A), in 3D and in plane stress (per metre of depth), and
  the support gives -F.
- One force over two faces of different areas equals the traction F / (A1 + A2) written by hand,
  also with the mixed formulation.
- Axisymmetric: F along z over the whole ring.
- Large displacements: the force is over the area before deforming, as a traction; the stretch is
  that of the neo-Hookean bar under F.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
E, FORCE = 200e9, 5.0e5  # Pa, N

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [bar]
  boundaries: [{boundaries}]
  source: {{{source}, sides: {{{sides}}}}}
mesh: {{max_size: {mesh}}}
materials:
  m: {{regions: bar, properties: {{youngs_modulus: {e} Pa, poissons_ratio: {nu}}}}}
physics:
  solid:
    type: {physics}
{extra}    boundary_conditions:
{conditions}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  tip: {{point: {tip}}}
"""

BOX = {
    "space": "3d",
    "boundaries": "left, right, front, bottom, top",
    "source": "primitive: box, size: [1 m, 20 cm, 10 cm]",
    "sides": "left: xmin, right: xmax, front: ymin, bottom: zmin, top: zmax",
    "mesh": "10 cm",
    "physics": "solid_mechanics",
    "tip": "[1 m, 10 cm, 5 cm]",
}
HELD = [
    "type: prescribed_displacement, boundaries: left, displacement_x: 0 m",
    "type: prescribed_displacement, boundaries: front, displacement_y: 0 m",
    "type: prescribed_displacement, boundaries: bottom, displacement_z: 0 m",
]


def _solve(
    write: Write,
    rows: Callable[[Path], list[dict[str, str]]],
    out: Path,
    name: str,
    conditions: list[str],
    shape: dict[str, str],
    extra: str = "",
    e: float = E,
    nu: float = 0.3,
) -> tuple[dict[tuple[str, str], float], dict[str, float]]:
    """Run a model; return the forces on each face and the displacement of the tip."""
    listed = "\n".join(f"      - {{{c}}}" for c in conditions)
    text = MODEL.format(name=name, conditions=listed, extra=extra, e=e, nu=nu, **shape)
    report = run(write(name, text), out / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    forces = {(q.name, q.boundary): q.value for q in report.result.boundary_quantities}
    [row] = rows(out / name / "main_solid_probes.csv")
    found = {k.split(" ")[0]: float(v) for k, v in row.items() if k.startswith("displacement")}
    return forces, found


def test_bar_pulled_by_a_force(
    write_model: Write, probe_rows: Callable[[Path], list[dict[str, str]]], shared_dir: Path
) -> None:
    pull = f"type: total_force, boundaries: right, force_x: {FORCE / 1000} kN"
    forces, tip = _solve(write_model, probe_rows, shared_dir, "bar", [*HELD, pull], BOX)
    assert forces["reaction_force_x", "right"] == pytest.approx(FORCE, rel=1e-12)
    assert forces["reaction_force_x", "left"] == pytest.approx(-FORCE, rel=1e-8)
    assert tip["displacement_x"] == pytest.approx(FORCE * 1.0 / (E * 0.02), rel=1e-8)


def test_plane_model_takes_it_per_metre_of_depth(
    write_model: Write, probe_rows: Callable[[Path], list[dict[str, str]]], shared_dir: Path
) -> None:
    plate = {
        "space": "2d",
        "boundaries": "left, right, front",
        "source": "primitive: rectangle, size: [1 m, 20 cm]",
        "sides": "left: xmin, right: xmax, front: ymin",
        "mesh": "10 cm",
        "physics": "solid_mechanics_plane_stress",
        "tip": "[1 m, 10 cm]",
    }
    pull = f"type: total_force, boundaries: right, force_x: {FORCE} N"
    forces, tip = _solve(write_model, probe_rows, shared_dir, "plate", [*HELD[:2], pull], plate)
    assert forces["reaction_force_x", "left"] == pytest.approx(-FORCE, rel=1e-8)
    assert tip["displacement_x"] == pytest.approx(FORCE * 1.0 / (E * 0.2), rel=1e-8)


@pytest.mark.parametrize("mixed", [False, True])
def test_two_faces_share_it_by_area(
    mixed: bool,
    write_model: Write,
    probe_rows: Callable[[Path], list[dict[str, str]]],
    shared_dir: Path,
) -> None:
    # right is 0.2 m x 0.1 m and top 1 m x 0.2 m
    areas = {"right": 0.02, "top": 0.2}
    fx, fz = FORCE / sum(areas.values()), -2 * FORCE / sum(areas.values())
    total = (
        f"type: total_force, boundaries: [right, top], force_x: {FORCE} N, force_z: {-2 * FORCE} N"
    )
    by_hand = (
        f"type: traction, boundaries: [right, top], traction_x: {fx!r} Pa, traction_z: {fz!r} Pa"
    )
    extra = "    options: {formulation: mixed}\n    discretization: {degree: 2}\n" if mixed else ""
    case = "mixed" if mixed else "plain"
    forces, tip = _solve(
        write_model, probe_rows, shared_dir, f"total_{case}", [*HELD, total],
        BOX, extra,
    )  # fmt: skip
    same, tip_by_hand = _solve(
        write_model, probe_rows, shared_dir, f"hand_{case}", [*HELD, by_hand],
        BOX, extra,
    )  # fmt: skip
    assert tip == pytest.approx(tip_by_hand, rel=1e-9)
    for key, value in same.items():
        assert forces[key] == pytest.approx(value, rel=1e-9, abs=1e-6 * FORCE), key
    for name, area in areas.items():
        assert forces["reaction_force_x", name] == pytest.approx(fx * area, rel=1e-10)


def test_tube_pushed_over_the_whole_ring(
    write_model: Write, probe_rows: Callable[[Path], list[dict[str, str]]], shared_dir: Path
) -> None:
    tube = {
        "space": "2d_axisymmetric",
        "boundaries": "foot, top",
        "source": "primitive: rectangle, size: [1 cm, 10 cm], origin: [2 cm, 0 cm]",
        "sides": "foot: ymin, top: ymax",
        "mesh": "5 mm",
        "physics": "solid_mechanics",
        "tip": "[2.5 cm, 10 cm]",
    }
    conditions = [
        "type: prescribed_displacement, boundaries: foot, displacement_z: 0 m",
        "type: total_force, boundaries: top, force_z: -10 kN",
    ]
    forces, tip = _solve(write_model, probe_rows, shared_dir, "tube", conditions, tube)
    area = math.pi * (0.03**2 - 0.02**2)
    assert forces["reaction_force_z", "top"] == pytest.approx(-1e4, rel=1e-12)
    assert forces["reaction_force_z", "foot"] == pytest.approx(1e4, rel=1e-8)
    assert tip["displacement_z"] == pytest.approx(-1e4 * 0.1 / (E * area), rel=1e-7)


def test_large_displacements_keep_the_first_area(
    write_model: Write, probe_rows: Callable[[Path], list[dict[str, str]]], shared_dir: Path
) -> None:
    # nu = 0: no contraction, so P = mu (s - 1/s) + lambda ln(s)/s with lambda = 0, mu = E/2
    stretch, e = 1.5, 1e6
    force = e / 2 * (stretch - 1 / stretch) * 0.02
    forces, tip = _solve(
        write_model,
        probe_rows,
        shared_dir,
        "stretched",
        [*HELD, f"type: total_force, boundaries: right, force_x: {force!r} N"],
        {**BOX, "mesh": "20 cm"},
        "    options: {material_model: neo_hookean}\n",
        e=e,
        nu=0.0,
    )
    assert tip["displacement_x"] == pytest.approx(stretch - 1, rel=1e-6)
    assert forces["reaction_force_x", "left"] == pytest.approx(-force, rel=1e-6)
