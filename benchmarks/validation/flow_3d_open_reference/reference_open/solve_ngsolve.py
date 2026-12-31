"""Solve the two 3D flows with NGSolve, independently of Omphys (ADR 0054).

Hexahedra graded towards the walls, velocity of order k and pressure of order k - 1 (Taylor and
Hood); the temperature is of order k and is solved together with the flow by Newton's
method. The cylinder is exact to order k: a mapping of a mesh with a square hole. The
forces come from the balance of the equations (the integrals of the stress over the surface are
kept as a check) and the heat flow from the slope of the temperature at the wall.
The numbers of the problem come from ``../flows.py``; the equations are written here. ::

    uv run --only-group reference-ngsolve python \
        benchmarks/validation/flow_3d_open_reference/reference_open/solve_ngsolve.py [RUN ...]
"""

from __future__ import annotations

import itertools
import math
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import netgen.meshing as nm
import ngsolve as ng
import numpy as np
from ngsolve.krylovspace import GMResSolver

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flows
import open_reference_tools as tools

RESULTS = Path(__file__).with_name("results_ngsolve.json")
# case -> run -> order, level of the grid
CASES: dict[str, dict[str, tuple[int, int]]] = {
    "duct": {"p3_l1": (3, 1), "p4_l1": (4, 1), "p5_l1": (5, 1)},
    **{case: {"p4_l1": (4, 1), "p5_l1": (5, 1), "p5_l2": (5, 2)} for case in flows.CUBE_RUNS},
}
# level -> the marks of the cube along x and z, and along y up to the plane of symmetry
CUBE_GRIDS = {
    1: ([0, 0.08, 0.25, 0.5, 0.75, 0.92, 1], [0, 0.12, 0.5]),
    2: ([0, 0.05, 0.15, 0.3, 0.5, 0.7, 0.85, 0.95, 1], [0, 0.08, 0.25, 0.5]),
}
YARDSTICK = {"duct": "p5_l1"} | dict.fromkeys(flows.CUBE_RUNS, "p5_l2")


Point = tuple[float, float]
Quad = tuple[Point, Point, Point, Point]


def grid(x: list[float], y: list[float]) -> list[Quad]:
    """Return the rectangles between the marks, their corners counter-clockwise."""
    return [
        ((a, c), (b, c), (b, d), (a, d))
        for a, b in itertools.pairwise(x)
        for c, d in itertools.pairwise(y)
    ]


def extrude(quads: list[Quad], z: list[float], name: Callable[[Point, float], str]) -> ng.Mesh:
    """Return the hexahedra over ``quads`` between the marks ``z``.

    ``name`` gives the name of a side from the middle of its face; every face is ordered so
    that its normal points out.
    """
    mesh = nm.Mesh(dim=3)
    points: dict[tuple[float, float, int], Any] = {}
    faces: dict[str, int] = {}

    def node(where: Point, layer: int) -> Any:
        key = (round(where[0], 9), round(where[1], 9), layer)
        if key not in points:
            points[key] = mesh.Add(nm.MeshPoint(nm.Pnt(*where, z[layer])))
        return points[key]

    def side(corners: list[tuple[Point, int]]) -> None:
        middle = [sum(c[0][i] for c in corners) / 4 for i in (0, 1)]
        label = name((middle[0], middle[1]), sum(z[c[1]] for c in corners) / 4)
        if label not in faces:
            n = len(faces) + 1
            faces[label] = mesh.Add(nm.FaceDescriptor(surfnr=n, domin=1, domout=0, bc=n))
        mesh.Add(nm.Element2D(faces[label], [node(*c) for c in corners]))

    edges: dict[frozenset[Any], tuple[Point, Point] | None] = {}
    for quad in quads:
        for a, b in zip(quad, (*quad[1:], quad[0]), strict=True):
            key = frozenset((node(a, 0), node(b, 0)))
            edges[key] = None if key in edges else (a, b)
    last = len(z) - 1
    for k in range(last):
        for quad in quads:
            mesh.Add(nm.Element3D(1, [node(p, k + n) for n in (0, 1) for p in quad]))
        for edge in edges.values():
            if edge is not None:  # of one quadrilateral only
                a, b = edge
                side([(a, k), (b, k), (b, k + 1), (a, k + 1)])
    for quad in quads:
        side([(p, 0) for p in reversed(quad)])
        side([(p, last) for p in quad])
    for n, label in enumerate(faces):
        mesh.SetBCName(n, label)
    return ng.Mesh(mesh)


def split(marks: list[float], level: int) -> list[float]:
    """Return the marks with each interval cut in ``level`` equal parts."""
    fine = [a + (b - a) * n / level for a, b in itertools.pairwise(marks) for n in range(level)]
    return [*fine, marks[-1]]


LEVEL = 1e-9
"""Factor of a term that sets the level of the pressure where no boundary gives it."""


def creeping(u: Any, p: Any, v: Any, q: Any, viscosity: float) -> Any:
    """Return the weak balances of momentum and mass, -p I + mu grad u the stress, no inertia."""
    friction = viscosity * ng.InnerProduct(ng.Grad(u), ng.Grad(v))
    return friction - p * ng.div(v) - q * ng.div(u) - LEVEL * p * q


def inertia(u: Any, v: Any, density: float) -> Any:
    """Return the weak inertia of a steady flow."""
    return density * ng.InnerProduct(ng.Grad(u) * u, v)


def newton(space: Any, solution: Any, residual: Any, symmetric: Any, steps: int = 25) -> int:
    """Solve ``residual(u, v) = 0`` from ``solution``; return the number of steps.

    Each linear system is solved by GMRES. The preconditioner is one factorisation of
    ``symmetric``, the equations without what the flow carries and without buoyancy.
    """
    trial, test = space.TnT()
    near = ng.BilinearForm(space, condense=True, symmetric=True)
    near += symmetric(trial, test)
    near.Assemble()
    free = space.FreeDofs(True)
    factors = near.mat.Inverse(free, inverse="sparsecholesky")
    print(f"    factorised {sum(free)} unknowns", flush=True)
    form = ng.BilinearForm(space, condense=True)
    form += residual(trial, test)
    change = solution.vec.CreateVector()
    defect = solution.vec.CreateVector()
    size = 0.0
    for step in range(1, steps + 1):
        form.AssembleLinearization(solution.vec)
        form.Apply(solution.vec, defect)
        defect.data += form.harmonic_extension_trans * defect
        krylov = GMResSolver(mat=form.mat, pre=factors, maxiter=600, tol=1e-5, printrates=False)
        change.data = krylov.Solve(rhs=defect)
        change.data += form.harmonic_extension * change
        change.data += form.inner_solve * defect
        solution.vec.data -= change
        size = change.Norm() / solution.vec.Norm()
        print(f"    Newton {step}: {krylov.iterations} iterations, change {size:.1e}", flush=True)
        if size < 1e-8:
            return step
    raise RuntimeError(f"Newton's method did not converge: last change {size:.1e}")


def rings(marks: list[float], parts: int) -> list[Quad]:
    """Return the block around the cylinder: squares of half side ``marks``, cut along rays.

    Each side of the squares has ``parts`` cells. ``curve`` moves the inner square to the circle.
    """
    cx, cy = flows.DUCT.centre
    steps = [-1 + 2 * n / parts for n in range(parts + 1)]
    turns = ((1, 0), (0, 1), (-1, 0), (0, -1))  # the four sides, counter-clockwise

    def corner(size: float, step: float, c: int, s: int) -> Point:
        return cx + size * (c - s * step), cy + size * (s + c * step)

    return [
        (corner(a, u, c, s), corner(b, u, c, s), corner(b, v, c, s), corner(a, v, c, s))
        for a, b in itertools.pairwise(marks)
        for c, s in turns
        for u, v in itertools.pairwise(steps)
    ]


def duct_side(where: Point, height: float) -> str:
    """Return the name of the side of the duct that holds a point."""
    d = flows.DUCT
    (x, y), (cx, cy) = where, d.centre
    if x < 1e-9:
        return "inlet"
    if x > d.length - 1e-9:
        return "outlet"
    if height > d.height / 2 - 1e-9:
        return "middle"
    if height < 1e-9 or y < 1e-9 or y > d.height - 1e-9:
        return "wall"
    assert max(abs(x - cx), abs(y - cy)) < 1.001 * d.radius
    return "hole"


def start_from(solution: Any, coarse: Any) -> None:
    """Set ``solution`` to ``coarse``, of a lower order, but for its values on the boundary."""
    free = solution.space.FreeDofs()
    guess = ng.GridFunction(solution.space)
    for part, given in zip(guess.components, coarse.components, strict=True):
        part.Set(given, dual=True)
    solution.vec.data += ng.Projector(free, True) * (guess.vec - solution.vec)


def cube_side(where: Point, height: float) -> str:
    """Return the name of the side of the half cube that holds a point."""
    x, y = where
    if x < 1e-9 or x > 1 - 1e-9:
        return "warm" if x < 0.5 else "cold"
    return "middle" if y > 0.5 - 1e-9 else "wall"


def solve_duct(order: int, level: int) -> dict[str, Any]:
    """Solve the cylinder in the duct on one mesh."""
    d = flows.DUCT
    (cx, cy), r, half = d.centre, d.radius, d.height / 2
    outer = 2 * r  # half side of the square block around the cylinder
    block = [-outer, 0.0, outer]
    marks_x = [0, 0.2, 0.33, *(cx + a for a in block), 0.7, 0.85, 1.1, 1.5, 2.0, d.length]
    marks_y = [0, 0.03, *(cy + a for a in block), 0.375, d.height]
    marks_z = split([0, 0.02, 0.07, half], level)
    around = [
        quad
        for quad in grid(split(marks_x, level), split(marks_y, level))
        if max(abs(sum(p[0] for p in quad) / 4 - cx), abs(sum(p[1] for p in quad) / 4 - cy))
        > outer
    ]
    mesh = extrude(
        around + rings(split([r, 1.3 * r, outer], level), 2 * level), marks_z, duct_side
    )
    curve(mesh, order, outer)
    inlet = 16 * d.peak * ng.y * ng.z * (d.height - ng.y) * (d.height - ng.z) / d.height**4
    fixed = "inlet|wall|hole"

    def start(k: int) -> tuple[Any, Any]:  # the unknowns of order k, and the inlet in them
        space = ng.FESpace(
            [
                ng.VectorH1(mesh, order=k, dirichlet=fixed, dirichletz=fixed + "|middle"),
                ng.H1(mesh, order=k - 1),
            ]
        )
        found = ng.GridFunction(space)
        found.components[0].components[0].Set(inlet, definedon=mesh.Boundaries("inlet"))
        return space, found

    dx = ng.dx(bonus_intorder=2)

    def residual(trial: Any, test: Any) -> Any:
        (u, p), (v, q) = trial, test
        return (creeping(u, p, v, q, d.viscosity) + inertia(u, v, d.density)) * dx

    def symmetric(trial: Any, test: Any) -> Any:
        (u, p), (v, q) = trial, test
        return creeping(u, p, v, q, d.viscosity) * dx

    space, solution = start(3)
    steps = newton(space, solution, residual, symmetric)
    if order > 3:  # from the solution of order 3
        coarse = solution
        space, solution = start(order)
        start_from(solution, coarse)
        steps = newton(space, solution, residual, symmetric)
    flow, p = solution.components
    u = flow.components
    normal = ng.specialcf.normal(3)  # out of the fluid

    def traction(i: int) -> Any:  # of the fluid on what bounds it
        slope = d.viscosity * ng.BoundaryFromVolumeCF(ng.grad(u[i]))
        return ng.BoundaryFromVolumeCF(p) * normal[i] - slope * normal

    twice = 2 * d.coefficient  # half of the duct is solved
    drag, lift = (
        twice * force for force in reactions(space, solution, residual(*space.TnT()), traction)
    )
    surface = [
        twice * ng.Integrate(traction(i) * ng.ds("hole", bonus_intorder=4), mesh) for i in (0, 1)
    ]
    flux = [ng.Integrate(u[0] * ng.ds(s), mesh) for s in ("inlet", "outlet")]

    values = {
        "drag": drag,
        "lift": lift,
        "pressure_drop": p(mesh(cx - r, cy, half)) - p(mesh(cx + r, cy, half)),
    }
    for name, where in flows.DUCT_POINTS.items():
        for i, axis in enumerate("xyz"):
            values[f"u{axis}_{name}"] = u[i](mesh(*where))
    return {
        "elements": mesh.ne,
        "unknowns": space.ndof,
        "condensed": sum(space.FreeDofs(True)),
        "newton": steps,
        "checks": {
            "flow_out_over_in": flux[1] / flux[0],
            "cylinder_area": area(mesh),
            "drag_by_stress": surface[0],
            "lift_by_stress": surface[1],
        },
        "values": values,
    }


def curve(mesh: ng.Mesh, order: int, outer: float) -> None:
    """Move the square hole of the mesh onto the circle, by a mapping of order ``order``."""
    d = flows.DUCT
    (cx, cy), r = d.centre, d.radius
    a, b = ng.x - cx, ng.y - cy
    wide = ng.sqrt(a * a) - ng.sqrt(b * b)
    big = ng.IfPos(wide, ng.sqrt(a * a), ng.sqrt(b * b))
    ratio = ng.IfPos(wide, b / ng.IfPos(a * a - 1e-20, a, 1), a / ng.IfPos(b * b - 1e-20, b, 1))
    angle = math.pi / 4 * ratio
    sign_a, sign_b = ng.IfPos(a, 1, -1), ng.IfPos(b, 1, -1)
    circle_a = ng.IfPos(wide, sign_a * ng.cos(angle), sign_b * ng.sin(angle))
    circle_b = ng.IfPos(wide, sign_a * ng.sin(angle), sign_b * ng.cos(angle))
    weight = (outer - big) / (outer - r)  # 1 on the hole, 0 on the outer square
    moved = ng.CF(
        (weight * (r * circle_a - r * a / big), weight * (r * circle_b - r * b / big), 0)
    )
    space = ng.VectorH1(mesh, order=order)
    deformation = ng.GridFunction(space)
    deformation.Set(ng.IfPos(outer - big, moved, ng.CF((0, 0, 0))), dual=True)
    mesh.SetDeformation(deformation)
    mesh.deformation_kept = deformation


def reactions(space: Any, solution: Any, form: Any, traction: Any) -> list[float]:
    """Return the force on the cylinder (x, y) from the balance of the equations, on the half.

    The residual for a velocity that is 1 on the cylinder and falls to 0 over the first cells.
    That velocity is not 0 on the wall at the end of the cylinder, next to it: what the wall
    takes there, a small part, is integrated from the ``traction`` and left out.
    """
    balance = ng.BilinearForm(space)
    balance += form
    residual = solution.vec.CreateVector()
    balance.Apply(solution.vec, residual)
    found = []
    for i in range(2):
        test = ng.GridFunction(space)
        velocity = test.components[0].components[i]
        velocity.Set(1, definedon=space.mesh.Boundaries("hole"))
        wall = ng.Integrate(velocity * traction(i) * ng.ds("wall", bonus_intorder=4), space.mesh)
        found.append(-ng.InnerProduct(residual, test.vec) - wall)
    return found


def area(mesh: ng.Mesh) -> float:
    """Return the area of the hole over that of the cylinder."""
    d = flows.DUCT
    found = ng.Integrate(ng.CF(1) * ng.ds("hole"), mesh)
    return float(found / (2 * math.pi * d.radius * d.height / 2))


def solve_cube(order: int, level: int, rayleigh: float) -> dict[str, Any]:
    """Solve the heated cube on one mesh."""
    c = flows.CUBE
    marks, deep = CUBE_GRIDS[level]
    mesh = extrude(grid(marks, deep), marks, cube_side)
    walls = "warm|cold|wall"

    def start(k: int) -> tuple[Any, Any]:  # the unknowns of order k, and the conduction in them
        space = ng.FESpace(
            [
                ng.VectorH1(mesh, order=k, dirichlet=walls, dirichlety=walls + "|middle"),
                ng.H1(mesh, order=k - 1),
                ng.H1(mesh, order=k, dirichlet="warm|cold"),
            ]
        )
        found = ng.GridFunction(space)
        found.components[2].Set(1 - ng.x)
        return space, found

    def equations(number: float) -> Any:
        def residual(trial: Any, test: Any) -> Any:
            (u, p, t), (v, q, s) = trial, test
            flow = creeping(u, p, v, q, c.prandtl) + inertia(u, v, 1.0)
            buoyancy = number * c.prandtl * (t - c.reference) * v[2]
            heat = ng.grad(t) * ng.grad(s) + (u * ng.grad(t)) * s
            return (flow - buoyancy + heat) * ng.dx

        return residual

    def symmetric(trial: Any, test: Any) -> Any:
        (u, p, t), (v, q, s) = trial, test
        return (creeping(u, p, v, q, c.prandtl) + ng.grad(t) * ng.grad(s)) * ng.dx

    # order 3, up to the Rayleigh number asked for; then the order asked for, from there
    space, coarse = start(3)
    for number in [n for n in (1e3, 1e4) if n < rayleigh] + [rayleigh]:
        newton(space, coarse, equations(number), symmetric)
    space, solution = start(order)
    start_from(solution, coarse)
    steps = newton(space, solution, equations(rayleigh), symmetric)
    flow, _, t = solution.components
    u = flow.components

    def nusselt(side_: str, sign: float) -> float:
        slope = ng.BoundaryFromVolumeCF(ng.grad(t))[0]
        return float(2 * sign * ng.Integrate(slope * ng.ds(side_), mesh))

    along = np.linspace(0, 1, c.samples)
    points, weights = np.polynomial.legendre.leggauss(12)
    middle = 0.0
    for low, high in itertools.pairwise(marks):
        for node, weight in zip(points, weights, strict=True):
            height = (low + high) / 2 + node * (high - low) / 2
            middle -= weight * (high - low) / 2 * ng.grad(t)(mesh(0, 0.5, height))[0]
    values = {
        "nusselt": nusselt("warm", -1),
        "nusselt_middle": float(middle),
        "largest_ux": max(u[0](mesh(0.5, 0.5, float(z))) for z in along),
        "largest_uz": max(u[2](mesh(float(x), 0.5, 0.5)) for x in along),
    }
    for name, where in flows.CUBE_POINTS.items():
        values[f"T_{name}"] = t(mesh(*where))
    return {
        "elements": mesh.ne,
        "unknowns": space.ndof,
        "condensed": sum(space.FreeDofs(True)),
        "newton": steps,
        "checks": {"nusselt_cold": nusselt("cold", -1)},
        "values": values,
    }


def solve(order: int, level: int, case: str) -> dict[str, Any]:
    """Solve one run of a case and return its summary."""
    timer = tools.Timer()
    with ng.TaskManager():
        if case == "duct":
            found = solve_duct(order, level)
        else:
            found = solve_cube(order, level, float(case.removeprefix("cube_")))
    return {**found, "elapsed_s": timer.elapsed()}


def main() -> None:
    """Solve the runs named ``case/run`` (default: all) and add them to the results."""
    ng.SetNumThreads(3)
    asked = sys.argv[1:] or [f"{c}/{r}" for c, runs in CASES.items() for r in runs]
    done = tools.read_json(RESULTS)["runs"] if RESULTS.is_file() else {}
    for name in asked:
        case, run = name.split("/")
        print(name, flush=True)
        done.setdefault(case, {})[run] = solve(*CASES[case][run], case)
        print("  ", done[case][run], flush=True)
        ordered = {
            c: {r: done[c][r] for r in CASES[c] if r in done[c]} for c in CASES if c in done
        }
        tools.write_json(
            RESULTS,
            {
                "code": "NGSolve",
                "versions": tools.versions(tools.NGSOLVE_STACK),
                "yardstick": YARDSTICK,
                "runs": ordered,
            },
        )


if __name__ == "__main__":
    main()
