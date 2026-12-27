"""Round primitives and shapes combined by booleans (ADR 0046), measured against formulas.

Each region's area (volume) and each boundary's length (area) are integrated
on the dolfinx mesh and compared with the closed form; the mesh's straight
facets cut the curved ones short by O(h^2), so the tolerance follows the mesh
size. The run report gives the exact OpenCASCADE values (and, in
2d_axisymmetric, the revolved ones, by Pappus), compared to 1e-6.

- Disk, annulus, sphere, cylinder and tube.
- Two disks: union, difference and intersection (the lens), with the arcs of
  each disk named after the operation.
- A box drilled by a cylinder; a hemisphere (sphere intersected with a box).
- A core in a shell (two regions, conforming), with their interface.
- 2d_axisymmetric: a layered sphere (three shells: volumes 4/3 pi (R_o^3 - R_i^3),
  surface 4 pi R^2), a hollow sphere and a torus.
- 1D: union and difference of intervals.
- Errors found by Gmsh: overlapping regions, an empty region, a boundary that
  lies only between regions.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import pytest

from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.domain.geometry import Boundary, Geometry, MeshSize, MeshSpec, Region, Space
from omphys.domain.model import SimulationModel
from omphys.domain.shared import Identifier, Quantity

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")
pytest.importorskip("gmsh")

PI = math.pi


@dataclass(frozen=True, slots=True)
class _Model:
    """What the Gmsh meshers read from a model: its name, geometry and mesh settings."""

    name: Identifier
    geometry: Geometry
    mesh: MeshSpec
    constraints: tuple[object, ...] = ()  # periodic constraints (ADR 0052): none


def _model(
    space: Space,
    regions: list[str],
    boundaries: list[str],
    max_size: float,
    interfaces: dict[str, tuple[str, str]] | None = None,
) -> SimulationModel:
    outer = tuple(Boundary(Identifier(name)) for name in boundaries)
    inner = tuple(
        Boundary(Identifier(name), sides=(Identifier(a), Identifier(b)))
        for name, (a, b) in (interfaces or {}).items()
    )
    geometry = Geometry(space, tuple(Region(Identifier(name)) for name in regions), outer + inner)
    spec = MeshSpec(MeshSize(Quantity(max_size, "m")))
    return cast("SimulationModel", _Model(Identifier("csg"), geometry, spec))


def _mesh(model: SimulationModel, source: dict[str, Any]) -> MeshedGeometry:
    from omphys.infrastructure.gmsh.mesher import GmshMesher

    return GmshMesher().mesh(model, source, Path())


def _integral(
    meshed: MeshedGeometry, axisymmetric: bool, *, region: str = "", boundary: str = ""
) -> float:
    """Area or volume of a region, or length or area of a boundary, on the mesh.

    In 2d_axisymmetric the integrand is 2 pi r: the revolved volume or area.
    """
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    data = meshed.handle
    mesh = data.mesh
    if region:
        measure = ufl.Measure("dx", domain=mesh, subdomain_data=data.cell_tags)
        dm = measure(meshed.region_tags[region])
    else:
        measure = ufl.Measure("ds", domain=mesh, subdomain_data=data.facet_tags)
        dm = measure(meshed.boundary_tags[boundary])
    weight: Any = fem.Constant(mesh, 1.0)
    if axisymmetric:
        weight = 2 * PI * ufl.SpatialCoordinate(mesh)[0]
    local = fem.assemble_scalar(fem.form(weight * dm))
    total: float = mesh.comm.allreduce(float(local), op=MPI.SUM)
    return total


def _check(
    meshed: MeshedGeometry,
    regions: dict[str, float],
    boundaries: dict[str, float],
    rel: float,
    *,
    axisymmetric: bool = False,
) -> None:
    """Mesh integrals within ``rel`` of the formulas, report values within 1e-6."""
    report = meshed.report
    region_key = "revolved_volume_m3" if axisymmetric else None
    for name, expected in regions.items():
        assert _integral(meshed, axisymmetric, region=name) == pytest.approx(expected, rel=rel), (
            name
        )
        entry = report["regions"][name]
        key = region_key or next(k for k in ("volume_m3", "area_m2", "length_m") if k in entry)
        assert entry[key] == pytest.approx(expected, rel=1e-6), (name, entry)
    for name, expected in boundaries.items():
        assert _integral(meshed, axisymmetric, boundary=name) == pytest.approx(
            expected, rel=rel
        ), name
        entry = report["boundaries"][name]
        key = (
            "revolved_area_m2"
            if axisymmetric
            else next((k for k in ("area_m2", "length_m") if k in entry), "")
        )
        if key:
            assert entry[key] == pytest.approx(expected, rel=1e-6), (name, entry)


# --------------------------------------------------------------------------- primitives


def test_disk() -> None:
    radius = 0.05
    model = _model(Space.PLANE, ["plate"], ["rim"], radius / 20)
    source = {
        "primitive": "disk",
        "radius": "5 cm",
        "center": ["1 cm", "2 cm"],
        "sides": {"rim": "outer"},
    }
    _check(_mesh(model, source), {"plate": PI * radius**2}, {"rim": 2 * PI * radius}, 2e-3)


def test_annulus() -> None:
    inner, outer = 0.02, 0.05
    model = _model(Space.PLANE, ["ring"], ["hole", "rim"], 0.002)
    source = {
        "primitive": "annulus",
        "inner_radius": "2 cm",
        "outer_radius": "5 cm",
        "sides": {"hole": "inner", "rim": "outer"},
    }
    meshed = _mesh(model, source)
    _check(
        meshed,
        {"ring": PI * (outer**2 - inner**2)},
        {"hole": 2 * PI * inner, "rim": 2 * PI * outer},
        2e-3,
    )
    assert meshed.report["source"] == "primitive"


def test_sphere() -> None:
    radius = 0.1
    model = _model(Space.SOLID, ["ball"], ["surface"], radius / 6)
    source = {"primitive": "sphere", "radius": "10 cm", "sides": {"surface": "outer"}}
    _check(
        _mesh(model, source),
        {"ball": 4 / 3 * PI * radius**3},
        {"surface": 4 * PI * radius**2},
        1.5e-2,
    )


def test_cylinder_and_tube() -> None:
    radius, inner, height = 0.02, 0.01, 0.05
    model = _model(Space.SOLID, ["rod"], ["bottom", "top", "side"], 0.004)
    source = {
        "primitive": "cylinder",
        "radius": "2 cm",
        "height": "5 cm",
        "axis": "x",
        "origin": ["1 cm", "0 m", "0 m"],
        "sides": {"bottom": "bottom", "top": "top", "side": "outer"},
    }
    _check(
        _mesh(model, source),
        {"rod": PI * radius**2 * height},
        {"bottom": PI * radius**2, "top": PI * radius**2, "side": 2 * PI * radius * height},
        1e-2,
    )
    model = _model(Space.SOLID, ["tube"], ["bore", "ends"], 0.003)
    tube = {
        "primitive": "cylinder",
        "radius": "2 cm",
        "inner_radius": "1 cm",
        "height": "5 cm",
        "sides": {"bore": "inner", "ends": ["bottom", "top"]},
    }
    _check(
        _mesh(model, tube),
        {"tube": PI * (radius**2 - inner**2) * height},
        {"bore": 2 * PI * inner * height, "ends": 2 * PI * (radius**2 - inner**2)},
        1e-2,
    )


# --------------------------------------------------------------------------- booleans in 2D

R, D = 0.03, 0.04
"""Two disks of radius R whose centres are D apart, in m."""
THETA = math.acos(D / (2 * R))
LENS = 2 * R**2 * THETA - D / 2 * math.sqrt(4 * R**2 - D**2)
OUTSIDE_ARC = R * (2 * PI - 2 * THETA)
"""Length of the arc of one disk outside the other."""
INSIDE_ARC = 2 * R * THETA


def _two_disks(region: Any, boundaries: dict[str, Any]) -> MeshedGeometry:
    model = _model(Space.PLANE, ["part"], list(boundaries), R / 25)
    source = {
        "shapes": {
            "a": {"primitive": "disk", "radius": f"{R} m"},
            "b": {"primitive": "disk", "radius": f"{R} m", "center": [f"{D} m", "0 m"]},
        },
        "regions": {"part": region},
        "boundaries": boundaries,
    }
    return _mesh(model, source)


def test_union_of_two_disks() -> None:
    meshed = _two_disks({"union": ["a", "b"]}, {"left": "a.outer", "right": "b.outer"})
    _check(
        meshed,
        {"part": 2 * PI * R**2 - LENS},
        {"left": OUTSIDE_ARC, "right": OUTSIDE_ARC},
        2e-3,
    )
    assert meshed.report["regions"]["part"]["expression"] == {"union": ["a", "b"]}
    assert meshed.report["boundaries"]["left"]["sides"] == ["a.outer"]
    assert meshed.report["unselected_outer_edges"] == 0


def test_difference_of_two_disks() -> None:
    meshed = _two_disks({"difference": ["a", "b"]}, {"rim": "a.outer", "bite": "b.outer"})
    _check(meshed, {"part": PI * R**2 - LENS}, {"rim": OUTSIDE_ARC, "bite": INSIDE_ARC}, 2e-3)


def test_intersection_of_two_disks() -> None:
    meshed = _two_disks({"intersection": ["a", "b"]}, {"edge": ["a.outer", "b.outer"]})
    _check(meshed, {"part": LENS}, {"edge": 2 * INSIDE_ARC}, 2e-3)


# --------------------------------------------------------------------------- booleans in 3D


def test_box_drilled_by_a_cylinder() -> None:
    side, radius = 0.04, 0.01
    model = _model(Space.SOLID, ["block"], ["bore", "top", "walls"], 0.004)
    source = {
        "shapes": {
            "cube": {"primitive": "box", "size": ["4 cm", "4 cm", "4 cm"]},
            "drill": {
                "primitive": "cylinder",
                "radius": "1 cm",
                "height": "6 cm",
                "origin": ["2 cm", "2 cm", "-1 cm"],
            },
        },
        "regions": {"block": {"difference": ["cube", "drill"]}},
        "boundaries": {
            "bore": "drill.outer",
            "top": "cube.zmax",
            "walls": ["cube.xmin", "cube.xmax", "cube.ymin", "cube.ymax"],
        },
    }
    meshed = _mesh(model, source)
    _check(
        meshed,
        {"block": side**3 - PI * radius**2 * side},
        {
            "bore": 2 * PI * radius * side,
            "top": side**2 - PI * radius**2,
            "walls": 4 * side**2,
        },
        1e-2,
    )
    assert meshed.report["unselected_outer_faces"] == 1  # the bottom face


def test_hemisphere_is_a_sphere_intersected_with_a_box() -> None:
    radius = 0.05
    model = _model(Space.SOLID, ["dome"], ["shell", "base"], radius / 6)
    source = {
        "shapes": {
            "ball": {"primitive": "sphere", "radius": "5 cm"},
            "upper": {
                "primitive": "box",
                "origin": ["-6 cm", "-6 cm", "0 m"],
                "size": ["12 cm", "12 cm", "6 cm"],
            },
        },
        "regions": {"dome": {"intersection": ["ball", "upper"]}},
        "boundaries": {"shell": "ball.outer", "base": "upper.zmin"},
    }
    _check(
        _mesh(model, source),
        {"dome": 2 / 3 * PI * radius**3},
        {"shell": 2 * PI * radius**2, "base": PI * radius**2},
        1.5e-2,
    )


def test_core_and_shell_share_an_interface() -> None:
    r_core, r_out = 0.03, 0.05
    model = _model(
        Space.SOLID,
        ["core", "shell"],
        ["surface"],
        0.006,
        interfaces={"contact": ("core", "shell")},
    )
    source = {
        "shapes": {
            "small": {"primitive": "sphere", "radius": "3 cm"},
            "big": {"primitive": "sphere", "radius": "5 cm"},
        },
        "regions": {"core": "small", "shell": {"difference": ["big", "small"]}},
        "boundaries": {"surface": ["big.outer", "small.outer"]},
    }
    meshed = _mesh(model, source)
    _check(
        meshed,
        {"core": 4 / 3 * PI * r_core**3, "shell": 4 / 3 * PI * (r_out**3 - r_core**3)},
        {"surface": 4 * PI * r_out**2},
        2e-2,
    )
    # small.outer lies between the regions: an interface, not part of the boundary.
    assert meshed.report["boundaries"]["surface"]["inner_faces_skipped"] == 1
    contact = meshed.report["interfaces"]["contact"]
    assert contact["between"] == ["core", "shell"]
    assert contact["area_m2"] == pytest.approx(4 * PI * r_core**2, rel=2e-2)


def test_rod_in_a_block() -> None:
    """The example of the model-file reference: two regions, an interface and named ends."""
    side, radius = 0.04, 0.005
    model = _model(
        Space.SOLID,
        ["block", "rod"],
        ["faces", "rod_ends"],
        0.002,
        interfaces={"contact": ("block", "rod")},
    )
    source = {
        "shapes": {
            "cube": {"primitive": "box", "size": ["4 cm", "4 cm", "4 cm"]},
            "bar": {
                "primitive": "cylinder",
                "radius": "5 mm",
                "height": "4 cm",
                "origin": ["2 cm", "2 cm", "0 m"],
            },
        },
        "regions": {
            "block": {"difference": ["cube", "bar"]},
            "rod": {"intersection": ["bar", "cube"]},
        },
        "boundaries": {
            "faces": ["cube.xmin", "cube.xmax", "cube.ymin", "cube.ymax"],
            "rod_ends": ["bar.bottom", "bar.top"],
        },
    }
    meshed = _mesh(model, source)
    rod = PI * radius**2 * side
    _check(
        meshed,
        {"block": side**3 - rod, "rod": rod},
        {"faces": 4 * side**2, "rod_ends": 2 * PI * radius**2},
        3e-2,  # a 5 mm radius with 2 mm facets
    )
    assert meshed.report["unselected_outer_faces"] == 2  # the block's ends
    contact = meshed.report["interfaces"]["contact"]
    assert contact["area_m2"] == pytest.approx(2 * PI * radius * side, rel=3e-2)
    with pytest.raises(SimulationError, match="lies on sides of both boundaries faces and"):
        both = {"faces": [*source["boundaries"]["faces"], "cube.zmin"], "rod_ends": "bar.bottom"}
        _mesh(model, {**source, "boundaries": both})


# --------------------------------------------------------------------------- 2d_axisymmetric


def test_axisymmetric_layered_sphere() -> None:
    radii = (0.01, 0.015, 0.02)
    model = _model(
        Space.AXISYMMETRIC,
        ["core", "middle", "skin"],
        ["surface", "axis"],
        0.0005,
        interfaces={"inner": ("core", "middle"), "outer": ("middle", "skin")},
    )
    source = {
        "primitive": "disk",
        "center": ["0 m", "1 cm"],
        "layers": {"core": "1 cm", "middle": "5 mm", "skin": "5 mm"},
        "sides": {"surface": "outer", "axis": "axis"},
    }
    meshed = _mesh(model, source)
    shells = [0.0, *radii]
    volumes = {
        name: 4 / 3 * PI * (shells[i + 1] ** 3 - shells[i] ** 3)
        for i, name in enumerate(("core", "middle", "skin"))
    }
    _check(meshed, volumes, {"surface": 4 * PI * radii[-1] ** 2}, 2e-3, axisymmetric=True)
    # The axis has no revolved area; its length is the diameter.
    assert meshed.report["boundaries"]["axis"]["length_m"] == pytest.approx(0.04, rel=1e-9)
    for name, radius in (("inner", radii[0]), ("outer", radii[1])):
        assert meshed.report["interfaces"][name]["length_m"] == pytest.approx(
            PI * radius, rel=2e-3
        )


def test_axisymmetric_hollow_sphere_and_torus() -> None:
    inner, outer = 0.01, 0.02
    model = _model(Space.AXISYMMETRIC, ["shell"], ["cavity", "surface"], 0.0005)
    source = {
        "primitive": "annulus",
        "inner_radius": "1 cm",
        "outer_radius": "2 cm",
        "sides": {"cavity": "inner", "surface": "outer"},
    }
    _check(
        _mesh(model, source),
        {"shell": 4 / 3 * PI * (outer**3 - inner**3)},
        {"cavity": 4 * PI * inner**2, "surface": 4 * PI * outer**2},
        2e-3,
        axisymmetric=True,
    )
    a, radius = 0.05, 0.01
    model = _model(Space.AXISYMMETRIC, ["ring"], ["skin"], 0.0005)
    source = {
        "shapes": {"tube": {"primitive": "disk", "radius": "1 cm", "center": ["5 cm", "0 m"]}},
        "regions": {"ring": "tube"},
        "boundaries": {"skin": "tube.outer"},
    }
    _check(
        _mesh(model, source),
        {"ring": 2 * PI**2 * a * radius**2},
        {"skin": 4 * PI**2 * a * radius},
        2e-3,
        axisymmetric=True,
    )


# --------------------------------------------------------------------------- 1D


def test_intervals() -> None:
    model = _model(Space.LINE, ["bar"], ["left", "right"], 0.001)
    source = {
        "shapes": {
            "a": {"primitive": "interval", "size": ["3 cm"]},
            "b": {"primitive": "interval", "size": ["3 cm"], "origin": ["2 cm"]},
        },
        "regions": {"bar": {"union": ["a", "b"]}},
        "boundaries": {"left": "a.xmin", "right": "b.xmax"},
    }
    meshed = _mesh(model, source)
    _check(meshed, {"bar": 0.05}, {}, 1e-9)
    assert meshed.report["boundaries"]["left"]["points"] == 1
    model = _model(Space.LINE, ["bar"], ["cut"], 0.001)
    source = {
        **source,
        "regions": {"bar": {"difference": ["b", "a"]}},
        "boundaries": {"cut": "a.xmax"},
    }
    meshed = _mesh(model, source)
    _check(meshed, {"bar": 0.02}, {}, 1e-9)
    assert meshed.report["boundaries"]["cut"]["points"] == 1


# --------------------------------------------------------------------------- errors


SPHERES = {
    "small": {"primitive": "sphere", "radius": "3 cm"},
    "big": {"primitive": "sphere", "radius": "5 cm"},
}


@pytest.mark.parametrize(
    ("regions", "boundaries", "message"),
    [
        (
            {"core": "small", "shell": "big"},
            {"surface": "big.outer"},
            "regions core and shell overlap",
        ),
        (
            {"core": "small", "shell": {"difference": ["small", "big"]}},
            {"surface": "big.outer"},
            "shell: the expression gives an empty volume",
        ),
        (
            {"core": "small", "shell": {"difference": ["big", "small"]}},
            {"surface": "small.outer"},
            "boundary surface: no outer face on small.outer; they lie only between two regions",
        ),
    ],
)
def test_errors_found_by_gmsh(
    regions: dict[str, Any], boundaries: dict[str, Any], message: str
) -> None:
    model = _model(Space.SOLID, ["core", "shell"], ["surface"], 0.02)
    source = {"shapes": SPHERES, "regions": regions, "boundaries": boundaries}
    with pytest.raises(SimulationError, match=message):
        _mesh(model, source)
