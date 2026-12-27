"""Every side a boundary lists gets its faces, or the model is refused (ADR 0046).

OpenCASCADE merges the aligned faces of a union into one, which lies on the side of no
single shape: such a boundary used to lose it without a word. The lengths (areas) of the
boundaries are integrated on the mesh and compared with the exact ones; all the shapes are
flat, so they agree to rounding.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.domain.geometry import Boundary, Geometry, MeshSize, MeshSpec, Region, Space
from omphys.domain.shared import Identifier, Quantity

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")
pytest.importorskip("gmsh")


class _Model:
    """What the Gmsh meshers read from a model."""

    def __init__(self, space: Space, regions: Any, boundaries: Any, interfaces: Any) -> None:
        inner = tuple(
            Boundary(Identifier(name), sides=(Identifier(a), Identifier(b)))
            for name, (a, b) in interfaces.items()
        )
        outer = tuple(Boundary(Identifier(name)) for name in boundaries)
        self.constraints: tuple[Any, ...] = ()
        self.name = Identifier("sides")
        self.geometry = Geometry(
            space, tuple(Region(Identifier(name)) for name in regions), outer + inner
        )
        size = 0.25 if space is Space.PLANE else 0.5
        self.mesh = MeshSpec(MeshSize(Quantity(size, "m")))
        self.constraints = ()


def _rectangle(x: float, y: float, dx: float = 1, dy: float = 1) -> dict[str, Any]:
    return {
        "primitive": "rectangle",
        "origin": [f"{x} m", f"{y} m"],
        "size": [f"{dx} m", f"{dy} m"],
    }


def _box(x: float, y: float, z: float, dx: float = 1) -> dict[str, Any]:
    return {
        "primitive": "box",
        "origin": [f"{x} m", f"{y} m", f"{z} m"],
        "size": [f"{dx} m", "1 m", "1 m"],
    }


def _mesh(
    space: Space,
    shapes: dict[str, Any],
    regions: dict[str, Any],
    boundaries: dict[str, Any],
    interfaces: dict[str, tuple[str, str]] | None = None,
) -> MeshedGeometry:
    from omphys.infrastructure.gmsh.mesher import GmshMesher

    model: Any = _Model(space, regions, boundaries, interfaces or {})
    source = {"shapes": shapes, "regions": regions, "boundaries": boundaries}
    return GmshMesher().mesh(model, source, Path())


def _size(meshed: MeshedGeometry, name: str) -> float:
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    data = meshed.handle
    ds = ufl.Measure("ds", domain=data.mesh, subdomain_data=data.facet_tags)
    form = fem.form(fem.Constant(data.mesh, 1.0) * ds(meshed.boundary_tags[name]))
    total: float = data.mesh.comm.allreduce(float(fem.assemble_scalar(form)), op=MPI.SUM)
    return total


def _check(meshed: MeshedGeometry, expected: dict[str, float]) -> None:
    for name, size in expected.items():
        assert _size(meshed, name) == pytest.approx(size, rel=1e-9), name


PAIR = {"a": _rectangle(0, 0), "b": _rectangle(1, 0)}
OVERLAPPED = {"a": _rectangle(0, 0, 1.5), "b": _rectangle(1, 0)}
JOINED = {"plate": {"union": ["a", "b"]}}


@pytest.mark.parametrize("shapes", [PAIR, OVERLAPPED], ids=["touching", "overlapping"])
def test_aligned_sides_of_one_boundary(shapes: dict[str, Any]) -> None:
    meshed = _mesh(
        Space.PLANE, shapes, JOINED, {"top": ["a.ymax", "b.ymax"], "ends": ["a.xmin", "b.xmax"]}
    )
    _check(meshed, {"top": 2, "ends": 2})
    # One boundary has the whole edge, so it stays merged and the mesh is what it was.
    assert meshed.report["boundaries"]["top"]["edges"] == 1
    assert "aligned_edges_kept_apart" not in meshed.report


def test_aligned_sides_of_two_boundaries() -> None:
    meshed = _mesh(
        Space.PLANE,
        PAIR,
        JOINED,
        {"hot": "a.ymax", "cold": "b.ymax", "rest": ["a.xmin", "b.xmax", "a.ymin", "b.ymin"]},
    )
    _check(meshed, {"hot": 1, "cold": 1, "rest": 4})
    assert meshed.report["aligned_edges_kept_apart"] is True
    assert meshed.report["regions"]["plate"]["area_m2"] == pytest.approx(2)
    assert meshed.report["unselected_outer_edges"] == 0


def test_one_of_two_aligned_sides() -> None:
    """The other half of the edge is left without a boundary, and counted."""
    meshed = _mesh(Space.PLANE, PAIR, JOINED, {"hot": "a.ymax"})
    _check(meshed, {"hot": 1})
    assert meshed.report["unselected_outer_edges"] == 5


def test_a_side_takes_no_more_than_its_own_extent() -> None:
    """The merged edge is longer than the side: it used to be given to it whole."""
    meshed = _mesh(Space.PLANE, OVERLAPPED, JOINED, {"hot": "a.ymax"})
    _check(meshed, {"hot": 1.5})


def test_three_squares_around_a_corner() -> None:
    """The model the defect was found with: two of the merged edges had no condition."""
    shapes = {"a": _rectangle(0, 0), "b": _rectangle(-1, 0), "c": _rectangle(-1, -1)}
    meshed = _mesh(
        Space.PLANE,
        {**shapes, "d": _rectangle(0, -1)},
        {"plate": {"union": ["a", "b", "c"]}, "rest": "d"},
        {"outer": ["a.xmax", "a.ymax", "b.xmin", "b.ymax", "c.xmin", "c.ymin"]},
        {"corner": ("plate", "rest")},
    )
    _check(meshed, {"outer": 6})
    assert meshed.report["interfaces"]["corner"]["length_m"] == pytest.approx(2)


def test_coplanar_faces() -> None:
    shapes = {"a": _box(0, 0, 0), "b": _box(1, 0, 0)}
    ends = ["a.xmin", "b.xmax"]
    one = _mesh(Space.SOLID, shapes, JOINED, {"top": ["a.zmax", "b.zmax"], "ends": ends})
    _check(one, {"top": 2, "ends": 2})
    assert one.report["boundaries"]["top"]["faces"] == 1
    two = _mesh(Space.SOLID, shapes, JOINED, {"hot": "a.zmax", "cold": "b.zmax", "ends": ends})
    _check(two, {"hot": 1, "cold": 1, "ends": 2})
    assert two.report["regions"]["plate"]["volume_m3"] == pytest.approx(2)


def test_a_union_inside_a_difference() -> None:
    """A slot cut by two aligned shapes: its bottom belongs to two boundaries."""
    shapes = {"plate": _rectangle(0, 0, 4, 2), "a": _rectangle(1, 1), "b": _rectangle(2, 1)}
    meshed = _mesh(
        Space.PLANE,
        shapes,
        {"part": {"difference": ["plate", {"union": ["a", "b"]}]}},
        {"left": "a.ymin", "right": "b.ymin", "walls": ["a.xmin", "b.xmax"]},
    )
    _check(meshed, {"left": 1, "right": 1, "walls": 2})


def test_an_intersection_with_a_union() -> None:
    shapes = {**PAIR, "window": _rectangle(0.5, -1, 1, 3)}
    meshed = _mesh(
        Space.PLANE,
        shapes,
        {"part": {"intersection": [{"union": ["a", "b"]}, "window"]}},
        {"left": "a.ymax", "right": "b.ymax"},
    )
    _check(meshed, {"left": 0.5, "right": 0.5})


def test_stacked_cylinders() -> None:
    """Coaxial curved faces are merged too."""
    base = {"primitive": "cylinder", "radius": "1 m", "height": "1 m"}
    meshed = _mesh(
        Space.SOLID,
        {"a": base, "b": {**base, "origin": ["0 m", "0 m", "1 m"]}},
        JOINED,
        {"low": "a.outer", "high": "b.outer"},
    )
    report = meshed.report["boundaries"]
    assert report["low"]["area_m2"] == pytest.approx(2 * math.pi)
    assert report["high"]["area_m2"] == pytest.approx(2 * math.pi)


@pytest.mark.parametrize(
    ("shapes", "region", "boundaries", "message"),
    [
        (PAIR, {"union": ["a", "b"]}, ["a.ymax", "a.xmax"], r"no part of a\.xmax is left"),
        (
            {"a": _rectangle(0, 0, 4, 4), "b": _rectangle(1, 1)},
            {"union": ["a", "b"]},
            ["a.ymax", "b.ymax"],
            r"no part of b\.ymax is left",
        ),
        (  # b lies along part of the top of a, on the inside: the edge of a is longer
            {"a": _rectangle(0, 0, 4, 4), "b": _rectangle(1.1, 3, 0.1)},
            {"intersection": ["a", {"union": ["a", "b"]}]},
            ["a.xmin", "b.ymax"],
            None,
        ),
        (
            # b and c do not meet, so b leaves no mark on a
            {"a": _rectangle(0, 0, 4), "b": _rectangle(1.1, 1, 0.1), "c": _rectangle(9, 9)},
            {"difference": ["a", {"intersection": ["b", "c"]}]},
            ["a.xmin", "b.ymin"],
            r"b\.ymin covers only part of an outer edge",
        ),
    ],
    ids=["seam", "inside", "union-splits", "part"],
)
def test_a_side_is_named_or_refused(
    shapes: dict[str, Any], region: Any, boundaries: list[str], message: str | None
) -> None:
    if message is None:
        meshed = _mesh(Space.PLANE, shapes, {"plate": region}, {"some": boundaries})
        _check(meshed, {"some": 4.1})
        return
    with pytest.raises(SimulationError, match=message) as caught:
        _mesh(Space.PLANE, shapes, {"plate": region}, {"some": boundaries})
    assert caught.value.location == ("geometry", "source", "boundaries", "some")


def test_part_of_a_face_is_refused_in_3d() -> None:
    shapes = {
        "a": _box(0, 0, 0, 4),
        "b": {
            "primitive": "cylinder",
            "radius": "5 cm",
            "height": "1 m",
            "origin": ["1.3 m", "40 cm", "1 m"],
        },
        "c": _box(9, 9, 9),
    }
    region = {"difference": ["a", {"intersection": ["b", "c"]}]}
    with pytest.raises(SimulationError, match=r"b\.bottom covers only part of an outer face"):
        _mesh(Space.SOLID, shapes, {"block": region}, {"some": ["a.xmin", "b.bottom"]})
