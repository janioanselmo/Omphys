"""Conduction in bodies made from an outline and in the same bodies made of primitives.

Stage 3 of ADR 0066, item 4 of its verification. A flux q enters one side and the opposite one
has a fixed temperature, the others insulated. The temperature is linear along the body, so P1
is nodally exact on any mesh of a body with flat walls: T_max = T_c + q L / k, and what flows out
is q times the area. It must be so for the primitive, for the outline, and for the outline turned
and mirrored. The flat cells of a tube do not make a prism, whether the tube is a primitive or a
revolved outline, so there both come within 1 % of the rise.

The pipe conducts across its wall instead: T(r) is a logarithm, and the primitive and the
outline are compared with it and with each other.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")
pytest.importorskip("gmsh")

MODEL = """\
schema_version: 1
name: body
geometry:
  space: {space}
  regions: [body]
  boundaries: [heated, cooled]
  source:
    shapes:
      part: {shape}
    regions: {{body: part}}
    boundaries: {{heated: part.{heated}, cooled: part.{cooled}}}
mesh: {{max_size: {size}}}
materials:
  metal: {{regions: body, properties: {{thermal_conductivity: 0.5 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: heat_flux, boundaries: heated, heat_flux: 1000 W/m^2}}
      - {{type: temperature, boundaries: cooled, temperature: 300 K}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

WALL = "points: [[1 mm, 2 mm], [4 mm, 2 mm], [4 mm, 12 mm], [1 mm, 12 mm]]"
RING = "points: [[1 mm, 0 mm], [2 mm, 0 mm], [2 mm, 3 mm], [1 mm, 3 mm]]"
MOVED = ", rotate: {angle: 0.3 rad}, mirror: {normal: [1, 2]}, move: [1 cm, -2 cm]"
MOVED_3D = (
    ", rotate: {angle: 40 deg, axis: [1, 1, 0]}, mirror: {normal: [0, 1, 2]}, "
    "move: [1 cm, 0 cm, 2 cm]"
)

# name: (space, shape, heated side, cooled side, exact area of each of the two sides)
BODIES = {
    "rectangle": (
        "2d", "{primitive: rectangle, size: [3 mm, 10 mm], origin: [1 mm, 2 mm]}",
        "xmin", "xmax", 0.01,
    ),
    "polygon": ("2d", f"{{primitive: polygon, {WALL}}}", "side4", "side2", 0.01),
    "polygon moved": (
        "2d", f"{{primitive: polygon, {WALL}{MOVED}}}", "side4", "side2", 0.01,
    ),
    "box": (
        "3d", "{primitive: box, size: [3 mm, 10 mm, 2 mm], origin: [1 mm, 2 mm, 0 mm]}",
        "xmin", "xmax", 2e-5,
    ),
    "extrude": (
        "3d", f"{{primitive: extrude, {WALL}, height: 2 mm}}", "side4", "side2", 2e-5,
    ),
    "extrude moved": (
        "3d", f"{{primitive: extrude, {WALL}, height: 2 mm{MOVED_3D}}}", "side4", "side2", 2e-5,
    ),
    "tube": (
        "3d", "{primitive: cylinder, radius: 2 mm, inner_radius: 1 mm, height: 3 mm}",
        "bottom", "top", 3e-6 * math.pi,
    ),
    "revolve": ("3d", f"{{primitive: revolve, {RING}}}", "side1", "side3", 3e-6 * math.pi),
    "revolve moved": (
        "3d", f"{{primitive: revolve, {RING}{MOVED_3D}}}", "side1", "side3", 3e-6 * math.pi,
    ),
}  # fmt: skip


@pytest.fixture
def shared_dir(tmp_path: Path) -> Path:
    """A folder seen by every MPI process (rank 0's ``tmp_path``)."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    return Path(comm.bcast(str(tmp_path) if comm.rank == 0 else None, root=0))


def _solve(folder: Path, name: str, **fields: Any) -> tuple[float, float, float, dict[str, Any]]:
    """Return the lowest and highest temperature (K), the heat that leaves and the manifest."""
    from mpi4py import MPI

    path = folder / f"{name}.yaml"
    if MPI.COMM_WORLD.rank == 0:
        path.write_text(MODEL.format(**fields), encoding="utf-8")
    MPI.COMM_WORLD.barrier()
    report = run(path, folder / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    [field] = report.result.fields
    flows = {
        q.boundary: q.value for q in report.result.boundary_quantities if q.name == "heat_flow"
    }
    return field.minimum, field.maximum, flows["cooled"], dict(report.manifest["geometry"])


@pytest.mark.parametrize("body", list(BODIES))
def test_an_outlined_body_conducts_as_the_primitive(body: str, shared_dir: Path) -> None:
    space, shape, heated, cooled, area = BODIES[body]
    low, high, flow, geometry = _solve(
        shared_dir, "body", space=space, shape=shape, heated=heated, cooled=cooled,
        size="1 mm" if space == "2d" else "0.5 mm",
    )  # fmt: skip
    assert low == pytest.approx(300, rel=1e-12)
    curved = "revolve" in body or body == "tube"
    assert high - 300 == pytest.approx(1000 * 0.003 / 0.5, rel=0.01 if curved else 1e-7)
    key = "length_m" if space == "2d" else "area_m2"
    for boundary in ("heated", "cooled"):
        assert geometry["boundaries"][boundary][key] == pytest.approx(area, rel=1e-9)
    assert flow == pytest.approx(1000 * area, rel=0.05 if curved else 1e-9)


def test_a_pipe_section_from_an_outline(shared_dir: Path) -> None:
    """Flux in at r = 1 mm, 300 K at r = 2 mm: T_max = 300 + q a ln(b/a) / k."""
    exact = 300 + 1000 * 0.001 * math.log(2) / 0.5
    found = {}
    for name, shape, heated, cooled in [
        ("primitive", "{primitive: rectangle, size: [1 mm, 3 mm], origin: [1 mm, 0 mm]}",
         "xmin", "xmax"),
        ("outline", f"{{primitive: polygon, {RING}}}", "side4", "side2"),
    ]:  # fmt: skip
        found[name] = _solve(
            shared_dir, name, space="2d_axisymmetric", shape=shape,
            heated=heated, cooled=cooled, size="0.1 mm",
        )  # fmt: skip
        assert found[name][1] - 300 == pytest.approx(exact - 300, rel=1e-3)
        assert found[name][2] == pytest.approx(1000 * 2 * math.pi * 0.001 * 0.003, rel=1e-6)
    assert found["outline"][1] == pytest.approx(found["primitive"][1], rel=1e-6)


def test_a_field_that_a_box_ignores_changes_nothing_in_its_run(shared_dir: Path) -> None:
    """The validation warns of it and the run goes on, with the size of the box (ADR 0056)."""
    from mpi4py import MPI

    text = MODEL.format(space="3d", shape="x", heated="xmin", cooled="xmax", size="1 mm")
    start, rest = text.split("  source:\n")
    source = (
        "  source: {primitive: box, size: [3 mm, 10 mm, 2 mm], radius: 7 mm, "
        "sides: {heated: xmin, cooled: xmax}}\n"
    )
    path = shared_dir / "box.yaml"
    if MPI.COMM_WORLD.rank == 0:
        path.write_text(start + source + rest[rest.index("mesh:") :], encoding="utf-8")
    MPI.COMM_WORLD.barrier()
    report = run(path, shared_dir / "box")
    assert [w.field for w in report.validation.warnings] == ["geometry.source.radius"]
    assert report.result is not None
    [temperature] = report.result.fields
    assert temperature.maximum == pytest.approx(306.0)  # 300 K + q L / k
