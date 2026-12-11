"""Hyperelasticity (large deformations, ADR 0034): MMS, uniaxial stretch, small-strain limit.

- MMS (CLAUDE.md, rule 6): a manufactured large displacement (strains up to
  about 0.5), the body force -Div P and the traction P N of the test's own
  neo-Hookean (or Saint Venant-Kirchhoff) stress, in plane strain, 3D and
  2d_axisymmetric (divergence in cylindrical coordinates, with the hoop
  stress). Expected L2 rates p + 1: P1 -> 2, P2 -> 3.
- Uniaxial stretch of a block on rollers through ``omphys run``: the
  deformation is homogeneous, so P1 is exact and the results match the closed
  form to round-off: the nominal stress P11 (the reaction force over the
  reference area), the lateral stretch (the root of P22 = 0, or a closed form
  for Saint Venant-Kirchhoff) and the Cauchy (von Mises) stress, under a
  prescribed displacement, a dead traction P11 and a follower pressure
  -sigma11; in 3D, plane strain and 2d_axisymmetric; stretched and compressed;
  in one stationary step and in load increments (a quasi-static transient
  step).
- Small strains: both hyperelastic models give the linear elastic result.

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
    """Return (lambda, mu), in Pa."""
    return young * nu / ((1 + nu) * (1 - 2 * nu)), young / (2 * (1 + nu))


# --------------------------------------------------------------------------- MMS

E_MMS, NU_MMS = 10.0, 0.3  # Pa, dimensionless
RAMP = (0.25, 0.5, 0.75, 1.0)
"""Load increments of the MMS: in one step, Newton's first iterate inverts cells."""

MMS = """\
schema_version: 1
name: mms_hyper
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
    type: solid_mechanics
    options: {{material_model: {model}}}
    boundary_conditions:
      - {{type: fixed, boundaries: fixed}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

MMS_CASES = {  # space, primitive, size, sides held fixed, mesh divisions
    "plane_strain": ("2d", "rectangle", "[1 m, 1 m]", "[xmin, ymin, ymax]", (8, 16, 32)),
    "3d": ("3d", "box", "[1 m, 1 m, 1 m]", "[xmin, ymin, ymax, zmin, zmax]", (4, 8, 16)),
    "axisymmetric": (
        "2d_axisymmetric", "rectangle", "[1 m, 1 m]", "[xmin, ymin, ymax]", (8, 16, 32)
    ),
}  # fmt: skip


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


def _piola(model: str, F: Any, lam: float, mu: float) -> Any:  # noqa: N803
    """The test's own first Piola-Kirchhoff stress, 3x3, in Pa."""
    import ufl

    if model == "neo_hookean":
        inverse_t = ufl.inv(F).T
        return mu * (F - inverse_t) + lam * ufl.ln(ufl.det(F)) * inverse_t
    green = (F.T * F - ufl.Identity(3)) / 2
    return F * (lam * ufl.tr(green) * ufl.Identity(3) + 2 * mu * green)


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
    formulation = SolidFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)
    u = fem.Function(forms.space)
    terms = formulation.nonlinear(context, setup, u)
    assert terms is not None

    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    scale = fem.Constant(domain, 0.0)  # load continuation: the solution scaled by 1/4, ..., 1
    exact = scale * _exact(case, x)
    lam, mu = _lame(E_MMS, NU_MMS)
    g = ufl.grad(exact)
    if case == "3d":
        F = ufl.Identity(3) + g  # noqa: N806
    else:
        hoop = 1 + exact[0] / x[0] if case == "axisymmetric" else 1
        F = ufl.as_matrix([[1 + g[0, 0], g[0, 1], 0], [g[1, 0], 1 + g[1, 1], 0], [0, 0, hoop]])  # noqa: N806
    P = _piola(model, F, lam, mu)  # noqa: N806
    n = ufl.FacetNormal(domain)
    if case == "axisymmetric":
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
        plane = ufl.as_matrix([[P[0, 0], P[0, 1]], [P[1, 0], P[1, 1]]])
        force = -ufl.div(plane)
    if case == "3d":
        traction = P * n
    else:
        traction = ufl.as_matrix([[P[0, 0], P[0, 1]], [P[1, 0], P[1, 1]]]) * n
    v = ufl.TestFunction(forms.space)
    quadrature = 2 * degree + 4
    residual = (
        ufl.action(forms.a, u)
        - forms.L
        + terms.form
        - ufl.dot(force, v) * with_degree(context.dx(), quadrature)
        - ufl.dot(traction, v) * with_degree(context.ds([Identifier("fed")]), quadrature)
    )
    boundary = fem.Function(forms.space)
    interpolated = fem.Expression(exact, forms.space.element.interpolation_points)
    bcs = [fem.dirichletbc(boundary, context.boundary_dofs(forms.space, [Identifier("fixed")]))]
    settings = SolverSettings(relative_tolerance=1e-11, absolute_tolerance=1e-13)
    options = newton_options(
        settings, {"ksp_type": "preonly", "pc_type": "lu", "pc_factor_mat_solver_type": "mumps"}
    )
    newton = NewtonSolver(residual, u, bcs, options, f"hyper_{path.stem}_")
    iterations = 0
    for fraction in RAMP:
        scale.value = fraction
        boundary.interpolate(interpolated)
        iterations += newton.solve()
    newton.close()

    weight = x[0] if context.axisymmetric else 1
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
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
        ("3d", "neo_hookean", 1),
        ("3d", "neo_hookean", 2),
        ("axisymmetric", "neo_hookean", 1),
        ("axisymmetric", "neo_hookean", 2),
    ],
)
def test_l2_convergence_rate_large_displacement(
    case: str, model: str, degree: int, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    space, primitive, size, fixed, divisions = MMS_CASES[case]
    if case == "3d" and degree == 2:
        divisions = (3, 6, 12)
    errors, unknowns, iterations = [], [], []
    for n in divisions:
        text = MMS.format(
            space=space,
            primitive=primitive,
            size=size,
            fixed=fixed,
            max_size=1 / n,
            e=E_MMS,
            nu=NU_MMS,
            model=model,
        )
        path = write_model(f"mms_hyper_{case}_{model}_{degree}_{n}", text)
        with single_threaded():  # as the backend: threaded MUMPS/BLAS is far slower
            error, dofs, its = _mms_error(path, case, model, degree)
        errors.append(error)
        unknowns.append(dofs)
        iterations.append(its)
    rate = np.polyfit(np.log(1 / np.array(divisions)), np.log(errors), 1)[0]
    print(
        f"MMS hyperelastic {case} {model} P{degree}: L2 rate {rate:.2f}, errors {errors}, "
        f"N {unknowns}, Newton {iterations}"
    )
    assert rate == pytest.approx(degree + 1, abs=0.2), (rate, errors, unknowns)


# --------------------------------------------------------------------------- uniaxial stretch

E, NU = 1.0e6, 0.3  # Pa (a rubber-like stiffness), dimensionless
LAM, MU = _lame(E, NU)
LENGTH, WIDTH, HEIGHT = 1.0, 0.5, 0.25  # m
RADIUS = 0.5  # m, of the axisymmetric cylinder (its length is LENGTH, along z)


def _lateral(model: str, stretch: float, plane_strain: bool) -> float:
    """Lateral stretch of uniaxial stress (P22 = 0, and P33 = 0 unless in plane strain).

    Neo-Hookean: the root of mu (l2^2 - 1) + lam ln J = 0, J = l1 l2^2 (l1 l2 in
    plane strain), by Newton's method to round-off. Saint Venant-Kirchhoff:
    E22 = -lam E11 / (2 (lam + mu)) (-lam E11 / (lam + 2 mu) in plane strain).
    """
    if model == "saint_venant_kirchhoff":
        e11 = (stretch**2 - 1) / 2
        e22 = -LAM * e11 / (LAM + 2 * MU) if plane_strain else -LAM * e11 / (2 * (LAM + MU))
        return math.sqrt(1 + 2 * e22)
    power = 1 if plane_strain else 2
    lateral = 1.0
    for _ in range(100):
        value = MU * (lateral**2 - 1) + LAM * math.log(stretch * lateral**power)
        slope = 2 * MU * lateral + LAM * power / lateral
        change = value / slope
        lateral -= change
        if abs(change) < 1e-16:
            break
    return lateral


def _closed_form(model: str, stretch: float, plane_strain: bool) -> dict[str, float]:
    """Nominal P11, lateral stretch, Cauchy sigma11 and sigma33 and von Mises, in Pa."""
    lateral = _lateral(model, stretch, plane_strain)
    third = 1.0 if plane_strain else lateral
    jacobian = stretch * lateral * third
    if model == "neo_hookean":
        p11 = MU * (stretch - 1 / stretch) + LAM * math.log(jacobian) / stretch
        p33 = MU * (third - 1 / third) + LAM * math.log(jacobian) / third
    else:
        green = [(s**2 - 1) / 2 for s in (stretch, lateral, third)]
        trace = sum(green)
        p11 = stretch * (LAM * trace + 2 * MU * green[0])
        p33 = third * (LAM * trace + 2 * MU * green[2])
    sigma11 = p11 * stretch / jacobian
    sigma33 = p33 * third / jacobian
    return {
        "p11": p11,
        "lateral": lateral,
        "sigma11": sigma11,
        "sigma33": sigma33,
        "von_mises": math.sqrt(sigma11**2 + sigma33**2 - sigma11 * sigma33),
    }


BLOCK = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [block]
  boundaries: {boundaries}
  source:
    primitive: {primitive}
    size: {size}
    sides: {sides}
mesh: {{max_size: 12.5 cm}}
materials:
  rubber: {{regions: block, properties: {{youngs_modulus: {e} Pa, poissons_ratio: {nu}}}}}
physics:
  solid:
    type: solid_mechanics
    options: {{material_model: {model}}}
    boundary_conditions:
{conditions}
studies:
  main:
    steps:
      - {step}
"""

SOLVER = "solver: {relative_tolerance: 1e-12, absolute_tolerance: 1e-12, max_iterations: 50}"


def _block(name: str, space: str, model: str, load: str, step: str) -> str:
    """A block (or a cylinder) on rollers, loaded on its far end along the first/axial axis."""
    if space == "3d":
        primitive, size = "box", f"[{LENGTH} m, {WIDTH} m, {HEIGHT} m]"
        boundaries = "[left, right, front, bottom]"
        sides = "{left: xmin, right: xmax, front: ymin, bottom: zmin}"
        rollers = [
            "{type: prescribed_displacement, boundaries: left, displacement_x: 0 m}",
            "{type: prescribed_displacement, boundaries: front, displacement_y: 0 m}",
            "{type: prescribed_displacement, boundaries: bottom, displacement_z: 0 m}",
        ]
    elif space == "2d":
        primitive, size = "rectangle", f"[{LENGTH} m, {WIDTH} m]"
        boundaries = "[left, right, front]"
        sides = "{left: xmin, right: xmax, front: ymin}"
        rollers = [
            "{type: prescribed_displacement, boundaries: left, displacement_x: 0 m}",
            "{type: prescribed_displacement, boundaries: front, displacement_y: 0 m}",
        ]
    else:  # a cylinder along z: r in [0, RADIUS], z in [0, LENGTH]
        primitive, size = "rectangle", f"[{RADIUS} m, {LENGTH} m]"
        boundaries = "[left, right, axis]"
        sides = "{left: ymin, right: ymax, axis: xmin}"
        rollers = [
            "{type: prescribed_displacement, boundaries: left, displacement_z: 0 m}",
            "{type: prescribed_displacement, boundaries: axis, displacement_r: 0 m}",
        ]
    return BLOCK.format(
        name=name,
        space=space,
        primitive=primitive,
        size=size,
        boundaries=boundaries,
        sides=sides,
        e=E,
        nu=NU,
        model=model,
        conditions="\n".join(f"      - {c}" for c in [*rollers, load]),
        step=step,
    )


def _run(
    path: Path, out: Path
) -> tuple[dict[tuple[str, str], BoundaryQuantity], dict[str, FieldSummary], dict[str, Any]]:
    """Run a model; return its boundary quantities, fields by name and the engine info."""
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    forces = {(q.name, q.boundary): q for q in report.result.boundary_quantities}
    fields = {f.name: f for f in report.result.fields}
    info = dict(report.result.info)
    info["options"] = report.manifest["physics"]["solid"]["options"]
    return forces, fields, info


SPACES = {"3d": ("x", WIDTH * HEIGHT), "2d": ("x", WIDTH), "2d_axisymmetric": ("z", None)}


@pytest.mark.parametrize("space", ["3d", "2d", "2d_axisymmetric"])
@pytest.mark.parametrize(
    ("model", "stretch"),
    [
        ("neo_hookean", 1.5),
        ("neo_hookean", 0.7),
        ("saint_venant_kirchhoff", 1.5),
        # Saint Venant-Kirchhoff softens in compression: at 0.7 the homogeneous state is
        # not the solution the increments follow (a non-uniform one, 5 % less force).
        ("saint_venant_kirchhoff", 0.85),
    ],
)
def test_uniaxial_stretch_matches_the_closed_form(
    space: str,
    model: str,
    stretch: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    axis, area = SPACES[space]
    if area is None:
        area = math.pi * RADIUS**2
    plane_strain = space == "2d"
    end = (stretch - 1) * LENGTH
    if stretch > 1:  # in one step from the undeformed state
        value = f"{end!r} m"
        step = f"{{type: stationary, {SOLVER}}}"
    else:  # in 10 increments: in one, the first Newton iterate would turn cells inside out
        value = f'{{expression: "{end!r}[m]*t/1[s]"}}'
        step = f"{{type: transient, span: {{end: 1 s, step: 0.1 s}}, {SOLVER}}}"
    load = f"{{type: prescribed_displacement, boundaries: right, displacement_{axis}: {value}}}"
    name = f"stretch_{space}_{model}_{stretch}".replace(".", "_")
    forces, fields, _ = _run(
        write_model(name, _block(name, space, model, load, step)), shared_dir / name
    )
    exact = _closed_form(model, stretch, plane_strain)
    lateral = exact["lateral"]
    side = RADIUS if space == "2d_axisymmetric" else WIDTH
    u = fields["displacement"]
    reaction = forces[(f"reaction_force_{axis}", "left")].value
    print(
        f"stretch {space} {model} {stretch}: P11 {exact['p11']!r} reaction {reaction!r}, "
        f"lateral {lateral!r} u {u.minimum!r} {u.maximum!r}"
    )
    expected = sorted([(stretch - 1) * LENGTH, (lateral - 1) * side, 0.0])
    assert u.minimum == pytest.approx(expected[0], rel=1e-10, abs=1e-13)
    assert u.maximum == pytest.approx(expected[2], rel=1e-10, abs=1e-13)
    assert reaction == pytest.approx(-exact["p11"] * area, rel=1e-9)
    assert forces[(f"reaction_force_{axis}", "right")].value == pytest.approx(
        exact["p11"] * area, rel=1e-9
    )
    vm = fields["von_mises_stress"]
    assert (vm.minimum, vm.maximum) == pytest.approx(
        (exact["von_mises"], exact["von_mises"]), rel=1e-8
    )
    component = {"3d": "xx", "2d": "xx", "2d_axisymmetric": "zz"}[space]
    sigma = fields[f"cauchy_stress_{component}"]
    assert (sigma.minimum, sigma.maximum) == pytest.approx(
        (exact["sigma11"], exact["sigma11"]), rel=1e-8
    )
    if plane_strain:
        out = fields["cauchy_stress_zz"]
        assert out.maximum == pytest.approx(exact["sigma33"], rel=1e-8)


@pytest.mark.parametrize("load", ["traction", "pressure", "increments"])
def test_neo_hookean_stretch_by_traction_pressure_and_increments(
    load: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """A dead traction P11, a follower pressure -sigma11, or the stretch in 4 increments."""
    stretch = 1.5
    exact = _closed_form("neo_hookean", stretch, plane_strain=False)
    step = f"{{type: stationary, {SOLVER}}}"
    if load == "traction":
        text = f"{{type: traction, boundaries: right, traction_x: {exact['p11']!r} Pa}}"
    elif load == "pressure":
        text = f"{{type: pressure, boundaries: right, pressure: {-exact['sigma11']!r} Pa}}"
    else:
        rate = (stretch - 1) * LENGTH
        text = (
            "{type: prescribed_displacement, boundaries: right, "
            f'displacement_x: {{expression: "{rate!r}[m]*t/1[s]"}}}}'
        )
        step = f"{{type: transient, span: {{end: 1 s, step: 0.25 s}}, {SOLVER}}}"
    name = f"stretch_nh_{load}"
    forces, fields, engine = _run(
        write_model(name, _block(name, "3d", "neo_hookean", text, step)), shared_dir / name
    )
    u = fields["displacement"]
    print(f"neo-Hookean by {load}: u {u.minimum!r} {u.maximum!r}, engine {engine}")
    assert engine["options"] == {
        "material_model": "neo_hookean",
        "formulation": "displacement",
        "stress_field": "continuous",
    }
    assert u.maximum == pytest.approx((stretch - 1) * LENGTH, rel=1e-9)
    assert u.minimum == pytest.approx((exact["lateral"] - 1) * WIDTH, rel=1e-9)
    reaction = forces[("reaction_force_x", "left")].value
    assert reaction == pytest.approx(-exact["p11"] * WIDTH * HEIGHT, rel=1e-9)
    vm = fields["von_mises_stress"]
    assert vm.maximum == pytest.approx(exact["sigma11"], rel=1e-8)


# --------------------------------------------------------------------------- small strains

CANTILEVER = """\
schema_version: 1
name: {name}
geometry:
  space: 3d
  regions: [beam]
  boundaries: [clamped, tip]
  source:
    primitive: box
    size: [1 m, 0.2 m, 0.1 m]
    sides: {{clamped: xmin, tip: xmax}}
mesh: {{max_size: 5 cm}}
materials:
  steel:
    regions: beam
    properties: {{youngs_modulus: 200e9 Pa, poissons_ratio: 0.3, density: 7850 kg/m^3}}
physics:
  solid:
    type: solid_mechanics
    options: {{material_model: {model}}}
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: fixed, boundaries: clamped}}
      - {{type: traction, boundaries: tip, traction_y: -1e3 Pa, traction_z: 2e3 Pa}}
      - {{type: pressure, boundaries: tip, pressure: 5e3 Pa}}
    sources:
      - {{type: gravity, regions: beam, acceleration_y: -9.81 m/s^2}}
studies:
  main: {{steps: [{{type: stationary, {solver}}}]}}
"""


def test_small_strains_give_linear_elasticity(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """Strains of about 1e-6: the hyperelastic results agree with linear ones to ~1e-5."""
    results = {}
    for model in ("linear_elastic", "neo_hookean", "saint_venant_kirchhoff"):
        name = f"small_{model}"
        text = CANTILEVER.format(name=name, model=model, solver=SOLVER)
        results[model] = _run(write_model(name, text), shared_dir / name)
    forces, fields, _ = results["linear_elastic"]
    scale = max(abs(fields["displacement"].minimum), abs(fields["displacement"].maximum))
    for model in ("neo_hookean", "saint_venant_kirchhoff"):
        f, d, _ = results[model]
        u, linear = d["displacement"], fields["displacement"]
        print(
            f"small strains {model}: u {u.minimum!r} {u.maximum!r} vs {linear.minimum!r} "
            f"{linear.maximum!r}, vm {d['von_mises_stress'].maximum!r} vs "
            f"{fields['von_mises_stress'].maximum!r}"
        )
        assert u.minimum == pytest.approx(linear.minimum, rel=1e-5, abs=1e-6 * scale)
        assert u.maximum == pytest.approx(linear.maximum, rel=1e-5, abs=1e-6 * scale)
        assert d["von_mises_stress"].maximum == pytest.approx(
            fields["von_mises_stress"].maximum, rel=3e-5
        )
        # The follower pressure turns with the tip (slope ~1e-5): reactions within 1e-5 of
        # the total load, about 1.7 kN (weight 1541 N, pressure 100 N, tractions 20 N, 40 N).
        for key in ("reaction_force_y", "reaction_force_z", "reaction_force_x"):
            hyper, lin = f[(key, "clamped")].value, forces[(key, "clamped")].value
            print(f"  {key}: {hyper!r} vs {lin!r}")
            assert hyper == pytest.approx(lin, abs=1.7e-2), key
