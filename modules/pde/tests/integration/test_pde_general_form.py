"""The general-form PDE: flux, source and storage (ADR 0026, PR 6; CLAUDE.md rule 6).

Space: a regularised p-Laplacian (p = 3) with a field-dependent source,
solved by Newton's method; the source and the boundary flux that make ``u_m``
exact are written here from the **strong** operator
``div Gamma(u_m) - F(u_m)``, not taken from the formulation. Expected L2 rates
p + 1, P1 and P2.

Storage in space: a transient with ``S = (2 + x) u`` (spatially varying, not
unit) and a manufactured solution linear in time, which the time scheme
integrates exactly, so the error at the end is the spatial one: rates p + 1.

Storage in time: a nonlinear storage ``S = (2 + x) u + 0.1 u^2`` with a
conservative convection in the flux and a source in ``u``, through the
backend's time integration with the formulation's ``storage`` form:
backward Euler -> 1, Crank-Nicolson -> 2.

Analytic: ``c du/dt = D d2u/dx2`` written as ``storage: c u``, ``flux: -D du/dx``
on ``[0, L]`` with ``u = 0`` at both ends and ``u(x, 0) = sin(pi x / L)``:
``u = exp(-t / tau) sin(pi x / L)`` with ``tau = c L^2 / (D pi^2)``, the time
constant scaled by ``c``; through ``omphys run``, whose manifest records the
storage term with its unit.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import SolverSettings, Stationary, Transient
from omphys.infrastructure.fenicsx import FenicsxContext, integrate
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_pde.infrastructure.fenicsx import PdeFenicsxFormulation

pytestmark = pytest.mark.integration

SPACE_MODEL = """\
schema_version: 1
name: general_mms
geometry:
  space: 2d
  regions: [body]
  boundaries: [fixed, fed]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{fixed: [xmin, ymin, ymax], fed: xmax}}
mesh: {{max_size: {max_size} m}}
materials: {{}}
physics:
  eq:
    type: pde
    equation:
      form: general
      field: u
      unit: 1
      source_unit: 1/m^2
      coefficients:
{coefficients}
    boundary_conditions:
      - {{type: dirichlet, boundaries: fixed, u: 0}}
      - {{type: flux, boundaries: fed, flux: 0.5 1/m, absorption: 1 1/m}}
{initial}studies:
  main: {{steps: [{step}]}}
"""

P_LAPLACIAN = """\
        flux:
          - {expression: "-(1 + x/1[m] + sqrt(1[1/m^2] + diff(u, x)^2 + diff(u, y)^2)*1[m])\
*diff(u, x)"}
          - {expression: "-(1 + x/1[m] + sqrt(1[1/m^2] + diff(u, x)^2 + diff(u, y)^2)*1[m])\
*diff(u, y)"}
        source: {expression: "1[1/m^2] - u^3*1[1/m^2]"}"""

WITH_STORAGE = """\
        storage: {expression: "(2 + x/1[m])*u*1[s/m^2]"}
        flux:
          - {expression: "-(1 + 0.5*u^2)*diff(u, x)"}
          - {expression: "-(1 + 0.5*u^2)*diff(u, y)"}"""


type Laws = Callable[[Any, Any], tuple[Any, Any, Callable[[Any], Any] | None]]
"""Flux and source at ``(x, u)``, and the storage as a function of ``u`` (or ``None``)."""


def _p_laplacian(x: Any, u: Any) -> tuple[Any, Any, Callable[[Any], Any] | None]:
    """Flux and source of :data:`P_LAPLACIAN`, in UFL; no storage."""
    import ufl

    grad = ufl.grad(u)
    k = 1 + x[0] + ufl.sqrt(1 + ufl.dot(grad, grad))
    return -k * grad, 1 - u**3, None


def _with_storage(x: Any, u: Any) -> tuple[Any, Any, Callable[[Any], Any] | None]:
    """Flux, source and storage of :data:`WITH_STORAGE`, in UFL."""
    import ufl

    return -(1 + 0.5 * u**2) * ufl.grad(u), 0.0, lambda w: (2 + x[0]) * w


def _setup(path: Path) -> tuple[Any, Any, Any]:
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    step = model.studies[0].steps[0]
    return FenicsxContext(model, mesh, setup, step), setup, step


def _manufactured(context: Any, exact: Any, rate: Any, laws: Laws) -> tuple[Any, Any]:
    """Return the domain source and the extra inward boundary flux on ``fed`` that make ``exact``.

    ``rate`` is d(exact)/dt; the storage's rate is dS/du * rate (UFL ``diff``).
    """
    import ufl

    x = ufl.SpatialCoordinate(context.mesh)
    flux, source, storage = laws(x, exact)
    stored: Any = 0.0
    if storage is not None:  # dS/dt = dS/du du/dt
        variable = ufl.variable(exact)
        stored = ufl.diff(storage(variable), variable) * rate
    domain = stored + ufl.div(flux) - source
    n = ufl.FacetNormal(context.mesh)
    # -n . Gamma(u_m) = g + extra - q u_m on ``fed``, with g = 0.5 and q = 1
    extra = -ufl.dot(flux, n) + exact - 0.5
    return domain, extra


def _exact_2d(x: Any) -> Any:
    import ufl

    return ufl.sin(ufl.pi * x[1]) * (x[0] + ufl.sin(2 * x[0]))


def _l2(context: Any, u: Any, exact: Any, degree: int) -> float:
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((u - exact) ** 2 * dx))
    return float(np.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM)))


def _stationary_error(path: Path, degree: int) -> float:
    import ufl
    from dolfinx import fem

    from omphys.infrastructure.fenicsx.backend import petsc_options
    from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver, newton_options

    context, setup, step = _setup(path)
    assert isinstance(step, Stationary)
    formulation = PdeFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)
    u = fem.Function(forms.space)
    terms = formulation.nonlinear(context, setup, u)
    assert terms is not None  # the flux reads the field: Newton's method

    exact = _exact_2d(ufl.SpatialCoordinate(context.mesh))
    source, extra = _manufactured(context, exact, 0.0, _p_laplacian)
    v = ufl.TestFunction(forms.space)
    fed = context.ds([Identifier("fed")])
    residual = ufl.action(forms.a, u) - forms.L + terms.form
    residual = residual - source * v * context.dx() - extra * v * fed

    settings = SolverSettings(relative_tolerance=1e-12, absolute_tolerance=1e-12)
    options = newton_options(settings, petsc_options(settings))
    NewtonSolver(residual, u, forms.bcs, options, f"pde_{path.stem}_").solve()
    return _l2(context, u, exact, degree)


def _transient_error(path: Path, degree: int, laws: Laws) -> float:
    """Integrate a transient model with the storage form; L2 error at the end against ``exact``."""
    import ufl
    from dolfinx import fem

    context, setup, step = _setup(path)
    assert isinstance(step, Transient)
    formulation = PdeFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)
    unknown = fem.Function(forms.space)
    terms = formulation.nonlinear(context, setup, unknown)
    storage = formulation.storage(context, setup, unknown)
    assert storage is not None

    x, t = ufl.SpatialCoordinate(context.mesh), context.time
    if laws is _with_storage:
        exact = _exact_2d(x) * (1 + t)
        rate = _exact_2d(x)
    else:
        exact = 1 + ufl.sin(ufl.pi * x[0]) * ufl.cos(t)
        rate = -ufl.sin(ufl.pi * x[0]) * ufl.sin(t)
    source, extra = _manufactured(context, exact, rate, laws)
    v = ufl.TestFunction(forms.space)
    forms.L = forms.L + source * v * context.dx()
    if laws is _with_storage:
        forms.L = forms.L + extra * v * context.ds([Identifier("fed")])

    state = fem.Function(forms.space)
    context.time.value = 0.0
    state.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    options = {"ksp_type": "preonly", "pc_type": "lu"}
    integrate(
        context,
        forms,
        None,
        state,
        step,
        options,
        f"pde_{path.stem}_",
        nonlinear=terms,
        unknown=unknown,
        storage=storage,
    )
    assert float(context.time.value) == pytest.approx(float(step.span.end.si_value))
    return _l2(context, state, exact, degree)


def _rate(sizes: tuple[float, ...], errors: list[float]) -> float:
    import numpy as np

    return float(np.polyfit(np.log(sizes), np.log(errors), 1)[0])


@pytest.mark.parametrize("degree", [1, 2])
def test_p_laplacian_space_rate(degree: int, write_model: Callable[[str, str], Path]) -> None:
    divisions = (8, 16, 32)
    errors = [
        _stationary_error(
            write_model(
                f"plap_{degree}_{n}",
                SPACE_MODEL.format(
                    max_size=1 / n,
                    coefficients=P_LAPLACIAN,
                    initial="",
                    step="{type: stationary}",
                ),
            ),
            degree,
        )
        for n in divisions
    ]
    rate = _rate(tuple(1 / n for n in divisions), errors)
    print(f"MMS pde general p-Laplacian P{degree}: L2 rate {rate:.2f}, errors {errors}")
    assert rate == pytest.approx(degree + 1, abs=0.2), (rate, errors)


@pytest.mark.parametrize("degree", [1, 2])
def test_storage_space_rate(degree: int, write_model: Callable[[str, str], Path]) -> None:
    divisions = (8, 16, 32)
    errors = []
    for n in divisions:
        text = SPACE_MODEL.format(
            max_size=1 / n,
            coefficients=WITH_STORAGE,
            initial="    initial: {u: 0}\n",
            step="{type: transient, span: {end: 0.5 s, step: 0.1 s}, scheme: backward_euler}",
        )
        path = write_model(f"store_{degree}_{n}", text)
        errors.append(_transient_error(path, degree, _with_storage))
    rate = _rate(tuple(1 / n for n in divisions), errors)
    print(f"MMS pde general storage (2 + x) u, P{degree}: L2 rate {rate:.2f}, errors {errors}")
    assert rate == pytest.approx(degree + 1, abs=0.2), (rate, errors)


TIME_MODEL = """\
schema_version: 1
name: general_time
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {{primitive: interval, size: [1 m], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: 0.005 m}}
materials: {{}}
physics:
  eq:
    type: pde
    discretization: {{degree: 2}}
    equation:
      form: general
      field: u
      unit: K
      source_unit: K/s
      coefficients:
        storage: {{expression: "(2 + x/1[m])*u + 0.1[1/K]*u^2"}}
        flux: [{{expression: "-0.1[m^2/s]*diff(u, x) + 1[m/s]*u"}}]
        source: {{expression: "-0.5[1/s]*u"}}
    boundary_conditions:
      - {{type: dirichlet, boundaries: [left, right], u: 1 K}}
    initial: {{u: 1 K}}
studies:
  main:
    steps:
      - {{type: transient, span: {{end: 1 s, step: {dt} s}}, scheme: {scheme}}}
"""


def _time_laws(x: Any, u: Any) -> tuple[Any, Any, Callable[[Any], Any] | None]:
    """Flux, source and storage of :data:`TIME_MODEL`, in UFL."""
    import ufl

    flux = ufl.as_vector([-0.1 * ufl.grad(u)[0] + u])
    return flux, -0.5 * u, lambda w: (2 + x[0]) * w + 0.1 * w**2


@pytest.mark.parametrize(
    ("scheme", "steps", "expected"),
    [("backward_euler", (0.1, 0.05, 0.025), 1.0), ("crank_nicolson", (0.05, 0.025, 0.0125), 2.0)],
)
def test_nonlinear_storage_time_rate(
    scheme: str,
    steps: tuple[float, ...],
    expected: float,
    write_model: Callable[[str, str], Path],
) -> None:
    errors = [
        _transient_error(
            write_model(f"store_{scheme}_{i}", TIME_MODEL.format(dt=dt, scheme=scheme)),
            2,
            _time_laws,
        )
        for i, dt in enumerate(steps)
    ]
    rate = _rate(steps, errors)
    print(f"MMS pde general storage time {scheme}: rate {rate:.2f}, errors {errors}")
    assert rate == pytest.approx(expected, abs=0.15), (rate, errors)


DECAY = """\
schema_version: 1
name: decay_{tag}
geometry:
  space: 1d
  regions: [bar]
  boundaries: [ends]
  source: {{primitive: interval, size: [1 m], sides: {{ends: [xmin, xmax]}}}}
mesh: {{max_size: 0.02 m}}
materials: {{}}
physics:
  eq:
    type: pde
    discretization: {{degree: 2}}
    equation:
      form: general
      field: u
      unit: 1
      source_unit: 1/s
      coefficients:
        storage: {{expression: "{c}*u"}}
        flux: [{{expression: "-0.1[m^2/s]*diff(u, x)"}}]
    boundary_conditions:
      - {{type: dirichlet, boundaries: ends, u: 0}}
    initial: {{u: {{expression: "sin(pi*x/1[m])"}}}}
probes:
  middle: {{point: [0.5 m]}}
studies:
  main:
    steps:
      - {{type: transient, span: {{end: {end} s, step: 0.01 s}}, scheme: crank_nicolson}}
"""


def _middle(rows: list[dict[str, str]]) -> list[tuple[float, float]]:
    [key] = [k for k in rows[0] if k.startswith("u [")]
    return sorted((float(r["time [s]"]), float(r[key])) for r in rows if r["probe"] == "middle")


@pytest.mark.parametrize("c", [1.0, 4.0])
def test_diffusion_with_storage_decays_with_the_scaled_time_constant(
    c: float,
    shared_dir: Path,
    write_model: Callable[[str, str], Path],
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    diffusivity, length = 0.1, 1.0
    tau = c * length**2 / (diffusivity * math.pi**2)
    end = round(tau, 2)  # about one time constant
    tag = f"c{int(c)}"
    out = shared_dir / f"out_decay_{tag}"
    report = run(write_model(f"decay_{tag}", DECAY.format(tag=tag, c=c, end=end)), out)
    assert report.ok, [str(p) for p in report.problems]

    history = _middle(probe_rows(out))
    worst = max(abs(u - math.exp(-t / tau)) for t, u in history)
    final_t, final_u = history[-1]
    measured_tau = -final_t / math.log(final_u)
    print(
        f"decay c = {c}: tau {tau:.6f} s, measured {measured_tau:.6f} s, "
        f"worst probe error {worst:.2e} over {len(history)} instants"
    )
    assert final_t == pytest.approx(end)
    assert worst < 2e-4
    assert measured_tau == pytest.approx(tau, rel=1e-3)

    manifest = report.manifest  # type: ignore[attr-defined]
    equation = manifest["physics"]["eq"]["equation"]
    assert equation["form"] == "general"
    storage = equation["coefficients"]["storage"]
    assert storage == {"symbol": "S", "value": f"{c}*u", "unit": "1", "term": "storage"}
    flux = equation["coefficients"]["flux"]
    assert flux["unit"] == "m/s"
    assert flux["term"] == "N"
    assert manifest["engine"]["nonlinear_storage"] == ["eq"]
