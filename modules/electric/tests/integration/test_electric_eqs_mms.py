r"""Method of manufactured solutions for electroquasistatics (CLAUDE.md, rule 6; ADR 0044).

The equation
:math:`-\nabla \cdot (\sigma \nabla V) - \nabla \cdot (\varepsilon \nabla \partial_t V) = Q_j`
is integrated by the backend's ``integrate`` with the formulation's forms
(``stationary`` and ``mass``) and a manufactured source that depends on
``FenicsxContext.time``; the inward total current :math:`(\sigma \nabla V +
\varepsilon \nabla \partial_t V) \cdot \mathbf{n}` is given on one boundary, the
potential (zero) on the others.

* Space: :math:`V = (1 + t) f(\mathbf{x})`, linear in time, which backward Euler
  integrates exactly; L2 error at :math:`t = 0.5` s, expected rates p + 1 (P1 -> 2,
  P2 -> 3), in plane 2D and 2d_axisymmetric (with the :math:`1/r` terms).
* Time: :math:`V = 50 \sin(\pi x) \cos t` in 1D with P2 on a fine mesh, so the error is
  that of the time integration: backward Euler -> 1, Crank-Nicolson -> 2.

:math:`\sigma` and :math:`\varepsilon` give a relaxation time eps/sigma of 2/3 s, so both
terms count.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import Transient
from omphys.infrastructure.fenicsx import FenicsxContext, integrate
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import validate
from omphys_electric.infrastructure.fenicsx import ElectricFenicsxFormulation
from omphys_electric.infrastructure.fenicsx.formulation import VACUUM_PERMITTIVITY

pytestmark = pytest.mark.integration

SIGMA = 3.0  # S/m
EPS_R = 2.0 / VACUUM_PERMITTIVITY  # eps = 2 F/m: a relaxation time of 2/3 s
EPS = EPS_R * VACUUM_PERMITTIVITY

MODEL = """\
schema_version: 1
name: mms_eqs
geometry:
  space: {space}
  regions: [body]
  boundaries: [fixed, fed]
  source:
    primitive: {primitive}
    size: {size}
    sides: {{fixed: {fixed}, fed: {fed}}}
mesh: {{max_size: {max_size} m}}
materials:
  m:
    regions: body
    properties: {{electrical_conductivity: {sigma} S/m, relative_permittivity: {eps_r!r}}}
physics:
  electric:
    type: electric_currents
    options: {{formulation: electroquasistatic}}
    boundary_conditions:
      - {{type: ground, boundaries: fixed}}
      - {{type: normal_current_density, boundaries: fed, current_density: 0 A/m^2}}
    initial: {{electric_potential: 0 V}}
studies:
  main:
    steps:
      - {{type: transient, scheme: {scheme}, span: {{end: {end} s, step: {dt} s}}}}
"""

CASES = {  # primitive, size, sides held fixed, mesh divisions
    "2d": ("rectangle", "[1 m, 1 m]", "[xmin, ymin, ymax]", (12, 24, 48)),
    "2d_axisymmetric": ("rectangle", "[1 m, 1 m]", "[ymin, ymax]", (12, 24, 48)),
}


def _space_profile(space: str, x: Any) -> Any:
    """Spatial factor f of the manufactured potential (zero on the fixed sides), in V."""
    import ufl

    if space == "2d_axisymmetric":  # zero on z = 0 and 1, df/dr = 0 on the axis
        r, z = x[0], x[1]
        return ufl.sin(ufl.pi * z) * (5 * ufl.cos(ufl.pi * r / 2) + 3 * r**2)
    if space == "1d":
        return 50 * ufl.sin(ufl.pi * x[0])
    return ufl.sin(ufl.pi * x[1]) * (5 * ufl.sin(0.75 * ufl.pi * x[0]) + 3 * x[0] ** 2)


def _solve(path: Path, space: str, degree: int, timing: str) -> tuple[float, int]:
    """Integrate on the mesh of ``path``; return the L2 error at the end and the unknowns.

    ``timing`` is ``linear`` (V = (1 + t) f) or ``cosine`` (V = cos(t) f).
    """
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    step = model.studies[0].steps[0]
    assert isinstance(step, Transient)
    assert not setup.quasi_static
    context = FenicsxContext(model, mesh, setup, step)
    formulation = ElectricFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)
    mass = formulation.mass(context, setup, forms.space)
    assert mass is not None

    domain = context.mesh
    x, t = ufl.SpatialCoordinate(domain), context.time
    f = _space_profile(space, x)
    if timing == "linear":
        exact, rate = (1 + t) * f, f
    else:
        exact, rate = ufl.cos(t) * f, -ufl.sin(t) * f
    grad, grad_rate = ufl.grad(exact), ufl.grad(rate)
    source = -ufl.div(SIGMA * grad) - ufl.div(EPS * grad_rate)
    if context.axisymmetric:
        source = source - (SIGMA * grad[0] + EPS * grad_rate[0]) / x[0]
    normal = ufl.FacetNormal(domain)
    inward = ufl.dot(SIGMA * grad + EPS * grad_rate, normal)  # -(J + dD/dt) . n
    v = ufl.TestFunction(forms.space)
    forms.L = forms.L + source * v * context.dx() + inward * v * context.ds([Identifier("fed")])

    state = fem.Function(forms.space)
    context.time.value = 0.0
    state.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    options = {"ksp_type": "preonly", "pc_type": "lu"}
    integrate(context, forms, mass, state, step, options, f"mms_eqs_{path.stem}_")
    assert float(context.time.value) == pytest.approx(step.span.end.si_value)

    weight = x[0] if context.axisymmetric else 1
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((state - exact) ** 2 * weight * dx))
    error = float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))
    return error, forms.space.dofmap.index_map.size_global


@pytest.mark.parametrize(
    ("space", "degree"),
    [("2d", 1), ("2d", 2), ("2d_axisymmetric", 1), ("2d_axisymmetric", 2)],
)
def test_space_convergence_rate(
    space: str, degree: int, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    primitive, size, fixed, divisions = CASES[space]
    errors, unknowns = [], []
    for n in divisions:
        text = MODEL.format(
            space=space,
            primitive=primitive,
            size=size,
            fixed=fixed,
            fed="xmax",
            max_size=1 / n,
            sigma=SIGMA,
            eps_r=EPS_R,
            scheme="backward_euler",
            end=0.5,
            dt=0.1,
        )
        path = write_model(f"mms_eqs_{space}_{degree}_{n}", text)
        error, dofs = _solve(path, space, degree, "linear")
        errors.append(error)
        unknowns.append(dofs)
    h = np.log(1 / np.array(divisions))
    rate = np.polyfit(h, np.log(errors), 1)[0]
    print(f"MMS EQS {space} P{degree}: L2 rate {rate:.2f}, errors {errors}, N {unknowns}")
    assert rate == pytest.approx(degree + 1, abs=0.2), (rate, errors, unknowns)


@pytest.mark.parametrize(
    ("scheme", "steps", "expected"),
    [("backward_euler", (0.1, 0.05, 0.025), 1.0), ("crank_nicolson", (0.1, 0.05, 0.025), 2.0)],
)
def test_time_convergence_rate(
    scheme: str,
    steps: tuple[float, ...],
    expected: float,
    write_model: Callable[[str, str], Path],
) -> None:
    import numpy as np

    errors = []
    for i, dt in enumerate(steps):
        text = MODEL.format(
            space="1d",
            primitive="interval",
            size="[1 m]",
            fixed="[xmin]",
            fed="xmax",
            max_size=0.005,
            sigma=SIGMA,
            eps_r=EPS_R,
            scheme=scheme,
            end=1.0,
            dt=dt,
        )
        error, _ = _solve(write_model(f"mms_eqs_time_{scheme}_{i}", text), "1d", 2, "cosine")
        errors.append(error)
    rate = np.polyfit(np.log(steps), np.log(errors), 1)[0]
    print(f"MMS EQS time {scheme}: rate {rate:.2f}, errors {errors}")
    assert rate == pytest.approx(expected, abs=0.15), (rate, errors)
