"""Periodic conditions on transient heat conduction (ADR 0052, decision 8, case 6; rule 6).

The constraint is the core's; heat exercises the θ steps (linear, and Newton's
method with a temperature-dependent conductivity).

1. MMS in time: ``T = 300 + 10 cos(t) w``, ``w = 10 p(x) + y^2``,
   ``p = x (1 - x) (1 - 2x)`` (x, y in m, t in s) on the unit square, periodic
   in x, Dirichlet from ``T`` on y = 0 and y = 1. ``p`` and ``p'`` take the
   same values at x = 0 and x = 1, so ``T`` solves the periodic problem, while
   its normal flux there is not zero (a natural condition would give another
   field). ``T`` is a cubic in space, so P3 represents it exactly and the error
   is the scheme's alone: backward Euler -> 1, Crank-Nicolson -> 2, with a
   constant and a temperature-dependent conductivity. The conductivity is small
   (0.1 W/(m K)), so the slowest mode decays slowly and the error is the
   accumulated truncation error (with 2 W/(m K) Crank-Nicolson's error at
   these steps fell faster than dt^2, before its asymptotic range).
2. MMS in space: ``T = 300 + 10 (1 + t) w`` with the trigonometric ``w`` of the
   stationary test, linear in time (backward Euler is exact in time): L2 rates
   P1 -> 2, P2 -> 3; H1 rates P1 -> 1, P2 -> 2.
3. Analytic: a decaying mode of the periodic strip ``[0, L] x [0, H]``,
   ``T = 300 + 10 exp(-lambda t) sin(alpha x) sin(pi y / H)``, ``alpha = 2 pi / L``,
   ``lambda = k (alpha^2 + (pi / H)^2) / (rho c_p)``, ``T = 300 K`` on y = 0, H,
   through ``omphys run`` with probes (Crank-Nicolson).

Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import itertools
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.infrastructure.fenicsx.backend import FenicsxSolverBackend
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx_mpc")

MODEL = """\
schema_version: 1
name: periodic_transient
geometry:
  space: 2d
  regions: [cell]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{left: xmin, right: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: {size} m}}
constraints:
  cell_x: {{type: periodic, source: left, target: right, translation: [1 m, 0 m]}}
materials:
  m:
    regions: cell
    properties:
      thermal_conductivity: {k}
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    initial: {{temperature: {{expression: "{initial}"}}}}
    boundary_conditions:
      - type: temperature
        boundaries: [bottom, top]
        temperature: {{expression: "{exact}"}}
    sources:
      - type: heat_source
        regions: cell
        power_density: {{expression: "{source}"}}
studies:
  main:
    steps:
      - type: transient
        span: {{end: {end} s, step: {dt} s}}
        scheme: {scheme}
        solver: {{relative_tolerance: 1e-11}}
"""

# -- 1: MMS in time, exact in space --------------------------------------------------------

X, Y, G, DG = "(x/1[m])", "(y/1[m])", "cos(t/1[s])", "(-sin(t/1[s]))"
P = f"({X} - 3*{X}^2 + 2*{X}^3)"  # x (1 - x) (1 - 2x)
DP = f"(1 - 6*{X} + 6*{X}^2)"
W = f"(10*{P} + {Y}^2)"
LAP_W = f"(120*{X} - 58)"  # Lap(w), m^-2 dropped
CUBIC = f"300[K] + 10[K]*{G}*{W}"
STORED = f"1[J/(m^3*K)]*10[K]*{DG}*{W}/1[s]"
CUBIC_LINEAR = ("0.1 W/(m*K)", f"{STORED} - 0.1[W/(m*K)]*10[K/m^2]*{G}*{LAP_W}")
CUBIC_NONLINEAR = (
    '{expression: "0.1[W/(m*K)]*(1 + 0.01[1/K]*(temperature - 300[K]))"}',
    f"{STORED} - 0.1[W/(m*K)]*(1 + 0.1*{G}*{W})*10[K/m^2]*{G}*{LAP_W}"
    f" - 0.001[W/(m*K^2)]*100[K^2/m^2]*{G}^2*(100*{DP}^2 + 4*{Y}^2)",
)


def _solve(path: Path, out: Path) -> tuple[Any, list[dict[str, Any]]]:
    """Mesh and solve the model's only physics with the backend; return the field and record."""
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    states: dict[str, Any] = {}
    constrained: list[dict[str, Any]] = []
    FenicsxSolverBackend()._solve_one(
        model,
        mesh,
        model.physics[0],
        model.studies[0].steps[0],
        out,
        "main_heat",
        states,
        constrained=constrained,
    )
    return states["heat"], constrained


def _errors(uh: Any, exact: Any, degree: int) -> tuple[float, float]:
    """L2 error and H1 seminorm error of ``uh`` against the UFL expression ``exact``."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    domain = uh.function_space.mesh
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    e = uh - exact
    values = [
        fem.assemble_scalar(fem.form(e**2 * dx)),
        fem.assemble_scalar(fem.form(ufl.inner(ufl.grad(e), ufl.grad(e)) * dx)),
    ]
    l2, h1 = (float(np.sqrt(domain.comm.allreduce(v, op=MPI.SUM))) for v in values)
    return l2, h1


def _cubic_exact(uh: Any, t: float) -> Any:
    import ufl

    x = ufl.SpatialCoordinate(uh.function_space.mesh)
    p = x[0] - 3 * x[0] ** 2 + 2 * x[0] ** 3
    return 300 + 10 * math.cos(t) * (10 * p + x[1] ** 2)


@pytest.mark.parametrize(
    ("scheme", "order", "material"),
    [
        ("backward_euler", 1, CUBIC_LINEAR),
        ("crank_nicolson", 2, CUBIC_LINEAR),
        ("backward_euler", 1, CUBIC_NONLINEAR),
        ("crank_nicolson", 2, CUBIC_NONLINEAR),
    ],
    ids=["euler", "crank-nicolson", "euler-nonlinear", "crank-nicolson-nonlinear"],
)
def test_time_rates_with_a_periodic_constraint(
    scheme: str,
    order: int,
    material: tuple[str, str],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    errors = []
    steps = (1 / 4, 1 / 8, 1 / 16)
    for n, dt in enumerate(steps):
        name = f"time_{scheme}_{len(material[0])}_{n}"
        text = MODEL.format(
            size=0.25,
            degree=3,
            k=material[0],
            initial=CUBIC.replace("t/1[s]", "0"),
            exact=CUBIC,
            source=material[1],
            end=1,
            dt=dt,
            scheme=scheme,
        )
        uh, [record] = _solve(write_model(name, text), shared_dir / name)
        errors.append(_errors(uh, _cubic_exact(uh, 1.0), 3)[0])
        assert record["masters"] == "matching"
        assert record["slave_dofs"] > 0
    rates = [math.log2(a / b) for a, b in itertools.pairwise(errors)]
    print(f"periodic transient {scheme} {material[0][:8]}: rates {rates}, errors {errors}")
    assert rates[-1] == pytest.approx(order, abs=0.15), (rates, errors)


# -- 2: MMS in space ----------------------------------------------------------------------------

A, B = "(2*pi*x/1[m])", "(pi*y/1[m])"
WT = f"(sin({A})*cos({B}) + {Y}*cos({A}))"
LAPLACIAN = f"(5*pi^2*sin({A})*cos({B}) + 4*pi^2*{Y}*cos({A}))"  # -Lap(w), m^-2 dropped
LINEAR_IN_TIME = f"300[K] + 10[K]*(1 + t/1[s])*{WT}"
LINEAR_SOURCE = f"1[J/(m^3*K)]*10[K]*{WT}/1[s] + 2[W/(m*K)]*10[K/m^2]*(1 + t/1[s])*{LAPLACIAN}"


@pytest.mark.parametrize(
    ("degree", "sizes"),
    [(1, (1 / 8, 1 / 16, 1 / 32)), (2, (1 / 4, 1 / 8, 1 / 16))],
    ids=["p1", "p2"],
)
def test_space_rates_with_a_periodic_constraint(
    degree: int,
    sizes: tuple[float, ...],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    import numpy as np
    import ufl

    errors, dofs = [], []
    for n, size in enumerate(sizes):
        name = f"space_{degree}_{n}"
        text = MODEL.format(
            size=size,
            degree=degree,
            k="2 W/(m*K)",
            initial=LINEAR_IN_TIME.replace("t/1[s]", "0"),
            exact=LINEAR_IN_TIME,
            source=LINEAR_SOURCE,
            end=1,
            dt=0.5,
            scheme="backward_euler",
        )
        uh, _ = _solve(write_model(name, text), shared_dir / name)
        x = ufl.SpatialCoordinate(uh.function_space.mesh)
        a, b = 2 * ufl.pi * x[0], ufl.pi * x[1]
        exact = 300 + 20 * (ufl.sin(a) * ufl.cos(b) + x[1] * ufl.cos(a))  # t = 1 s
        errors.append(_errors(uh, exact, degree))
        dofs.append(uh.function_space.dofmap.index_map.size_global)
    l2, h1 = (
        float(-2 * np.polyfit(np.log(dofs), np.log([e[i] for e in errors]), 1)[0])
        for i in range(2)
    )
    print(f"periodic transient MMS P{degree}: L2 {l2:.3f}, H1 {h1:.3f}, {errors}")
    assert l2 == pytest.approx(degree + 1, abs=0.2), (l2, errors, dofs)
    assert h1 == pytest.approx(degree, abs=0.2), (h1, errors, dofs)


# -- 3: analytic decaying mode ----------------------------------------------------------------

K, RHO_C, LENGTH, HEIGHT, END = 2.0, 1000.0, 1.0, 0.5, 5.0  # W/(m*K), J/(m^3*K), m, m, s
ALPHA = 2 * math.pi / LENGTH
DECAY = K * (ALPHA**2 + (math.pi / HEIGHT) ** 2) / RHO_C  # 1/s
PROBES = [(0.0, 0.25), (1.0, 0.25), (0.1, 0.1), (0.35, 0.25), (0.6, 0.4), (0.85, 0.2)]

STRIP = f"""\
schema_version: 1
name: strip_transient
geometry:
  space: 2d
  regions: [strip]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [{LENGTH} m, {HEIGHT} m]
    sides: {{left: xmin, right: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: 0.0625 m}}
constraints:
  strip_x: {{type: periodic, source: left, target: right, translation: [{LENGTH} m, 0 m]}}
materials:
  m:
    regions: strip
    properties:
      thermal_conductivity: {K} W/(m*K)
      density: {RHO_C} kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    initial:
      temperature: {{expression: "300[K] + 10[K]*sin(2*pi*x/{LENGTH}[m])*sin(pi*y/{HEIGHT}[m])"}}
    boundary_conditions:
      - {{type: temperature, boundaries: [bottom, top], temperature: 300 K}}
studies:
  main:
    steps:
      - type: transient
        span: {{end: {END} s, step: 0.25 s}}
        scheme: crank_nicolson
probes:
@PROBES@
"""


def _strip_exact(x: float, y: float, t: float) -> float:
    """``T(x, y, t)`` of case 3, in K."""
    return 300 + 10 * math.exp(-DECAY * t) * math.sin(ALPHA * x) * math.sin(math.pi * y / HEIGHT)


def _final_probes(path: Path) -> list[float]:
    """Temperatures at the probes at the last instant, read on rank 0 and shared."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    values = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        last = max(float(r["time [s]"]) for r in rows)
        assert last == pytest.approx(END)
        values = [float(r["temperature [K]"]) for r in rows if float(r["time [s]"]) == last]
    found: list[float] = comm.bcast(values, root=0)
    return found


def test_analytic_decaying_mode_of_a_periodic_strip(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    probes = "\n".join(f"  p{i}: {{point: [{x} m, {y} m]}}" for i, (x, y) in enumerate(PROBES))
    report = run(
        write_model("strip_transient", STRIP.replace("@PROBES@", probes)), shared_dir / "s"
    )
    assert report.ok, [str(p) for p in report.problems]
    values = _final_probes(shared_dir / "s" / "main_heat_probes.csv")
    gaps = [v - _strip_exact(x, y, END) for (x, y), v in zip(PROBES, values, strict=True)]
    largest = max(map(abs, gaps))
    print(f"periodic strip, decaying mode (CN, P2): largest probe error {largest:.2e} K")
    assert values[0] == pytest.approx(values[1], abs=1e-9)  # the two sides agree
    assert largest < 1e-2, gaps  # the mode's amplitude is 4.5 K at the end
    [entry] = report.manifest["engine"]["constraints"]
    assert (entry["physics"], entry["study"], entry["step"]) == ("heat", "main", 1)
    assert entry["masters"] == "matching"
