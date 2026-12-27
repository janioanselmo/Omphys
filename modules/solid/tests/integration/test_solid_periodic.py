"""Periodic conditions on a vector field: linear elasticity (ADR 0052, decision 8, case 5).

The constraint is the core's (``constraints:`` in the model, ``dolfinx_mpc`` in
the FEniCSx backend); with a translation every displacement component of the
target follows the source. Plane strain, ``E = 10 Pa``, ``nu = 0.3``, on the unit
square periodic in x, the exact displacement prescribed on y = 0 and y = 1.

1. MMS, stationary: ``u = (sin(2 pi x) cos(pi y), cos(2 pi x) y^2)`` (m). Its
   stress is periodic in x but ``sigma_xx`` is not zero at x = 0, 1, so a free
   (natural) side would give another field. L2 rates P1 -> 2, P2 -> 3; H1 rates
   P1 -> 1, P2 -> 2.
2. MMS in time, generalized-alpha (``rho_inf = 0.8``): ``u = cos(t) (y^2, y^2)``.
   Its traction on x = 0 and x = 1 is not zero (``sigma_xx = 2 lambda y cos t``),
   so a free side would give another motion; the periodic sides carry it from one
   to the other. P2 holds ``u`` exactly, so the error is the scheme's alone:
   rate 2. The solid is soft (``E = 0.1 Pa``), so that the free modes the
   steps excite are resolved (with 10 Pa the error at t = 1 s was not monotone
   in dt at these steps). (A displacement that varies in x and is periodic with a periodic
   stress is not a quadratic, so P2 cannot hold it, and on a coarse mesh the
   spatial error hid the time rate.)
3. Generalized-alpha with Newton's method: a neo-Hookean strip periodic in x,
   fixed at the bottom, started with a velocity periodic in x, ``rho_inf = 1``:
   ``kinetic + strain`` stays at its start to Newton's tolerance (the discrete
   gradient) and the two periodic sides move alike.

Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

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

E, NU = 10.0, 0.3  # Pa, dimensionless
MU = E / (2 * (1 + NU))  # Pa
LAM = E * NU / ((1 + NU) * (1 - 2 * NU))  # Pa

MODEL = """\
schema_version: 1
name: periodic_solid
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
    properties: {{youngs_modulus: {E} Pa, poissons_ratio: {NU}, density: 1 kg/m^3}}
physics:
  solid:
    type: solid_mechanics
    discretization: {{degree: {degree}}}
{extra}
    boundary_conditions:
      - type: prescribed_displacement
        boundaries: [bottom, top]
        displacement_x: {{expression: "({ux})*1[m]"}}
        displacement_y: {{expression: "({uy})*1[m]"}}
    sources:
      - type: body_force
        regions: cell
        force_density_x: {{expression: "({fx})*1[N/m^3]"}}
        force_density_y: {{expression: "({fy})*1[N/m^3]"}}
studies:
  main:
    steps:
      - {step}
"""

X, Y = "(x/1[m])", "(y/1[m])"
K = "(2*pi)"
S, C = f"sin({K}*{X})", f"cos({K}*{X})"
SY, CY = f"sin(pi*{Y})", f"cos(pi*{Y})"


def _model(**values: Any) -> str:
    return MODEL.format(**{"E": E, "NU": NU, **values})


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
        "main_solid",
        states,
        constrained=constrained,
    )
    return states["solid"], constrained


def _errors(uh: Any, exact: Any, degree: int) -> tuple[float, float]:
    """L2 error and H1 seminorm error of ``uh`` against the UFL vector ``exact``."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    domain = uh.function_space.mesh
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    e = uh - exact
    values = [
        fem.assemble_scalar(fem.form(ufl.inner(e, e) * dx)),
        fem.assemble_scalar(fem.form(ufl.inner(ufl.grad(e), ufl.grad(e)) * dx)),
    ]
    l2, h1 = (float(np.sqrt(domain.comm.allreduce(v, op=MPI.SUM))) for v in values)
    return l2, h1


# -- 1: stationary MMS ----------------------------------------------------------------------

UX, UY = f"{S}*{CY}", f"{C}*{Y}^2"
FX = (
    f"{MU}*({K}^2 + pi^2)*{S}*{CY} + {LAM + MU}*({K}^2*{S}*{CY} + 2*{K}*{S}*{Y})"  # -(div sigma)_x
)
FY = f"{MU}*({K}^2*{C}*{Y}^2 - 2*{C}) + {LAM + MU}*({K}*pi*{C}*{SY} - 2*{C})"


@pytest.mark.parametrize(
    ("degree", "sizes"),
    [(1, (1 / 8, 1 / 16, 1 / 32)), (2, (1 / 4, 1 / 8, 1 / 16))],
    ids=["p1", "p2"],
)
def test_stationary_mms_periodic_in_x(
    degree: int,
    sizes: tuple[float, ...],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    import numpy as np
    import ufl

    errors, dofs = [], []
    for n, size in enumerate(sizes):
        name = f"static_{degree}_{n}"
        text = _model(
            size=size,
            degree=degree,
            extra="",
            ux=UX,
            uy=UY,
            fx=FX,
            fy=FY,
            step="{type: stationary}",
        )
        uh, [record] = _solve(write_model(name, text), shared_dir / name)
        x = ufl.SpatialCoordinate(uh.function_space.mesh)
        s, c = ufl.sin(2 * ufl.pi * x[0]), ufl.cos(2 * ufl.pi * x[0])
        exact = ufl.as_vector([s * ufl.cos(ufl.pi * x[1]), c * x[1] ** 2])
        errors.append(_errors(uh, exact, degree))
        dofs.append(uh.function_space.dofmap.index_map.size_global)
        assert record["masters"] == "matching"
        assert record["slave_dofs"] > 0
    l2, h1 = (
        float(-2 * np.polyfit(np.log(dofs), np.log([e[i] for e in errors]), 1)[0])
        for i in range(2)
    )
    print(f"periodic elasticity MMS P{degree}: L2 {l2:.3f}, H1 {h1:.3f}, {errors}")
    assert l2 == pytest.approx(degree + 1, abs=0.2), (l2, errors, dofs)
    assert h1 == pytest.approx(degree, abs=0.2), (h1, errors, dofs)


def test_every_component_of_the_target_follows_the_source(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    import numpy as np
    from dolfinx import fem, geometry
    from mpi4py import MPI

    text = _model(
        size=0.125, degree=2, extra="", ux=UX, uy=UY, fx=FX, fy=FY, step="{type: stationary}"
    )
    uh, [record] = _solve(write_model("components", text), shared_dir / "components")
    domain = uh.function_space.mesh
    comm = domain.comm
    # two slaves per target node off the Dirichlet corners: one per component
    scalar, _ = uh.function_space.sub(0).collapse()
    inner = fem.locate_dofs_geometrical(
        scalar, lambda x: np.isclose(x[0], 1.0) & (x[1] > 1e-9) & (x[1] < 1 - 1e-9)
    )
    owned = int(np.count_nonzero(inner < scalar.dofmap.index_map.size_local))
    assert record["slave_dofs"] == 2 * comm.allreduce(owned, op=MPI.SUM)
    ys = np.linspace(0.05, 0.95, 7)
    points = np.array([[x, y, 0.0] for x in (0.0, 1.0) for y in ys])
    tree = geometry.bb_tree(domain, domain.topology.dim)
    cells = geometry.compute_colliding_cells(
        domain, geometry.compute_collisions_points(tree, points), points
    )
    local: dict[int, Any] = {}
    for i in range(len(points)):
        found = cells.links(i)
        if len(found):
            local[i] = uh.eval(points[i], found[:1])
    values: dict[int, Any] = {}
    for part in comm.allgather(local):
        for i, value in part.items():
            values.setdefault(i, value)
    left = np.array([values[i] for i in range(len(ys))])
    right = np.array([values[len(ys) + i] for i in range(len(ys))])
    print(f"periodic elasticity, largest side difference {np.max(np.abs(left - right)):.1e} m")
    assert np.max(np.abs(left - right)) < 1e-10, (left, right)
    assert np.max(np.abs(left)) > 0.1  # both components move


# -- 2: generalized-alpha MMS in time --------------------------------------------------------

E_SOFT = 0.1  # Pa: the free modes the steps excite are resolved (wave speed 0.35 m/s)
MU_SOFT, LAM_SOFT = MU * E_SOFT / E, LAM * E_SOFT / E  # Pa
UX3 = UY3 = f"cos(t/1[s])*{Y}^2"
FX3 = f"-cos(t/1[s])*({Y}^2 + {2 * MU_SOFT})"  # rho u'' - (div sigma)_x
FY3 = f"-cos(t/1[s])*({Y}^2 + {2 * MU_SOFT + 2 * (LAM_SOFT + MU_SOFT)})"
INITIAL = (
    f'    initial: {{displacement_x: {{expression: "{Y}^2*1[m]"}}, '
    f'displacement_y: {{expression: "{Y}^2*1[m]"}}}}'
)


def test_generalized_alpha_time_rate_with_a_periodic_constraint(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    import ufl

    errors = []
    for n, dt in enumerate((1 / 4, 1 / 8, 1 / 16)):
        step = "{type: transient, span: {end: 1 s, step: " + str(dt) + " s}, spectral_radius: 0.8}"
        text = _model(
            E=E_SOFT,
            size=0.25,
            degree=2,
            extra="    dynamics: dynamic\n" + INITIAL,
            ux=UX3,
            uy=UY3,
            fx=FX3,
            fy=FY3,
            step=step,
        )
        uh, [record] = _solve(write_model(f"alpha_{n}", text), shared_dir / f"alpha_{n}")
        x = ufl.SpatialCoordinate(uh.function_space.mesh)
        exact = math.cos(1.0) * ufl.as_vector([x[1] ** 2, x[1] ** 2])
        errors.append(_errors(uh, exact, 2)[0])
        assert record["masters"] == "matching"
        assert record["slave_dofs"] > 0
    rates = [math.log2(a / b) for a, b in itertools.pairwise(errors)]
    print(f"periodic elastodynamics, generalized-alpha: rates {rates}, errors {errors}")
    assert rates[-1] == pytest.approx(2.0, abs=0.15), (rates, errors)


# -- 3: generalized-alpha with Newton's method -----------------------------------------------

STRIP = """\
schema_version: 1
name: periodic_swing
geometry:
  space: 2d
  regions: [strip]
  boundaries: [left, right, bottom]
  source:
    primitive: rectangle
    size: [1 m, 0.25 m]
    sides: {left: xmin, right: xmax, bottom: ymin}
mesh: {max_size: 62.5 mm}
constraints:
  strip_x: {type: periodic, source: left, target: right, translation: [1 m, 0 m]}
materials:
  m:
    regions: strip
    properties: {youngs_modulus: 1e5 Pa, poissons_ratio: 0.3, density: 1 kg/m^3}
physics:
  solid:
    type: solid_mechanics
    options: {material_model: neo_hookean}
    discretization: {degree: 2}
    dynamics: dynamic
    boundary_conditions:
      - {type: fixed, boundaries: bottom}
    initial:
      velocity_x: {expression: "20[m/s]*y/1[m]*cos(2*pi*x/1[m])"}
      velocity_y: {expression: "10[m/s]*y/1[m]*sin(2*pi*x/1[m])"}
studies:
  main:
    steps:
      - type: transient
        span: {end: 0.05 s, step: 0.0025 s}
        spectral_radius: 1
        solver: {relative_tolerance: 1e-12}
probes:
  left: {point: [0 m, 0.25 m]}
  right: {point: [1 m, 0.25 m]}
"""


def test_newton_generalized_alpha_conserves_energy_with_a_periodic_constraint(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    report = run(write_model("swing", STRIP), shared_dir / "swing")
    assert report.ok, [str(p) for p in report.problems]
    [entry] = report.manifest["engine"]["dynamics"]
    assert entry["energy_conserving"] is True
    totals = [e["kinetic_J"] + e["strain_J"] for e in entry["energies"]]
    deviation = max(abs(t - totals[0]) for t in totals) / totals[0]
    strain = max(e["strain_J"] for e in entry["energies"])
    rows = probe_rows(shared_dir / "swing" / "main_solid_probes.csv")
    by_time: dict[str, dict[str, tuple[float, float]]] = {}
    for r in rows:
        by_time.setdefault(r["time [s]"], {})[r["probe"]] = (
            float(r["displacement[0] [m]"]),
            float(r["displacement[1] [m]"]),
        )
    gap = max(
        abs(a - b)
        for pair in by_time.values()
        for a, b in zip(pair["left"], pair["right"], strict=True)
    )
    largest = max(abs(v) for pair in by_time.values() for v in pair["left"])
    print(
        f"periodic neo-Hookean strip: energy deviation {deviation:.2e}, strain up to "
        f"{strain:.3e} J/m of {totals[0]:.3e}, displacement up to {largest:.3e} m, "
        f"side gap {gap:.1e}"
    )
    assert strain > 0.1 * totals[0]  # a real exchange of kinetic and strain energy
    assert deviation < 1e-8
    assert gap < 1e-10 * max(largest, 1e-30)
    [constraint] = report.manifest["engine"]["constraints"]
    assert constraint["physics"] == "solid"


@pytest.mark.parametrize("material", ["linear_elastic", "neo_hookean"])
def test_work_of_a_base_that_moves_under_periodic_sides(
    material: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """The base holds the corners of both sides: their forces are counted once each.

    ``dynamics`` is that of :data:`STRIP`; the base shakes in both directions, by an amount
    that varies along it, so that the corners move and the ties carry forces.
    """
    text = STRIP.replace("{material_model: neo_hookean}", f"{{material_model: {material}}}")
    base = "0.02[m]*sin(60[1/s]*t)^2"
    text = text.replace(
        "{type: fixed, boundaries: bottom}",
        "{type: prescribed_displacement, boundaries: bottom, "
        f'displacement_x: {{expression: "{base}*(1 + 0.3*cos(2*pi*x/1[m]))"}}, '
        f'displacement_y: {{expression: "-{base}"}}}}',
    )
    name = f"shaken_base_{material}"
    report = run(write_model(name, text), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    [entry] = report.manifest["engine"]["dynamics"]
    rows = entry["energies"]
    totals = [e["kinetic_J"] + e["strain_J"] + e["dissipated_J"] - e["work_J"] for e in rows]
    size = max(abs(e["work_J"]) for e in rows)
    gap = max(abs(t - totals[0]) for t in totals) / size
    print(f"periodic, base that moves, {material}: work up to {size:.3e} J/m, balance {gap:.1e}")
    assert all(e["work_J"] == e["prescribed_work_J"] for e in rows)
    assert size > 0.01 * totals[0]
    assert gap < 1e-9
