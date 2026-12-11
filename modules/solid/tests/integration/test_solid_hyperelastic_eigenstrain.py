"""Hyperelasticity with an eigenstrain (thermal expansion): MMS with the strain given.

The thermal strain enters a hyperelastic model by the multiplicative split
``F = F_e F_s``, ``F_s = (1 + s) I`` with ``s = alpha (T - T_ref)`` (module
docstring of the formulation). Here ``s(x)`` is given (the temperature is not
solved): a smooth field up to about 0.2, with a manufactured displacement
``s(X) X`` (the expansion) plus a large one (gradients up to about 0.5), the
body force ``-Div P`` and the traction ``P N`` of the test's own stress
``P = J_s P_e(F F_s^-1) F_s^-T``. The eigenstrain goes through the extension
point the couplings use (``store["solid.eigenstrain"]`` and its measure).
Cases: plane strain, 3D, 2d_axisymmetric (divergence in cylindrical
coordinates, with the hoop stress) and plane stress (the test's own
``S33 = 0``, its stress in weak form, ``P : grad v``, so that its iteration
is not differentiated in space), neo-Hookean and Saint Venant-Kirchhoff. Expected L2 rates p + 1:
P1 -> 2, P2 -> 3. Each check holds under ``mpirun -n 2``. The coupled cases
(heat -> solid, ``omphys run``) are in ``omphys-multiphysics``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import SolverSettings, Stationary
from omphys.infrastructure.engine import single_threaded
from omphys.infrastructure.fenicsx import FenicsxContext
from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver, newton_options
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import validate
from omphys_solid.infrastructure.fenicsx import SolidFenicsxFormulation
from omphys_solid.infrastructure.fenicsx.formulation import (
    EIGENSTRAIN_KEY,
    MEASURE_KEY,
    with_degree,
)

pytestmark = pytest.mark.integration

E_MMS, NU_MMS = 10.0, 0.3  # Pa, dimensionless
RAMP = (0.25, 0.5, 0.75, 1.0)
"""Load increments: displacement and eigenstrain grow together."""

MMS = """\
schema_version: 1
name: mms_eigen
geometry:
  space: {space}
  regions: [body]
  boundaries: [fixed, fed]
  source:
    primitive: {primitive}
    size: {size}
    sides: {{fixed: {fixed}, fed: xmax}}
mesh: {{max_size: {max_size} m}}
materials:
  m: {{regions: body, properties: {{youngs_modulus: {e} Pa, poissons_ratio: {nu}}}}}
physics:
  solid:
    type: {physics}
    options: {{material_model: {model}}}
    boundary_conditions:
      - {{type: fixed, boundaries: fixed}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

CASES = {  # space, physics, primitive, size, sides held fixed, mesh divisions
    "plane_strain": (
        "2d", "solid_mechanics", "rectangle", "[1 m, 1 m]", "[xmin, ymin, ymax]", (8, 16, 32)
    ),
    "plane_stress": (
        "2d", "solid_mechanics_plane_stress", "rectangle", "[1 m, 1 m]", "[xmin, ymin, ymax]",
        (8, 16, 32),
    ),
    "3d": (
        "3d", "solid_mechanics", "box", "[1 m, 1 m, 1 m]", "[xmin, ymin, ymax, zmin, zmax]",
        (4, 8, 16),
    ),
    "axisymmetric": (
        "2d_axisymmetric", "solid_mechanics", "rectangle", "[1 m, 1 m]", "[xmin, ymin, ymax]",
        (8, 16, 32),
    ),
}  # fmt: skip


def _lame(young: float, nu: float) -> tuple[float, float]:
    """Return (lambda, mu), in Pa."""
    return young * nu / ((1 + nu) * (1 - 2 * nu)), young / (2 * (1 + nu))


def _exact(case: str, x: Any) -> Any:
    """Manufactured large displacement, in m (displacement gradients up to about 0.5)."""
    import ufl

    if case == "axisymmetric":  # u_r = r g(r, z): smooth hoop stretch on the axis
        r, z = x[0], x[1]
        return ufl.as_vector(
            [
                r * (1 + ufl.sin(ufl.pi * z)) * (1 + r**2) / 8,
                (ufl.cos(ufl.pi * r) * z**2 + r**2) / 5,
            ]
        )
    if case == "3d":
        return ufl.as_vector(
            [
                ufl.sin(ufl.pi * x[0]) * ufl.cos(x[1]) * ufl.exp(x[2]) / 20,
                (x[0] ** 2 * x[2] + ufl.sin(x[1])) / 10,
                ufl.cos(ufl.pi * x[1]) * x[0] * x[2] / 10,
            ]
        )
    return ufl.as_vector(
        [
            (ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + x[0] ** 2) / 10,
            (ufl.cos(ufl.pi * x[0]) * ufl.sin(2 * x[1]) + x[0] * x[1]) / 10,
        ]
    )


def _strain(x: Any) -> Any:
    """Given isotropic eigenstrain s(x) (an alpha dT), dimensionless, 0.05 to about 0.2."""
    import ufl

    return 0.05 + 0.1 * x[0] * (1 + ufl.sin(ufl.pi * x[1]) / 2)


def _piola(model: str, F: Any, lam: float, mu: float) -> Any:  # noqa: N803
    """The test's own first Piola-Kirchhoff stress, 3x3, in Pa."""
    import ufl

    if model == "neo_hookean":
        inverse_t = ufl.inv(F).T
        return mu * (F - inverse_t) + lam * ufl.ln(ufl.det(F)) * inverse_t
    green = (F.T * F - ufl.Identity(3)) / 2
    return F * (lam * ufl.tr(green) * ufl.Identity(3) + 2 * mu * green)


def _plane_stress_piola(model: str, F2: Any, lam: float, mu: float) -> Any:  # noqa: N803
    """The test's own 3x3 stress of an in-plane F2 with S33 = 0 (P33 = 0), in Pa."""
    import ufl

    area = ufl.det(F2)
    if model == "saint_venant_kirchhoff":  # S33 = lam tr E + 2 mu E33 = 0
        e_in = (ufl.tr(F2.T * F2) - 2) / 2
        stretch: Any = ufl.sqrt(1 + 2 * (-lam * e_in / (lam + 2 * mu)))
    else:  # mu (l^2 - 1) + lam ln(J2 l) = 0, Newton in l from the small-strain root
        stretch = ufl.exp(-lam * ufl.ln(area) / (lam + 2 * mu))
        for _ in range(8):
            value = mu * (stretch**2 - 1) + lam * ufl.ln(area * stretch)
            stretch = stretch - value / (2 * mu * stretch + lam / stretch)
    F = ufl.as_matrix(  # noqa: N806
        [[F2[0, 0], F2[0, 1], 0], [F2[1, 0], F2[1, 1], 0], [0, 0, stretch]]
    )
    P = _piola(model, F, lam, mu)  # noqa: N806
    return ufl.as_matrix([[P[0, 0], P[0, 1], 0], [P[1, 0], P[1, 1], 0], [0, 0, 0]])


def _strained_piola(case: str, model: str, F: Any, s: Any, lam: float, mu: float) -> Any:  # noqa: N803
    """P = J_s P_e(F / (1 + s)) / (1 + s) = (1 + s)^2 P_e(F / (1 + s)), 3x3, in Pa."""
    import ufl

    stretch = 1 + s
    if case == "plane_stress":
        F2 = ufl.as_matrix([[F[0, 0], F[0, 1]], [F[1, 0], F[1, 1]]]) / stretch  # noqa: N806
        return stretch**2 * _plane_stress_piola(model, F2, lam, mu)
    return stretch**2 * _piola(model, F / stretch, lam, mu)


def _mms_error(path: Path, case: str, model: str, degree: int) -> tuple[float, int, int]:
    """Solve on the mesh of ``path``; return the L2 error, the unknowns and Newton's iterations."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    mesh = GmshPrimitiveMesher().mesh(report.model, report.document.geometry.source, path.parent)
    setup = report.model.physics[0]
    step = report.model.studies[0].steps[0]
    assert isinstance(step, Stationary)
    context = FenicsxContext(report.model, mesh, setup, step)
    formulation = SolidFenicsxFormulation(degree, plane_stress=case == "plane_stress")
    forms = formulation.stationary(context, setup)
    u = fem.Function(forms.space)
    terms = formulation.nonlinear(context, setup, u)
    assert terms is not None

    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    scale = fem.Constant(domain, 0.0)  # load continuation: the solution scaled by 1/4, ..., 1
    s = scale * _strain(x)
    # The body expands with s (u = s X) plus a large elastic displacement on top.
    exact = scale * _exact(case, x) + s * ufl.as_vector([x[i] for i in range(x.ufl_shape[0])])
    # The eigenstrain through the couplings' extension point (as thermal_expansion does).
    v = ufl.TestFunction(forms.space)
    add, measure = context.store[EIGENSTRAIN_KEY], context.store[MEASURE_KEY]
    eigen = -add(s * ufl.Identity(3), v) * measure(context.regions())

    lam, mu = _lame(E_MMS, NU_MMS)
    g = ufl.grad(exact)
    if case == "3d":
        F = ufl.Identity(3) + g  # noqa: N806
    else:
        hoop = 1 + exact[0] / x[0] if case == "axisymmetric" else 1
        F = ufl.as_matrix([[1 + g[0, 0], g[0, 1], 0], [g[1, 0], 1 + g[1, 1], 0], [0, 0, hoop]])  # noqa: N806
    P = _strained_piola(case, model, F, s, lam, mu)  # noqa: N806
    n = ufl.FacetNormal(domain)
    force: Any = None
    traction: Any = None
    if case == "plane_stress":
        pass
    elif case == "axisymmetric":
        r = x[0]
        force = -ufl.as_vector(
            [
                P[0, 0].dx(0) + P[0, 1].dx(1) + (P[0, 0] - P[2, 2]) / r,
                P[1, 0].dx(0) + P[1, 1].dx(1) + P[1, 0] / r,
            ]
        )
    elif case == "3d":
        force = -ufl.div(P)
    else:
        plane2 = ufl.as_matrix([[P[0, 0], P[0, 1]], [P[1, 0], P[1, 1]]])
        force = -ufl.div(plane2)
    if case == "3d":
        traction = P * n
    elif case != "plane_stress":
        traction = ufl.as_matrix([[P[0, 0], P[0, 1]], [P[1, 0], P[1, 1]]]) * n
    quadrature = 2 * degree + 4
    residual = ufl.action(forms.a, u) - forms.L + terms.form + eigen
    if case == "plane_stress":  # weak form: the stretch's iteration is not differentiated
        plane = ufl.as_matrix([[P[0, 0], P[0, 1]], [P[1, 0], P[1, 1]]])
        residual -= ufl.inner(plane, ufl.grad(v)) * with_degree(context.dx(), quadrature)
    else:
        residual -= ufl.dot(force, v) * with_degree(context.dx(), quadrature)
        residual -= ufl.dot(traction, v) * with_degree(context.ds([Identifier("fed")]), quadrature)
    boundary = fem.Function(forms.space)
    interpolated = fem.Expression(exact, forms.space.element.interpolation_points)
    bcs = [fem.dirichletbc(boundary, context.boundary_dofs(forms.space, [Identifier("fixed")]))]
    settings = SolverSettings(relative_tolerance=1e-11, absolute_tolerance=1e-13)
    options = newton_options(
        settings, {"ksp_type": "preonly", "pc_type": "lu", "pc_factor_mat_solver_type": "mumps"}
    )
    newton = NewtonSolver(residual, u, bcs, options, f"eigen_{path.stem}_")
    iterations = 0
    for fraction in RAMP:
        scale.value = fraction
        boundary.interpolate(interpolated)
        iterations += newton.solve()
    newton.close()

    weight = x[0] if context.axisymmetric else 1
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": quadrature})
    local = fem.assemble_scalar(fem.form(ufl.inner(u - exact, u - exact) * weight * dx))
    error = float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))
    size = forms.space.dofmap.index_map.size_global * forms.space.dofmap.index_map_bs
    return error, size, iterations


@pytest.mark.parametrize(
    ("case", "model", "degree"),
    [
        ("plane_strain", "neo_hookean", 1),
        ("plane_strain", "neo_hookean", 2),
        ("plane_strain", "saint_venant_kirchhoff", 1),
        ("plane_strain", "saint_venant_kirchhoff", 2),
        ("plane_stress", "neo_hookean", 1),
        ("plane_stress", "neo_hookean", 2),
        ("plane_stress", "saint_venant_kirchhoff", 1),
        ("3d", "neo_hookean", 1),
        ("3d", "neo_hookean", 2),
        ("axisymmetric", "neo_hookean", 1),
        ("axisymmetric", "neo_hookean", 2),
    ],
)
def test_l2_convergence_rate_with_an_eigenstrain(
    case: str, model: str, degree: int, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    space, physics, primitive, size, fixed, divisions = CASES[case]
    if case == "3d" and degree == 2:
        divisions = (3, 6, 12)
    errors, unknowns, iterations = [], [], []
    for n in divisions:
        text = MMS.format(
            space=space,
            physics=physics,
            primitive=primitive,
            size=size,
            fixed=fixed,
            max_size=1 / n,
            e=E_MMS,
            nu=NU_MMS,
            model=model,
        )
        path = write_model(f"mms_eigen_{case}_{model}_{degree}_{n}", text)
        with single_threaded():  # as the backend: threaded MUMPS/BLAS is far slower
            error, dofs, its = _mms_error(path, case, model, degree)
        errors.append(error)
        unknowns.append(dofs)
        iterations.append(its)
    rate = np.polyfit(np.log(1 / np.array(divisions)), np.log(errors), 1)[0]
    print(
        f"MMS eigenstrain {case} {model} P{degree}: L2 rate {rate:.2f}, errors {errors}, "
        f"N {unknowns}, Newton {iterations}"
    )
    assert rate == pytest.approx(degree + 1, abs=0.2), (rate, errors, unknowns)


def test_a_second_eigenstrain_is_refused(write_model: Callable[[str, str], Path]) -> None:
    import ufl
    from dolfinx import fem

    from omphys.application.ports.simulation import SimulationError

    space, physics, primitive, size, fixed, _ = CASES["plane_strain"]
    text = MMS.format(
        space=space, physics=physics, primitive=primitive, size=size, fixed=fixed,
        max_size=0.5, e=E_MMS, nu=NU_MMS, model="neo_hookean",
    )  # fmt: skip
    path = write_model("eigen_twice", text)
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    mesh = GmshPrimitiveMesher().mesh(report.model, report.document.geometry.source, path.parent)
    setup = report.model.physics[0]
    step = report.model.studies[0].steps[0]
    context = FenicsxContext(report.model, mesh, setup, step)
    formulation = SolidFenicsxFormulation(1)
    forms = formulation.stationary(context, setup)
    formulation.nonlinear(context, setup, fem.Function(forms.space))
    v = ufl.TestFunction(forms.space)
    add = context.store[EIGENSTRAIN_KEY]
    add(0.01 * ufl.Identity(3), v)
    with pytest.raises(SimulationError, match="takes one eigenstrain"):
        add(0.01 * ufl.Identity(3), v)
