"""Solve the thermal stress cases with NGSolve (open reference, ADR 0054).

The problems and the numbers are those of ``../problem.py``; the geometry (Open CASCADE), the
mesh (Netgen), the weak forms and the solvers are NGSolve's or written here. Nothing else is
shared with the Omphys side:

- heat: the unknown is the temperature in degC; the conductivity of the last solution is used in
  a linear problem, solved again until nothing changes (Omphys: Newton's method, in kelvin);
- solid: the displacement that makes the elastic energy of ``strain - thermal strain`` least; the
  equations come from differentiating that energy. The stiffness and the thermal strain are
  functions of the temperature, at each integration point;
- order 3 to 8, with meshes that shrink geometrically towards the ends of the joint between the
  steels, where the stress has no limit.

Run with::

    uv run --only-group reference-ngsolve python \
        benchmarks/validation/thermal_stress_reference/reference_open/solve_ngsolve.py [CASE ...]
"""

from __future__ import annotations

import math
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import open_reference_tools as tools
import problem

HERE = Path(__file__).resolve().parent
MM = 1e-3
# case -> name -> (order, levels of refinement at the ends of the joint, mesh size in mm)
RUNS: dict[str, dict[str, tuple[int, int, float]]] = {
    "strip": {"p4_h4": (4, 0, 4.0), "p6_h4": (6, 4, 4.0), "p8_h2": (8, 6, 2.0)},
    "cylinder": {"p4_h2": (4, 0, 2.0), "p6_h2": (6, 0, 2.0), "p8_h2": (8, 0, 2.0)},
    "joint": {"p4_l3_h5": (4, 3, 5.0), "p6_l5_h5": (6, 5, 5.0), "p8_l6_h2.5": (8, 6, 2.5)},
    "pad": {"p2_l1_h6": (2, 1, 6.0), "p3_l2_h6": (3, 2, 6.0), "p4_l2_h5": (4, 2, 5.0)},
}
YARDSTICK = {"strip": "p8_h2", "cylinder": "p8_h2", "joint": "p8_l6_h2.5", "pad": "p4_l2_h5"}
POINTS = {
    "strip": problem.STRIP_POINTS,
    "cylinder": problem.CYLINDER_POINTS,
    "joint": problem.JOINT_POINTS,
    "pad": problem.PAD_POINTS,
}
AXES = {"strip": "xy", "cylinder": "rz", "joint": "rz", "pad": "xyz"}
# Edges or faces where each component of the displacement is zero.
HELD = {
    "strip": ("middle", "end"),
    "cylinder": ("", "bottom|top"),
    "joint": ("", "bottom"),
    "pad": ("symmetry_x", "symmetry_y", "rim"),
}


def _plane(low: tuple[float, float], size: tuple[float, float]) -> Any:
    from netgen.occ import MoveTo

    return MoveTo(*low).Rectangle(*size).Face()


def _box(low: tuple[float, ...], size: tuple[float, ...]) -> Any:
    from netgen.occ import Box, Pnt

    return Box(Pnt(*low), Pnt(*(a + b for a, b in zip(low, size, strict=True))))


def _named(parts: list[Any], names: Callable[[tuple[float, ...]], str], *, solid: bool) -> Any:
    """Glue ``parts`` and name their edges (or faces) by their middle."""
    from netgen.occ import Glue

    shape = Glue(parts)
    for side in shape.faces if solid else shape.edges:
        middle = side.center
        side.name = names((middle.x, middle.y, middle.z)) or "free"
    return shape


def build_mesh(case: str, levels: int, max_size: float) -> Any:
    """Return the Netgen mesh (mm), refined towards the ends of the joint between the steels."""
    from netgen.occ import OCCGeometry
    from ngsolve import Mesh

    def near(a: float, b: float) -> bool:
        return abs(a - b) < 1e-9

    singular: tuple[tuple[float, float], ...] = ()
    if case == "strip":
        length, split = problem.STRIP_LENGTH, problem.STRIP_CARBON
        total = split + problem.STRIP_STAINLESS
        carbon = _plane((0, 0), (length, split))
        stainless = _plane((0, split), (length, total - split))
        singular = ((length, split),)

        def names(p: tuple[float, ...]) -> str:
            sides = (p[1], 0.0, "cool"), (p[1], total, "hot"), (p[0], 0.0, "middle")
            return next((n for v, w, n in (*sides, (p[0], length, "end")) if near(v, w)), "")

    elif case == "cylinder":
        a, c, b = problem.CYLINDER_RADII
        height = problem.CYLINDER_HEIGHT
        carbon = _plane((c, 0), (b - c, height))
        stainless = _plane((a, 0), (c - a, height))

        def names(p: tuple[float, ...]) -> str:
            sides = (p[0], a, "hot"), (p[0], b, "cool"), (p[1], 0.0, "bottom")
            return next((n for v, w, n in (*sides, (p[1], height, "top")) if near(v, w)), "")

    elif case == "joint":
        a, b, half = problem.PIPE_BORE, problem.PIPE_OUTSIDE, problem.PIPE_HALF
        carbon = _plane((a, -half), (b - a, half))
        stainless = _plane((a, 0), (b - a, half))
        singular = ((a, 0.0), (b, 0.0))

        def names(p: tuple[float, ...]) -> str:
            sides = (p[0], a, "hot"), (p[0], b, "cool"), (p[1], -half, "bottom")
            return next((n for v, w, n in sides if near(v, w)), "")

    else:
        plate, thick = problem.PLATE, problem.PLATE_THICKNESS
        pad, top = problem.PAD, problem.PLATE_THICKNESS + problem.PAD_THICKNESS
        carbon = _box((0, 0, 0), (plate, plate, thick))
        stainless = _box((0, 0, thick), (pad, pad, top - thick))

        def names(p: tuple[float, ...]) -> str:
            sides = (p[2], 0.0, "cool"), (p[2], top, "hot"), (p[0], 0.0, "symmetry_x")
            more = (p[1], 0.0, "symmetry_y"), (p[0], plate, "rim"), (p[1], plate, "rim")
            return next((n for v, w, n in (*sides, *more) if near(v, w)), "")

    if case == "pad":
        carbon.solids.name, stainless.solids.name = "carbon", "stainless"
        shape = _named([carbon, stainless], names, solid=True)
        for edge in shape.edges:  # the border of the joint inside the quarter
            x, y, z = edge.center.x, edge.center.y, edge.center.z
            if near(z, thick) and (
                (near(x, pad) and near(y, pad / 2)) or (near(y, pad) and near(x, pad / 2))
            ):
                edge.hpref = 1
        mesh = Mesh(OCCGeometry(shape).GenerateMesh(maxh=max_size))
    else:
        carbon.faces.name, stainless.faces.name = "carbon", "stainless"
        shape = _named([carbon, stainless], names, solid=False)
        for vertex in shape.vertices:
            if any(math.dist((vertex.p.x, vertex.p.y), at) < 1e-9 for at in singular):
                vertex.hpref = 1
        mesh = Mesh(OCCGeometry(shape, dim=2).GenerateMesh(maxh=max_size))
    if levels:
        mesh.RefineHP(levels=levels, factor=0.15)
    return mesh


def solve(order: int, levels: int, max_size: float, case: str) -> dict[str, Any]:
    """Solve one configuration; temperatures in degC, every other value in SI units."""
    import ngsolve as ng

    timer = tools.Timer()
    mesh = build_mesh(case, levels, max_size)
    ring = case in ("cylinder", "joint")
    around = 2 * math.pi * ng.x if ring else ng.CF(1.0)  # mm
    fixed = case in ("strip", "cylinder")  # given temperatures; otherwise two fluids

    def by_steel(value: Callable[[problem.Steel], Any]) -> Any:
        return mesh.MaterialCF({name: value(steel) for name, steel in problem.STEELS.items()})

    def line(pair: Callable[[problem.Steel], tuple[float, float]], theta: Any) -> Any:
        return by_steel(lambda s: pair(s)[0]) + by_steel(lambda s: pair(s)[1]) * theta

    # Heat, per metre of depth in the strip: k in W/(mm K), h in W/(mm^2 K).
    heat = ng.H1(mesh, order=order, dirichlet="hot|cool" if fixed else "")
    t, s = heat.TnT()
    theta = ng.GridFunction(heat)
    if fixed:
        given = mesh.BoundaryCF({"hot": problem.HOT, "cool": problem.COOL}, default=0.0)
        theta.Set(given, definedon=mesh.Boundaries("hot|cool"))
    else:
        theta.Set(ng.CF(0.5 * (problem.HOT + problem.COOL)))
    if case == "cylinder":
        conductivity = by_steel(lambda s: s.constants()[1])
    else:
        conductivity = line(lambda s: s.conductivity, theta)
    form = ng.BilinearForm(heat, symmetric=True)
    form += around * conductivity * MM * ng.grad(t) * ng.grad(s) * ng.dx(bonus_intorder=4)
    load = ng.LinearForm(heat)
    if not fixed:
        for side, h, fluid in (
            ("hot", problem.H_HOT, problem.HOT),
            ("cool", problem.H_COOL, problem.COOL),
        ):
            film = around * h * MM**2 * ng.ds(side, bonus_intorder=2)
            form += t * s * film
            load += fluid * s * film
    load.Assemble()
    change = ng.GridFunction(heat)
    for step in range(60):
        form.Assemble()
        inverse = form.mat.Inverse(heat.FreeDofs(), inverse="sparsecholesky")
        change.vec.data = inverse * (load.vec - form.mat * theta.vec).Evaluate()
        theta.vec.data += change.vec
        size = ng.Integrate(change * change, mesh) / ng.Integrate(theta * theta, mesh)
        if size < 1e-26:
            break
    else:
        raise RuntimeError(f"{case}: the temperature did not settle ({size:.1e})")

    # Solid: the least energy of (strain - thermal strain). Displacements in mm.
    free = {f"dirichlet{'xyz'[i]}": side for i, side in enumerate(HELD[case]) if side}
    space = ng.VectorH1(mesh, order=order, **free)
    nu = problem.POISSON
    if case == "cylinder":
        young = by_steel(lambda s: s.constants()[0])
        expansion = by_steel(lambda s: s.constants()[2])
    else:
        young = line(problem.Steel.young_at, theta)
        expansion = line(problem.Steel.expansion_at, theta)
    thermal = expansion * (theta - problem.STRESS_FREE)
    size = 2 if case == "strip" else 3

    def elastic(w: Any) -> Any:
        """Strain minus thermal strain; in a ring the third direction is the hoop."""
        gradient = ng.Grad(w)
        strain = 0.5 * (gradient + gradient.trans)
        if ring:
            strain = ng.CF(
                (strain[0, 0], strain[0, 1], 0, strain[1, 0], strain[1, 1], 0, 0, 0, w[0] / ng.x),
                dims=(3, 3),
            )
        return strain - thermal * ng.Id(size)

    # Of tr(e)^2 in the energy; in plane stress the strain across the sheet is eliminated.
    volume = nu / (1 - nu) if case == "strip" else nu / (1 - 2 * nu)

    def density(w: Any) -> Any:
        e = elastic(w)
        return 0.5 * young / (1 + nu) * (ng.InnerProduct(e, e) + volume * ng.Trace(e) ** 2)

    energy = ng.BilinearForm(space, symmetric=True)
    energy += ng.Variation(around * density(space.TrialFunction()) * ng.dx(bonus_intorder=6))
    moved = ng.GridFunction(space)
    energy.AssembleLinearization(moved.vec)
    inverse = energy.mat.Inverse(space.FreeDofs(), inverse="sparsecholesky")
    force = moved.vec.CreateVector()
    for _ in range(3):  # linear: the later passes only remove round-off
        energy.Apply(moved.vec, force)
        moved.vec.data -= inverse * force
    energy.Apply(moved.vec, force)
    e = elastic(moved)
    stress = young / (1 + nu) * (e + volume * ng.Trace(e) * ng.Id(size))
    shear = stress - ng.Trace(stress) / 3 * ng.Id(size)
    third = (ng.Trace(stress) / 3) ** 2 if case == "strip" else 0.0
    mises = ng.sqrt(1.5 * (ng.InnerProduct(shear, shear) + third))

    result: dict[str, Any] = {
        "order": order,
        "levels": levels,
        "max_size_mm": max_size,
        "elements": mesh.ne,
        "unknowns": int(heat.ndof + space.ndof),
        "temperature": {},
        "displacement": {},
        "von_mises": {},
    }
    for name, at in POINTS[case].items():
        here = mesh(*at)
        result["temperature"][name] = float(theta(here))
        result["von_mises"][name] = float(mises(here))
        for axis, value in zip(AXES[case], moved(here), strict=True):
            result["displacement"][f"{name}_{axis}"] = float(value) * MM
    if ring:
        lift = ng.GridFunction(space)
        lift.Set(ng.CF((0.0, 1.0)), definedon=mesh.Boundaries("bottom"))
        reaction = float(ng.InnerProduct(force, lift.vec)) * MM**2
        result["reaction_z"] = reaction
        result["mean_hoop"] = {}
        for name in problem.STEELS:
            where = {"definedon": mesh.Materials(name), "order": 2 * order + 4}
            volume_of = ng.Integrate(around, mesh, **where)
            result["mean_hoop"][name] = float(
                ng.Integrate(around * stress[2, 2], mesh, **where) / volume_of
            )
    result["elapsed_s"] = timer.elapsed()
    return result


def main(cases: list[str]) -> None:
    """Run the configurations of ``cases`` (default all) and write ``results_ngsolve.json``."""
    path = HERE / "results_ngsolve.json"
    runs = tools.read_json(path)["runs"] if path.is_file() else {}
    for case in cases or list(RUNS):
        runs[case] = {}
        for name, configuration in RUNS[case].items():
            run = runs[case][name] = solve(*configuration, case)
            print(case, name, {k: run[k] for k in ("elements", "unknowns", "elapsed_s")}, flush=True)
    data = {
        "code": "NGSolve",
        "versions": tools.versions(tools.NGSOLVE_STACK),
        "yardstick": YARDSTICK,
        "runs": {case: runs[case] for case in RUNS if case in runs},
    }
    tools.write_json(path, data)


if __name__ == "__main__":
    main(sys.argv[1:])
