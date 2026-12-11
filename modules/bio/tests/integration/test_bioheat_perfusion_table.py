r"""Blood perfusion tabulated in temperature, :math:`\omega_b(T)` (ADR 0032 item 5.1).

The perfusion term leaves the linear forms for Newton's residual,
:math:`\int \omega_b(T) \rho_b c_b (T - T_a) v \, dx`. Checks:

- **MMS** in 2D with a five-point table (piecewise linear in T), metabolic heat
  and convection, through the formulation's forms and the backend's Newton
  solver: L2 rates P1 -> 2, P2 -> 3;
- **half-space** (steady 1D, skin at :math:`T_s`, deep insulated core, no
  metabolic heat) with :math:`\omega_b` linear in T,
  :math:`h(\theta) = h_0 + h_1 \theta`, :math:`\theta = T - T_a`: then
  :math:`k \theta'' = h_0 \theta + h_1 \theta^2`, whose decaying solution is
  :math:`\theta = A / \sinh^2(\kappa (x + x_0))` with :math:`\kappa = \sqrt{h_0/k}/2`,
  :math:`A = 3 h_0 / (2 h_1)` and :math:`\sinh^2(\kappa x_0) = A / \theta_s`; the
  first integral gives the heat flow through the skin,
  :math:`k \theta'(0) = -\sqrt{k (h_0 \theta_s^2 + 2 h_1 \theta_s^3 / 3)}`;
- **lumped** (insulated, uniform start): :math:`\dot\theta = -(a + b \theta) \theta`,
  :math:`a = h_0/(\rho c_p)`, :math:`b = h_1/(\rho c_p)`, so
  :math:`\theta = a \theta_0 e^{-a t} / (a + b \theta_0 (1 - e^{-a t}))`: backward
  Euler converges at order 1, Crank-Nicolson at order 2.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import SolverSettings, Stationary
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_bio.infrastructure.fenicsx import BioheatFenicsxFormulation

pytestmark = pytest.mark.integration

MMS = """\
schema_version: 1
name: mms_perfusion_table
geometry:
  space: 2d
  regions: [square]
  boundaries: [fixed, cooled]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{fixed: [xmin, ymin, ymax], cooled: xmax}}
mesh: {{max_size: {max_size} m}}
materials:
  tissue:
    regions: square
    properties:
      thermal_conductivity: 2 W/(m*K)
      metabolic_heat: 400 W/m^3
      blood_perfusion_rate:
        table:
          temperature: [250 K, 300 K, 350 K, 400 K, 450 K]
          value: [5e-3 1/s, 1e-2 1/s, 2.5e-2 1/s, 3e-2 1/s, 3.2e-2 1/s]
physics:
  tissue:
    type: bioheat
    parameters:
      blood_density: 1000 kg/m^3
      blood_heat_capacity: 4 J/(kg*K)
      arterial_temperature: 310 K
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
    """Solve the manufactured problem with Newton; return the L2 error and the unknowns."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.backend import petsc_options
    from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver, newton_options

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    step = model.studies[0].steps[0]
    assert isinstance(step, Stationary)
    context = FenicsxContext(model, mesh, setup, step)
    formulation = BioheatFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)
    u = fem.Function(forms.space)
    terms = formulation.nonlinear(context, setup, u)
    assert terms is not None  # the perfusion is in Newton's residual

    x = ufl.SpatialCoordinate(context.mesh)
    exact = 300 + 50 * ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + 30 * x[0] ** 2
    omega = context.material_expression("blood_perfusion_rate", {"temperature": exact})
    n = ufl.FacetNormal(context.mesh)
    v = ufl.TestFunction(forms.space)
    source = -ufl.div(2.0 * ufl.grad(exact)) + omega * 4000.0 * (exact - 310.0) - 400.0
    robin = 2.0 * ufl.dot(ufl.grad(exact), n) + 10.0 * (exact - 273.15)
    rhs = forms.L + source * v * context.dx() + robin * v * context.ds([Identifier("cooled")])
    residual = ufl.action(forms.a, u) - rhs + terms.form

    boundary = fem.Function(forms.space)
    boundary.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    dofs = context.boundary_dofs(forms.space, [Identifier("fixed")])
    u.x.array[:] = terms.guess
    settings = SolverSettings(relative_tolerance=1e-12, absolute_tolerance=1e-12)
    options = newton_options(settings, petsc_options(settings))
    bcs = [fem.dirichletbc(boundary, dofs)]
    NewtonSolver(residual, u, bcs, options, f"bio_perf{degree}_").solve()

    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((u - exact) ** 2 * dx))
    error = float(np.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM)))
    return error, forms.space.dofmap.index_map.size_global


@pytest.mark.parametrize(("degree", "expected"), [(1, 2.0), (2, 3.0)])
def test_l2_convergence_rate_with_tabulated_perfusion(
    degree: int, expected: float, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    errors, unknowns = [], []
    for divisions in (12, 24, 48):
        path = write_model(f"perf_{degree}_{divisions}", MMS.format(max_size=1 / divisions))
        error, dofs = _mms_error(path, degree)
        errors.append(error)
        unknowns.append(dofs)
    rate = -2 * np.polyfit(np.log(unknowns), np.log(errors), 1)[0]
    print(f"bioheat omega(T) MMS P{degree}: rate {rate:.3f}, errors {errors}")
    assert rate == pytest.approx(expected, abs=0.2), (rate, errors, unknowns)


K = 0.5  # W/(m*K)
RHO_B, C_B, T_A = 1050.0, 3617.0, 310.15  # kg/m^3, J/(kg*K), K
RHO, C_P = 1090.0, 3421.0  # kg/m^3, J/(kg*K) of the tissue
OMEGA_0, SLOPE = 5.0e-4, 1.0e-4  # 1/s at T_a, 1/(s*K)
TOP = 340.0  # K: the table runs from T_a to TOP, linear
H_0, H_1 = OMEGA_0 * RHO_B * C_B, SLOPE * RHO_B * C_B  # W/(m^3*K), W/(m^3*K^2)

SLAB = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [muscle]
  boundaries: [skin, core]
  source: {{primitive: interval, size: [{length!r} m], sides: {{skin: xmin, core: xmax}}}}
mesh: {{max_size: {max_size!r} m}}
materials:
  muscle:
    regions: muscle
    properties:
      thermal_conductivity: 0.5 W/(m*K)
      density: 1090 kg/m^3
      heat_capacity: 3421 J/(kg*K)
      blood_perfusion_rate:
        table:
          temperature: [{t_a!r} K, {top!r} K]
          value: [{low!r} 1/s, {high!r} 1/s]
physics:
  tissue:
    type: bioheat
    discretization: {{degree: 2}}
    parameters:
      blood_density: 1050 kg/m^3
      blood_heat_capacity: 3617 J/(kg*K)
      arterial_temperature: {t_a!r} K
{conditions}{initial}studies:
  main: {{steps: [{step}]}}
probes:
  across: {{line: {{from: [0 m], to: [{length!r} m], points: 81}}}}
  middle: {{point: [{middle!r} m]}}
"""


def _slab(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
    name: str,
    length: float,
    max_size: float,
    *,
    conditions: str = "",
    initial: str = "",
    step: str = "{type: stationary}",
) -> tuple[list[tuple[float, float]], dict[str, float], dict[str, object]]:
    """Run; return the ``across`` probe (x, T) at the last instant, the flows and the engine."""
    text = SLAB.format(
        name=name,
        length=length,
        middle=length / 2,
        max_size=max_size,
        t_a=T_A,
        top=TOP,
        low=OMEGA_0,
        high=OMEGA_0 + SLOPE * (TOP - T_A),
        conditions=conditions,
        initial=initial,
        step=step,
    )
    out = shared_dir / name
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    rows = probe_rows(out / "main_tissue_probes.csv")
    last = max(float(r["time [s]"]) for r in rows)
    profile = sorted(
        (float(r["x [m]"]), float(r["temperature [K]"]))
        for r in rows
        if r["probe"] == "across" and float(r["time [s]"]) == pytest.approx(last)
    )
    flows = {
        e["boundary"]: e["value"]
        for e in report.manifest.get("boundary_quantities", [])
        if e["name"] == "heat_flow"
    }
    return profile, flows, report.manifest["engine"]


def test_half_space_with_perfusion_linear_in_temperature(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    skin = 318.15  # K (45 degC)
    theta_s = skin - T_A
    kappa = math.sqrt(H_0 / K) / 2  # 1/m
    amplitude = 3 * H_0 / (2 * H_1)  # K
    x_0 = math.asinh(math.sqrt(amplitude / theta_s)) / kappa
    length = 16 / (2 * kappa)  # 16 decay lengths of the linearised problem
    condition = f"{{type: temperature, boundaries: skin, temperature: {skin!r} K}}"
    profile, flows, engine = _slab(
        write_model,
        shared_dir,
        probe_rows,
        "half_space",
        length,
        2.5e-4,
        conditions=f"    boundary_conditions:\n      - {condition}\n",
    )
    worst = max(
        abs(t - (T_A + amplitude / math.sinh(kappa * (x + x_0)) ** 2))
        for x, t in profile
        if x <= length / 2
    )
    flow = -math.sqrt(K * (H_0 * theta_s**2 + 2 * H_1 * theta_s**3 / 3))  # W/m^2
    print(
        f"half-space omega(T): max |T - exact| {worst:.2e} K; skin flow {flows['skin']:.8g} "
        f"vs {flow:.8g}; Newton {engine['newton_iterations']}"
    )
    assert engine["newton_iterations"] >= 2
    assert worst < 1e-5
    assert flows["skin"] == pytest.approx(flow, rel=1e-6)


THETA_0, LUMPED_END = 330.0 - T_A, 1000.0  # K, s


def _lumped_exact(time: float) -> float:
    a, b = H_0 / (RHO * C_P), H_1 / (RHO * C_P)
    decay = math.exp(-a * time)
    return T_A + a * THETA_0 * decay / (a + b * THETA_0 * (1 - decay))


@pytest.mark.parametrize(("scheme", "order"), [("backward_euler", 1.0), ("crank_nicolson", 2.0)])
def test_lumped_cooling_and_the_order_of_the_time_scheme(
    scheme: str,
    order: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    exact = _lumped_exact(LUMPED_END)
    errors = []
    for dt in (100.0, 50.0, 25.0):
        step = (
            f"{{type: transient, span: {{end: {LUMPED_END!r} s, step: {dt!r} s}}, "
            f"scheme: {scheme}}}"
        )
        profile, _, _ = _slab(
            write_model,
            shared_dir,
            probe_rows,
            f"lumped_{scheme}_{round(dt)}",
            0.01,
            0.005,
            initial=f"    initial: {{temperature: {T_A + THETA_0!r} K}}\n",
            step=step,
        )
        values = [t for _, t in profile]
        assert max(values) - min(values) < 1e-9  # uniform: no gradient ever appears
        errors.append(abs(values[0] - exact))
    rates = [math.log2(a / b) for a, b in pairwise(errors)]
    print(f"lumped omega(T) {scheme}: T {exact:.9g} K; errors {errors} K; rates {rates}")
    assert rates[-1] == pytest.approx(order, abs=0.1)
