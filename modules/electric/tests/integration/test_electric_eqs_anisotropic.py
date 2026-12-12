r"""Electroquasistatics with tensor properties (ADR 0044, ADR 0048): manufactured solutions.

The equation
:math:`-\nabla \cdot (\sigma \nabla V) - \nabla \cdot (\varepsilon \nabla \partial_t V) = Q_j`
with a full conductivity ``tensor`` and a relative permittivity given by
``principal`` values rotated by 20 deg (ratio 4), both in the model file. As in
``test_electric_eqs_mms``, the backend's ``integrate`` advances the formulation's
forms (``stationary`` and ``mass``) and the test adds the manufactured source,
which depends on ``FenicsxContext.time``, and the inward total current
:math:`(\sigma \nabla V + \varepsilon \nabla \partial_t V) \cdot \mathbf{n}` on one
boundary, with its own copy of both tensors; the potential is zero on the others.

:math:`V = (1 + t) f(\mathbf{x})`, linear in time, which backward Euler integrates
exactly: the L2 error at :math:`t = 0.5` s, fitted over three meshes, converges at
order p + 1, in plane 2D and on an axisymmetric (r, z) model (with the
:math:`(\cdot)_r / r` terms); measured P1 1.98, P2 3.05 in 2D, 2.08 and 2.99
axisymmetric. The scale of :math:`\varepsilon` gives relaxation
times :math:`\varepsilon_i / \sigma` of the order of a second, so both terms count.
"""

from __future__ import annotations

import math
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

SIGMA = ((3.0, 1.0), (1.0, 2.0))  # S/m
EPS_1, EPS_2 = 4.0, 1.0  # principal permittivities, F/m (relative ones times eps0)
ANGLE = 20.0  # deg

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [body]
  boundaries: [fixed, fed]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{fixed: {fixed}, fed: xmax}}
mesh: {{max_size: {max_size} m}}
materials:
  m:
    regions: body
    orientation: {{angle: {angle} deg}}
    properties:
      electrical_conductivity:
        tensor: [["3 S/m", "1 S/m"], ["1 S/m", "2 S/m"]]
      relative_permittivity: {{principal: [{eps_1!r}, {eps_2!r}]}}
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
      - {{type: transient, scheme: backward_euler, span: {{end: 0.5 s, step: 0.1 s}}}}
"""

FIXED = {"2d": "[xmin, ymin, ymax]", "2d_axisymmetric": "[ymin, ymax]"}


def _profile(space: str, x: Any) -> Any:
    """Spatial factor f of the manufactured potential (zero on the fixed sides), in V."""
    import ufl

    if space == "2d_axisymmetric":  # zero on z = 0 and 1, df/dr = 0 on the axis
        r, z = x[0], x[1]
        return ufl.sin(ufl.pi * z) * (5 * ufl.cos(ufl.pi * r / 2) + 3 * r**2)
    return ufl.sin(ufl.pi * x[1]) * (5 * ufl.sin(0.75 * ufl.pi * x[0]) + 3 * x[0] ** 2)


def _permittivity() -> Any:
    """The test's own absolute permittivity tensor, in F/m."""
    import ufl

    c, s = math.cos(math.radians(ANGLE)), math.sin(math.radians(ANGLE))
    rotation = ufl.as_matrix([[c, -s], [s, c]])
    return rotation * ufl.diag(ufl.as_vector([EPS_1, EPS_2])) * rotation.T


def _solve(path: Path, space: str, degree: int) -> float:
    """Integrate on the mesh of ``path``; return the L2 error at the end (V m, weighted by r)."""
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
    context = FenicsxContext(model, mesh, setup, step)
    formulation = ElectricFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)
    mass = formulation.mass(context, setup, forms.space)
    assert mass is not None

    domain = context.mesh
    x, t = ufl.SpatialCoordinate(domain), context.time
    f = _profile(space, x)
    exact = (1 + t) * f
    sigma, eps = ufl.as_matrix(SIGMA), _permittivity()
    total = sigma * ufl.grad(exact) + eps * ufl.grad(f)  # sigma grad V + eps grad dV/dt
    source = -ufl.div(total)
    if context.axisymmetric:
        source = source - total[0] / x[0]
    inward = ufl.dot(total, ufl.FacetNormal(domain))  # -(J + dD/dt) . n
    v = ufl.TestFunction(forms.space)
    forms.L = forms.L + source * v * context.dx() + inward * v * context.ds([Identifier("fed")])

    state = fem.Function(forms.space)
    context.time.value = 0.0
    state.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    options = {"ksp_type": "preonly", "pc_type": "lu"}
    integrate(context, forms, mass, state, step, options, f"aniso_eqs_{path.stem}_")
    assert float(context.time.value) == pytest.approx(step.span.end.si_value)

    weight = x[0] if context.axisymmetric else 1
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((state - exact) ** 2 * weight * dx))
    return float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))


@pytest.mark.parametrize(
    ("space", "degree"),
    [("2d", 1), ("2d", 2), ("2d_axisymmetric", 1), ("2d_axisymmetric", 2)],
)
def test_space_convergence_with_tensor_conductivity_and_permittivity(
    space: str, degree: int, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    divisions = (8, 16, 32)
    errors = []
    for n in divisions:
        name = f"aniso_eqs_{space}_p{degree}_{n}"
        text = MODEL.format(
            name=name,
            space=space,
            fixed=FIXED[space],
            max_size=1 / n,
            angle=ANGLE,
            eps_1=EPS_1 / VACUUM_PERMITTIVITY,
            eps_2=EPS_2 / VACUUM_PERMITTIVITY,
        )
        errors.append(_solve(write_model(name, text), space, degree))
    rates = [math.log(errors[i] / errors[i + 1], 2) for i in range(len(errors) - 1)]
    rate = np.polyfit(np.log(1 / np.array(divisions)), np.log(errors), 1)[0]
    print(f"EQS tensor {space} P{degree}: L2 {errors}, rates {rates}, fit {rate:.2f}")
    assert rate == pytest.approx(degree + 1, abs=0.2), (errors, rates)
