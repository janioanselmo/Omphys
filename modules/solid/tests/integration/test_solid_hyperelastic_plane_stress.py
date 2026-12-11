"""Hyperelastic plane stress (thin plate, ADR 0034): MMS, uniaxial tension, small strains.

The formulation eliminates the out-of-plane stretch lambda_3 with S33 = 0 (closed
form for Saint Venant-Kirchhoff, local Newton steps in UFL for neo-Hookean). The
checks here use the test's own stresses, from the 3D laws:

- MMS (CLAUDE.md, rule 6): a manufactured large in-plane displacement
  (gradients up to about 0.5); the test finds lambda_3 by its own iteration on
  S33 = 0 (in lambda_3, not in ln lambda_3^2, from 1) or the Saint Venant-Kirchhoff
  closed form, takes the in-plane block of the 3D first Piola-Kirchhoff stress
  and manufactures the source in weak form, the integral of P(u_exact) : grad v
  (that is, the body force -Div P and the traction P N on the free edge, without
  differentiating the test's iteration in space). Expected L2 rates p + 1:
  P1 -> 2, P2 -> 3.
- Uniaxial tension of a thin plate on rollers through ``omphys run``: plane
  stress with P22 = P33 = 0 is the 3D uniaxial state, so the lateral stretch and
  the thickness ratio are both the 3D lateral stretch; P1 is exact (homogeneous
  deformation), so the nominal stress (reaction over the reference width), the
  lateral stretch, the ``out_of_plane_stretch`` field, the Cauchy stress and the
  von Mises stress match the closed form to round-off, under a prescribed
  displacement (stretched and compressed), a dead traction and a follower
  pressure (whose deformed edge is thinner by lambda_3).
- Small strains: both hyperelastic models give linear plane stress.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import BoundaryQuantity, FieldSummary
from omphys.domain.shared import Identifier
from omphys.domain.study import SolverSettings, Stationary
from omphys.infrastructure.engine import single_threaded
from omphys.infrastructure.fenicsx import FenicsxContext
from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver, newton_options
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_solid.infrastructure.fenicsx import SolidFenicsxFormulation
from omphys_solid.infrastructure.fenicsx.formulation import with_degree

pytestmark = pytest.mark.integration


def _lame(young: float, nu: float) -> tuple[float, float]:
    """Return the 3D (lambda, mu), in Pa."""
    return young * nu / ((1 + nu) * (1 - 2 * nu)), young / (2 * (1 + nu))


# --------------------------------------------------------------------------- MMS

E_MMS, NU_MMS = 10.0, 0.3  # Pa, dimensionless
RAMP = (0.25, 0.5, 0.75, 1.0)
"""Load increments of the MMS, as in the 3D and plane strain MMS."""

MMS = """\
schema_version: 1
name: mms_plate
geometry:
  space: 2d
  regions: [plate]
  boundaries: [fixed, fed]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{fixed: [xmin, ymin, ymax], fed: xmax}}
mesh: {{max_size: {max_size} m}}
materials:
  m: {{regions: plate, properties: {{youngs_modulus: {e} Pa, poissons_ratio: {nu}}}}}
physics:
  plate:
    type: solid_mechanics_plane_stress
    options: {{material_model: {model}}}
    boundary_conditions:
      - {{type: fixed, boundaries: fixed}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _exact(x: Any) -> Any:
    """Manufactured large in-plane displacement, in m (gradients up to about 0.5)."""
    import ufl

    return ufl.as_vector(
        [
            (ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + x[0] ** 2) / 10,
            (ufl.cos(ufl.pi * x[0]) * ufl.sin(2 * x[1]) + x[0] * x[1]) / 10,
        ]
    )


def _plane_stress_piola(model: str, g: Any, lam: float, mu: float) -> Any:
    """The test's own in-plane block of the 3D Piola-Kirchhoff stress with S33 = 0, Pa."""
    import ufl

    F2 = ufl.Identity(2) + g  # noqa: N806
    area = ufl.det(F2)
    if model == "saint_venant_kirchhoff":  # S33 = lam tr E + 2 mu E33 = 0
        e_in = (ufl.tr(F2.T * F2) - 2) / 2
        stretch = ufl.sqrt(1 + 2 * (-lam * e_in / (lam + 2 * mu)))
    else:  # mu (l^2 - 1) + lam ln(J2 l) = 0, Newton in l from the small-strain root
        stretch: Any = ufl.exp(-lam * ufl.ln(area) / (lam + 2 * mu))
        for _ in range(8):
            value = mu * (stretch**2 - 1) + lam * ufl.ln(area * stretch)
            stretch = stretch - value / (2 * mu * stretch + lam / stretch)
    F = ufl.as_matrix(  # noqa: N806
        [[F2[0, 0], F2[0, 1], 0], [F2[1, 0], F2[1, 1], 0], [0, 0, stretch]]
    )
    if model == "neo_hookean":
        inverse_t = ufl.inv(F).T
        P = mu * (F - inverse_t) + lam * ufl.ln(ufl.det(F)) * inverse_t  # noqa: N806
    else:
        green = (F.T * F - ufl.Identity(3)) / 2
        P = F * (lam * ufl.tr(green) * ufl.Identity(3) + 2 * mu * green)  # noqa: N806
    return ufl.as_matrix([[P[0, 0], P[0, 1]], [P[1, 0], P[1, 1]]])


def _mms_error(path: Path, model: str, degree: int) -> tuple[float, int, int]:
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
    formulation = SolidFenicsxFormulation(degree, plane_stress=True)
    forms = formulation.stationary(context, setup)
    u = fem.Function(forms.space)
    terms = formulation.nonlinear(context, setup, u)
    assert terms is not None

    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    scale = fem.Constant(domain, 0.0)
    exact = scale * _exact(x)
    lam, mu = _lame(E_MMS, NU_MMS)
    P = _plane_stress_piola(model, ufl.grad(exact), lam, mu)  # noqa: N806
    v = ufl.TestFunction(forms.space)
    quadrature = 2 * degree + 4
    residual = (
        ufl.action(forms.a, u)
        - forms.L
        + terms.form
        - ufl.inner(P, ufl.grad(v)) * with_degree(context.dx(), quadrature)
    )
    boundary = fem.Function(forms.space)
    interpolated = fem.Expression(exact, forms.space.element.interpolation_points)
    bcs = [fem.dirichletbc(boundary, context.boundary_dofs(forms.space, [Identifier("fixed")]))]
    settings = SolverSettings(relative_tolerance=1e-11, absolute_tolerance=1e-13)
    options = newton_options(
        settings, {"ksp_type": "preonly", "pc_type": "lu", "pc_factor_mat_solver_type": "mumps"}
    )
    newton = NewtonSolver(residual, u, bcs, options, f"plate_{path.stem}_")
    iterations = 0
    for fraction in RAMP:
        scale.value = fraction
        boundary.interpolate(interpolated)
        iterations += newton.solve()
    newton.close()

    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": quadrature})
    local = fem.assemble_scalar(fem.form(ufl.inner(u - exact, u - exact) * dx))
    error = float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))
    size = forms.space.dofmap.index_map.size_global * forms.space.dofmap.index_map_bs
    return error, size, iterations


@pytest.mark.parametrize("model", ["neo_hookean", "saint_venant_kirchhoff"])
@pytest.mark.parametrize("degree", [1, 2])
def test_l2_convergence_rate_large_displacement_plane_stress(
    model: str, degree: int, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    divisions = (8, 16, 32)
    errors, unknowns, iterations = [], [], []
    for n in divisions:
        text = MMS.format(max_size=1 / n, e=E_MMS, nu=NU_MMS, model=model)
        path = write_model(f"mms_plate_{model}_{degree}_{n}", text)
        with single_threaded():  # as the backend: threaded MUMPS/BLAS is far slower
            error, dofs, its = _mms_error(path, model, degree)
        errors.append(error)
        unknowns.append(dofs)
        iterations.append(its)
    rate = np.polyfit(np.log(1 / np.array(divisions)), np.log(errors), 1)[0]
    print(
        f"MMS hyperelastic plane stress {model} P{degree}: L2 rate {rate:.2f}, errors {errors}, "
        f"N {unknowns}, Newton {iterations}"
    )
    assert rate == pytest.approx(degree + 1, abs=0.2), (rate, errors, unknowns)


# --------------------------------------------------------------------------- uniaxial tension

E, NU = 1.0e6, 0.3  # Pa (a rubber-like stiffness), dimensionless
LAM, MU = _lame(E, NU)
LENGTH, WIDTH = 1.0, 0.5  # m; the reference thickness is 1 m (results per metre of depth)


def _lateral(model: str, stretch: float) -> float:
    """Lateral stretch (= thickness ratio) of uniaxial stress: P22 = P33 = 0.

    Neo-Hookean: the root of mu (l^2 - 1) + lam ln(s l^2) = 0 by Newton's method
    to round-off. Saint Venant-Kirchhoff: E22 = -lam E11 / (2 (lam + mu)).
    """
    if model == "saint_venant_kirchhoff":
        e11 = (stretch**2 - 1) / 2
        return math.sqrt(1 - LAM * e11 / (LAM + MU))
    lateral = 1.0
    for _ in range(100):
        value = MU * (lateral**2 - 1) + LAM * math.log(stretch * lateral**2)
        change = value / (2 * MU * lateral + 2 * LAM / lateral)
        lateral -= change
        if abs(change) < 1e-16:
            break
    return lateral


def _closed_form(model: str, stretch: float) -> dict[str, float]:
    """Nominal P11, lateral stretch and Cauchy sigma11 (the von Mises stress), in Pa."""
    lateral = _lateral(model, stretch)
    jacobian = stretch * lateral**2
    if model == "neo_hookean":
        p11 = MU * (stretch - 1 / stretch) + LAM * math.log(jacobian) / stretch
    else:
        green = [(s**2 - 1) / 2 for s in (stretch, lateral, lateral)]
        p11 = stretch * (LAM * sum(green) + 2 * MU * green[0])
    return {"p11": p11, "lateral": lateral, "sigma11": p11 * stretch / jacobian}


PLATE = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [plate]
  boundaries: [left, right, front]
  source:
    primitive: rectangle
    size: [{length} m, {width} m]
    sides: {{left: xmin, right: xmax, front: ymin}}
mesh: {{max_size: 12.5 cm}}
materials:
  rubber: {{regions: plate, properties: {{youngs_modulus: {e} Pa, poissons_ratio: {nu}}}}}
physics:
  plate:
    type: solid_mechanics_plane_stress
    options: {{material_model: {model}}}
    boundary_conditions:
      - {{type: prescribed_displacement, boundaries: left, displacement_x: 0 m}}
      - {{type: prescribed_displacement, boundaries: front, displacement_y: 0 m}}
      - {load}
studies:
  main:
    steps:
      - {step}
"""

SOLVER = "solver: {relative_tolerance: 1e-12, absolute_tolerance: 1e-12, max_iterations: 50}"
STATIONARY = f"{{type: stationary, {SOLVER}}}"


def _plate(name: str, model: str, load: str, step: str) -> str:
    """A thin plate on rollers (left and front), loaded on its right edge along x."""
    return PLATE.format(
        name=name, length=LENGTH, width=WIDTH, e=E, nu=NU, model=model, load=load, step=step
    )


def _run(
    path: Path, out: Path
) -> tuple[dict[tuple[str, str], BoundaryQuantity], dict[str, FieldSummary], dict[str, Any]]:
    """Run a model; return its boundary quantities, fields by name and the chosen options."""
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    forces = {(q.name, q.boundary): q for q in report.result.boundary_quantities}
    fields = {f.name: f for f in report.result.fields}
    return forces, fields, report.manifest["physics"]["plate"]["options"]


def _check_uniaxial(
    model: str,
    stretch: float,
    forces: dict[tuple[str, str], BoundaryQuantity],
    fields: dict[str, FieldSummary],
    rel: float,
) -> None:
    """Compare a uniaxial run with the closed form."""
    exact = _closed_form(model, stretch)
    lateral = exact["lateral"]
    u = fields["displacement"]
    reaction = forces[("reaction_force_x", "left")].value
    thickness = fields["out_of_plane_stretch"]
    print(
        f"plate {model} {stretch}: P11 {exact['p11']!r} reaction/W {-reaction / WIDTH!r}, "
        f"lateral {lateral!r} thickness {thickness.minimum!r} {thickness.maximum!r}"
    )
    expected = sorted([(stretch - 1) * LENGTH, (lateral - 1) * WIDTH, 0.0])
    assert u.minimum == pytest.approx(expected[0], rel=rel, abs=1e-13)
    assert u.maximum == pytest.approx(expected[2], rel=rel, abs=1e-13)
    assert reaction == pytest.approx(-exact["p11"] * WIDTH, rel=rel)
    assert forces[("reaction_force_x", "right")].value == pytest.approx(
        exact["p11"] * WIDTH, rel=rel
    )
    assert (thickness.minimum, thickness.maximum) == pytest.approx((lateral, lateral), rel=rel)
    for name in ("von_mises_stress", "cauchy_stress_xx"):
        field = fields[name]
        assert (field.minimum, field.maximum) == pytest.approx(
            (abs(exact["sigma11"]) if name == "von_mises_stress" else exact["sigma11"],) * 2,
            rel=10 * rel,
        ), name
    for name in ("cauchy_stress_yy", "cauchy_stress_xy"):
        field = fields[name]
        assert max(abs(field.minimum), abs(field.maximum)) < 10 * rel * abs(exact["sigma11"])
    assert "cauchy_stress_zz" not in fields  # zero by construction


@pytest.mark.parametrize(
    ("model", "stretch"),
    [
        ("neo_hookean", 1.5),
        ("neo_hookean", 0.7),
        ("saint_venant_kirchhoff", 1.5),
        ("saint_venant_kirchhoff", 0.85),  # it softens in compression (see the 3D test)
    ],
)
def test_uniaxial_tension_of_a_thin_plate_matches_the_closed_form(
    model: str, stretch: float, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    end = (stretch - 1) * LENGTH
    if stretch > 1:  # in one step from the undeformed state
        value, step = f"{end!r} m", STATIONARY
    else:  # in 10 increments
        value = f'{{expression: "{end!r}[m]*t/1[s]"}}'
        step = f"{{type: transient, span: {{end: 1 s, step: 0.1 s}}, {SOLVER}}}"
    load = f"{{type: prescribed_displacement, boundaries: right, displacement_x: {value}}}"
    name = f"plate_{model}_{stretch}".replace(".", "_")
    forces, fields, options = _run(
        write_model(name, _plate(name, model, load, step)), shared_dir / name
    )
    assert options == {"material_model": model, "stress_field": "continuous"}
    _check_uniaxial(model, stretch, forces, fields, rel=1e-9)


@pytest.mark.parametrize("model", ["neo_hookean", "saint_venant_kirchhoff"])
@pytest.mark.parametrize("load", ["traction", "pressure"])
def test_thin_plate_by_dead_traction_and_follower_pressure(
    model: str, load: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """A dead traction P11, or a follower pressure -sigma11 on the thinner, narrower edge."""
    stretch = 1.5
    exact = _closed_form(model, stretch)
    if load == "traction":
        text = f"{{type: traction, boundaries: right, traction_x: {exact['p11']!r} Pa}}"
    else:
        text = f"{{type: pressure, boundaries: right, pressure: {-exact['sigma11']!r} Pa}}"
    name = f"plate_{model}_{load}"
    forces, fields, _ = _run(
        write_model(name, _plate(name, model, text, STATIONARY)), shared_dir / name
    )
    _check_uniaxial(model, stretch, forces, fields, rel=1e-9)


# --------------------------------------------------------------------------- small strains

CANTILEVER = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [beam]
  boundaries: [clamped, tip]
  source:
    primitive: rectangle
    size: [1 m, 0.2 m]
    sides: {{clamped: xmin, tip: xmax}}
mesh: {{max_size: 5 cm}}
materials:
  steel:
    regions: beam
    properties: {{youngs_modulus: 200e9 Pa, poissons_ratio: 0.3, density: 7850 kg/m^3}}
physics:
  plate:
    type: solid_mechanics_plane_stress
    options: {{material_model: {model}}}
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: fixed, boundaries: clamped}}
      - {{type: traction, boundaries: tip, traction_x: 2e3 Pa, traction_y: -1e3 Pa}}
      - {{type: pressure, boundaries: tip, pressure: 5e3 Pa}}
    sources:
      - {{type: gravity, regions: beam, acceleration_y: -9.81 m/s^2}}
studies:
  main: {{steps: [{{type: stationary, {solver}}}]}}
"""


def test_small_strains_give_linear_plane_stress(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """Strains of about 1e-7: the hyperelastic plate agrees with linear plane stress."""
    results = {}
    for model in ("linear_elastic", "neo_hookean", "saint_venant_kirchhoff"):
        name = f"small_plate_{model}"
        text = CANTILEVER.format(name=name, model=model, solver=SOLVER)
        results[model] = _run(write_model(name, text), shared_dir / name)
    forces, fields, _ = results["linear_elastic"]
    linear = fields["displacement"]
    scale = max(abs(linear.minimum), abs(linear.maximum))
    for model in ("neo_hookean", "saint_venant_kirchhoff"):
        f, d, _ = results[model]
        u = d["displacement"]
        thickness = d["out_of_plane_stretch"]
        print(
            f"small strains plate {model}: u {u.minimum!r} {u.maximum!r} vs {linear.minimum!r} "
            f"{linear.maximum!r}, vm {d['von_mises_stress'].maximum!r} vs "
            f"{fields['von_mises_stress'].maximum!r}, lambda_3 {thickness.minimum!r} "
            f"{thickness.maximum!r}"
        )
        # The deflection (u_y, the minimum) to 1e-5; the small axial u_x (the maximum)
        # also shortens by the rotation, theta^2 L ~ 1e-10 m: within 1e-5 of the scale.
        assert u.minimum == pytest.approx(linear.minimum, rel=1e-5, abs=1e-6 * scale)
        assert u.maximum == pytest.approx(linear.maximum, rel=1e-5, abs=1e-5 * scale)
        assert d["von_mises_stress"].maximum == pytest.approx(
            fields["von_mises_stress"].maximum, rel=3e-5
        )
        assert abs(thickness.minimum - 1) < 1e-5 and abs(thickness.maximum - 1) < 1e-5
        # Loads: weight 15.4 kN/m, tractions 0.4 kN/m and 0.2 kN/m, pressure 1 kN/m.
        for key in ("reaction_force_x", "reaction_force_y"):
            hyper, lin = f[(key, "clamped")].value, forces[(key, "clamped")].value
            print(f"  {key}: {hyper!r} vs {lin!r}")
            assert hyper == pytest.approx(lin, abs=0.2), key
