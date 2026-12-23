"""Solve the plate with a hole with NGSolve (open reference, ADR 0054).

The same problem as ``../model.yaml`` (a quarter of the plate, pulled by a prescribed
displacement), plane stress and plane strain, with NGSolve's own geometry (Netgen,
OpenCASCADE), mesh, elements and solver: nothing is read from the Omphys side. The solution
has no singular point (rollers on right angles, a free smooth hole), so curved elements of
high order converge very fast; the reference's own mesh error is estimated from the runs of
lower order and coarser mesh. The reaction is the consistent one (the bilinear form with an
extension of 1 on the pulled edge), as in Omphys.

A second family (``polygon_<n>``) replaces the quarter circle by ``n`` equal chords: Omphys's
cells are straight (``geometric_order: 1``), so its hole is a polygon too, and these runs
measure how much of its difference from the circle is geometry::

    uv run --only-group reference-ngsolve python \
        benchmarks/validation/plate_hole_reference/reference_open/solve_ngsolve.py
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import open_reference_tools as tools

HERE = Path(__file__).resolve().parent
MM = 1e-3
WIDTH, HEIGHT, RADIUS = 50.0, 30.0, 10.0  # mm
PULL = 0.02  # mm, displacement of the edge x = 50 mm
YOUNG, POISSON = 70e9, 0.33
# The same names and positions (mm) as the probes of ../model.yaml.
POINTS = {
    "hole_top": (0.0, 10.0),
    "hole_side": (10.0, 0.0),
    "ligament": (0.0, 20.0),
    "near_hole": (9.0, 9.0),
    "middle": (25.0, 15.0),
    "free_corner": (50.0, 30.0),
}
MODES = ("plane_stress", "plane_strain")
# name -> (order, mesh size in mm)
RUNS = {"p3_h5": (3, 5.0), "p5_h5": (5, 5.0), "p7_h5": (7, 5.0), "p8_h2.5": (8, 2.5)}
RUNS["p10_h2.5"] = (10, 2.5)
YARDSTICK = "p10_h2.5"
POLYGONS = (16, 32, 63)  # chords of the quarter circle in the Omphys meshes of 1, 0.5, 0.25 mm


def build_mesh(max_size: float, curve: int, chords: int | None) -> Any:
    """Return the Netgen mesh (mm); a polygonal hole when ``chords`` is given."""
    from netgen.occ import Circle, MoveTo, OCCGeometry
    from ngsolve import Mesh

    sheet = MoveTo(0, 0).Rectangle(WIDTH, HEIGHT).Face()
    if chords is None:
        plate = sheet - Circle((0, 0), RADIUS).Face()
    else:
        corners = [
            (
                RADIUS * math.cos(0.5 * math.pi * k / chords),
                RADIUS * math.sin(0.5 * math.pi * k / chords),
            )
            for k in range(chords + 1)
        ]
        path = MoveTo(0, 0)
        for corner in corners:
            path = path.LineTo(*corner)
        plate = sheet - path.Close().Face()
    for edge in plate.edges:
        x, y = edge.center.x, edge.center.y
        if abs(x) < 1e-9:
            edge.name = "symmetry_x"
        elif abs(y) < 1e-9:
            edge.name = "symmetry_y"
        elif abs(x - WIDTH) < 1e-9:
            edge.name = "pulled"
        elif abs(y - HEIGHT) < 1e-9:
            edge.name = "free"
        else:
            edge.name = "hole"
    mesh = Mesh(OCCGeometry(plate, dim=2).GenerateMesh(maxh=max_size))
    if chords is None:
        mesh.Curve(curve)
    return mesh


def solve(
    order: int, max_size: float, mode: str = "plane_stress", chords: int | None = None
) -> dict[str, Any]:
    """Solve one configuration; every value in SI units (per metre of depth)."""
    import ngsolve as ng

    timer = tools.Timer()
    mesh = build_mesh(max_size, order, chords)
    space = ng.VectorH1(mesh, order=order, dirichletx="symmetry_x|pulled", dirichlety="symmetry_y")
    mu = YOUNG / (2 * (1 + POISSON))
    lam = YOUNG * POISSON / ((1 + POISSON) * (1 - 2 * POISSON))
    if mode == "plane_stress":
        lam = 2 * lam * mu / (lam + 2 * mu)

    def strain(w: Any) -> Any:
        return ng.Sym(ng.Grad(w))

    def stress(w: Any) -> Any:
        return lam * ng.Trace(strain(w)) * ng.Id(2) + 2 * mu * strain(w)

    # Displacements in mm on a mesh in mm: strains have no unit, forces come out in Pa mm.
    u, v = space.TnT()
    form = ng.BilinearForm(space, symmetric=True)
    form += ng.InnerProduct(stress(u), strain(v)) * ng.dx
    form.Assemble()
    lift = ng.GridFunction(space)
    # Only the pulled edge: Set on every edge would average values at shared unknowns.
    lift.Set(ng.CF((1.0, 0.0)), definedon=mesh.Boundaries("pulled"))
    solution = ng.GridFunction(space)
    solution.vec.data = PULL * lift.vec
    inverse = form.mat.Inverse(space.FreeDofs(), inverse="sparsecholesky")
    for _ in range(2):  # the second pass removes the factorisation's round-off
        residual = (-form.mat * solution.vec).Evaluate()
        solution.vec.data += inverse * residual
    reaction = float(ng.InnerProduct((form.mat * solution.vec).Evaluate(), lift.vec)) * MM
    sigma = stress(solution)
    sxx, syy, sxy = sigma[0, 0], sigma[1, 1], sigma[0, 1]
    szz = POISSON * (sxx + syy) if mode == "plane_strain" else ng.CF(0.0)
    mises = ng.sqrt(0.5 * ((sxx - syy) ** 2 + (syy - szz) ** 2 + (szz - sxx) ** 2) + 3 * sxy**2)
    density = 0.5 * ng.InnerProduct(sigma, strain(solution))
    energy = float(ng.Integrate(density, mesh, order=2 * order + 2)) * MM**2
    displacement: dict[str, float] = {}
    stresses: dict[str, float] = {}
    for name, (x, y) in POINTS.items():
        here = mesh(x, y)
        displacement[f"{name}_x"], displacement[f"{name}_y"] = (
            float(value) * MM for value in solution(here)
        )
        stresses[name] = float(mises(here))
    return {
        "order": order,
        "max_size_mm": max_size,
        "chords": chords,
        "elements": mesh.ne,
        "unknowns": int(space.ndof),
        "elapsed_s": timer.elapsed(),
        "reaction": {"pulled_x": reaction},
        "energy": {"plate": energy},
        "displacement": displacement,
        "von_mises": stresses,
    }


def main() -> None:
    """Run every configuration and write ``results_ngsolve.json``."""
    runs: dict[str, dict[str, Any]] = {mode: {} for mode in MODES}
    for mode in MODES:
        for name, (order, max_size) in RUNS.items():
            runs[mode][name] = solve(order, max_size, mode)
        for chords in POLYGONS:
            runs[mode][f"polygon_{chords}"] = solve(6, 2.5, mode, chords)
        for name, run in runs[mode].items():
            summary = {k: run[k] for k in ("elements", "unknowns", "elapsed_s")}
            print(mode, name, summary, run["reaction"], run["von_mises"]["hole_top"], flush=True)
    data = {
        "code": "NGSolve",
        "versions": tools.versions(tools.NGSOLVE_STACK),
        "yardstick": YARDSTICK,
        "runs": runs,
    }
    tools.write_json(HERE / "results_ngsolve.json", data)


if __name__ == "__main__":
    main()
