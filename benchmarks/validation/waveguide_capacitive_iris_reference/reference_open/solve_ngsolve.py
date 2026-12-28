r"""Solve the iris across the width of a WR-90 guide in 3D with NGSolve (ADR 0054).

Nothing is read from the Omphys side: Netgen's mesh of the plan (x, z), refined geometrically at
the two edges of the slot (``RefineHP``) and extruded over half the width, one element; the middle
of the guide is a magnetic wall by symmetry. H(curl) elements of order 3 to 5, complex with losses.

The ports are not those of ``omphys-rf``, which gives the whole tangential field the impedance of
TE10. Here the field on a port is expanded in TE_1n and TM_1n, each with its own admittance Y
(times :math:`j \omega \mu_0`): with the port left as a magnetic wall, the matrix K of
``curl curl - k0^2 eps`` gives :math:`Z = B^T K^{-1} B` for the projections B on the modes, and
the amplitudes are

.. math:: (I + Z Y) a = 2 Y_1 Z u, \qquad S_{11} = a_{1,1} - 1, \quad S_{21} = a_{2,1}

for a wave of unit amplitude in port 1. Time factor ``exp(+j omega t)``, S at the ports.
``absorbed`` is the power lost in the slot over the incident one, integrated from the field::

    uv run --only-group reference-ngsolve python \
        benchmarks/validation/waveguide_capacitive_iris_reference/reference_open/solve_ngsolve.py
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_reference_tools as tools
import problem

HERE = Path(__file__).resolve().parent
MM = 1e3
WIDTH, HEIGHT = problem.WIDTH * MM, problem.HEIGHT * MM
SLOT, WALL, DISTANCE = problem.SLOT * MM, problem.WALL * MM, problem.DISTANCE * MM
ORDERS_OVER_HEIGHT = 5  # n = 0 to 4 in the modes of the ports
# name -> (order, levels of geometric refinement, mesh size in mm)
RUNS = {"p3_l2_h8": (3, 2, 8.0), "p4_l3_h8": (4, 3, 8.0), "p5_l4_h8": (5, 4, 8.0)}


def build_mesh(levels: int, max_size: float, slot: float = SLOT) -> Any:
    """Return the mesh (mm), one element over half the width; no wall if ``slot`` is HEIGHT."""
    from netgen.meshing import Element2D, Element3D, FaceDescriptor, MeshPoint, Pnt
    from netgen.meshing import Mesh as NetgenMesh
    from netgen.occ import Glue, MoveTo, OCCGeometry
    from ngsolve import BND, VOL, Mesh

    x1, x2, x3 = DISTANCE, DISTANCE + WALL, 2 * DISTANCE + WALL
    parts = [
        MoveTo(0, 0).Rectangle(x1, HEIGHT).Face(),
        MoveTo(x1, 0).Rectangle(x2 - x1, slot).Face(),
        MoveTo(x2, 0).Rectangle(x3 - x2, HEIGHT).Face(),
    ]
    for part, name in zip(parts, ("air", "slot", "air"), strict=True):
        part.faces.name = name
    plan = Glue(parts)
    for edge in plan.edges:
        x, z = edge.center.x, edge.center.y
        edge.name = "metal"
        if min(abs(x), abs(x - x3)) < 1e-9:
            edge.name = "port1" if x < 1 else "port2"
        elif min(abs(x - x1), abs(x - x2)) < 1e-9 and z < slot:
            edge.name = "opening"
    if slot < HEIGHT:
        corners = [
            v
            for v in plan.vertices
            if min(abs(v.p.x - x1), abs(v.p.x - x2)) < 1e-9 and abs(v.p.y - slot) < 1e-9
        ]
        if len({round(v.p.x, 6) for v in corners}) != 2:
            raise RuntimeError("the two corners of the slot were not found")
        for vertex in corners:
            vertex.hpref = 1
    flat = Mesh(OCCGeometry(plan, dim=2).GenerateMesh(maxh=max_size))
    if levels and slot < HEIGHT:
        flat.RefineHP(levels=levels, factor=0.15)

    solid = NetgenMesh(dim=3)
    solid.SetMaterial(1, "air")
    solid.SetMaterial(2, "slot")
    layers = [
        [solid.Add(MeshPoint(Pnt(v.point[0], y, v.point[1]))) for v in flat.vertices]
        for y in (0.0, WIDTH / 2)
    ]
    index = {}
    for number, name in enumerate(("port1", "port2", "metal", "middle"), start=1):
        index[name] = solid.Add(FaceDescriptor(surfnr=number, domin=1, domout=0, bc=number))
        solid.SetBCName(number - 1, name)
    for element in flat.Elements(VOL):
        nodes = [v.nr for v in element.vertices]
        a, b, c = (flat.vertices[n].point for n in nodes[:3])
        # y points into the plan (x, z), so the order is the opposite of that of a plan (x, y)
        if (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]) > 0:
            nodes.reverse()
        near, far = ([layer[n] for n in nodes] for layer in layers)
        solid.Add(Element3D(1 if element.mat == "air" else 2, near + far))
        solid.Add(Element2D(index["metal"], near[::-1]))
        solid.Add(Element2D(index["middle"], far))
    for element in flat.Elements(BND):
        if element.mat in index:
            a, b = (v.nr for v in element.vertices)
            sides = [layers[0][a], layers[0][b], layers[1][b], layers[1][a]]
            solid.Add(Element2D(index[element.mat], sides))
    return Mesh(solid)


def port_modes() -> list[tuple[str, float, Any, Any]]:
    """Return kind, wavenumber over the height, and the y and z fields of each mode.

    Of unit norm on half the section.
    """
    import ngsolve as ng

    ky = math.pi / WIDTH
    found = []
    for kind in ("te", "tm"):
        for n in range(0 if kind == "te" else 1, ORDERS_OVER_HEIGHT):
            kz = n * math.pi / HEIGHT
            norm = math.sqrt((8 if n else 4) / (WIDTH * HEIGHT)) / math.hypot(ky, kz)
            along, up = (-kz, ky) if kind == "te" else (ky, kz)
            field_y = norm * along * ng.cos(ky * ng.y) * ng.sin(kz * ng.z)
            field_z = norm * up * ng.sin(ky * ng.y) * ng.cos(kz * ng.z)
            found.append((kind, kz, field_y, field_z))
    return found


def solve(
    order: int,
    levels: int,
    max_size: float,
    frequencies: tuple[float, ...] = problem.FREQUENCIES,
    slot: float = SLOT,
    cases: dict[str, complex] = problem.CASES,
) -> dict[str, Any]:
    """Solve one configuration for every case and frequency."""
    import ngsolve as ng
    import numpy as np

    timer = tools.Timer()
    mesh = build_mesh(levels, max_size, slot)
    modes = port_modes()
    found: dict[str, Any] = {}
    worst, unknowns = 0.0, 0
    for case, permittivity in cases.items():
        lossy = permittivity.imag != 0
        epsilon = permittivity if lossy else permittivity.real
        space = ng.HCurl(mesh, order=order, dirichlet="metal", complex=lossy)
        unknowns = int(space.ndof)
        u, v = space.TnT()
        curls = ng.BilinearForm(space, symmetric=True)
        curls += ng.curl(u) * ng.curl(v) * ng.dx
        curls.Assemble()
        mass = ng.BilinearForm(space, symmetric=True)
        mass += mesh.MaterialCF({"air": 1, "slot": epsilon}) * u * v * ng.dx
        mass.Assemble()
        loads = []
        for port in ("port1", "port2"):
            for _, _, field_y, field_z in modes:
                load = ng.LinearForm(space)
                tangential = v.Trace()
                load += (field_y * tangential[1] + field_z * tangential[2]) * ng.ds(
                    port, bonus_intorder=8
                )
                load.Assemble()
                loads.append(load.vec)
        free = ng.Projector(space.FreeDofs(), True)
        matrix = curls.mat.CreateMatrix()
        found[case] = {}
        for f in frequencies:
            k0 = problem.wavenumber(f) / MM
            matrix.AsVector().data = curls.mat.AsVector() - k0**2 * mass.mat.AsVector()
            inverse = matrix.Inverse(space.FreeDofs(), inverse="sparsecholesky")
            z = np.empty((len(loads), len(loads)), dtype=complex)
            fields = []
            for j, load in enumerate(loads):
                field = (inverse * load).Evaluate()
                for _ in range(2):  # refinement: the factors are not pivoted
                    field.data += inverse * (free * (load - matrix * field)).Evaluate()
                rest = (free * (load - matrix * field)).Evaluate()
                worst = max(worst, ng.Norm(rest) / ng.Norm((free * load).Evaluate()))
                fields.append(field)
                for i, other in enumerate(loads):
                    z[i, j] = (
                        ng.InnerProduct(field, other, conjugate=False)
                        if lossy
                        else ng.InnerProduct(field, other)
                    )
            gammas = [
                np.sqrt(complex((math.pi / WIDTH) ** 2 + kz**2 - k0**2)) for _, kz, *_ in modes
            ]
            admittance = np.array(
                [
                    g if kind == "te" else -(k0**2) / g
                    for (kind, *_), g in zip(modes, gammas, strict=True)
                ]
                * 2
            )
            a = np.linalg.solve(np.eye(len(loads)) + z * admittance, 2 * admittance[0] * z[:, 0])
            s11, s21 = complex(a[0] - 1), complex(a[len(modes)])
            point: dict[str, Any] = {"s11": [s11.real, s11.imag], "s21": [s21.real, s21.imag]}
            if lossy:
                drive = -admittance * a
                drive[0] += 2 * admittance[0]
                total = ng.GridFunction(space)
                total.vec[:] = 0
                for weight, field in zip(drive, fields, strict=True):
                    total.vec.data += complex(weight) * field
                inside = ng.Integrate(
                    ng.InnerProduct(total, total),
                    mesh,
                    order=2 * order + 2,
                    definedon=mesh.Materials("slot"),
                )
                beta = admittance[0].imag
                point["absorbed"] = -(k0**2) * permittivity.imag * complex(inside).real / beta
            found[case][f"{f / 1e9:g}"] = point
    return {
        "order": order,
        "levels": levels,
        "max_size_mm": max_size,
        "elements": mesh.ne,
        "unknowns": unknowns,
        "elapsed_s": timer.elapsed(),
        "residual": worst,
        "s": found,
    }


def main() -> None:
    """Run every configuration and write ``results_ngsolve.json``."""
    runs = {}
    for name, configuration in RUNS.items():
        runs[name] = solve(*configuration)
        print(name, runs[name], flush=True)
    data = {
        "code": "NGSolve",
        "versions": tools.versions(tools.NGSOLVE_STACK),
        "yardstick": "p5_l4_h8",
        "runs": runs,
    }
    tools.write_json(HERE / "results_ngsolve.json", data)


if __name__ == "__main__":
    main()
