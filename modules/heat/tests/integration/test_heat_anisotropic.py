r"""Anisotropic thermal conductivity (ADR 0048, RF-08): verification of the heat forms.

The conductivity is written in the model file (``principal`` values and an
``orientation``, or a full ``tensor``); the forms come from the formulation and
the test adds, in UFL, the manufactured source :math:`f = -\nabla\cdot(K\nabla T)`
(with the :math:`(K\nabla T)_r / r` term on axisymmetric models), the inward
flux :math:`n \cdot K \nabla T` on one boundary and the Dirichlet data, with its
own copy of :math:`K = R\,\mathrm{diag}(k_i)\,R^T`.

1. MMS, principal values (ratio 10) rotated by 30 deg in 2D and by three
   Z-Y'-X'' angles in 3D: L2 rates p + 1, H1 rates p (P1, P2).
2. MMS with an orientation that varies in space (an angle expression of x and
   y) and a principal value tabulated in the temperature (Newton's residual).
3. Axisymmetric MMS with a full (r, z) tensor with off-diagonal terms, on a ring
   away from the axis.
4. Orthotropic plate ``diag(k_x, k_y)``, ``T = sin(pi x/a)`` on the top and 0
   elsewhere, against the closed form; the same plate rotated by 30 deg (mesh
   and ``orientation``) gives the same errors (the meshes are congruent).
5. Rotated slab through ``omphys run``: ``T = T0 + G x`` held on the x faces and
   the flux ``n . K grad T = +-K_yx G`` given on the y faces (an insulated face
   would be ``n . K grad T = 0``, not ``dT/dn = 0``): exact at P1 (patch test);
   the consistent heat flows are ``-+K_xx G H`` through the x faces and
   ``-+K_yx G W`` through the y faces.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import Stationary
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [body]
  boundaries: [fixed, fed]
  source:
    primitive: {primitive}
    size: {size}
    origin: {origin}
    sides: {{fixed: {fixed}, fed: {fed}}}
mesh: {{max_size: {max_size} m}}
materials:
  ply:
    regions: body
{material}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: fixed, temperature: 300 K}}
      - {{type: heat_flux, boundaries: fed, heat_flux: 0 W/m^2}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

W = "W/(m*K)"
ROTATED_2D = f"""\
    orientation: {{angle: 30 deg}}
    properties:
      thermal_conductivity: {{principal: ["10 {W}", "1 {W}"]}}"""
ROTATED_3D = f"""\
    orientation: {{angles: [30 deg, 20 deg, 10 deg]}}
    properties:
      thermal_conductivity: {{principal: ["10 {W}", "3 {W}", "1 {W}"]}}"""
VARYING = f"""\
    orientation: {{angle: {{expression: "0.5*x/1[m] + 0.3*y/1[m]"}}}}
    properties:
      thermal_conductivity:
        principal:
          - {{table: {{temperature: ["250 K", "350 K"], value: ["5 {W}", "15 {W}"]}}}}
          - "1 {W}"
"""
AXISYMMETRIC = f"""\
    properties:
      thermal_conductivity: {{tensor: [["2 {W}", "0.5 {W}"], ["0.5 {W}", "1 {W}"]]}}"""


def _rotation_2d(angle: Any) -> Any:
    import ufl

    c, s = ufl.cos(angle), ufl.sin(angle)
    return ufl.as_matrix([[c, -s], [s, c]])


def _principal(rotation: Any, values: list[Any]) -> Any:
    import ufl

    return rotation * ufl.diag(ufl.as_vector(values)) * rotation.T


def _conductivity(case: str, x: Any, t: Any) -> Any:
    """The test's own K, in W/(m K)."""
    import ufl

    if case == "rotated_2d":
        return _principal(_rotation_2d(math.radians(30)), [10.0, 1.0])
    if case == "rotated_3d":
        a, b, g = (math.radians(d) for d in (30, 20, 10))
        rz = ufl.as_matrix(
            [[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]]
        )
        ry = ufl.as_matrix(
            [[math.cos(b), 0, math.sin(b)], [0, 1, 0], [-math.sin(b), 0, math.cos(b)]]
        )
        rx = ufl.as_matrix(
            [[1, 0, 0], [0, math.cos(g), -math.sin(g)], [0, math.sin(g), math.cos(g)]]
        )
        return _principal(rz * ry * rx, [10.0, 3.0, 1.0])
    if case == "varying":  # k1 linear in T between the table's points (the solution stays inside)
        return _principal(_rotation_2d(0.5 * x[0] + 0.3 * x[1]), [5 + 0.1 * (t - 250), 1.0])
    return ufl.as_matrix([[2.0, 0.5], [0.5, 1.0]])  # axisymmetric


def _exact(space: str, x: Any) -> Any:
    """Manufactured temperature, in K."""
    import ufl

    if space == "2d_axisymmetric":
        r, z = x[0], x[1]
        return 300 + ufl.sin(ufl.pi * z) * (5 * ufl.cos(ufl.pi * r / 2) + 3 * r**2)
    if space == "3d":
        return 300 + ufl.sin(ufl.pi * x[0]) * ufl.cos(x[1]) * ufl.exp(x[2]) + x[0] ** 2
    return 300 + 20 * ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + 10 * x[0] ** 2


def _setup(path: Path, rotate: float = 0.0) -> tuple[FenicsxContext, Any]:
    """Validate and mesh a model file (the mesh rotated by ``rotate`` rad); build the context."""
    import numpy as np

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    if rotate:
        points = mesh.handle.mesh.geometry.x
        c, s = np.cos(rotate), np.sin(rotate)
        x, y = points[:, 0].copy(), points[:, 1].copy()
        points[:, 0], points[:, 1] = c * x - s * y, s * x + c * y
    setup = model.physics[0]
    step = model.studies[0].steps[0]
    assert isinstance(step, Stationary)
    return FenicsxContext(model, mesh, setup, step), setup


def _solve(
    context: FenicsxContext,
    setup: Any,
    degree: int,
    exact: Any,
    conductivity: Callable[[Any], Any],
    prefix: str,
) -> tuple[float, float, float]:
    """Solve with the manufactured data; return the L2 and H1-seminorm errors and a size h.

    ``h`` is ``N^(-1/d)`` with ``N`` the number of unknowns: rates measured
    against it do not depend on how Gmsh grades the unstructured meshes.
    """
    import numpy as np
    import ufl
    from dolfinx import fem
    from dolfinx.fem.petsc import LinearProblem, NonlinearProblem
    from mpi4py import MPI

    formulation = HeatFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)
    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    k = conductivity(exact)
    flux = k * ufl.grad(exact)
    source = -ufl.div(flux)
    if context.axisymmetric:
        source = source - flux[0] / x[0]
    v = ufl.TestFunction(forms.space)
    rhs = forms.L + source * v * context.dx()
    if "fed" in context.meshed.boundary_tags:
        inward = ufl.dot(flux, ufl.FacetNormal(domain))
        rhs = rhs + inward * v * context.ds([Identifier("fed")])
    boundary = fem.Function(forms.space)
    boundary.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    bcs = [fem.dirichletbc(boundary, context.boundary_dofs(forms.space, [Identifier("fixed")]))]
    options = {"ksp_type": "preonly", "pc_type": "lu"}
    uh = fem.Function(forms.space)
    terms = formulation.nonlinear(context, setup, uh)
    if terms is None:
        solution = LinearProblem(
            forms.a, rhs, bcs=bcs, petsc_options=options, petsc_options_prefix=prefix
        ).solve()
        uh = solution[0] if isinstance(solution, tuple) else solution
    else:
        uh.x.array[:] = 300.0
        residual = terms.form - rhs
        options |= {"snes_type": "newtonls", "snes_rtol": 1e-12, "snes_atol": 1e-12}
        NonlinearProblem(
            residual, uh, bcs=bcs, petsc_options=options, petsc_options_prefix=prefix
        ).solve()
    weight = x[0] if context.axisymmetric else 1
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    difference = uh - exact
    errors = []
    for integrand in (difference**2, ufl.inner(ufl.grad(difference), ufl.grad(difference))):
        local = fem.assemble_scalar(fem.form(integrand * weight * dx))
        errors.append(float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM))))
    unknowns = forms.space.dofmap.index_map.size_global
    return errors[0], errors[1], unknowns ** (-1 / domain.geometry.dim)


CASES = {  # space, primitive, size, origin, fixed, fed, material, mesh divisions
    "rotated_2d": (
        "2d",
        "rectangle",
        "[1 m, 1 m]",
        "[0 m, 0 m]",
        "[xmin, ymin, ymax]",
        "xmax",
        ROTATED_2D,
        (8, 16, 32),
    ),
    "rotated_3d": (
        "3d",
        "box",
        "[1 m, 1 m, 1 m]",
        "[0 m, 0 m, 0 m]",
        "[xmin, ymin, ymax, zmin, zmax]",
        "xmax",
        ROTATED_3D,
        (3, 6, 12),
    ),
    "varying": (
        "2d",
        "rectangle",
        "[1 m, 1 m]",
        "[0 m, 0 m]",
        "[xmin, ymin, ymax]",
        "xmax",
        VARYING,
        (8, 16, 32),
    ),
    "axisymmetric": (
        "2d_axisymmetric",
        "rectangle",
        "[1 m, 1 m]",
        "[0.5 m, 0 m]",
        "[xmin, ymin, ymax]",
        "xmax",
        AXISYMMETRIC,
        (8, 16, 32),
    ),
}


def _rates(errors: list[float], sizes: list[float]) -> list[float]:
    return [
        math.log(errors[i] / errors[i + 1]) / math.log(sizes[i] / sizes[i + 1])
        for i in range(len(errors) - 1)
    ]


@pytest.mark.parametrize("degree", [1, 2])
@pytest.mark.parametrize("case", list(CASES))
def test_mms_rates(case: str, degree: int, write_model: Callable[[str, str], Path]) -> None:
    space, primitive, size, origin, fixed, fed, material, divisions = CASES[case]
    l2, h1, sizes = [], [], []
    for n in divisions:
        name = f"aniso_{case}_p{degree}_{n}"
        text = MODEL.format(
            name=name,
            space=space,
            primitive=primitive,
            size=size,
            origin=origin,
            fixed=fixed,
            fed=fed,
            max_size=1 / n,
            material=material,
        )
        context, setup = _setup(write_model(name, text))
        x = __import__("ufl").SpatialCoordinate(context.mesh)
        exact = _exact(space, x)
        errors = _solve(
            context,
            setup,
            degree,
            exact,
            lambda t, x=x: _conductivity(case, x, t),
            f"aniso_{case}_p{degree}_{n}_",
        )
        l2.append(errors[0])
        h1.append(errors[1])
        sizes.append(errors[2])
    l2_rates, h1_rates = _rates(l2, sizes), _rates(h1, sizes)
    print(case, degree, "L2", l2, l2_rates, "H1", h1, h1_rates)
    assert l2_rates[-1] > degree + 1 - 0.25
    assert h1_rates[-1] > degree - 0.15


PLATE = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [body]
  boundaries: [fixed]
  source:
    primitive: rectangle
    size: [1 m, 0.5 m]
    sides: {{fixed: [xmin, xmax, ymin, ymax]}}
mesh: {{max_size: {max_size} m}}
materials:
  plate:
    regions: body
    orientation: {{angle: {angle} deg}}
    properties:
      thermal_conductivity: {{principal: ["4 W/(m*K)", "1 W/(m*K)"]}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: fixed, temperature: 0 K}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _plate(x: Any, angle: float) -> Any:
    """Closed form of the orthotropic plate, in the plate's own axes (rotated by ``angle``)."""
    import ufl

    c, s = math.cos(angle), math.sin(angle)
    xl, yl = c * x[0] + s * x[1], -s * x[0] + c * x[1]
    m = math.pi * math.sqrt(4.0 / 1.0)
    return ufl.sin(ufl.pi * xl) * ufl.sinh(m * yl) / math.sinh(m * 0.5)


@pytest.mark.parametrize("degree", [1, 2])
def test_orthotropic_plate_and_rotation_invariance(
    degree: int, write_model: Callable[[str, str], Path]
) -> None:
    import ufl

    errors: dict[float, list[float]] = {0.0: [], 30.0: []}
    sizes: list[float] = []
    for angle in errors:
        for n in (8, 16, 32):
            name = f"plate_{int(angle)}_p{degree}_{n}"
            path = write_model(name, PLATE.format(name=name, max_size=1 / n, angle=angle))
            context, setup = _setup(path, rotate=math.radians(angle))
            x = ufl.SpatialCoordinate(context.mesh)
            exact = _plate(x, math.radians(angle))
            k = _principal(_rotation_2d(math.radians(angle)), [4.0, 1.0])
            l2, _, h = _solve(context, setup, degree, exact, lambda t, k=k: k, f"{name}_")
            errors[angle].append(l2)
            if angle == 0.0:
                sizes.append(h)
    rates = _rates(errors[0.0], sizes)
    print("plate", degree, errors, rates)
    assert rates[-1] > degree + 1 - 0.25
    for straight, turned in zip(errors[0.0], errors[30.0], strict=True):
        assert turned == pytest.approx(straight, rel=1e-6)


SLAB = """\
schema_version: 1
name: slab
geometry:
  space: 2d
  regions: [body]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [2 m, 1 m]
    sides: {{left: xmin, right: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: 0.25 m}}
materials:
  ply:
    regions: body
    orientation: {{angle: 30 deg}}
    properties:
      thermal_conductivity: {{principal: ["10 W/(m*K)", "1 W/(m*K)"]}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - type: temperature
        boundaries: [left, right]
        temperature: {{expression: "300[K] + 50[K/m]*x"}}
      - {{type: heat_flux, boundaries: top, heat_flux: {flux!r} W/m^2}}
      - {{type: heat_flux, boundaries: bottom, heat_flux: {minus!r} W/m^2}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  a: {{point: [0.3 m, 0.4 m]}}
  b: {{point: [1.7 m, 0.9 m]}}
"""


def test_rotated_slab_is_exact_and_its_flows_are_k_g(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    from mpi4py import MPI

    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    k_xx, k_xy = 10 * c * c + s * s, 9 * c * s
    g, width, height = 50.0, 2.0, 1.0
    out = shared_dir / "slab"
    text = SLAB.format(flux=k_xy * g, minus=-k_xy * g)
    report = run(write_model("slab", text), out)
    assert report.ok, [str(p) for p in report.problems]
    rows = None
    if MPI.COMM_WORLD.rank == 0:
        with (out / "main_heat_probes.csv").open(encoding="utf-8", newline="") as stream:
            rows = [float(r["temperature [K]"]) for r in csv.DictReader(stream)]
    values = MPI.COMM_WORLD.bcast(rows, root=0)
    for x, value in zip((0.3, 1.7), values, strict=True):
        assert value == pytest.approx(300 + 50 * x, abs=1e-9)
    flows = {
        q["boundary"]: q["value"]
        for q in report.manifest["boundary_quantities"]
        if q["name"] == "heat_flow"
    }
    assert flows["right"] == pytest.approx(-k_xx * g * height, rel=1e-9)
    assert flows["left"] == pytest.approx(k_xx * g * height, rel=1e-9)
    assert flows["top"] == pytest.approx(-k_xy * g * width, rel=1e-9)
    assert flows["bottom"] == pytest.approx(k_xy * g * width, rel=1e-9)
    entry = report.manifest["anisotropic_materials"]["ply"]["thermal_conductivity"]
    assert entry["regions"] == ["body"]
    assert entry["matrix_si"][0][1] == pytest.approx(k_xy)


CLAMPED = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [body]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [2 m, 1 m]
    sides: {{left: xmin, right: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: {max_size} m}}
materials:
  ply:
    regions: body
    orientation: {{angle: 30 deg}}
    properties:
      thermal_conductivity: {{principal: ["10 W/(m*K)", "1 W/(m*K)"]}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - type: temperature
        boundaries: [left, right, bottom, top]
        temperature: {{expression: "300[K] + 50[K/m]*x"}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def test_clamped_rotated_slab_shares_corner_reactions_by_convention(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """All four faces fixed: the total closes, each face is off by the corners' share.

    The same exact field as the rotated slab, ``T = T0 + G x``, now held on
    every face. The reaction of a corner node (fixed by two faces) mixes the
    flux through both faces, ``K_xx G`` on an x face and ``K_yx G`` on a y face,
    and is split equally between them (``reaction.py``): each face's flow is off
    by a share of order ``h (K_xx - K_yx) G``, which halves when the mesh is
    refined, while the four flows still add up to zero (no source) to round-off.
    """
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    k_xx, k_xy = 10 * c * c + s * s, 9 * c * s
    g, width, height = 50.0, 2.0, 1.0
    exact = {
        "left": k_xx * g * height,
        "right": -k_xx * g * height,
        "bottom": k_xy * g * width,
        "top": -k_xy * g * width,
    }
    worst = []
    for size in (0.25, 0.125):
        name = f"clamped_{int(1 / size)}"
        report = run(
            write_model(name, CLAMPED.format(name=name, max_size=size)), shared_dir / name
        )
        assert report.ok, [str(p) for p in report.problems]
        flows = {
            q["boundary"]: q["value"]
            for q in report.manifest["boundary_quantities"]
            if q["name"] == "heat_flow"
        }
        assert sum(flows.values()) == pytest.approx(0.0, abs=1e-9 * k_xx * g * height)
        errors = [abs(flows[face] - value) for face, value in exact.items()]
        print("clamped", size, flows, errors)
        assert max(errors) > 1e-3 * k_xy * g  # the corner share is visible
        assert max(errors) < size * (k_xx + k_xy) * g  # and bounded by the corner cells
        worst.append(max(errors))
    assert worst[1] < 0.7 * worst[0]  # first order in h
