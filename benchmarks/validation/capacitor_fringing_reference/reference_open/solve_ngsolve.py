"""Solve the disc capacitor with fringing field with NGSolve (open reference, ADR 0054).

The same axisymmetric problem as ``../model.yaml``, with NGSolve's own geometry (Netgen,
OpenCASCADE), mesh, elements and solver: nothing is read from the Omphys side. Weak form in
the (r, z) half-section, ``∫ 2 pi r eps0 eps_r grad(V).grad(v) dr dz = 0``, continuous
elements of high order on triangles. The electrode edges and the rims of the slab, where
the field is singular, are resolved by geometric refinement (``RefineHP``: each level
shrinks the elements at the marked points by 0.125), so energies converge fast.

Charges are the consistent ones (the bilinear form with an extension of 1 on the
electrode), as in Omphys. The reference's own mesh error is estimated from the runs of
lower order, fewer levels and a coarser mesh in ``results_ngsolve.json``::

    uv run --only-group reference-ngsolve python \
        benchmarks/validation/capacitor_fringing_reference/reference_open/solve_ngsolve.py
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import open_reference_tools as tools

HERE = Path(__file__).resolve().parent
EPS0 = 8.8541878188e-12  # F/m, CODATA 2022
EPS_SLAB = 4.0
VOLTAGE = 100.0  # V, top electrode
MM = 1e-3
# Half-section, mm: (r0, z0, r1, z1).
CAN = (0.0, 0.0, 40.0, 40.0)
BOTTOM = (0.0, 14.0, 10.0, 15.0)
SLAB = (0.0, 15.0, 12.0, 17.0)
TOP = (0.0, 17.0, 10.0, 18.0)
SINGULAR = (  # corners where the field is singular
    *((10.0, z) for z in (14.0, 15.0, 17.0, 18.0)),
    *((12.0, z) for z in (15.0, 17.0)),
)
# Points away from the singular corners, mm; the same names as the probes of ../model.yaml.
POINTS = {
    "slab_centre": (0.0, 16.0),
    "slab_mid": (6.0, 15.5),
    "slab_edge": (11.0, 16.0),
    "air_side": (15.0, 16.0),
    "air_above": (5.0, 25.0),
    "air_below": (5.0, 7.0),
    "air_far": (25.0, 20.0),
}
# name -> (order, levels of geometric refinement, mesh size in mm)
RUNS = {
    "p4_l3_h4": (4, 3, 4.0),
    "p6_l4_h4": (6, 4, 4.0),
    "p8_l5_h4": (8, 5, 4.0),
    "p8_l6_h2": (8, 6, 2.0),
    "p10_l7_h2": (10, 7, 2.0),
}
YARDSTICK = "p10_l7_h2"


def build_mesh(levels: int, max_size: float) -> Any:
    """Return the Netgen mesh of the dielectrics (mm), refined towards the corners."""
    from netgen.occ import Glue, MoveTo, OCCGeometry
    from ngsolve import Mesh

    def rectangle(box: tuple[float, float, float, float]) -> Any:
        r0, z0, r1, z1 = box
        return MoveTo(r0, z0).Rectangle(r1 - r0, z1 - z0).Face()

    def on_boundary(box: tuple[float, float, float, float], r: float, z: float) -> bool:
        r0, z0, r1, z1 = box
        inside = r0 - 1e-9 <= r <= r1 + 1e-9 and z0 - 1e-9 <= z <= z1 + 1e-9
        return inside and min(abs(r - r1), abs(z - z0), abs(z - z1)) < 1e-9

    slab = rectangle(SLAB)
    slab.faces.name = "slab"
    air = rectangle(CAN) - rectangle(BOTTOM) - rectangle(TOP) - slab
    air.faces.name = "air"
    shape = Glue([air, slab])
    for edge in shape.edges:  # named by the middle of each edge
        r, z = edge.center.x, edge.center.y
        edge.name = "axis" if abs(r) < 1e-9 else "slab_surface"
        for box, name in ((CAN, "can"), (BOTTOM, "bottom"), (TOP, "top")):
            if abs(r) > 1e-9 and on_boundary(box, r, z):
                edge.name = name
    marked = set()  # a vertex is listed once per edge that ends on it
    for vertex in shape.vertices:
        for corner in SINGULAR:
            if math.dist((vertex.p.x, vertex.p.y), corner) < 1e-9:
                vertex.hpref = 1
                marked.add(corner)
    if marked != set(SINGULAR):
        raise RuntimeError(f"corners not found: {set(SINGULAR) - marked}")
    mesh = Mesh(OCCGeometry(shape, dim=2).GenerateMesh(maxh=max_size))
    mesh.RefineHP(levels=levels, factor=0.125)
    return mesh


def solve(order: int, levels: int, max_size: float) -> dict[str, Any]:
    """Solve one configuration; every value in SI units."""
    import ngsolve as ng

    timer = tools.Timer()
    mesh = build_mesh(levels, max_size)
    space = ng.H1(mesh, order=order, dirichlet="top|bottom|can")
    # Mesh in mm: r dr dz gives mm^3 and grad.grad mm^-2, so one factor of 1e-3 is left.
    weight = 2 * math.pi * ng.x * MM * EPS0 * mesh.MaterialCF({"slab": EPS_SLAB, "air": 1.0})
    u, v = space.TnT()
    form = ng.BilinearForm(space, symmetric=True)
    form += weight * ng.grad(u) * ng.grad(v) * ng.dx(bonus_intorder=2)
    form.Assemble()
    inverse = form.mat.Inverse(space.FreeDofs(), inverse="sparsecholesky")

    def unit(name: str) -> tuple[Any, Any]:
        """Solution with one electrode at 1 V, and its extension by zero dofs inside."""
        lift = ng.GridFunction(space)
        # Only the electrodes: Set on every edge would average in the zeros of the axis and
        # of the slab's surface at the unknowns they share with an electrode.
        conductors = mesh.Boundaries("top|bottom|can")
        lift.Set(mesh.BoundaryCF({name: 1.0}, default=0.0), definedon=conductors)
        field = ng.GridFunction(space)
        field.vec.data = lift.vec
        for _ in range(2):  # the second pass removes the factorisation's round-off
            residual = (-form.mat * field.vec).Evaluate()
            field.vec.data += inverse * residual
        return field, lift

    fields = {name: unit(name) for name in ("top", "bottom")}

    def charge(name: str, field: Any) -> float:
        return float(ng.InnerProduct((form.mat * field.vec).Evaluate(), fields[name][1].vec))

    c = {f"C_{i}_{j}": charge(i, fields[j][0]) for i in fields for j in fields}
    c11, c12, c22 = c["C_top_top"], c["C_top_bottom"], c["C_bottom_bottom"]
    potential = ng.GridFunction(space)
    potential.vec.data = VOLTAGE * fields["top"][0].vec
    gradient = ng.grad(potential)
    energy = {
        where: float(
            ng.Integrate(
                0.5 * weight * gradient * gradient,
                mesh,
                order=2 * order + 2,
                definedon=mesh.Materials(where),
            )
        )
        for where in ("slab", "air")
    }
    points: dict[str, float] = {}
    strengths: dict[str, float] = {}
    for name, (r, z) in POINTS.items():
        here = mesh(r, z)
        points[name] = float(potential(here))
        strengths[name] = float(ng.Norm(gradient)(here)) / MM
    return {
        "order": order,
        "levels": levels,
        "max_size_mm": max_size,
        "elements": mesh.ne,
        "unknowns": int(space.ndof),
        "elapsed_s": timer.elapsed(),
        "capacitance": {**c, "C_two_terminal": (c11 * c22 - c12**2) / (c11 + c22 + 2 * c12)},
        "charge": {"top": VOLTAGE * c11, "bottom": VOLTAGE * c12},
        "energy": {**energy, "total": sum(energy.values())},
        "potential": points,
        "field": strengths,
    }


def main() -> None:
    """Run every configuration and write ``results_ngsolve.json``."""
    runs = {}
    for name, configuration in RUNS.items():
        runs[name] = solve(*configuration)
        summary = {k: runs[name][k] for k in ("elements", "unknowns", "elapsed_s")}
        print(name, summary, runs[name]["capacitance"], flush=True)
    data = {
        "code": "NGSolve",
        "versions": tools.versions(tools.NGSOLVE_STACK),
        "yardstick": YARDSTICK,
        "runs": runs,
    }
    tools.write_json(HERE / "results_ngsolve.json", data)


if __name__ == "__main__":
    main()
