"""Periodic conditions on the members of a segregated coupled group (ADR 0052, PR 5; rule 6).

Electric currents and heat, two-way coupled: ``sigma(T) = sigma0 (1 + beta (T - T0))`` and the
Joule source ``sigma |grad V|^2``. The constraint is the core's; each member is a solve of
one physics on its constrained space, and the others read its complete field.

1. MMS on the unit square, periodic in x, ``T = 300 + 10 g w1`` and ``V = g w2`` with
   ``w1 = sin a cos b + y cos a``, ``w2 = cos a cos b + y sin a``, ``a = 2 pi x``,
   ``b = pi y`` (lengths in m, V in volt): neither has a zero normal derivative on the
   periodic sides. Stationary, L2 rates P1 -> 2, P2 -> 3 and H1 rates P1 -> 1, P2 -> 2,
   with the constraint on both physics and on only one (the other has its exact values
   on the four sides); and on sides that do not match (P1).
2. MMS in time with cubics in x, which P3 holds exactly, and ``g = cos t``: backward Euler
   -> 1, Crank-Nicolson -> 2. The prescribed values change at every step.
3. Relaxation, Aitken's and Anderson's acceleration: the same solution as plain sweeps.
4. A sector against the full circle meshed with its turned copies: the discrete solutions are
   the same, to the tolerance. The potential changes sign from one sector to the next and
   the temperature does not (an antiperiodic and a periodic constraint on the same cuts);
   stationary, and transient with fixed and adaptive steps and a state variable solved with
   the temperature. Heat and a solid with inertia, whose displacement turns with the sector.
5. One cell against two, the electric physics on one of two layers (another mesh).
6. Analytic: electrodes on the sides that are periodic for the temperature only.
7. Balances: Joule power and source against the heat that leaves and the heat stored, and the
   current through the two electrodes, on sides that match and on sides that do not.
8. A member broken on a contact interface next to a constrained one.
9. The monolithic strategy is refused.

Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import dataclasses
import itertools
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.fenicsx import backend
from omphys.infrastructure.gmsh.mesher import GmshMesher
from omphys.interfaces.api import RunReport, run, validate

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx_mpc")

Write = Callable[[str, str], Path]
Solve = Callable[[str, str], tuple[RunReport, dict[str, Any]]]


@pytest.fixture
def solve(write_model: Write, shared_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Solve:
    """Run a model through ``omphys run``; return the report and the members' solutions."""
    solutions: dict[str, Any] = {}
    solve_cluster = backend.solve_cluster

    def keeping(*args: Any, **named: Any) -> Any:
        result = solve_cluster(*args, **named)
        solutions.update({str(m.setup.label): m.solution for m in result.members})
        return result

    monkeypatch.setattr(backend, "solve_cluster", keeping)

    def solved(name: str, text: str) -> tuple[RunReport, dict[str, Any]]:
        solutions.clear()
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        return report, dict(solutions)

    return solved


def _values(uh: Any, points: list[tuple[float, float]]) -> Any:
    """Values of ``uh`` at points (n x components), the same on every process."""
    import numpy as np
    from dolfinx import geometry

    domain = uh.function_space.mesh
    x = np.array([(*p, 0.0) for p in points])
    tree = geometry.bb_tree(domain, domain.topology.dim)
    cells = geometry.compute_colliding_cells(
        domain, geometry.compute_collisions_points(tree, x), x
    )
    local = {i: uh.eval(x[i], cells.links(i)[:1]) for i in range(len(x)) if len(cells.links(i))}
    found: dict[int, Any] = {}
    for part in domain.comm.allgather(local):
        found = {**part, **found}
    assert len(found) == len(x)
    return np.array([np.atleast_1d(found[i]) for i in range(len(x))])


def _errors(uh: Any, exact: Any, degree: int) -> tuple[float, float]:
    """L2 error and H1 seminorm error of ``uh`` against the UFL expression ``exact``."""
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    domain = uh.function_space.mesh
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    e = uh - exact
    l2, h1 = (
        math.sqrt(domain.comm.allreduce(fem.assemble_scalar(fem.form(f * dx)), op=MPI.SUM))
        for f in (e**2, ufl.inner(ufl.grad(e), ufl.grad(e)))
    )
    return l2, h1


def _entries(report: RunReport) -> dict[str, dict[str, Any]]:
    """``engine.constraints`` of the manifest, by physics."""
    return {e["physics"]: e for e in report.manifest["engine"]["constraints"]}


# -- 1 to 3: manufactured solutions ----------------------------------------------------------

MMS = """\
schema_version: 1
name: periodic_joule
geometry:
  space: 2d
  regions: [cell]
  boundaries: [left, right, bottom, top]
  source: @SOURCE@
mesh: {max_size: @SIZE@ m}
constraints:
  cell_x:
    type: periodic
    source: left
    target: right
    translation: [1 m, 0 m]
@FILTER@
materials:
  m:
    regions: cell
    properties:
      thermal_conductivity: @K@ W/(m*K)
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
      electrical_conductivity: {expression: "1[S/m]*(1 + 0.01[1/K]*(temperature - 300[K]))"}
physics:
  electric:
    type: electric_currents
    discretization: {degree: @DEGREE@}
    boundary_conditions:
      - type: electric_potential
        boundaries: [@FIXED_V@]
        electric_potential: {expression: "@V@"}
    sources:
      - {type: current_source, regions: cell, current_source: {expression: "@CURRENT@"}}
  heat:
    type: heat_transfer
    discretization: {degree: @DEGREE@}
    initial: {temperature: {expression: "@T0@"}}
    boundary_conditions:
      - type: temperature
        boundaries: [@FIXED_T@]
        temperature: {expression: "@T@"}
    sources:
      - {type: heat_source, regions: cell, power_density: {expression: "@HEAT@"}}
couplings:
  joule: {type: joule_heating, physics: {electric: electric, heat: heat}}
studies:
  main:
    steps:
      - {@STEP@, solver: {relative_tolerance: 1e-12}, coupling: {tolerance: 1e-11@LOOP@}}
"""
RECTANGLE = (
    "{primitive: rectangle, size: [1 m, 1 m], "
    "sides: {left: xmin, right: xmax, bottom: ymin, top: ymax}}"
)

X, Y, T = "(x/1[m])", "(y/1[m])", "(t/1[s])"
A, B = "(2*pi*x/1[m])", "(pi*y/1[m])"


@dataclasses.dataclass(frozen=True)
class Shape:
    """A function of x, y with minus its Laplacian and its two derivatives, in metres."""

    value: str
    laplacian: str
    dx: str
    dy: str


SINE = Shape(
    f"(sin({A})*cos({B}) + {Y}*cos({A}))",
    f"(5*pi^2*sin({A})*cos({B}) + 4*pi^2*{Y}*cos({A}))",
    f"(2*pi*cos({A})*cos({B}) - 2*pi*{Y}*sin({A}))",
    f"(cos({A}) - pi*sin({A})*sin({B}))",
)
COSINE = Shape(
    f"(cos({A})*cos({B}) + {Y}*sin({A}))",
    f"(5*pi^2*cos({A})*cos({B}) + 4*pi^2*{Y}*sin({A}))",
    f"(2*pi*{Y}*cos({A}) - 2*pi*sin({A})*cos({B}))",
    f"(sin({A}) - pi*cos({A})*sin({B}))",
)
# x (1 - x) (1 - 2x) and its derivative take the same values at x = 0 and x = 1.
CUBIC, SLOPE = f"({X} - 3*{X}^2 + 2*{X}^3)", f"(1 - 6*{X} + 6*{X}^2)"
CUBIC_T = Shape(f"(10*{CUBIC} + {Y}^2)", f"(58 - 120*{X})", f"(10*{SLOPE})", f"(2*{Y})")
CUBIC_V = Shape(f"(5*{CUBIC} + {Y})", f"(30 - 60*{X})", f"(5*{SLOPE})", "1")


def _mms(
    w1: Shape,
    w2: Shape,
    *,
    degree: int,
    size: float,
    step: str = "type: stationary",
    g: str = "1",
    dg: str = "0",
    k: float = 1.0,
    physics: str = "",
    source: str = RECTANGLE,
    loop: str = "",
) -> str:
    """The model whose solution is ``T = 300 + 10 g w1`` and ``V = g w2`` (K and V)."""
    sigma = f"(1 + 0.1*{g}*{w1.value})"
    crossed = f"({w1.dx}*{w2.dx} + {w1.dy}*{w2.dy})"
    current = f"({sigma}*{g}*{w2.laplacian} - 0.1*{g}^2*{crossed})*1[A/m^3]"
    heat = (
        f"(10*{dg}*{w1.value} + {10 * k}*{g}*{w1.laplacian} "
        f"- {sigma}*{g}^2*({w2.dx}^2 + {w2.dy}^2))*1[W/m^3]"
    )
    temperature = f"300[K] + 10[K]*{g}*{w1.value}"
    every = "bottom, top, left, right"
    entries = {
        "@SOURCE@": source,
        "@SIZE@": str(size),
        "@FILTER@": f"    physics: [{physics}]" if physics else "",
        "@K@": str(k),
        "@DEGREE@": str(degree),
        "@FIXED_V@": every if physics == "heat" else "bottom, top",
        "@FIXED_T@": every if physics == "electric" else "bottom, top",
        "@V@": f"1[V]*{g}*{w2.value}",
        "@CURRENT@": current,
        "@T0@": temperature.replace(T, "0"),
        "@T@": temperature,
        "@HEAT@": heat,
        "@STEP@": step,
        "@LOOP@": loop,
    }
    text = MMS
    for key, value in entries.items():
        text = text.replace(key, value)
    return text


def _sines(uh: Any) -> tuple[Any, Any]:
    """``w1`` and ``w2`` of case 1 in UFL."""
    import ufl

    x = ufl.SpatialCoordinate(uh.function_space.mesh)
    a, b = 2 * ufl.pi * x[0], ufl.pi * x[1]
    return (
        ufl.sin(a) * ufl.cos(b) + x[1] * ufl.cos(a),
        ufl.cos(a) * ufl.cos(b) + x[1] * ufl.sin(a),
    )


def _rates(
    solve: Solve, tag: str, degree: int, sizes: tuple[float, ...], **options: Any
) -> dict[str, tuple[float, float]]:
    """L2 and H1 rates of each field over the meshes, by the number of unknowns."""
    import numpy as np

    sources = options.pop("sources", (RECTANGLE,) * len(sizes))
    errors: dict[str, list[tuple[float, float]]] = {"heat": [], "electric": []}
    dofs = []
    for n, (size, source) in enumerate(zip(sizes, sources, strict=True)):
        text = _mms(SINE, COSINE, degree=degree, size=size, source=source, **options)
        report, found = solve(f"{tag}_{n}", text)
        w1, w2 = _sines(found["heat"])
        errors["heat"].append(_errors(found["heat"], 300 + 10 * w1, degree))
        errors["electric"].append(_errors(found["electric"], w2, degree))
        dofs.append(found["heat"].function_space.dofmap.index_map.size_global)
        filtered = options.get("physics")
        assert set(_entries(report)) == ({filtered} if filtered else {"heat", "electric"})
    rates = {
        label: (
            float(-2 * np.polyfit(np.log(dofs), np.log([e[0] for e in pairs]), 1)[0]),
            float(-2 * np.polyfit(np.log(dofs), np.log([e[1] for e in pairs]), 1)[0]),
        )
        for label, pairs in errors.items()
    }
    print(f"periodic Joule MMS {tag}: rates (L2, H1) {rates}, errors {errors}")
    return rates


@pytest.mark.parametrize(
    ("degree", "sizes", "physics"),
    [
        (1, (1 / 8, 1 / 16, 1 / 32), ""),
        (2, (1 / 4, 1 / 8, 1 / 16), ""),
        (2, (1 / 4, 1 / 8, 1 / 16), "heat"),
        (2, (1 / 4, 1 / 8, 1 / 16), "electric"),
    ],
    ids=["p1", "p2", "p2-heat-only", "p2-electric-only"],
)
def test_space_rates(degree: int, sizes: tuple[float, ...], physics: str, solve: Solve) -> None:
    rates = _rates(solve, f"space_{degree}_{physics}", degree, sizes, physics=physics)
    for l2, h1 in rates.values():
        assert l2 == pytest.approx(degree + 1, abs=0.25), rates
        assert h1 == pytest.approx(degree, abs=0.2), rates


def _uneven_square(path: Path, left: int, right: int) -> None:
    """Mesh the unit square with other divisions on x = 0 than on x = 1 (rank 0)."""
    import gmsh
    from mpi4py import MPI

    if MPI.COMM_WORLD.rank == 0:
        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setNumber("Mesh.MeshSizeMax", 1 / left)
            geo = gmsh.model.geo
            p = [geo.addPoint(*c, 0) for c in ((0, 0), (1, 0), (1, 1), (0, 1))]
            lines = [geo.addLine(p[i], p[(i + 1) % 4]) for i in range(4)]
            geo.addPlaneSurface([geo.addCurveLoop(lines)])
            for line, cells in zip(lines, (left, right, left, left), strict=True):
                geo.mesh.setTransfiniteCurve(line, cells + 1)
            geo.synchronize()
            for line, name in zip(lines, ("bottom", "right", "top", "left"), strict=True):
                gmsh.model.addPhysicalGroup(1, [line], name=name)
            gmsh.model.addPhysicalGroup(2, [1], name="cell")
            gmsh.model.mesh.generate(2)
            gmsh.write(str(path))
        finally:
            gmsh.finalize()
    MPI.COMM_WORLD.barrier()


def test_space_rates_on_sides_that_do_not_match(solve: Solve, shared_dir: Path) -> None:
    divisions = ((8, 11), (16, 22), (32, 44))
    names = [f"uneven_{left}.msh" for left, _ in divisions]
    for name, (left, right) in zip(names, divisions, strict=True):
        _uneven_square(shared_dir / name, left, right)
    rates = _rates(
        solve,
        "uneven",
        1,
        tuple(1 / left for left, _ in divisions),
        sources=[f"{{mesh: {name}}}" for name in names],
    )
    for l2, h1 in rates.values():
        assert l2 == pytest.approx(2, abs=0.25), rates
        assert h1 == pytest.approx(1, abs=0.2), rates


@pytest.mark.parametrize(("scheme", "order"), [("backward_euler", 1), ("crank_nicolson", 2)])
def test_time_rates(scheme: str, order: int, solve: Solve) -> None:
    import ufl

    errors: dict[str, list[float]] = {"heat": [], "electric": []}
    for n in (4, 8, 16):
        step = f"type: transient, span: {{end: 1 s, step: {1 / n} s}}, scheme: {scheme}"
        text = _mms(
            CUBIC_T,
            CUBIC_V,
            degree=3,
            size=0.25,
            step=step,
            g=f"cos({T})",
            dg=f"(-sin({T}))",
            k=0.1,
        )
        report, found = solve(f"time_{scheme}_{n}", text)
        x = ufl.SpatialCoordinate(found["heat"].function_space.mesh)
        p = x[0] - 3 * x[0] ** 2 + 2 * x[0] ** 3
        end = math.cos(1.0)
        errors["heat"].append(_errors(found["heat"], 300 + 10 * end * (10 * p + x[1] ** 2), 3)[0])
        errors["electric"].append(_errors(found["electric"], end * (5 * p + x[1]), 3)[0])
        assert {e["masters"] for e in _entries(report).values()} == {"matching"}
    rates = {
        label: [math.log2(a / b) for a, b in itertools.pairwise(found)]
        for label, found in errors.items()
    }
    print(f"periodic Joule {scheme}: rates {rates}, errors {errors}")
    for found in rates.values():
        assert found[-1] == pytest.approx(order, abs=0.2), (rates, errors)


def test_relaxation_and_acceleration_reach_the_same_periodic_fields(
    solve: Solve, shared_dir: Path
) -> None:
    import numpy as np

    _uneven_square(shared_dir / "loop.msh", 6, 9)  # one target node follows a prescribed corner
    heights = [0.0, 0.03, 0.21, 0.5, 0.77, 0.98, 1.0]
    sides = [(x, y) for x in (0.0, 1.0) for y in heights]
    points = [*sides, (0.31, 0.42), (0.68, 0.87)]
    loops = {
        "plain": "",
        "relaxed": ", relaxation: 0.7, max_iterations: 100",
        "aitken": ", acceleration: aitken",
        "anderson": ", acceleration: anderson",
    }
    found = {}
    for name, loop in loops.items():
        text = _mms(SINE, COSINE, degree=2, size=0.2, source="{mesh: loop.msh}", loop=loop)
        report, fields = solve(f"loop_{name}", text)
        [entry] = report.manifest["engine"]["coupling"]
        print(f"periodic Joule, {name}: {entry['iterations']} sweeps")
        found[name] = np.hstack([_values(fields[label], points) for label in ("heat", "electric")])
        assert {e["masters"] for e in _entries(report).values()} == {"interpolated"}
    for name, values in found.items():
        assert np.abs(values - found["plain"]).max() < 1e-7, name


# -- 4: a sector and the full circle ------------------------------------------------------------

START = 0.17  # rad: no cut along an axis


def _pie(folder: Path, name: str, sector: float, copies: int, n: int, m: int) -> str:
    """Write ``copies`` sectors of ``sector`` rad of the unit disk (rank 0); return the file.

    Each is meshed alike (``n`` rings, ``m`` steps in angle), so that a full circle holds the
    very mesh of one sector, turned.
    """
    from mpi4py import MPI

    path = folder / f"{name}.msh"
    if MPI.COMM_WORLD.rank == 0:
        steps = copies * m
        closed = abs(copies * sector - 2 * math.pi) < 1e-9

        def node(i: int, j: int) -> tuple[int, int]:
            return (i, 0 if i == 0 else (j % steps if closed else j))

        triangles = [(node(0, 0), node(1, j), node(1, j + 1)) for j in range(steps)]
        for i, j in itertools.product(range(1, n), range(steps)):
            corner = node(i + 1, j + 1)
            triangles += [
                (node(i, j), node(i + 1, j), corner),
                (node(i, j), corner, node(i, j + 1)),
            ]
        edges = [(3, node(n, j), node(n, j + 1)) for j in range(steps)]
        if not closed:
            edges += [(1, node(i, 0), node(i + 1, 0)) for i in range(n)]
            edges += [(2, node(i, steps), node(i + 1, steps)) for i in range(n)]
        names = {3: "outer"} if closed else {1: "cut_a", 2: "cut_b", 3: "outer"}
        keys = sorted({key for triangle in triangles for key in triangle})
        place = {
            (i, j): (
                i / n * math.cos(START + j * sector / m),
                i / n * math.sin(START + j * sector / m),
            )
            for i, j in keys
        }
        _write_mesh(path, place, names, {10: "pie"}, edges, [(10, *t) for t in triangles])
    MPI.COMM_WORLD.barrier()
    return path.name


def _write_mesh(
    path: Path,
    place: dict[Any, tuple[float, float]],
    sides: dict[int, str],
    regions: dict[int, str],
    edges: list[tuple[Any, ...]],
    triangles: list[tuple[Any, ...]],
) -> None:
    """Write a Gmsh 2.2 file of tagged edges and triangles over the nodes ``place``."""
    number = {key: index for index, key in enumerate(place, start=1)}
    lines = ["$MeshFormat", "2.2 0 8", "$EndMeshFormat", "$PhysicalNames"]
    lines += [f"{len(sides) + len(regions)}"]
    lines += [f'1 {tag} "{name}"' for tag, name in sides.items()]
    lines += [f'2 {tag} "{name}"' for tag, name in regions.items()]
    lines += ["$EndPhysicalNames", "$Nodes", f"{len(place)}"]
    lines += [f"{number[key]} {x:.17g} {y:.17g} 0" for key, (x, y) in place.items()]
    cells = [(1, *e) for e in edges] + [(2, *t) for t in triangles]
    lines += ["$EndNodes", "$Elements", f"{len(cells)}"]
    for index, (kind, tag, *corners) in enumerate(cells, start=1):
        listed = " ".join(str(number[c]) for c in corners)
        lines.append(f"{index} {kind} 2 {tag} {tag} {listed}")
    path.write_text("\n".join([*lines, "$EndElements", ""]), encoding="ascii")


def _turned(points: list[tuple[float, float]], angle: float) -> list[tuple[float, float]]:
    c, s = math.cos(angle), math.sin(angle)
    return [(c * x - s * y, s * x + c * y) for x, y in points]


CUBED = "((x^3 - 3*x*y^2)/1[m^3])"  # Re z^3: changes sign with a turn of 60 degrees
PIE = """\
schema_version: 1
name: pie
geometry:
  space: 2d
  regions: [pie]
  boundaries: [@SIDES@]
  source: {mesh: @MESH@}
@CONSTRAINTS@materials:
  m:
    regions: pie
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
      electrical_conductivity: {expression: "1[S/m]*(1 + 0.05[1/K]*(temperature - 300[K]))"}
physics:
  electric:
    type: electric_currents
    discretization: {degree: 2}
    boundary_conditions:
      - {type: electric_potential, boundaries: outer, electric_potential: {expression: "@V@"}}
  heat:
    type: heat_transfer
    discretization: {degree: 2}
    initial: {temperature: 300 K}
    boundary_conditions:
      - {type: temperature, boundaries: outer, temperature: 300 K}
@STATES@couplings:
  joule: {type: joule_heating, physics: {electric: electric, heat: heat}}
studies:
  main:
    steps:
      - {@STEP@, solver: {relative_tolerance: 1e-13}, coupling: {tolerance: 1e-12}}
output: {formats: []}
"""
CUTS = """\
constraints:
  potential:
    type: periodic
    source: cut_a
    target: cut_b
    rotation: {angle: 60 deg, center: [0 m, 0 m]}
    antiperiodic: true
    physics: [electric]
  temperature:
    type: periodic
    source: cut_a
    target: cut_b
    rotation: {angle: 60 deg, center: [0 m, 0 m]}
    physics: [heat]
"""
HARDENING = """\
    sources:
      - type: heat_source
        regions: pie
        power_density: {expression: "20[W/m^3]*(1 - y1)"}
state_variables:
  y1:
    physics: heat
    rate: "0.5[1/s]*(temperature/300[K])^30*(1 - y1)"
    initial: 0
    coupling: implicit
"""
MARCHES = {
    "stationary": ("type: stationary", "5[V]", ""),
    "euler": (
        "type: transient, span: {end: 0.4 s, step: 0.1 s}",
        "10[V]*(t/1[s])",
        "",
    ),
    "crank-nicolson-state": (
        "type: transient, span: {end: 0.4 s, step: 0.1 s}, scheme: crank_nicolson",
        "10[V]*(t/1[s])",
        HARDENING,
    ),
    "adaptive": (
        "type: transient, span: {end: 0.4 s, step: 0.1 s}, adaptive: {tolerance: 1e-4}",
        "10[V]*(t/1[s])",
        "",
    ),
}


@pytest.mark.parametrize("march", list(MARCHES))
def test_a_sector_with_a_potential_that_changes_sign(
    march: str, solve: Solve, shared_dir: Path
) -> None:
    import numpy as np

    step, amplitude, states = MARCHES[march]
    points = [(r * math.cos(a), r * math.sin(a)) for r in (0.3, 0.6, 0.9) for a in (0.2, 0.7, 1.1)]
    found = {}
    for copies in (1, 6):
        text = PIE.replace("@SIDES@", "cut_a, cut_b, outer" if copies == 1 else "outer")
        text = text.replace("@CONSTRAINTS@", CUTS if copies == 1 else "")
        text = text.replace("@STEP@", step).replace("@V@", f"{amplitude}*{CUBED}")
        text = text.replace("@STATES@", states)
        name = f"pie_{march}_{copies}"
        mesh = _pie(shared_dir, name, math.pi / 3, copies, 5, 4)
        report, fields = solve(name, text.replace("@MESH@", mesh))
        found[copies] = np.hstack([_values(fields[k], points) for k in ("electric", "heat")])
        if copies == 6:
            turned = _turned(points, math.pi / 3)
            volts, kelvin = (_values(fields[k], turned)[:, 0] for k in ("electric", "heat"))
            assert volts == pytest.approx(-found[6][:, 0], abs=1e-9)
            assert kelvin == pytest.approx(found[6][:, 1], abs=1e-8)
        else:
            kept = {k: e["constraints"][0]["name"] for k, e in _entries(report).items()}
            assert kept == {"electric": "potential", "heat": "temperature"}
    gap = np.abs(found[1] - found[6]).max(axis=0)
    rise = found[6][:, 1].max() - 300
    print(f"sector and circle, {march}: V {gap[0]:.1e} V, T {gap[1]:.1e} K, rise {rise:.3g} K")
    assert rise > 1
    assert gap[0] < 1e-9
    assert gap[1] < 1e-8


SOLID = """\
schema_version: 1
name: heated_pie
geometry:
  space: 2d
  regions: [pie]
  boundaries: [@SIDES@]
  source: {mesh: @MESH@}
@CONSTRAINTS@materials:
  m:
    regions: pie
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
      youngs_modulus: 100 Pa
      poissons_ratio: 0.3
      thermal_expansion_coefficient: 1e-3 1/K
physics:
  heat:
    type: heat_transfer
    discretization: {degree: 1}
    initial: {temperature: {expression: "310[K] + 5[K]*@CUBED@"}}
  solid:
    type: solid_mechanics_plane_stress
    options: {material_model: @MATERIAL@}
    discretization: {degree: 2}
    dynamics: dynamic
    damping: {rayleigh: {stiffness: 1 ms}}
    boundary_conditions: [@OUTER@]
couplings:
  expansion:
    type: thermal_expansion
    physics: {heat: heat, solid: solid}
    reference_temperature: 300 K
studies:
  main:
    steps:
      - type: transient
        span: {end: 0.1 s, step: 0.01 s}
        spectral_radius: 1
        solver: {relative_tolerance: 1e-12}
output: {formats: []}
"""


RIM = {
    "free": "",
    "pressed": '{type: pressure, boundaries: outer, pressure: {expression: "50[Pa]*(t/1[s])"}}',
    "moved": "{type: prescribed_displacement, boundaries: outer, "
    'displacement_x: {expression: "0.05*x*sin(20[1/s]*t)^2"}, '
    'displacement_y: {expression: "0.05*y*sin(20[1/s]*t)^2"}}',
}


@pytest.mark.parametrize("rim", list(RIM))
@pytest.mark.parametrize("material", ["linear_elastic", "neo_hookean"])
def test_a_sector_with_inertia_that_turns(
    solve: Solve, shared_dir: Path, material: str, rim: str
) -> None:
    """The work of the rim, whose ends lie on both cuts, is a third of the whole circle's."""
    import numpy as np

    points = [
        (r * math.cos(a), r * math.sin(a)) for r in (0.3, 0.6, 1.0) for a in (0.17, 0.8, 2.0)
    ]
    points = [(x * 0.999, y * 0.999) for x, y in points]  # inside the straight cells' outline
    points = [p for p in points if math.hypot(*p) < 0.95]
    cuts = (
        "constraints:\n  sector: {type: periodic, source: cut_a, target: cut_b, "
        "rotation: {angle: 120 deg, center: [0 m, 0 m]}}\n"
    )
    found, energies = {}, {}
    for copies in (1, 3):
        text = SOLID.replace("@SIDES@", "cut_a, cut_b, outer" if copies == 1 else "outer")
        text = text.replace("@CONSTRAINTS@", cuts if copies == 1 else "").replace("@CUBED@", CUBED)
        text = text.replace("@MATERIAL@", material).replace("@OUTER@", RIM[rim])
        name = f"solid_{material}_{rim}_{copies}"
        mesh = _pie(shared_dir, name, 2 * math.pi / 3, copies, 5, 8)
        report, fields = solve(name, text.replace("@MESH@", mesh))
        found[copies] = _values(fields["solid"], points)
        [entry] = report.manifest["engine"]["dynamics"]
        energies[copies] = entry["energies"]
    size = np.abs(found[3]).max()
    gap = np.abs(found[1] - found[3]).max() / size
    totals = [
        e["kinetic_J"] + e["strain_J"] + e["dissipated_J"] - e["work_J"] for e in energies[1]
    ]
    whole = max(totals[0], *(abs(e["work_J"]) for e in energies[1]))
    drift = max(abs(t - totals[0]) for t in totals) / whole
    print(
        f"turning sector with inertia, {material}, {rim}: "
        f"gap {gap:.1e} of {size:.2e} m, energy drift {drift:.1e}"
    )
    assert size > 1e-4
    assert gap < 1e-8
    assert max(e["kinetic_J"] for e in energies[1]) > 0.01 * whole
    assert (energies[1][-1]["prescribed_work_J"] != 0) == (rim == "moved")
    for one, three in zip(energies[1], energies[3], strict=True):
        for key in ("kinetic_J", "strain_J", "work_J", "dissipated_J", "prescribed_work_J"):
            assert 3 * one[key] == pytest.approx(three[key], abs=1e-8 * 3 * whole), key
    assert drift < 1e-8


# -- 5, 7 and 8: strips of two layers -----------------------------------------------------------


def _strip(folder: Path, name: str, copies: int) -> str:
    """Write ``copies`` cells of 1 m x 1 m side by side, two layers each (rank 0)."""
    from mpi4py import MPI

    n = 6
    path = folder / f"{name}.msh"
    if MPI.COMM_WORLD.rank == 0:
        wide = n * copies
        place = {(i, j): (i / n, j / n) for j in range(n + 1) for i in range(wide + 1)}
        triangles = []
        for i, j in itertools.product(range(wide), range(n)):
            tag, corner = 10 if j < n // 2 else 11, (i + 1, j + 1)
            triangles += [(tag, (i, j), (i + 1, j), corner), (tag, (i, j), corner, (i, j + 1))]
        edges = [(tag, (i, j), (i, j + 1)) for tag, i in ((1, 0), (2, wide)) for j in range(n)]
        edges += [
            (tag, (i, j), (i + 1, j))
            for tag, j in ((3, 0), (4, n), (5, n // 2))
            for i in range(wide)
        ]
        names = {1: "left", 2: "right", 3: "bottom", 4: "top", 5: "joint"}
        _write_mesh(path, place, names, {10: "lower", 11: "upper"}, edges, triangles)
    MPI.COMM_WORLD.barrier()
    return path.name


STRIP = """\
schema_version: 1
name: strip
geometry:
  space: 2d
  regions: [lower, upper]
  boundaries: [left, right, bottom, top]
  interfaces: {joint: {between: [lower, upper]}}
  source: {mesh: @MESH@}
@CONSTRAINTS@materials:
  m:
    regions: [lower, upper]
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
      electrical_conductivity: {expression: "1[S/m]*(1 + 0.05[1/K]*(temperature - 300[K]))"}
physics:
  electric:
    type: electric_currents
@REGIONS@    discretization: {degree: 2}
    boundary_conditions:
@ELECTRIC@
  heat:
    type: heat_transfer
    discretization: {degree: 2}
    initial: {temperature: 300 K}
    boundary_conditions:
      - {type: temperature, boundaries: top, temperature: 300 K}
@HEAT@couplings:
  joule: {type: joule_heating, physics: {electric: electric, heat: heat}}
studies:
  main:
    steps:
      - {@STEP@, solver: {relative_tolerance: 1e-13}, coupling: {tolerance: 1e-12}}
output: {formats: []}
"""


def _cell_constraint(length: float, physics: str = "") -> str:
    listed = f", physics: [{physics}]" if physics else ""
    return (
        "constraints:\n  cell_x: {type: periodic, source: left, target: right, "
        f"translation: [{length} m, 0 m]{listed}}}\n"
    )


@pytest.mark.parametrize("step", ["type: stationary", MARCHES["euler"][0]])
def test_one_cell_and_two_with_the_current_in_one_layer(
    step: str, solve: Solve, shared_dir: Path
) -> None:
    import numpy as np

    wave = "1[V]*(sin(2*pi*x/1[m]) + 0.5*cos(2*pi*x/1[m]))"
    points = [(x, y) for x in (0.0, 0.13, 0.55, 1.0) for y in (0.02, 0.27, 0.48)]
    found = {}
    for copies in (1, 2):
        text = STRIP.replace("@CONSTRAINTS@", _cell_constraint(copies))
        text = text.replace("@REGIONS@", "    regions: [lower]\n").replace("@HEAT@", "")
        text = text.replace(
            "@ELECTRIC@",
            "      - {type: electric_potential, boundaries: bottom, "
            f'electric_potential: {{expression: "{wave}"}}}}\n'
            "      - {type: ground, boundaries: joint}",
        )
        name = f"cells_{copies}"
        mesh = _strip(shared_dir, name, copies)
        report, fields = solve(name, text.replace("@STEP@", step).replace("@MESH@", mesh))
        assert set(_entries(report)) == {"electric", "heat"}
        electric, heat = fields["electric"], fields["heat"]
        assert electric.function_space.mesh is not heat.function_space.mesh
        found[copies] = np.hstack([_values(electric, points), _values(heat, points)])
    gap = np.abs(found[1] - found[2]).max(axis=0)
    rise = found[1][:, 1].max() - 300
    print(f"one cell and two: V {gap[0]:.1e} V, T {gap[1]:.1e} K, rise {rise:.3g} K")
    assert rise > 0.5
    assert gap[0] < 1e-9
    assert gap[1] < 1e-8
    assert found[1][:3] == pytest.approx(found[1][-3:], abs=1e-9)  # the two sides


ACROSS = """\
      - {type: electric_potential, boundaries: bottom, electric_potential: 2 V}
      - {type: ground, boundaries: top}
"""


def test_a_member_with_a_contact_next_to_a_constrained_one(solve: Solve, shared_dir: Path) -> None:
    import numpy as np

    text = STRIP.replace("@REGIONS@", "").replace("@ELECTRIC@\n", ACROSS)
    text = text.replace(
        "@HEAT@",
        "      - {type: thermal_contact, boundaries: joint, contact_resistance: 0.5 m^2*K/W}\n",
    )
    text = text.replace("@STEP@", "type: stationary")
    text = text.replace("@MESH@", _strip(shared_dir, "contact", 1))
    points = [(x, y) for x in (0.0, 0.4, 1.0) for y in (0.1, 0.4, 0.6, 0.9)]
    found = []
    for name, constraints in (("tied", _cell_constraint(1, "electric")), ("free", "")):
        report, fields = solve(name, text.replace("@CONSTRAINTS@", constraints))
        found.append(np.hstack([_values(fields[k], points) for k in ("electric", "heat")]))
        assert ("constraints" in report.manifest["engine"]) == bool(constraints)
    assert found[0][:, 1].max() > 300.3
    volts = found[0][:, 0]
    assert volts[:4] == pytest.approx(volts[-4:], abs=1e-10)  # the two sides
    # Nothing varies in x, so insulated sides give the periodic solution; the discrete ones
    # differ by the mesh error, since the triangles are not symmetric.
    assert np.abs(found[0] - found[1]).max() < 5e-5


def test_a_coupling_that_heats_an_interface_of_a_constrained_member_is_refused(
    write_model: Write, shared_dir: Path
) -> None:
    contact = (
        "      - {type: electrical_contact, boundaries: joint, contact_resistance: 1 ohm*m^2}\n"
    )
    text = STRIP.replace("@REGIONS@", "").replace("@ELECTRIC@\n", ACROSS + contact)
    text = text.replace("@HEAT@", "").replace("@STEP@", "type: stationary")
    text = text.replace("@CONSTRAINTS@", _cell_constraint(1, "heat"))
    text = text.replace("@MESH@", _strip(shared_dir, "joint", 1))
    report = run(write_model("joint", text), shared_dir / "joint")
    [problem] = [str(p) for p in report.problems]
    assert "cell_x on physics heat: a source, a condition or a coupling term on an" in problem


# -- 6: analytic --------------------------------------------------------------------------------


def test_electrodes_on_the_sides_that_are_periodic_for_the_temperature(solve: Solve) -> None:
    """``q = sigma (U/L)^2`` and ``q0 sin(alpha x)``: the closed form of the periodic strip."""
    k, joule, q0, alpha = 2.0, 8.0, 40.0, 2 * math.pi
    text = MMS.replace("@SOURCE@", RECTANGLE).replace("@SIZE@", "0.0625")
    text = text.replace("@FILTER@", "    physics: [heat]").replace("@K@", str(k))
    text = text.replace("@DEGREE@", "2").replace("@FIXED_T@", "bottom, top")
    text = text.replace('{expression: "1[S/m]*(1 + 0.01[1/K]*(temperature - 300[K]))"}', "2 S/m")
    text = text.replace("@FIXED_V@", "left, right").replace("@V@", "2[V]*(1 - x/1[m])")
    text = text.replace("@CURRENT@", "0[A/m^3]*(x/1[m])").replace("@T0@", "300[K] + 0[K/m]*x")
    text = text.replace("@T@", "300[K] + 0[K/m]*x").replace("@LOOP@", "")
    text = text.replace("@HEAT@", f"{q0}[W/m^3]*sin(2*pi*x/1[m])")
    report, fields = solve("strip", text.replace("@STEP@", "type: stationary"))
    points = [(0.0, 0.25), (1.0, 0.25), (0.1, 0.1), (0.35, 0.5), (0.6, 0.8), (0.85, 0.4)]
    exact = [
        300
        + joule * y * (1 - y) / (2 * k)
        + q0
        / (k * alpha**2)
        * (1 - math.cosh(alpha * (y - 0.5)) / math.cosh(alpha / 2))
        * math.sin(alpha * x)
        for x, y in points
    ]
    gap = max(abs(_values(fields["heat"], points)[:, 0] - exact))
    print(f"analytic strip with Joule heat: largest error {gap:.1e} K")
    assert set(_entries(report)) == {"heat"}
    assert gap < 1e-3


# -- 7: balances --------------------------------------------------------------------------------


BALANCED = """\
physics:
  electric:
    type: electric_currents
    discretization: {degree: @DEGREE@}
    boundary_conditions:
      - type: electric_potential
        boundaries: bottom
        electric_potential: {expression: "4[V]*(1 + 0.5*sin(2*pi*x/1[m]))"}
      - {type: ground, boundaries: top}
  heat:
    type: heat_transfer
    discretization: {degree: @DEGREE@}
    initial: {temperature: 300 K}
    boundary_conditions:
      - {type: temperature, boundaries: top, temperature: 300 K}
      - type: convection
        boundaries: bottom
        heat_transfer_coefficient: 5 W/(m^2*K)
        external_temperature: 295 K
"""


def _rows(path: Path) -> list[dict[str, str]]:
    """Rows of a CSV file, read on rank 0."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    found: list[dict[str, str]] = comm.bcast(rows, root=0)
    return found


@pytest.mark.parametrize("matching", [True, False], ids=["matching", "uneven"])
@pytest.mark.parametrize("transient", [False, True], ids=["stationary", "transient"])
def test_balances_of_heat_and_current(
    matching: bool, transient: bool, solve: Solve, shared_dir: Path
) -> None:
    """A constant satisfies the constraint, so the balance is exact on any sides.

    As long as no target node follows a prescribed corner, whose reaction lacks that node's
    share (as for a physics on its own): the uneven target side is the coarser one, and the
    elements are linear.
    """
    name = f"balance_{matching}_{transient}"
    source = RECTANGLE
    if not matching:
        _uneven_square(shared_dir / f"{name}.msh", 11, 8)
        source = f"{{mesh: {name}.msh}}"
    step = "type: transient, span: {end: 0.3 s, step: 0.1 s}" if transient else "type: stationary"
    text = _mms(SINE, COSINE, degree=2, size=0.125, step=step, source=source)
    before, after = text.index("physics:\n"), text.index("couplings:\n")
    output = (
        "output:\n  formats: []\n  region_integrals:\n"
        '    stored: {expression: "1[J/(m^3*K)]*temperature", physics: heat}\n'
    )
    if transient:
        output += "  boundary_series: true\n"
    physics = BALANCED.replace("@DEGREE@", "2" if matching else "1")
    report, _ = solve(name, text[:before] + physics + text[after:] + output)
    assert report.result is not None
    flows = {(q.name, q.boundary): q.value for q in report.result.boundary_quantities}
    assert set(flows) == {
        (quantity, side) for quantity in ("current", "heat_flow") for side in ("bottom", "top")
    }  # none on the periodic sides
    current = flows["current", "bottom"], flows["current", "top"]
    [entry] = report.manifest["engine"]["coupling"]
    if transient:
        [series] = [q for q in entry["quantity_series"]["series"] if q["region"] is None]
        power = series["values"]
        stored = [
            float(row["value"])
            for row in _rows(shared_dir / name / "main_heat_regions.csv")
            if not row["region"]
        ]
        leaving = [0.0] * 4
        for row in _rows(shared_dir / name / "main_heat_boundaries.csv"):
            leaving[round(float(row["time [s]"]) / 0.1)] += float(row["value"])
        gaps = [power[n] - leaving[n] - (stored[n] - stored[n - 1]) / 0.1 for n in range(1, 4)]
    else:
        power = [q["value"] for q in entry["quantities"] if q["region"] is None]
        gaps = [power[0] - flows["heat_flow", "bottom"] - flows["heat_flow", "top"]]
    print(f"{name}: power {power[-1]:.6g} W/m, heat gaps {gaps}, current {current}")
    assert power[-1] > 20
    assert max(map(abs, gaps)) < 1e-8 * power[-1]
    assert sum(current) == pytest.approx(0, abs=1e-8 * abs(current[0]))


def test_the_monolithic_strategy_is_refused(write_model: Write, shared_dir: Path) -> None:
    text = _mms(SINE, COSINE, degree=1, size=0.5)
    path = write_model("mono", text.replace("steps:", "coupling_strategy: monolithic\n    steps:"))
    problems = [str(p) for p in validate(path).problems]
    assert len(problems) == 2  # one of each physics
    for problem in problems:
        assert "periodic constraint(s) cell_x" in problem
        assert "use coupling_strategy: segregated" in problem

    plain = write_model("segregated", text)
    report = validate(plain)
    assert report.model is not None and report.document is not None
    model = report.model
    mesh = GmshMesher().mesh(model, report.document.geometry.source, plain.parent)
    [step] = model.studies[0].steps
    plan = model.solve_plan(model.studies[0], step)
    groups = [tuple(str(label) for label in group) for group in plan.groups]
    labels = [label for group in groups for label in group]
    with pytest.raises(SimulationError, match="use coupling_strategy: segregated"):
        backend.solve_cluster(
            model,
            dict.fromkeys(labels, mesh),
            step,
            groups,
            plan.settings,
            "monolithic",
            shared_dir,
            {label: label for label in labels},
            {},
            {},
            0.0,
            {},
            [],
        )
