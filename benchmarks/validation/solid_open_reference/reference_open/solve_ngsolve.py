"""Solve the solid cases with NGSolve (open reference, ADR 0054).

The problems and the numbers are those of ``../solids.py``; the geometry (Open CASCADE), the
meshes (Netgen), the energies and the solvers are NGSolve's or written here. Nothing else is
shared with the Omphys side:

- the equations come from differentiating an energy, not from a weak form. A pressure that
  follows the surface is the pressure times the volume it sweeps;
- the nearly incompressible cases have a pressure that jumps from cell to cell, two orders below
  the displacement (Omphys: a continuous one, degrees 2 and 1);
- eigenvalues: block Krylov spaces of ``K^-1 B`` (Omphys: SLEPc);
- time: a Runge-Kutta method of order 4, implicit and L-stable (Omphys: generalized-alpha,
  order 2);
- the meshes shrink geometrically towards the corners where the stress has no limit.

Units: mm, MPa, N, s, t (1000 kg). Results in SI units.

Run with::

    uv run --only-group reference-ngsolve python \
        benchmarks/validation/solid_open_reference/reference_open/solve_ngsolve.py [CASE ...]
"""

from __future__ import annotations

import itertools
import math
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import open_reference_tools as tools
import solids

HERE = Path(__file__).resolve().parent
MPA, MM = 1e6, 1e-3
THREADS = 4
DENSITY = 1e-12  # kg/m^3 -> t/mm^3

# case -> name of the run -> order, levels of refinement at the corners, cells (mm), step (s)
CASES: dict[str, dict[str, tuple[float, ...]]] = {
    "ring": {"p4_h20": (4, 0, 20.0), "p6_h20": (6, 0, 20.0)},
    "ring_fluid": {"p4_h20": (4, 0, 20.0), "p6_h20": (6, 0, 20.0)},
    "shell_fluid": {"p4_h30": (4, 0, 30.0), "p5_h30": (5, 0, 30.0)},
    "beam": {"p3": (3, 0, 0.0), "p5": (5, 0, 0.0)},
    "plate": {"p4_h10": (4, 0, 10.0), "p5_l1_h10": (5, 1, 10.0)},
    "tube": {"p4_h5": (4, 0, 5.0), "p8_h5": (8, 0, 5.0)},
    "cylinder": {"p4_h5": (4, 0, 5.0), "p8_h5": (8, 0, 5.0)},
    "cook": {"p5_l1_h5": (5, 1, 5.0), "p7_l2_h5": (7, 2, 5.0)},
    "cook_rubber": {"p5_l1_h5": (5, 1, 5.0), "p7_l2_h5": (7, 2, 5.0)},
    "bar": {"p3": (3, 0, 0.0), "p4": (4, 0, 0.0)},
    "bar_rubber": {"p3": (3, 0, 0.0), "p4": (4, 0, 0.0)},
    "membrane": {"p5_l4_h2500": (5, 4, 2500.0), "p8_l6_h2500": (8, 6, 2500.0)},
    "pulse": {"p5_h5": (5, 0, 5.0, 5e-7), "p7_h5": (7, 0, 5.0, 2.5e-7)},
    "knock": {"p5_l4_h2500": (5, 4, 2500.0, 1e-3), "p7_l5_h2500": (7, 5, 2500.0, 5e-4)},
    "swing": {"p5_l3_h10": (5, 3, 10.0, 2e-3), "p6_l3_h10": (6, 3, 10.0, 1e-3)},
    "swing_rubber": {"p5_l3_h10": (5, 3, 10.0, 2e-3), "p6_l3_h10": (6, 3, 10.0, 1e-3)},
}
YARDSTICK = {case: list(runs)[-1] for case, runs in CASES.items()}  # the finest


# --- meshes ---------------------------------------------------------------------------------


def _finish(shape: Any, dim: int, order: int, levels: int, size: float) -> Any:
    from netgen.occ import OCCGeometry
    from ngsolve import Mesh

    mesh = Mesh(OCCGeometry(shape, dim=dim).GenerateMesh(maxh=size))
    if levels:
        mesh.RefineHP(levels=levels, factor=0.15)
    mesh.Curve(order)
    return mesh


def _near(a: float, b: float) -> bool:
    return abs(a - b) < 1e-6


def _flat(points: Any, names: tuple[str, ...], singular: tuple[Any, ...] = ()) -> Any:
    """Return a polygon whose sides, in order, have ``names``."""
    from netgen.occ import MoveTo

    plane = MoveTo(*points[0])
    for point, name in zip((*points[1:], points[0]), names, strict=True):
        plane = plane.LineTo(*point, name)
    face = plane.Face()
    for vertex in face.vertices:
        if any(math.dist((vertex.p.x, vertex.p.y), at) < 1e-6 for at in singular):
            vertex.hpref = 1
    return face


def _box(low: tuple[float, ...], high: tuple[float, ...]) -> Any:
    from netgen.occ import Box, Pnt

    return Box(Pnt(*low), Pnt(*high))


def build_mesh(case: str, order: int, levels: int, size: float) -> Any:
    """Return the Netgen mesh of a case (mm)."""
    from netgen.occ import Circle, Cylinder, Pnt, Z

    if case == "shell_fluid":
        a, b = solids.RING_RADII
        body = Cylinder(Pnt(0, 0, 0), Z, r=b, h=solids.SHELL_LENGTH)
        body.faces.name = "outside"
        body = body - Cylinder(Pnt(0, 0, -1), Z, r=a, h=solids.SHELL_LENGTH + 2)
        body = body * _box((0, 0, 0), (2 * b, 2 * b, solids.SHELL_LENGTH))
        for name, face in (
            ("cut_x", body.faces.Min(_axis("x"))),
            ("cut_y", body.faces.Min(_axis("y"))),
            ("middle", body.faces.Min(_axis("z"))),
            ("end", body.faces.Max(_axis("z"))),
        ):
            face.name = name
        return _finish(body, 3, order, levels, size)
    if case in ("ring", "ring_fluid"):
        a, b = solids.RING_RADII
        ring = Circle((0, 0), b).Face()
        ring.edges.name = "outside"
        ring = (ring - Circle((0, 0), a).Face()) * _flat(
            ((0, 0), (2 * b, 0), (2 * b, 2 * b), (0, 2 * b)), ("cut_y", "", "", "cut_x")
        )
        return _finish(ring, 2, order, levels, size)
    if case in BRICKS:
        return _bricks(*(_split(lines, int(levels)) for lines in BRICKS[case]))
    if case == "plate":
        side, t = solids.PLATE, solids.PLATE_THICKNESS
        body = _box((0, 0, 0), (side, side, t))
        for name, face in (
            ("cut_x", body.faces.Min(_axis("x"))),
            ("cut_y", body.faces.Min(_axis("y"))),
            ("pressed", body.faces.Max(_axis("x"))),
            ("beside", body.faces.Max(_axis("y"))),
        ):
            face.name = name
        body = body - Cylinder(Pnt(0, 0, -1), Z, r=solids.PLATE_HOLE, h=t + 2)
        for edge in body.edges:  # of the two faces held along z, above and below
            x, y, z = edge.center.x, edge.center.y, edge.center.z
            if (_near(x, side) or _near(y, side)) and not _near(z, t / 2):
                edge.hpref = 1
        return _finish(body, 3, order, levels, size)
    if case in ("cook", "cook_rubber"):
        points, names = solids.COOK, ("", "end", "", "clamped")
    elif case in ("membrane", "knock"):
        points, names = solids.MEMBRANE, ("", "end", "", "clamped")
    elif case in ("swing", "swing_rubber"):
        length, height = solids.SWING
        points = ((0.0, 0.0), (length, 0.0), (length, height), (0.0, height))
        names = ("", "end", "", "clamped")
    else:
        (a, b), height = (
            (solids.PULSE_RADII, solids.PULSE_LENGTH)
            if case == "pulse"
            else (solids.TUBE_RADII, solids.TUBE_LENGTH)
        )
        points = ((a, 0.0), (b, 0.0), (b, height), (a, height))
        names = ("bottom", "", "top", "inside")
    held = (points[0], points[3]) if names[3] == "clamped" else ()
    if case.startswith("cook"):  # on the loaded end the shear stops at the corners too
        held = points
    return _finish(_flat(points, names, held), 2, order, levels, size)


# Planes that cut the 3D bars into bricks, thinner towards the edges of the held ends.
_THICK, _TALL = solids.BEAM[1:]
_HALF, _LONG = solids.BAR[0] / 2, solids.BAR[1]
_SIDE = (-_HALF, -0.9 * _HALF, 0.0, 0.9 * _HALF, _HALF)
_ALONG = (0.0, 0.5, 3.0, 10.0, 20.0, 30.0, _LONG - 3, _LONG - 0.5, _LONG)
BRICKS = {
    "beam": (
        (0.0, 0.1, 0.7, 4.0, 12.0, 30.0, 60.0, 100.0, 150.0, solids.BEAM[0]),
        (0.0, 0.3, _THICK - 0.3, _THICK),
        (0.0, 0.3, 2.0, _TALL / 2, _TALL - 2, _TALL - 0.3, _TALL),
    ),
    "bar": (_SIDE, _SIDE, _ALONG),
    "bar_rubber": (_SIDE, _SIDE, _ALONG),
}


def _split(planes: tuple[float, ...], times: int) -> tuple[float, ...]:
    """Halve every interval ``times`` times."""
    for _ in range(times):
        middles = [(a + b) / 2 for a, b in itertools.pairwise(planes)]
        planes = tuple(sorted((*planes, *middles)))
    return planes


def _bricks(xs: tuple[float, ...], ys: tuple[float, ...], zs: tuple[float, ...]) -> Any:
    """Return a mesh of bricks between the planes ``x = xs``, ``y = ys`` and ``z = zs``."""
    from ngsolve.meshes import MakeStructured3DMesh

    counts = [len(planes) - 1 for planes in (xs, ys, zs)]

    def place(x: float, y: float, z: float) -> tuple[float, float, float]:
        at = zip((x, y, z), (xs, ys, zs), counts, strict=True)
        found = [planes[round(part * count)] for part, planes, count in at]
        return found[0], found[1], found[2]

    nx, ny, nz = counts
    # Its names: back x = low, front x = high, bottom z = low, top z = high, left and right y.
    return MakeStructured3DMesh(hexes=True, nx=nx, ny=ny, nz=nz, mapping=place)


def _axis(name: str) -> Any:
    from netgen.occ import X, Y, Z

    return {"x": X, "y": Y, "z": Z}[name]


# --- energies -------------------------------------------------------------------------------

RINGS = ("tube", "cylinder", "pulse")  # (r, z)
HELD = {
    "ring": ("cut_x", "cut_y"),
    "ring_fluid": ("cut_x", "cut_y"),
    "shell_fluid": ("cut_x|end", "cut_y|end", "middle"),
    "plate": ("cut_x", "cut_y", "pressed|beside"),
    "bar": ("bottom|top",) * 3,
    "bar_rubber": ("bottom|top",) * 3,
    "tube": ("", "bottom|top"),
    "cylinder": ("", "bottom|top"),
    "pulse": ("", "bottom|top"),
    "beam": ("back",) * 3,
}


def _space(mesh: Any, case: str, order: int) -> Any:
    import ngsolve as ng

    held = HELD.get(case, ("clamped", "clamped"))
    return ng.VectorH1(
        mesh, order=order, **{f"dirichlet{'xyz'[i]}": s for i, s in enumerate(held) if s}
    )


def _around(case: str) -> Any:
    import ngsolve as ng

    return 2 * math.pi * ng.x if case in RINGS else ng.CF(1.0)


def _slopes(w: Any, case: str) -> Any:
    """Displacement gradient, 3 x 3: no strain across a plane body, the hoop in a ring."""
    import ngsolve as ng

    g = ng.Grad(w)
    if g.dims[0] == 3:
        return g
    third = w[0] / ng.x if case in RINGS else 0
    return ng.CF((g[0, 0], g[0, 1], 0, g[1, 0], g[1, 1], 0, 0, 0, third), dims=(3, 3))


def _linear(w: Any, case: str, material: solids.Material) -> Any:
    """Linear elastic energy density."""
    import ngsolve as ng

    if case in ("membrane", "knock"):  # plane stress: the strain across is eliminated
        g = ng.Grad(w)
        lame = 2 * material.lame * material.shear / (material.lame + 2 * material.shear)
    else:
        g, lame = _slopes(w, case), material.lame
    strain = (g + g.trans) / 2
    return material.shear * ng.InnerProduct(strain, strain) + lame / 2 * ng.Trace(strain) ** 2


def _stretched(w: Any, case: str) -> tuple[Any, Any, Any]:
    """Return ``F``, ``J`` and ``tr F^T F``."""
    import ngsolve as ng

    f = ng.Id(3) + _slopes(w, case)
    return f, ng.Det(f), ng.InnerProduct(f, f)


def _soft(w: Any, case: str, material: solids.Material) -> Any:
    """Compressible neo-Hookean energy density."""
    import ngsolve as ng

    _, j, first = _stretched(w, case)
    log = ng.log(j)
    return material.shear * ((first - 3) / 2 - log) + material.lame / 2 * log * log


def _rubber(w: Any, case: str, material: solids.Material, p: Any = None) -> Any:
    """Neo-Hookean energy of shape alone, plus that of volume; ``p``: the pressure, if unknown."""
    import ngsolve as ng

    _, j, first = _stretched(w, case)
    shape = material.shear / 2 * (ng.exp(-2 / 3 * ng.log(j)) * first - 3)
    if p is None:
        return shape + material.bulk / 2 * (j - 1) ** 2
    flexible = 0.0 if material.poisson == 0.5 else 1 / material.bulk
    return shape - p * (j - 1) - flexible / 2 * p * p


def _cauchy(w: Any, case: str, material: solids.Material, p: Any = None) -> Any:
    """Cauchy stress of the two laws above."""
    import ngsolve as ng

    f, j, first = _stretched(w, case)
    b = f * f.trans
    if case in ("cylinder", "cook", "bar"):
        return (material.shear * (b - ng.Id(3)) + material.lame * ng.log(j) * ng.Id(3)) / j
    mean = -p if p is not None else material.bulk * (j - 1)
    return material.shear * j ** (-5 / 3) * (b - first / 3 * ng.Id(3)) + mean * ng.Id(3)


# --- solvers --------------------------------------------------------------------------------


def _factor(matrix: Any, free: Any, *, positive: bool = True) -> Any:
    return matrix.Inverse(free, inverse="sparsecholesky" if positive else "umfpack")


def _settle(energy: Any, state: Any, *, positive: bool = True, passes: int = 40) -> None:
    """Newton's method for a stationary point of ``energy``; shorter steps while it grows.

    With ``energy.condense`` the unknowns inside the cells are eliminated cell by cell.
    """
    import ngsolve as ng

    condensed = energy.condense
    free = state.space.FreeDofs(coupling=condensed)
    mask = np.array([bool(b) for b in state.space.FreeDofs()])
    force, step, kept = (state.vec.CreateVector() for _ in range(3))

    def size() -> float:
        energy.Apply(state.vec, force)
        return float(np.linalg.norm(force.FV().NumPy()[mask]))

    before = first = size()
    for _ in range(passes):
        energy.AssembleLinearization(state.vec)
        if condensed:
            force.data += energy.harmonic_extension_trans * force
        step.data = _factor(energy.mat, free, positive=positive) * force
        if condensed:
            step.data += energy.harmonic_extension * step
            step.data += energy.inner_solve * force
        kept.data = state.vec
        part = 1.0
        while True:
            state.vec.data = kept - part * step
            now = size()
            if (math.isfinite(now) and (now < 2 * before or now < 1e-9 * first)) or part < 1e-3:
                break
            part /= 2
        rounded = now > before / 2  # nothing more to gain
        before = now
        moving = ng.InnerProduct(step, step) / max(ng.InnerProduct(state.vec, state.vec), 1e-300)
        if part == 1.0 and (moving < 1e-20 or (rounded and moving < 1e-12)):
            return
    raise RuntimeError(f"Newton's method did not settle: residual {before:.2e}")


def _largest(solve: Any, matrix: Any, metric: Any, free: Any, count: int) -> list[float]:
    """Eigenvalues ``mu`` of ``matrix x = mu metric x`` largest in size, ``solve = metric^-1``.

    Rayleigh and Ritz's method on the Krylov space of 8 starting vectors.
    """
    index = np.flatnonzero(np.array([bool(b) for b in free]))
    x, y = matrix.CreateColVector(), matrix.CreateColVector()

    def apply(operator: Any, columns: Any) -> Any:
        out = np.empty_like(columns)
        for k in range(columns.shape[1]):
            x[:] = 0.0
            x.FV().NumPy()[index] = columns[:, k]
            y.data = operator * x
            out[:, k] = y.FV().NumPy()[index]
        return out

    block = np.random.default_rng(1).standard_normal((index.size, 8))
    basis = np.empty((index.size, 0))
    weighed = np.empty((index.size, 0))
    last: Any = None
    small = np.empty((0, 0))
    for _ in range(25):
        for _ in range(2):
            block = block - basis @ (weighed.T @ block)
        heavy = apply(metric, block)
        root = np.linalg.cholesky(block.T @ heavy)
        block = np.linalg.solve(root, block.T).T
        heavy = np.linalg.solve(root, heavy.T).T
        basis, weighed = np.hstack([basis, block]), np.hstack([weighed, heavy])
        image = apply(matrix, block)
        cross = basis.T @ image
        old = basis.shape[1] - 8
        former, small = small, np.zeros((old + 8, old + 8))
        small[:old, :old] = former
        small[:, old:], small[old:, :] = cross, cross.T
        values = np.linalg.eigvalsh((small + small.T) / 2)
        values = values[np.argsort(-np.abs(values))][:count]
        if last is not None and np.abs(values / last - 1).max() < 1e-12:
            break
        last = values
        block = apply(solve, image)
    return [float(v) for v in values]


# Five stages, order 4, L-stable: Hairer and Wanner, *Solving Ordinary Differential Equations II*,
# table IV.6.5.
STAGES = (
    (1 / 4,),
    (1 / 2, 1 / 4),
    (17 / 50, -1 / 25, 1 / 4),
    (371 / 1360, -137 / 2720, 15 / 544, 1 / 4),
    (25 / 24, -49 / 48, 125 / 16, -85 / 12, 1 / 4),
)


def _march(
    stage: Callable[[Any, Any, float, float], None],
    u: Any,
    v: Any,
    end: float,
    step: float,
    report: Callable[[float], None],
) -> None:
    """Integrate a motion from rest: ``u`` and ``v`` hold the end of each step at ``report(t)``.

    ``stage(aim, speed, own, t)`` puts in ``u`` the displacement that balances the forces at ``t``
    with the acceleration ``a = (u - aim) / own^2`` and the velocity ``speed + own a``; it may
    start from the ``u`` it finds.
    """
    own = STAGES[0][0] * step
    rates = [(u.CreateVector(), u.CreateVector()) for _ in STAGES]
    first_u, first_v, base_v, aim = (u.CreateVector() for _ in range(4))
    for n in range(round(end / step)):
        first_u.data, first_v.data = u, v
        for row, (du, dv) in zip(STAGES, rates, strict=True):
            aim.data, base_v.data = first_u, first_v
            for weight, (past_u, past_v) in zip(row[:-1], rates, strict=False):
                aim.data += step * weight * past_u
                base_v.data += step * weight * past_v
            aim.data += own * base_v
            stage(aim, base_v, own, (n + sum(row)) * step)
            dv.data = 1 / own**2 * (u - aim)
            du.data = base_v + own * dv
        v.data = rates[-1][0]  # the last stage is the end of the step
        report((n + 1) * step)


# --- the cases ------------------------------------------------------------------------------


def _moved(values: dict[str, float], mesh: Any, u: Any, points: Any, case: str, at: str = ""):
    for name, point in points.items():
        here = mesh(*point)
        if case in RINGS:
            values[f"u_{name}{at}"] = float(u[0](here)) * MM
            continue
        for axis, value in zip("xyz", u(here), strict=False):
            values[f"u{axis}_{name}{at}"] = float(value) * MM


def _stability(case: str, mesh: Any, space: Any) -> dict[str, float]:
    """Linear buckling of pipes, ``beam`` and ``plate``; natural frequencies of ``plate``."""
    import ngsolve as ng

    trial, test = space.TnT()
    steel, free = solids.STEEL, space.FreeDofs()
    energy = ng.BilinearForm(space, symmetric=True)
    energy += ng.Variation(_linear(trial, case, steel) * ng.dx)
    moved = ng.GridFunction(space)
    energy.AssembleLinearization(moved.vec)
    stiffness = energy.mat
    solve = _factor(stiffness, free)
    normal = ng.specialcf.normal(mesh.dim)
    load = ng.LinearForm(space)
    if case in ("ring", "ring_fluid", "shell_fluid"):
        load += -solids.RING_PRESSURE * normal * test * ng.ds("outside")
    elif case == "beam":
        load += solids.BEAM_SHEAR * test[2] * ng.ds("front")
    else:
        load += -solids.PLATE_COMPRESSION * test[0] * ng.ds("pressed")
    load.Assemble()
    moved.vec.data = solve * load.vec
    slopes = _slopes(moved, case)
    strain = (slopes + slopes.trans) / 2
    stress = 2 * steel.shear * strain + steel.lame * ng.Trace(strain) * ng.Id(3)
    # The work of that stress on the part of the strain of second order, grad^T grad / 2.
    turned = ng.BilinearForm(space, symmetric=True)
    a, b = _slopes(trial, case), _slopes(test, case)
    turned += ng.InnerProduct(stress, a.trans * b) * ng.dx(bonus_intorder=space.globalorder)
    turned.Assemble()

    def factors(matrix: Any, count: int) -> list[float]:
        found = [-1 / mu for mu in _largest(solve, matrix, stiffness, free, count)]
        return sorted(f for f in found if f > 0)

    if case == "shell_fluid":
        # The pressure of a fluid: p times the volume inside, a third of the flux of the position,
        # with the area vector of the surface as it moves. Its second derivative, by NGSolve.
        fluid = ng.BilinearForm(space, symmetric=True)
        fluid += ng.InnerProduct(stress, a.trans * b) * ng.dx(bonus_intorder=space.globalorder)
        turn = ng.Id(3) + ng.Grad(trial).Trace()
        place = ng.CF((ng.x, ng.y, ng.z)) + trial
        volume = ng.InnerProduct(place, ng.Cof(turn) * normal) / 3
        fluid += ng.Variation(
            solids.RING_PRESSURE * volume * ng.ds("outside", bonus_intorder=2 * space.globalorder)
        )
        fluid.AssembleLinearization(ng.GridFunction(space).vec)
        return {"factor_1": factors(fluid.mat, 6)[0]}
    if case in ("ring", "ring_fluid"):
        # The pressure of a fluid: p times the area inside, half the integral of x dy - y dx.
        along = ng.CF((-normal[1], normal[0]))
        da, db = ng.Grad(trial).Trace() * along, ng.Grad(test).Trace() * along
        area = trial[0] * db[1] - trial[1] * db[0] + test[0] * da[1] - test[1] * da[0]
        fluid = ng.BilinearForm(space, symmetric=True)
        fluid += ng.InnerProduct(stress, a.trans * b) * ng.dx(bonus_intorder=space.globalorder)
        fluid += solids.RING_PRESSURE / 2 * area * ng.ds("outside")
        fluid.Assemble()
        if case == "ring_fluid":
            return {"factor_1": factors(fluid.mat, 6)[0]}
        return {
            "factor_1": factors(turned.mat, 6)[0],
            "factor_following": factors(fluid.mat, 6)[0],
        }
    if case == "beam":
        return {"factor_1": factors(turned.mat, 4)[0]}
    count = solids.PLATE_MODES
    values = {f"factor_{n}": f for n, f in enumerate(factors(turned.mat, 8)[:count], start=1)}
    mass = ng.BilinearForm(space, symmetric=True)
    mass += steel.density * DENSITY * trial * test * ng.dx
    mass.Assemble()
    pressed = stiffness.CreateMatrix()
    pressed.AsVector().data = stiffness.AsVector() + turned.mat.AsVector()
    for name, matrix in (("frequency", stiffness), ("loaded", pressed)):
        inverse = _factor(matrix, free)
        for n, mu in enumerate(_largest(inverse, mass.mat, matrix, free, count), start=1):
            values[f"{name}_{n}"] = math.sqrt(1 / mu) / (2 * math.pi)
    return values


def _stretch(case: str, mesh: Any, space: Any) -> dict[str, float]:
    """Solve the large strains, with the load in increments."""
    import ngsolve as ng

    grown = ng.Parameter(0.0)
    around = _around(case)
    values: dict[str, float] = {}
    if case in ("tube", "cylinder"):
        incompressible = case == "tube"
        material = solids.RUBBER if incompressible else solids.SOFT
        pressure = solids.TUBE_PRESSURE if incompressible else solids.CYLINDER_PRESSURE
        whole = space * ng.H1(space.mesh, order=space.globalorder - 1) if incompressible else space
        trial = whole.TrialFunction()
        u, p = trial if incompressible else (trial, None)
        energy = ng.BilinearForm(whole, symmetric=True)
        density = _rubber(u, case, material, p) if incompressible else _soft(u, case, material)
        energy += ng.Variation(around * density * ng.dx(bonus_intorder=6))
        # The pressure times the volume inside: pi r^2 dz of the deformed bore.
        swept = math.pi * (ng.x + u[0]) ** 2 * (1 + ng.Grad(u).Trace()[1, 1])
        energy += ng.Variation(-grown * pressure * swept * ng.ds("inside", bonus_intorder=6))
        state = ng.GridFunction(whole)
        for n in range(1, 11):
            grown.Set(n / 10)
            _settle(energy, state, positive=False)
        moved, mean = state.components if incompressible else (state, None)
        _moved(values, mesh, moved, solids.TUBE_POINTS, case)
        stress = _cauchy(moved, case, material, mean)
        for name, point in solids.TUBE_POINTS.items():
            here = mesh(*point)
            values[f"hoop_{name}"] = float(stress[2, 2](here)) * MPA
            if incompressible:
                values[f"pressure_{name}"] = float(mean(here)) * MPA
        # Mean of the axial force over the length; every section carries the same.
        f = ng.Id(3) + _slopes(moved, case)
        nominal = ng.Det(f) * stress * ng.Inv(f).trans
        force = ng.Integrate(around * nominal[1, 1], mesh, order=2 * space.globalorder + 6)
        values["force"] = float(force) / solids.TUBE_LENGTH * MPA * MM**2
        return values

    material, points = {
        "cook": (solids.COOK_SOFT, solids.COOK_POINTS),
        "cook_rubber": (solids.COOK_RUBBER, solids.COOK_POINTS),
        "bar": (solids.SOFT, solids.BAR_POINTS),
        "bar_rubber": (solids.BAR_RUBBER, solids.BAR_POINTS),
    }[case]
    rubber = case.endswith("rubber")  # with a pressure of its own in each cell
    whole = space * ng.L2(mesh, order=space.globalorder - 2) if rubber else space
    unknowns = whole.TrialFunction()
    trial, p = unknowns if rubber else (unknowns, None)
    energy = ng.BilinearForm(whole, symmetric=True, condense=True)
    density = _rubber(trial, case, material, p) if rubber else _soft(trial, case, material)
    energy += ng.Variation(density.Compile() * ng.dx(bonus_intorder=4))
    solution = ng.GridFunction(whole)
    state, mean = solution.components if rubber else (solution, None)
    pulled = case.startswith("bar")
    if not pulled:
        energy += ng.Variation(-grown * solids.COOK_SHEAR * trial[1] * ng.ds("end"))
    steps = 10
    for n in range(1, steps + 1):
        grown.Set(n / steps)
        if pulled:
            _turn(state, mesh, n / steps, (n - 1) / steps)
        _settle(energy, solution)
    _moved(values, mesh, state, points, case)
    stress = _cauchy(state, case, material, mean)
    pairs = ("xx", "yy", "zz", "xy", "xz", "yz") if pulled else ("xx", "yy", "xy")
    for name, point in points.items():
        if case.startswith("cook") and name in ("top", "tip"):
            continue  # on the loaded end; the displacement is what is compared there
        here = mesh(*point)
        for pair in pairs:
            i, j = ("xyz".index(c) for c in pair)
            values[f"s{pair}_{name}"] = float(stress[i, j](here)) * MPA
    if pulled:
        force = solution.vec.CreateVector()
        energy.Apply(solution.vec, force)
        lift = ng.GridFunction(whole)
        (lift.components[0] if rubber else lift).Set(
            ng.CF((0, 0, 1)), definedon=mesh.Boundaries("top")
        )
        values["force"] = float(ng.InnerProduct(force, lift.vec)) * MPA * MM**2
    return values


def _turn(state: Any, mesh: Any, now: float, before: float) -> None:
    """Move the upper plate from ``before`` to ``now``; the bar follows in proportion to z."""
    import ngsolve as ng

    length = solids.BAR[1]

    def field(part: float) -> Any:
        angle = solids.BAR_TURN * part * ng.z / length
        c, s = ng.cos(angle), ng.sin(angle)
        return ng.CF(
            (
                ng.x * (c - 1) - ng.y * s,
                ng.x * s + ng.y * (c - 1),
                solids.BAR_PULL * part * ng.z / length,
            )
        )

    change = ng.GridFunction(state.space)
    change.Set(field(now) - field(before))
    # On the plates themselves exactly the given motion, with nothing left of the projection.
    ends = ng.GridFunction(state.space)
    ends.Set(field(now), definedon=mesh.Boundaries("bottom|top"))
    state.vec.data += change.vec
    for dof, free in enumerate(state.space.FreeDofs()):
        if not free:
            state.vec[dof] = ends.vec[dof]


def _motion(case: str, mesh: Any, space: Any, step: float) -> dict[str, float]:
    """Solve ``pulse``, ``knock`` and the two ``swing`` cases in time."""
    import ngsolve as ng

    material, size, length, end, points, instants = {
        "pulse": (
            solids.STEEL,
            solids.PULSE_PRESSURE,
            solids.PULSE_TIME,
            solids.PULSE_END,
            solids.PULSE_POINTS,
            solids.PULSE_INSTANTS,
        ),
        "knock": (
            solids.MEMBRANE_STEEL,
            solids.KNOCK_SHEAR,
            solids.KNOCK_TIME,
            solids.KNOCK_END,
            solids.KNOCK_POINTS,
            solids.KNOCK_INSTANTS,
        ),
        "swing": (
            solids.SWING_SOFT,
            solids.SWING_SHEAR,
            solids.SWING_TIME,
            solids.SWING_END,
            solids.SWING_POINTS,
            solids.SWING_INSTANTS,
        ),
        "swing_rubber": (
            solids.SWING_RUBBER,
            solids.SWING_SHEAR,
            solids.SWING_TIME,
            solids.SWING_END,
            solids.SWING_POINTS,
            solids.SWING_INSTANTS,
        ),
    }[case]
    around, density = _around(case), material.density * DENSITY
    trial, test = space.TnT()
    mass = ng.BilinearForm(space, symmetric=True)
    mass += around * density * trial * test * ng.dx
    mass.Assemble()
    u, v = ng.GridFunction(space), ng.GridFunction(space)
    values: dict[str, float] = {}

    def push(t: float) -> float:
        return math.sin(math.pi * t / length) ** 2 if t < length else 0.0

    def report(t: float) -> None:
        if not any(abs(t - at) < 1e-6 * end for at in instants):
            return
        _moved(values, mesh, u, points, case, f"@{t:.6g}")
        if case.startswith("swing"):
            moving = ng.InnerProduct((mass.mat * v.vec).Evaluate(), v.vec) / 2
            values[f"kinetic@{t:.6g}"] = float(moving)  # J per metre of depth
            stored = ng.Integrate(energy_of(moved, mean), mesh, order=2 * space.globalorder + 4)
            values[f"strain@{t:.6g}"] = float(stored)

    if case.startswith("swing"):
        rubber = case == "swing_rubber"  # with a pressure of its own in each cell

        def energy_of(w: Any, p: Any) -> Any:
            return _rubber(w, case, material, p) if rubber else _soft(w, case, material)

        whole = space * ng.L2(mesh, order=space.globalorder - 2) if rubber else space
        unknowns = whole.TrialFunction()
        now, p = unknowns if rubber else (unknowns, None)
        aimed, force, inertia = ng.GridFunction(space), ng.Parameter(0.0), ng.Parameter(1.0)
        away = now - aimed
        # Its derivative is the balance of a stage: density (u - aim) / own^2 + dW/du = force.
        total = density * inertia / 2 * ng.InnerProduct(away, away) + energy_of(now, p)
        energy = ng.BilinearForm(whole, symmetric=True, condense=True)
        energy += ng.Variation(total.Compile() * ng.dx(bonus_intorder=4))
        energy += ng.Variation(-force * size * now[1] * ng.ds("end"))
        state = ng.GridFunction(whole)
        moved, mean = state.components if rubber else (state, None)

        def stage(aim: Any, speed: Any, own: float, t: float) -> None:
            aimed.vec.data = aim
            force.Set(push(t))
            inertia.Set(1 / own**2)
            _settle(energy, state)
            u.vec.data = moved.vec

    else:
        elastic = ng.BilinearForm(space, symmetric=True)
        elastic += ng.Variation(around * _linear(trial, case, material) * ng.dx(bonus_intorder=2))
        elastic.AssembleLinearization(u.vec)
        load = ng.LinearForm(space)
        if case == "pulse":
            load += around * size * test[0] * ng.ds("inside")
        else:
            load += size * test[1] * ng.ds("end")
        load.Assemble()
        alpha, beta = solids.rayleigh(solids.KNOCK_DAMPING) if case == "knock" else (0.0, 0.0)
        damping, system = elastic.mat.CreateMatrix(), elastic.mat.CreateMatrix()
        damping.AsVector().data = alpha * mass.mat.AsVector() + beta * elastic.mat.AsVector()
        factors: list[Any] = []
        right, change = u.vec.CreateVector(), u.vec.CreateVector()

        def stage(aim: Any, speed: Any, own: float, t: float) -> None:
            if not factors:
                system.AsVector().data = mass.mat.AsVector() + own * damping.AsVector()
                system.AsVector().data += own**2 * elastic.mat.AsVector()
                factors.append(_factor(system, space.FreeDofs()))
            right.data = push(t) * load.vec - damping * speed
            right.data -= elastic.mat * aim
            change.data = factors[0] * right
            u.vec.data = aim + own**2 * change

    _march(stage, u.vec, v.vec, end, step, report)
    return values


def solve(order: int, levels: int, max_size: float, *rest: Any) -> dict[str, Any]:
    """Solve one configuration: ``rest`` is the time step, if the case has one, and the case."""
    import ngsolve as ng

    ng.SetNumThreads(THREADS)
    with ng.TaskManager():
        return _solve(order, levels, max_size, *rest)


def _solve(order: int, levels: int, max_size: float, *rest: Any) -> dict[str, Any]:
    import ngsolve as ng

    *step, case = rest
    timer = tools.Timer()
    mesh = build_mesh(case, order, levels, max_size)
    space = _space(mesh, case, order)
    if case == "membrane":
        trial, test = space.TnT()
        steel = solids.MEMBRANE_STEEL
        energy = ng.BilinearForm(space, symmetric=True)
        energy += ng.Variation(_linear(trial, case, steel) * ng.dx)
        energy.AssembleLinearization(ng.GridFunction(space).vec)
        mass = ng.BilinearForm(space, symmetric=True)
        mass += steel.density * DENSITY * trial * test * ng.dx
        mass.Assemble()
        free = space.FreeDofs()
        inverse = _factor(energy.mat, free)
        found = _largest(inverse, mass.mat, energy.mat, free, solids.MEMBRANE_MODES)
        values = {
            f"frequency_{n}": math.sqrt(1 / mu) / (2 * math.pi)
            for n, mu in enumerate(found, start=1)
        }
    elif case in ("ring", "ring_fluid", "shell_fluid", "beam", "plate"):
        values = _stability(case, mesh, space)
    elif step:
        values = _motion(case, mesh, space, step[0])
    else:
        values = _stretch(case, mesh, space)
    return {
        "elements": mesh.ne,
        "unknowns": int(space.ndof),
        "elapsed_s": timer.elapsed(),
        "values": values,
    }


def main(cases: list[str]) -> None:
    """Run the configurations of ``cases`` (default all) and write ``results_ngsolve.json``."""
    path = HERE / "results_ngsolve.json"
    runs = tools.read_json(path)["runs"] if path.is_file() else {}
    for case in cases or list(CASES):
        runs[case] = {}
        for name, configuration in CASES[case].items():
            run = runs[case][name] = solve(*configuration, case)
            sizes = {k: run[k] for k in ("elements", "unknowns", "elapsed_s")}
            print(case, name, sizes, flush=True)
        data = {
            "code": "NGSolve",
            "versions": tools.versions(tools.NGSOLVE_STACK),
            "yardstick": YARDSTICK,
            "runs": {c: runs[c] for c in CASES if c in runs},
        }
        tools.write_json(path, data)


if __name__ == "__main__":
    main(sys.argv[1:])
