"""Radiation between the surfaces of second-order (curved) cells (ADR 0022, 2026-12-28).

Isothermal concentric shells of radii ``R_1 < R_2``, closed enclosure:

``Q = sigma A_1 (T_1^4 - T_2^4) / (1/e_1 + (A_1/A_2) (1/e_2 - 1))``,

on circles (2D, W/m), on spheres (2D axisymmetric and 3D, W) and on coaxial tubes with open ends
(3D, hexahedra; the net-radiation equations with Howell's view factor C-91). Straight cells miss
the areas by h^2, curved ones by h^4. Then a rod heated inside a cooled shell (conduction and
radiation, the closed form in 1D). Every case also runs under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

SIGMA = 5.670374419e-8
R_A, R_1, R_2, R_B = 0.4, 0.5, 1.0, 1.1
T_1, T_2, E_1, E_2 = 800.0, 400.0, 0.8, 0.5

Write = Callable[[str, str], Path]

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [inner, outer]
  boundaries: [s1, s2{more}]
  source: {{mesh: {name}.msh}}
mesh: {{geometric_order: {order}}}
materials:
  metal:
    regions: [inner, outer]
    properties: {{thermal_conductivity: {k} W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}, surface_to_surface: {settings}}}
    boundary_conditions:
{conditions}
{sources}studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _write_mesh(path: Path, build: Callable[[Any], None], order: int) -> None:
    """Mesh a Gmsh model with cells of the given order (rank 0)."""
    from mpi4py import MPI

    if MPI.COMM_WORLD.rank == 0:
        import gmsh

        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            build(gmsh)
            gmsh.model.mesh.setOrder(order)
            gmsh.write(str(path))
        finally:
            gmsh.finalize()
    MPI.COMM_WORLD.barrier()


def _shells(space: str, size: float, *, solid: bool = False) -> Callable[[Any], None]:
    """Two concentric shells (or a solid inside one), their sides named by radius."""

    def build(gmsh: Any) -> None:
        occ = gmsh.model.occ
        dim = 3 if space == "3d" else 2

        def body(inner: float, outer: float) -> int:
            def whole(radius: float) -> list[tuple[int, int]]:
                if dim == 3:
                    return [(3, occ.addSphere(0, 0, 0, radius))]
                return [(2, occ.addDisk(0, 0, 0, radius, radius))]

            shape = whole(outer)
            if inner > 0:
                shape, _ = occ.cut(shape, whole(inner))
            if space == "2d_axisymmetric":
                half = [(2, occ.addRectangle(0, -2 * outer, 0, 2 * outer, 4 * outer))]
                shape, _ = occ.intersect(shape, half)
            [(_, tag)] = shape
            return int(tag)

        bodies = {"inner": body(0.0 if solid else R_A, R_1), "outer": body(R_2, R_B)}
        occ.synchronize()
        for name, tag in bodies.items():
            gmsh.model.addPhysicalGroup(dim, [tag], name=name)
        sides: dict[float, list[int]] = {}
        for _, side in gmsh.model.getBoundary([(dim, t) for t in bodies.values()], oriented=False):
            box = gmsh.model.occ.getBoundingBox(dim - 1, side)
            for radius in (R_A, R_1, R_2, R_B):
                if box[3] == pytest.approx(radius, abs=1e-3) and box[3] - box[0] > 1e-6:
                    sides.setdefault(radius, []).append(side)
        names = {R_1: "s1", R_2: "s2", R_B: "cold"}
        for radius, name in names.items():
            gmsh.model.addPhysicalGroup(dim - 1, sides[radius], name=name)
        gmsh.option.setNumber("Mesh.MeshSizeMin", size)
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.model.mesh.generate(dim)

    return build


def _facing(settings: str = "{}", *, ambient: str = "", fixed: bool = True) -> dict[str, str]:
    lines = []
    for side, t, e in (("s1", T_1, E_1), ("s2", T_2, E_2)):
        if fixed:
            lines.append(f"{{type: temperature, boundaries: {side}, temperature: {t} K}}")
        lines.append(f"{{type: surface_to_surface, boundaries: {side}, emissivity: {e}{ambient}}}")
    conditions = "\n".join(f"      - {line}" for line in lines)
    return {"settings": settings, "conditions": conditions, "sources": "", "more": ", cold"}


def _run(
    write_model: Write, shared_dir: Path, name: str, space: str, order: int, **parts: Any
) -> Any:
    values = {"k": 50.0, "degree": 2, **parts}
    text = MODEL.format(name=name, space=space, order=order, **values)
    report = run(write_model(name, text), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    return report


def _net(report: Any) -> dict[str, float]:
    found = report.result.boundary_quantities
    return {q.boundary: q.value for q in found if q.name == "net_radiation"}


def _enclosure(report: Any) -> dict[str, Any]:
    [entry] = report.manifest["engine"]["nonlocal"]
    return dict(entry)


def _between_shells(area_1: float, area_2: float) -> float:
    return SIGMA * area_1 * (T_1**4 - T_2**4) / (1 / E_1 + (area_1 / area_2) * (1 / E_2 - 1))


CASES = {
    "2d": ((0.4, 0.2), 2 * math.pi, 1, 5e-5, 3.0),
    "2d_axisymmetric": ((0.4, 0.2), 4 * math.pi, 2, 1e-4, 3.0),
    "3d": ((0.5,), 4 * math.pi, 2, 5e-3, None),
}


@pytest.mark.parametrize("space", list(CASES))
def test_concentric_shells(space: str, write_model: Write, shared_dir: Path) -> None:
    sizes, unit, power, tolerance, rate = CASES[space]
    exact = _between_shells(unit * R_1**power, unit * R_2**power)
    errors: dict[int, list[float]] = {1: [], 2: []}
    for order, found in errors.items():
        for n, size in enumerate(sizes):
            name = f"shells{order}{n}"
            _write_mesh(shared_dir / f"{name}.msh", _shells(space, size), order)
            report = _run(write_model, shared_dir, name, space, order, **_facing())
            net = _net(report)
            assert abs(net["s1"] + net["s2"]) < 1e-9 * exact  # a closed enclosure conserves energy
            factors = _enclosure(report)["view_factors"]
            assert factors.get("curved", False) is (order == 2)
            assert factors["occluded"]
            assert factors["reciprocity_correction"] < 1e-12
            found.append(abs(net["s1"] / exact - 1.0))
    assert errors[2][-1] < tolerance, errors
    assert errors[1][-1] > 10 * errors[2][-1], errors
    if rate is not None:
        assert math.log2(errors[2][0] / errors[2][1]) > rate, errors
        assert math.log2(errors[1][0] / errors[1][1]) < 2.5, errors


def _tubes(cells: int) -> Callable[[Any], None]:
    """Two coaxial tubes of 1 m, of hexahedra: quarters of an annulus extruded."""

    def build(gmsh: Any) -> None:
        geo = gmsh.model.geo
        sides: dict[str, list[int]] = {}
        for name, low, high, side in (("inner", R_A, R_1, "s1"), ("outer", R_2, R_B, "s2")):
            centre = geo.addPoint(0, 0, 0)
            turns = [(1, 0), (0, 1), (-1, 0), (0, -1)]
            ring = [[geo.addPoint(r * x, r * y, 0) for x, y in turns] for r in (low, high)]
            arcs = [
                [geo.addCircleArc(p[i], centre, p[(i + 1) % 4]) for i in range(4)] for p in ring
            ]
            spokes = [geo.addLine(ring[0][i], ring[1][i]) for i in range(4)]
            volumes = []
            for i in range(4):
                loop = [arcs[0][i], spokes[(i + 1) % 4], -arcs[1][i], -spokes[i]]
                face = geo.addPlaneSurface([geo.addCurveLoop(loop)])
                for curve in (arcs[0][i], arcs[1][i]):
                    geo.mesh.setTransfiniteCurve(curve, cells + 1)
                for curve in (spokes[i], spokes[(i + 1) % 4]):
                    geo.mesh.setTransfiniteCurve(curve, 2)
                geo.mesh.setTransfiniteSurface(face)
                geo.mesh.setRecombine(2, face)
                made = geo.extrude([(2, face)], 0, 0, 1.0, numElements=[2], recombine=True)
                volumes.append(made[1][1])
                sides.setdefault(side, []).append(made[2 if side == "s2" else 4][1])
            geo.synchronize()
            gmsh.model.addPhysicalGroup(3, volumes, name=name)
        for side, tags in sides.items():
            gmsh.model.addPhysicalGroup(2, tags, name=side)
        gmsh.model.mesh.generate(3)

    return build


def test_coaxial_tubes_of_hexahedra(write_model: Write, shared_dir: Path) -> None:
    """The curved quadrilaterals of hexahedra, half the nodes of which come from the cell's map."""
    r, z = R_2 / R_1, 1.0 / R_1
    a, b = z * z + r * r - 1.0, z * z - r * r + 1.0
    root = math.sqrt((a + 2.0) ** 2 - (2.0 * r) ** 2)
    rest = root * math.acos(b / (r * a)) + b * math.asin(1.0 / r) - math.pi * a / 2.0
    exact = 1.0 - (math.acos(b / a) - rest / (2.0 * z)) / math.pi  # inner to outer
    errors = {}
    for order in (1, 2):
        name = f"tubes{order}"
        _write_mesh(shared_dir / f"{name}.msh", _tubes(3), order)
        parts = _facing(ambient=", ambient_temperature: 0 K") | {"more": ""}
        surface = _enclosure(_run(write_model, shared_dir, name, "3d", order, **parts))["surfaces"]
        errors[order] = abs(
            surface[0]["area"] * surface[0]["view_factors"]["s2"] / math.pi - exact
        )
    assert errors[2] < 1e-3, errors
    assert errors[1] > 5 * errors[2], errors


def test_heated_rod_in_a_cooled_shell(write_model: Write, shared_dir: Path) -> None:
    """Conduction and radiation, with the facets' irradiation in Newton's method."""
    source, k, cold = 2.0e4, 10.0, 300.0
    flow = source * math.pi * R_1**2  # W/m
    t2 = cold + flow * math.log(R_B / R_2) / (2 * math.pi * k)
    across = 1 / E_1 + (R_1 / R_2) * (1 / E_2 - 1)
    t1 = (t2**4 + flow * across / (SIGMA * 2 * math.pi * R_1)) ** 0.25
    centre = t1 + source * R_1**2 / (4 * k)
    errors = {}
    for order in (1, 2):
        name = f"rod{order}"
        _write_mesh(shared_dir / f"{name}.msh", _shells("2d", 0.2, solid=True), order)
        parts = _facing(fixed=False)
        parts["conditions"] += (
            "\n      - {type: temperature, boundaries: cold, temperature: 300 K}"
        )
        parts["sources"] = (
            "    sources:\n      - {type: heat_source, regions: inner, "
            f"power_density: {source} W/m^3}}\n"
        )
        report = _run(write_model, shared_dir, name, "2d", order, k=k, **parts)
        errors[order] = abs(report.result.fields[0].maximum - centre)
        assert report.result.info["newton_iterations"] <= 8
    assert errors[2] < 0.05, errors
    assert errors[1] > 10 * errors[2], errors
