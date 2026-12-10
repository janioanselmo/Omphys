"""Nearly incompressible and incompressible solids: the mixed u-p form (ADR 0037).

- MMS (CLAUDE.md, rule 6), Taylor-Hood P2-P1: a manufactured displacement and
  pressure, the body force and traction of the test's own stress and the
  constraint's source, for linear elasticity at nu = 0.4999 and nu = 0.5 (plane
  strain, 2d_axisymmetric, 3D) and the incompressible neo-Hookean at nu = 0.5
  and 0.4999 (plane strain, 2d_axisymmetric, large strains). Expected L2 rates:
  displacement 3, pressure 2 (or a little more on these meshes).
- Locking: for a divergence-free displacement (the same solution for every nu),
  the P1 displacement form at nu = 0.4999 is far off where nu = 0.3 is not, and
  converges slowly; the mixed form is as accurate at 0.4999 and 0.5 as at 0.3.
- Lamé's thick cylinder under internal pressure (2d_axisymmetric, plane strain
  along z) through ``omphys run``, at nu = 0.3, 0.4999 and 0.5: bore
  displacement, von Mises stress, the uniform pressure -p_i a^2 / (b^2 - a^2)
  and the radial force.
- Uniaxial stretch of the incompressible neo-Hookean (3D, plane strain,
  2d_axisymmetric) through ``omphys run``: lateral stretch lambda^-1/2 (1/lambda
  in plane strain), nominal stress mu (lambda - lambda^-2) (mu (lambda -
  lambda^-3) in plane strain) as the reaction, Cauchy stress, von Mises stress
  and the pressure -sigma11 / 3 (in plane strain -(sigma11 + sigma33) / 3), to
  round-off; in one step (small stretch) and in load increments.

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

LU = {"ksp_type": "preonly", "pc_type": "lu", "pc_factor_mat_solver_type": "mumps"}

# --------------------------------------------------------------------------- MMS

E_MMS = 10.0  # Pa

MMS = """\
schema_version: 1
name: mms_mixed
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
    options: {{material_model: {model}, formulation: {formulation}}}
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: fixed, boundaries: fixed}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

CASES = {  # space, primitive, size, sides held fixed, mesh divisions
    "plane_strain": ("2d", "rectangle", "[1 m, 1 m]", "[xmin, ymin, ymax]", (8, 16, 32)),
    "axisymmetric": (
        "2d_axisymmetric", "rectangle", "[1 m, 1 m]", "[xmin, ymin, ymax]", (8, 16, 32)
    ),
    "3d": ("3d", "box", "[1 m, 1 m, 1 m]", "[xmin, ymin, ymax, zmin, zmax]", (3, 6, 12)),
}  # fmt: skip


def _exact(case: str, x: Any, scale: float = 1.0) -> tuple[Any, Any]:
    """Manufactured displacement (m), divergence-free, and pressure (Pa).

    Plane: u = curl of a stream function; axisymmetric: u_r = r dg/dz, u_z =
    -(2 g + r dg/dr) (div u = 0 with the hoop strain, smooth on the axis); 3D:
    the curl of a vector potential.
    """
    import ufl

    if case == "axisymmetric":
        r, z = x[0], x[1]
        g = ufl.sin(ufl.pi * z) * (1 + r**2) / 4 + z**2 * r / 8
        u = ufl.as_vector([r * g.dx(1), -(2 * g + r * g.dx(0))])
        p = ufl.cos(ufl.pi * r) * z + r**2
    elif case == "3d":
        a = ufl.as_vector(
            [
                ufl.sin(ufl.pi * x[1]) * x[2] ** 2 / 4,
                ufl.cos(x[0]) * x[2] / 4,
                ufl.sin(ufl.pi * x[0]) * ufl.sin(x[1]) / 4,
            ]
        )
        u = ufl.curl(a)
        p = ufl.sin(ufl.pi * x[0]) * x[1] + x[2] ** 2
    else:
        psi = (ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + x[0] ** 2 * x[1]) / 4
        u = ufl.as_vector([psi.dx(1), -psi.dx(0)])
        p = ufl.cos(ufl.pi * x[0]) * x[1] + x[0] ** 2
    return scale * u, scale * p


def _divergence(case: str, tensor: Any, x: Any) -> Any:
    """Divergence of a 3x3 stress, by rows, in the model's coordinates (body force -div)."""
    import ufl

    if case == "axisymmetric":
        r = x[0]
        return ufl.as_vector(
            [
                tensor[0, 0].dx(0) + tensor[0, 1].dx(1) + (tensor[0, 0] - tensor[2, 2]) / r,
                tensor[1, 0].dx(0) + tensor[1, 1].dx(1) + tensor[1, 0] / r,
            ]
        )
    if case == "3d":
        return ufl.div(tensor)
    return ufl.div(ufl.as_matrix([[tensor[0, 0], tensor[0, 1]], [tensor[1, 0], tensor[1, 1]]]))


def _traction(case: str, tensor: Any, n: Any) -> Any:
    """Traction of a 3x3 stress on a boundary of the model's mesh."""
    import ufl

    if case == "3d":
        return tensor * n
    return ufl.as_matrix([[tensor[0, 0], tensor[0, 1]], [tensor[1, 0], tensor[1, 1]]]) * n


def _mms_errors(path: Path, case: str, model: str, nu: float) -> tuple[float, float, int]:
    """Solve the mixed MMS on the mesh of ``path``: L2 errors of u and p, and the unknowns."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from dolfinx.fem.petsc import LinearProblem
    from mpi4py import MPI

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    mesh = GmshPrimitiveMesher().mesh(report.model, report.document.geometry.source, path.parent)
    setup = report.model.physics[0]
    step = report.model.studies[0].steps[0]
    assert isinstance(step, Stationary)
    context = FenicsxContext(report.model, mesh, setup, step)
    formulation = SolidFenicsxFormulation()
    forms = formulation.stationary(context, setup)
    assert forms.primary == 0
    space = forms.space
    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    n = ufl.FacetNormal(domain)
    mu = E_MMS / (2 * (1 + nu))
    compliance = 3 * (1 - 2 * nu) / E_MMS
    v, q = ufl.split(ufl.TestFunction(space))
    hyperelastic = model == "incompressible_neo_hookean"
    scale = fem.Constant(domain, 1.0 if not hyperelastic else 0.0)
    exact_u, exact_p = _exact(case, x, 0.1 if hyperelastic else 1.0)  # strains up to ~0.25
    u_m, p_m = scale * exact_u, scale * exact_p
    if hyperelastic:
        F = formulation.deformation_gradient(context, u_m)  # noqa: N806
        J = ufl.det(F)  # noqa: N806
        stress = formulation.isochoric_piola(F, mu) - p_m * J * ufl.inv(F).T
        constraint = J - 1 + compliance * p_m
    else:
        eps = formulation.strain_3d(context, u_m)
        stress = 2 * mu * ufl.dev(eps) - p_m * ufl.Identity(3)
        constraint = ufl.tr(eps) + compliance * p_m
    quadrature = 8
    dx = with_degree(context.dx(), quadrature)
    ds = with_degree(context.ds([Identifier("fed")]), quadrature)
    manufactured = (
        -ufl.dot(_divergence(case, stress, x), v) * dx
        + ufl.dot(_traction(case, stress, n), v) * ds
        - q * constraint * dx
    )
    displacements = space.sub(0)
    collapsed, _ = displacements.collapse()
    boundary = fem.Function(collapsed)
    interpolated = fem.Expression(u_m, collapsed.element.interpolation_points)
    facets = context.facet_tags.find(context.facet_tag(Identifier("fixed")))
    dofs = fem.locate_dofs_topological((displacements, collapsed), context.dimension - 1, facets)
    bcs = [fem.dirichletbc(boundary, dofs, displacements)]
    if hyperelastic:
        w = fem.Function(space)
        terms = formulation.nonlinear(context, setup, w)
        assert terms is not None
        residual = ufl.action(forms.a, w) - forms.L + terms.form - manufactured
        settings = SolverSettings(relative_tolerance=1e-11, absolute_tolerance=1e-13)
        newton = NewtonSolver(residual, w, bcs, newton_options(settings, LU), f"mx_{path.stem}_")
        for fraction in (0.25, 0.5, 0.75, 1.0):  # load increments
            scale.value = fraction
            boundary.interpolate(interpolated)
            newton.solve()
        newton.close()
    else:
        boundary.interpolate(interpolated)
        problem = LinearProblem(
            forms.a,
            forms.L + manufactured,
            bcs=bcs,
            petsc_options=LU,
            petsc_options_prefix=f"mx_{path.stem}_",
        )
        solution = problem.solve()
        w = solution[0] if isinstance(solution, tuple) else solution
    u_h, p_h = ufl.split(w)
    weight = x[0] if context.axisymmetric else 1
    measure = ufl.dx(domain=domain, metadata={"quadrature_degree": quadrature})

    def norm(form: Any) -> float:
        local = fem.assemble_scalar(fem.form(form * weight * measure))
        return float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))

    error_u = norm(ufl.inner(u_h - u_m, u_h - u_m))
    error_p = norm((p_h - p_m) ** 2)
    return error_u, error_p, space.dofmap.index_map.size_global


@pytest.mark.parametrize(
    ("case", "model", "nu"),
    [
        ("plane_strain", "linear_elastic", 0.4999),
        ("plane_strain", "linear_elastic", 0.5),
        ("axisymmetric", "linear_elastic", 0.4999),
        ("axisymmetric", "linear_elastic", 0.5),
        ("3d", "linear_elastic", 0.5),
        ("plane_strain", "incompressible_neo_hookean", 0.5),
        ("plane_strain", "incompressible_neo_hookean", 0.4999),
        ("axisymmetric", "incompressible_neo_hookean", 0.5),
    ],
)
def test_mixed_l2_convergence_rates(
    case: str, model: str, nu: float, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    space, primitive, size, fixed, divisions = CASES[case]
    errors_u, errors_p, unknowns = [], [], []
    for n in divisions:
        text = MMS.format(
            space=space,
            primitive=primitive,
            size=size,
            fixed=fixed,
            max_size=1 / n,
            e=E_MMS,
            nu=nu,
            model=model,
            formulation="mixed",
            degree=2,
        )
        path = write_model(f"mms_mixed_{case}_{model}_{nu}_{n}".replace(".", "_"), text)
        with single_threaded():
            error_u, error_p, dofs = _mms_errors(path, case, model, nu)
        errors_u.append(error_u)
        errors_p.append(error_p)
        unknowns.append(dofs)
    h = np.log(1 / np.array(divisions))
    rate_u = np.polyfit(h, np.log(errors_u), 1)[0]
    rate_p = np.polyfit(h, np.log(errors_p), 1)[0]
    print(
        f"MMS mixed {case} {model} nu={nu}: u L2 rate {rate_u:.2f} {errors_u}, "
        f"p L2 rate {rate_p:.2f} {errors_p}, N {unknowns}"
    )
    assert rate_u == pytest.approx(3, abs=0.25), (rate_u, errors_u)
    assert rate_p > 1.8, (rate_p, errors_p)  # 2, or a little more before the asymptote


def _locking_error(path: Path, nu: float, mixed: bool) -> float:
    """L2 error of the displacement for the divergence-free plane-strain solution, p = 0."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from dolfinx.fem.petsc import LinearProblem
    from mpi4py import MPI

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    mesh = GmshPrimitiveMesher().mesh(report.model, report.document.geometry.source, path.parent)
    setup = report.model.physics[0]
    step = report.model.studies[0].steps[0]
    assert isinstance(step, Stationary)
    context = FenicsxContext(report.model, mesh, setup, step)
    formulation = SolidFenicsxFormulation()
    forms = formulation.stationary(context, setup)
    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    n = ufl.FacetNormal(domain)
    u_m, _ = _exact("plane_strain", x)
    mu = E_MMS / (2 * (1 + nu))
    stress = 2 * mu * formulation.strain_3d(context, u_m)  # div u = 0: no volumetric stress
    if mixed:
        v, _ = ufl.split(ufl.TestFunction(forms.space))
        displacements = forms.space.sub(0)
        collapsed, _ = displacements.collapse()
    else:
        v = ufl.TestFunction(forms.space)
        displacements = collapsed = forms.space
    rhs = (
        forms.L
        - ufl.dot(_divergence("plane_strain", stress, x), v) * context.dx()
        + ufl.dot(_traction("plane_strain", stress, n), v) * context.ds([Identifier("fed")])
    )
    boundary = fem.Function(collapsed)
    boundary.interpolate(fem.Expression(u_m, collapsed.element.interpolation_points))
    facets = context.facet_tags.find(context.facet_tag(Identifier("fixed")))
    where = (displacements, collapsed) if mixed else displacements
    dofs = fem.locate_dofs_topological(where, context.dimension - 1, facets)
    bc = fem.dirichletbc(boundary, dofs, *([displacements] if mixed else []))
    problem = LinearProblem(
        forms.a, rhs, bcs=[bc], petsc_options=LU, petsc_options_prefix=f"lock_{path.stem}_"
    )
    solution = problem.solve()
    w = solution[0] if isinstance(solution, tuple) else solution
    u_h = ufl.split(w)[0] if mixed else w
    measure = ufl.dx(domain=domain, metadata={"quadrature_degree": 8})
    local = fem.assemble_scalar(fem.form(ufl.inner(u_h - u_m, u_h - u_m) * measure))
    return float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))


def test_displacement_p1_locks_and_the_mixed_form_does_not(
    write_model: Callable[[str, str], Path],
) -> None:
    import numpy as np

    space, primitive, size, fixed, divisions = CASES["plane_strain"]
    errors: dict[tuple[str, float], list[float]] = {}
    for formulation, degree in (("displacement", 1), ("mixed", 2)):
        for nu in (0.3, 0.4999) if formulation == "displacement" else (0.3, 0.4999, 0.5):
            found = []
            for n in divisions:
                text = MMS.format(
                    space=space,
                    primitive=primitive,
                    size=size,
                    fixed=fixed,
                    max_size=1 / n,
                    e=E_MMS,
                    nu=nu,
                    model="linear_elastic",
                    formulation=formulation,
                    degree=degree,
                )
                name = f"lock_{formulation}_{nu}_{n}".replace(".", "_")
                with single_threaded():
                    path = write_model(name, text)
                    found.append(_locking_error(path, nu, formulation == "mixed"))
            errors[(formulation, nu)] = found
    h = np.log(1 / np.array(divisions))
    rates = {key: float(np.polyfit(h, np.log(e), 1)[0]) for key, e in errors.items()}
    for key, found in errors.items():
        print(f"locking {key}: L2 errors {found}, rate {rates[key]:.2f}")
    p1, p1_locked = errors[("displacement", 0.3)], errors[("displacement", 0.4999)]
    # P1 locks: at nu = 0.4999 it is ten times worse or more, and far from rate 2
    assert all(b > 10 * a for a, b in zip(p1, p1_locked, strict=True))
    assert rates[("displacement", 0.4999)] < 1.5
    # Taylor-Hood: the same accuracy for nu = 0.3, 0.4999 and 0.5, at rate 3
    th = errors[("mixed", 0.3)]
    for nu in (0.4999, 0.5):
        assert errors[("mixed", nu)] == pytest.approx(th, rel=0.05)
        assert rates[("mixed", nu)] == pytest.approx(3, abs=0.25)


# --------------------------------------------------------------------------- run: Lamé

E = 200e9  # Pa, of the cylinder
R1, R2, H, P = 0.1, 0.2, 0.02, 10e6  # m, m, m, Pa


def _run(
    path: Path, out: Path
) -> tuple[dict[tuple[str, str], BoundaryQuantity], dict[str, FieldSummary]]:
    """Run a model; return its boundary quantities by (name, boundary) and fields by name."""
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    forces = {(q.name, q.boundary): q for q in report.result.boundary_quantities}
    fields = {f.name: f for f in report.result.fields}
    return forces, fields


def _lame(nu: float) -> tuple[float, float, float]:
    """Bore displacement (m), bore von Mises stress (Pa) and pressure (Pa), plane strain."""
    c = P * R1**2 / (R2**2 - R1**2)
    u = (1 + nu) / E * ((1 - 2 * nu) * c * R1 + c * R2**2 / R1)
    radial, hoop = -P, c * (1 + R2**2 / R1**2)
    axial = nu * (radial + hoop)
    von_mises = math.sqrt(((radial - hoop) ** 2 + (hoop - axial) ** 2 + (axial - radial) ** 2) / 2)
    return u, von_mises, -(radial + hoop + axial) / 3


RING = """\
schema_version: 1
name: ring
geometry:
  space: 2d_axisymmetric
  regions: [wall]
  boundaries: [bore, outside, bottom, top]
  source:
    primitive: rectangle
    origin: [{r1} m, 0 m]
    size: [{t} m, {h} m]
    sides: {{bore: xmin, outside: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: 5 mm}}
materials:
  steel: {{regions: wall, properties: {{youngs_modulus: {e} Pa, poissons_ratio: {nu}}}}}
physics:
  solid:
    type: solid_mechanics
    options: {{formulation: mixed}}
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: pressure, boundaries: bore, pressure: {p} Pa}}
      - {{type: prescribed_displacement, boundaries: [bottom, top], displacement_z: 0 m}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


@pytest.mark.parametrize("nu", [0.3, 0.4999, 0.5])
def test_lame_cylinder_mixed(
    nu: float, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = RING.format(r1=R1, t=R2 - R1, h=H, e=E, nu=nu, p=P)
    name = f"ring_mixed_{nu}".replace(".", "_")
    forces, fields = _run(write_model(name, text), shared_dir / name)
    u, von_mises, pressure = _lame(nu)
    bore = fields["displacement"].maximum
    stress = fields["von_mises_stress"].maximum
    p = fields["pressure"]
    print(
        f"Lame mixed nu={nu}: u {bore / u - 1:.2e}, von Mises {stress / von_mises - 1:.2e}, "
        f"pressure {p.minimum / pressure - 1:.2e} {p.maximum / pressure - 1:.2e}"
    )
    assert bore == pytest.approx(u, rel=1e-5)
    assert stress == pytest.approx(von_mises, rel=0.005)
    assert (p.minimum, p.maximum) == pytest.approx((pressure, pressure), rel=1e-3)
    radial = forces[("reaction_force_r", "bore")]
    assert radial.value == pytest.approx(P * 2 * math.pi * R1 * H, rel=1e-10)
    assert forces[("reaction_force_z", "bore")].value == pytest.approx(0, abs=1e-6 * P * R1 * H)


# --------------------------------------------------------------------------- run: uniaxial

E_RUBBER = 1.0e6  # Pa
MU = E_RUBBER / 3  # nu = 0.5
LENGTH, WIDTH, HEIGHT, RADIUS = 1.0, 0.5, 0.25, 0.5  # m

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
mesh: {{max_size: 25 cm}}
materials:
  rubber: {{regions: block, properties: {{youngs_modulus: {e} Pa, poissons_ratio: 0.5}}}}
physics:
  solid:
    type: solid_mechanics
    options: {{material_model: incompressible_neo_hookean, formulation: mixed}}
    discretization: {{degree: 2}}
    boundary_conditions:
{conditions}
studies:
  main:
    steps:
      - {step}
"""

SOLVER = "solver: {relative_tolerance: 1e-12, absolute_tolerance: 1e-12, max_iterations: 50}"

GEOMETRY = {  # primitive, size, boundaries, sides, rollers, loaded axis, area
    "3d": (
        "box", f"[{LENGTH} m, {WIDTH} m, {HEIGHT} m]", "[left, right, front, bottom]",
        "{left: xmin, right: xmax, front: ymin, bottom: zmin}",
        ["left: displacement_x", "front: displacement_y", "bottom: displacement_z"],
        "x", WIDTH * HEIGHT,
    ),
    "2d": (
        "rectangle", f"[{LENGTH} m, {WIDTH} m]", "[left, right, front]",
        "{left: xmin, right: xmax, front: ymin}",
        ["left: displacement_x", "front: displacement_y"], "x", WIDTH,
    ),
    "2d_axisymmetric": (
        "rectangle", f"[{RADIUS} m, {LENGTH} m]", "[left, right, axis]",
        "{left: ymin, right: ymax, axis: xmin}",
        ["left: displacement_z", "axis: displacement_r"], "z", math.pi * RADIUS**2,
    ),
}  # fmt: skip


def _uniaxial(stretch: float, plane_strain: bool) -> dict[str, float]:
    """Incompressible neo-Hookean in uniaxial stress (sigma22 = 0, and sigma33 = 0 in 3D)."""
    if plane_strain:  # F = diag(l, 1/l, 1)
        lateral = 1 / stretch
        sigma11 = MU * (stretch**2 - lateral**2)
        sigma33 = MU * (1 - lateral**2)
    else:  # F = diag(l, l^-1/2, l^-1/2)
        lateral = stretch**-0.5
        sigma11 = MU * (stretch**2 - 1 / stretch)
        sigma33 = 0.0
    return {
        "lateral": lateral,
        "p11": sigma11 / stretch,
        "sigma11": sigma11,
        "von_mises": math.sqrt(sigma11**2 + sigma33**2 - sigma11 * sigma33),
        "pressure": -(sigma11 + sigma33) / 3,
    }


@pytest.mark.parametrize("space", ["3d", "2d", "2d_axisymmetric"])
@pytest.mark.parametrize("stretch", [1.1, 1.5, 0.7])
def test_incompressible_neo_hookean_uniaxial(
    space: str, stretch: float, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    primitive, size, boundaries, sides, rollers, axis, area = GEOMETRY[space]
    end = (stretch - 1) * LENGTH
    if abs(end) < 0.15:  # in one step
        value = f"{end!r} m"
        step = f"{{type: stationary, {SOLVER}}}"
    else:  # in load increments, a quasi-static transient step: Newton starts from the
        # prescribed end values, and a P2 cell next to an end moved by more than about a
        # third of its size turns inside out (J < 0) in that start
        value = f'{{expression: "{end!r}[m]*t/1[s]"}}'
        step = f"{{type: transient, span: {{end: 1 s, step: 0.1 s}}, {SOLVER}}}"
    conditions = [
        f"{{type: prescribed_displacement, boundaries: {r.split(': ')[0]}, "
        f"{r.split(': ')[1]}: 0 m}}"
        for r in rollers
    ]
    conditions.append(
        f"{{type: prescribed_displacement, boundaries: right, displacement_{axis}: {value}}}"
    )
    name = f"uniaxial_inh_{space}_{stretch}".replace(".", "_")
    text = BLOCK.format(
        name=name,
        space=space,
        primitive=primitive,
        size=size,
        boundaries=boundaries,
        sides=sides,
        e=E_RUBBER,
        conditions="\n".join(f"      - {c}" for c in conditions),
        step=step,
    )
    forces, fields = _run(write_model(name, text), shared_dir / name)
    exact = _uniaxial(stretch, space == "2d")
    side = RADIUS if space == "2d_axisymmetric" else WIDTH
    u = fields["displacement"]
    reaction = forces[(f"reaction_force_{axis}", "left")].value
    p = fields["pressure"]
    print(
        f"uniaxial incompressible neo-Hookean {space} {stretch}: P11 A {exact['p11'] * area!r} "
        f"reaction {reaction!r}, u {u.minimum!r} {u.maximum!r}, p {p.minimum!r} {p.maximum!r} "
        f"vs {exact['pressure']!r}"
    )
    expected = sorted([end, (exact["lateral"] - 1) * side, 0.0])
    assert u.minimum == pytest.approx(expected[0], rel=1e-9, abs=1e-12)
    assert u.maximum == pytest.approx(expected[2], rel=1e-9, abs=1e-12)
    assert reaction == pytest.approx(-exact["p11"] * area, rel=1e-8)
    assert forces[(f"reaction_force_{axis}", "right")].value == pytest.approx(
        exact["p11"] * area, rel=1e-8
    )
    assert (p.minimum, p.maximum) == pytest.approx((exact["pressure"],) * 2, rel=1e-8)
    vm = fields["von_mises_stress"]
    assert (vm.minimum, vm.maximum) == pytest.approx((exact["von_mises"],) * 2, rel=1e-8)
    component = "zz" if space == "2d_axisymmetric" else "xx"
    sigma = fields[f"cauchy_stress_{component}"]
    assert (sigma.minimum, sigma.maximum) == pytest.approx((exact["sigma11"],) * 2, rel=1e-8)
