"""Heat conduction on 2d_axisymmetric models: MMS, closed-form cylinders and a transient.

Mesh coordinates are (r, z); the context weighs every integral by 2 pi r.

- MMS with the cylindrical operator -(1/r) d/dr(r k dT/dr) - k d2T/dz2, an
  insulated axis, fixed temperature and convection: L2 rates P1 -> 2, P2 -> 3.
- Solid cylinder with a uniform source and convection at r = R:
  T(r) = T_inf + q R / (2 h) + q (R^2 - r^2) / (4 k), quadratic in r, so P2 is
  exact up to round-off.
- Pipe wall, fixed temperature inside and convection outside:
  T(r) = T_1 - (T_1 - T_inf) ln(r / r_1) / (ln(r_2 / r_1) + k / (h r_2)).
- Cylinder heated through its side (insulated ends, uniform start): after the
  start-up modes decay, T = T_0 + A t + q r^2 / (2 k R) - q R / (4 k) with
  A = 2 q / (rho c_p R). The rise A checks that the side's area (2 pi R H) and
  the volume (pi R^2 H) are weighed consistently; plane 2D would give half.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import Stationary
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation

pytestmark = pytest.mark.integration

K, H, T_EXT = 2.0, 10.0, 273.15  # W/(m*K), W/(m^2*K), K

MMS_MODEL = """\
schema_version: 1
name: mms_axi
geometry:
  space: 2d_axisymmetric
  regions: [cylinder]
  boundaries: [fixed, cooled]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{fixed: [ymin, ymax], cooled: xmax}}
mesh: {{max_size: {max_size} m}}
materials:
  m: {{regions: cylinder, properties: {{thermal_conductivity: 2 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: fixed, temperature: 300 K}}
      - type: convection
        boundaries: cooled
        heat_transfer_coefficient: 10 W/(m^2*K)
        external_temperature: 0 degC
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _mms_error(path: Path, degree: int) -> tuple[float, int]:
    """Solve the manufactured problem; return the weighted L2 error and the unknowns."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from dolfinx.fem.petsc import LinearProblem
    from mpi4py import MPI

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    step = model.studies[0].steps[0]
    assert isinstance(step, Stationary)
    context = FenicsxContext(model, mesh, setup, step)
    assert context.axisymmetric
    forms = HeatFenicsxFormulation(degree).stationary(context, setup)

    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    r, z = x[0], x[1]
    # Zero on z = 0 and z = 1 (fixed at 300 K) and dT/dr = 0 on the axis.
    exact = 300 + ufl.sin(ufl.pi * z) * (50 * ufl.cos(ufl.pi * r / 2) + 30 * r**2)
    n = ufl.FacetNormal(domain)
    v = ufl.TestFunction(forms.space)
    grad = ufl.grad(exact)
    source = -ufl.div(K * grad) - K * grad[0] / r
    robin = K * ufl.dot(grad, n) + H * (exact - T_EXT)
    rhs = forms.L + source * v * context.dx() + robin * v * context.ds([Identifier("cooled")])

    problem = LinearProblem(
        forms.a,
        rhs,
        bcs=forms.bcs,
        petsc_options={"ksp_type": "preonly", "pc_type": "lu"},
        petsc_options_prefix=f"mms_axi_p{degree}_",
    )
    solution = problem.solve()
    uh = solution[0] if isinstance(solution, tuple) else solution

    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((uh - exact) ** 2 * r * dx))
    error = float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))
    return error, forms.space.dofmap.index_map.size_global


@pytest.mark.parametrize(("degree", "expected"), [(1, 2.0), (2, 3.0)])
def test_axisymmetric_l2_convergence_rate(
    degree: int, expected: float, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    errors, unknowns = [], []
    for divisions in (12, 24, 48):
        path = write_model(
            f"mms_axi_{degree}_{divisions}", MMS_MODEL.format(max_size=1 / divisions)
        )
        error, dofs = _mms_error(path, degree)
        errors.append(error)
        unknowns.append(dofs)
    slope = np.polyfit(np.log(unknowns), np.log(errors), 1)[0]
    rate = -2 * slope
    assert rate == pytest.approx(expected, abs=0.2), (rate, errors, unknowns)


CYLINDER = """\
schema_version: 1
name: {name}
geometry:
  space: 2d_axisymmetric
  regions: [rod]
  boundaries: [{boundaries}]
  source:
    primitive: rectangle
    origin: [{r1} m, 0 m]
    size: [{width} m, {height} m]
    sides: {{{sides}}}
mesh: {{max_size: {max_size} m}}
materials:
  m:
    regions: rod
    properties:
      thermal_conductivity: {k} W/(m*K)
      density: {rho} kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
{conditions}
{extra}
studies:
  main: {{steps: [{step}]}}
"""


@pytest.fixture
def degree_two(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Make the backend use the heat formulation with P2 elements."""
    import omphys.infrastructure.fenicsx.backend as backend

    monkeypatch.setattr(backend, "load_formulation", lambda *_: HeatFenicsxFormulation(2))
    yield


def _field(path: Path, out: Path) -> tuple[float, float]:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    [field] = report.result.fields if report.result else []
    return field.minimum, field.maximum


def test_solid_cylinder_with_source_and_convection_is_exact_with_p2(
    degree_two: None, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    radius, q, k, h, t_inf = 0.02, 1.0e6, 15.0, 50.0, 300.0
    model = CYLINDER.format(
        name="rod",
        boundaries="surface",
        r1=0,
        width=radius,
        height=0.05,
        sides="surface: xmax",
        max_size=0.005,
        k=k,
        rho=1,
        conditions=(
            "      - type: convection\n"
            "        boundaries: surface\n"
            f"        heat_transfer_coefficient: {h} W/(m^2*K)\n"
            f"        external_temperature: {t_inf} K"
        ),
        extra=f"    sources: [{{type: heat_source, regions: rod, power_density: {q} W/m^3}}]",
        step="{type: stationary}",
    )
    low, high = _field(write_model("rod", model), shared_dir / "rod")
    surface = t_inf + q * radius / (2 * h)
    assert low == pytest.approx(surface, rel=1e-10)
    assert high == pytest.approx(surface + q * radius**2 / (4 * k), rel=1e-10)


@pytest.mark.parametrize(("degree", "rel"), [(1, 1e-5), (2, 1e-7)])
def test_pipe_wall_matches_the_logarithmic_profile(
    degree: int,
    rel: float,
    monkeypatch: pytest.MonkeyPatch,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    import omphys.infrastructure.fenicsx.backend as backend

    monkeypatch.setattr(backend, "load_formulation", lambda *_: HeatFenicsxFormulation(degree))
    r1, r2, k, h, t1, t_inf = 0.05, 0.08, 0.5, 20.0, 450.0, 290.0
    model = CYLINDER.format(
        name=f"pipe{degree}",
        boundaries="inner, outer",
        r1=r1,
        width=r2 - r1,
        height=0.01,
        sides="inner: xmin, outer: xmax",
        max_size=0.001,
        k=k,
        rho=1,
        conditions=(
            f"      - {{type: temperature, boundaries: inner, temperature: {t1} K}}\n"
            "      - type: convection\n"
            "        boundaries: outer\n"
            f"        heat_transfer_coefficient: {h} W/(m^2*K)\n"
            f"        external_temperature: {t_inf} K"
        ),
        extra="",
        step="{type: stationary}",
    )
    low, high = _field(write_model(f"pipe{degree}", model), shared_dir / f"pipe{degree}")
    outer = t1 - (t1 - t_inf) * math.log(r2 / r1) / (math.log(r2 / r1) + k / (h * r2))
    assert high == pytest.approx(t1, rel=1e-12)
    assert low == pytest.approx(outer, rel=rel)


def test_side_heated_cylinder_warms_at_the_rate_of_its_area_to_volume_ratio(
    degree_two: None, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    radius, q, k, rho_c, t0, end = 0.01, 1.0e3, 10.0, 1.0e4, 300.0, 5.0
    model = CYLINDER.format(
        name="warm",
        boundaries="side",
        r1=0,
        width=radius,
        height=0.02,
        sides="side: xmax",
        max_size=0.002,
        k=k,
        rho=rho_c,
        conditions=f"      - {{type: heat_flux, boundaries: side, heat_flux: {q} W/m^2}}",
        extra=f"    initial: {{temperature: {t0} K}}",
        step=f"{{type: transient, span: {{end: {end} s, step: 50 ms}}}}",
    )
    low, high = _field(write_model("warm", model), shared_dir / "warm")
    rise = 2 * q / (rho_c * radius) * end  # 2 q t / (rho c_p R): area 2 pi R H, volume pi R^2 H
    assert low == pytest.approx(t0 + rise - q * radius / (4 * k), rel=1e-9)
    assert high == pytest.approx(t0 + rise + q * radius / (4 * k), rel=1e-9)
