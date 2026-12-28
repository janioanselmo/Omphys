r"""Solve the iris in a WR-90 guide with NGSolve (open reference, ADR 0054).

Nothing is read from the Omphys side: geometry in Open CASCADE, Netgen's mesh, NGSolve's own
H(curl) elements, of order 3 to 5, refined geometrically towards the four edges of the slot, where
the field is singular (``RefineHP`` on the plan, extruded over the height).

The ports are not those of ``omphys-rf``, which gives the whole tangential field the impedance of
TE10. Here the field on a port is expanded in modes TE_m0, each with its own constant
:math:`\gamma_m = \sqrt{(m \pi / a)^2 - k_0^2}`, so evanescent modes leave too. With the port left
as a magnetic wall, the real matrix K of ``curl curl - k0^2`` gives the impedance matrix
:math:`Z = B^T K^{-1} B` of the projections B on the modes, and the amplitudes follow from

.. math:: (I + Z \Gamma) a = 2 \gamma_1 Z u, \qquad S_{11} = a_{1,1} - 1, \quad S_{21} = a_{2,1}

for a wave of unit amplitude in port 1. Time factor ``exp(+j omega t)``, reference planes at the
faces of the ports. ``residual`` in the results is the largest relative residual of the solves::

    uv run --only-group reference-ngsolve python \
        benchmarks/validation/waveguide_iris_reference/reference_open/solve_ngsolve.py
"""

from __future__ import annotations

import cmath
import math
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import open_reference_tools as tools

HERE = Path(__file__).resolve().parent
LIGHT_SPEED = 299_792_458.0  # m/s
WIDTH, HEIGHT = 22.86, 10.16  # mm, WR-90
SLOT, WALL, DISTANCE = 12.0, 2.0, 15.0  # mm
FREQUENCIES = tuple(8.5e9 + 0.5e9 * i for i in range(8))  # Hz
PORT_MODES = 6  # TE_10 to TE_60 at each port
# name -> (order, levels of geometric refinement, mesh size in mm)
RUNS = {"p3_l2_h8": (3, 2, 8.0), "p4_l3_h8": (4, 3, 8.0), "p5_l4_h8": (5, 4, 8.0)}
YARDSTICK = "p5_l4_h8"


def build_mesh(levels: int, max_size: float, slot: float = SLOT) -> Any:
    """Return the mesh (mm): Netgen's of the plan, one element high; no wall if ``slot`` is WIDTH.

    The plan (x, y) is refined geometrically towards the four corners of the slot and extruded
    over the height, as triangles to prisms and quadrilaterals to hexahedra. The solution does not
    vary along the height, but nothing in the elements assumes it.
    """
    from netgen.meshing import Element2D, Element3D, FaceDescriptor, MeshPoint, Pnt
    from netgen.meshing import Mesh as NetgenMesh
    from netgen.occ import Glue, MoveTo, OCCGeometry
    from ngsolve import BND, VOL, Mesh

    x1, x2, x3 = DISTANCE, DISTANCE + WALL, 2 * DISTANCE + WALL
    low, high = (WIDTH - slot) / 2, (WIDTH + slot) / 2
    plan = Glue(
        [
            MoveTo(0, 0).Rectangle(x1, WIDTH).Face(),
            MoveTo(x1, low).Rectangle(x2 - x1, slot).Face(),
            MoveTo(x2, 0).Rectangle(x3 - x2, WIDTH).Face(),
        ]
    )
    for edge in plan.edges:
        x, y = edge.center.x, edge.center.y
        opening = min(abs(x - x1), abs(x - x2)) < 1e-9 and low < y < high
        edge.name = (
            "port1"
            if abs(x) < 1e-9
            else "port2"
            if abs(x - x3) < 1e-9
            else "opening"
            if opening
            else "metal"
        )
    if slot < WIDTH:
        corners = set()
        for vertex in plan.vertices:
            x, y = vertex.p.x, vertex.p.y
            if min(abs(x - x1), abs(x - x2)) < 1e-9 and min(abs(y - low), abs(y - high)) < 1e-9:
                vertex.hpref = 1
                corners.add((round(x, 6), round(y, 6)))
        if len(corners) != 4:
            raise RuntimeError(f"{len(corners)} corners of the slot found, not 4")
    flat = Mesh(OCCGeometry(plan, dim=2).GenerateMesh(maxh=max_size))
    if levels and slot < WIDTH:
        flat.RefineHP(levels=levels, factor=0.15)

    solid = NetgenMesh(dim=3)
    layers = [
        [solid.Add(MeshPoint(Pnt(*vertex.point, z))) for vertex in flat.vertices]
        for z in (0.0, HEIGHT)
    ]
    index = {}
    for number, name in enumerate(("port1", "port2", "metal"), start=1):
        index[name] = solid.Add(FaceDescriptor(surfnr=number, domin=1, domout=0, bc=number))
        solid.SetBCName(number - 1, name)
    for element in flat.Elements(VOL):
        nodes = [v.nr for v in element.vertices]
        a, b, c = (flat.vertices[n].point for n in nodes[:3])
        if (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]) < 0:
            nodes.reverse()
        bottom, top = ([layer[n] for n in nodes] for layer in layers)
        solid.Add(Element3D(1, bottom + top))
        solid.Add(Element2D(index["metal"], bottom[::-1]))
        solid.Add(Element2D(index["metal"], top))
    for element in flat.Elements(BND):
        if element.mat in index:
            a, b = (v.nr for v in element.vertices)
            sides = [layers[0][a], layers[0][b], layers[1][b], layers[1][a]]
            solid.Add(Element2D(index[element.mat], sides))
    return Mesh(solid)


def solve(
    order: int,
    levels: int,
    max_size: float,
    frequencies: tuple[float, ...] = FREQUENCIES,
    slot: float = SLOT,
) -> dict[str, Any]:
    """Solve one configuration at every frequency."""
    import ngsolve as ng
    import numpy as np

    timer = tools.Timer()
    mesh = build_mesh(levels, max_size, slot)
    space = ng.HCurl(mesh, order=order, dirichlet="metal")
    u, v = space.TnT()
    curls = ng.BilinearForm(space, symmetric=True)
    curls += ng.curl(u) * ng.curl(v) * ng.dx
    curls.Assemble()
    mass = ng.BilinearForm(space, symmetric=True)
    mass += u * v * ng.dx
    mass.Assemble()
    norm = math.sqrt(2 / (WIDTH * HEIGHT))
    loads = []
    for port in ("port1", "port2"):
        for m in range(1, PORT_MODES + 1):
            mode = norm * ng.sin(m * math.pi / WIDTH * ng.y)
            load = ng.LinearForm(space)
            load += mode * v.Trace()[2] * ng.ds(port, bonus_intorder=6)
            load.Assemble()
            loads.append(load.vec)
    free = ng.Projector(space.FreeDofs(), True)
    matrix = curls.mat.CreateMatrix()
    points, worst = {}, 0.0
    for f in frequencies:
        k0 = 2 * math.pi * f / LIGHT_SPEED * 1e-3  # rad/mm
        matrix.AsVector().data = curls.mat.AsVector() - k0**2 * mass.mat.AsVector()
        inverse = matrix.Inverse(space.FreeDofs(), inverse="sparsecholesky")
        z = np.empty((len(loads), len(loads)))
        for j, load in enumerate(loads):
            field = (inverse * load).Evaluate()
            for _ in range(3):  # refinement: the matrix is indefinite, its factors not pivoted
                rest = (free * (load - matrix * field)).Evaluate()
                field.data += inverse * rest
            rest = (free * (load - matrix * field)).Evaluate()
            worst = max(worst, ng.Norm(rest) / ng.Norm((free * load).Evaluate()))
            z[:, j] = [ng.InnerProduct(other, field) for other in loads]
        gamma = np.array(
            [cmath.sqrt((m * math.pi / WIDTH) ** 2 - k0**2) for m in range(1, PORT_MODES + 1)] * 2
        )
        a = np.linalg.solve(np.eye(len(loads)) + z * gamma, 2 * gamma[0] * z[:, 0])
        s11, s21 = complex(a[0] - 1), complex(a[PORT_MODES])
        points[f"{f / 1e9:g}"] = {"s11": [s11.real, s11.imag], "s21": [s21.real, s21.imag]}
    return {
        "order": order,
        "levels": levels,
        "max_size_mm": max_size,
        "elements": mesh.ne,
        "unknowns": int(space.ndof),
        "elapsed_s": timer.elapsed(),
        "residual": worst,
        "s": points,
    }


def main() -> None:
    """Run every configuration and write ``results_ngsolve.json``."""
    runs = {}
    for name, configuration in RUNS.items():
        runs[name] = solve(*configuration)
        print(name, {k: v for k, v in runs[name].items() if k != "s"}, flush=True)
    data = {
        "code": "NGSolve",
        "versions": tools.versions(tools.NGSOLVE_STACK),
        "yardstick": YARDSTICK,
        "runs": runs,
    }
    tools.write_json(HERE / "results_ngsolve.json", data)


if __name__ == "__main__":
    main()
