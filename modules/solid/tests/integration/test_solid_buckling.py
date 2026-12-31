"""Linear buckling of elastic solids through ``omphys run`` (ADR 0051, verification items 4 and 6).

A ``buckling`` step after a ``stationary`` one solves ``K phi = -lambda K_sigma phi``
with the geometric stiffness of the stationary stress; ``lambda`` multiplies the
stationary loads.

- Euler columns, plane stress strip ``L = 1 m``, ``h = 20 mm`` (``L/h = 50``),
  ``nu = 0``, P2, compressed by 1 MPa (``P = 20 kN/m``): fixed-free
  ``lambda_1 = pi^2 E I / (4 L^2 P)`` (shear lowers it by about 3e-4 at this
  slenderness) and ``lambda_2 / lambda_1 = 9``. The load factors converge as the
  mesh is refined; the clamped corners are stress singularities, so the observed
  rate is below the ``h^4`` of smooth modes.
- Pinned-pinned ``pi^2 E I / (L^2 P)`` on a half column (symmetry at mid-span),
  the pinned end a loaded roller (``u_y = 0`` and the compression on the same
  edge): a uniform prestress and smooth modes, so the load factors converge at
  the ``h^4`` of P2 eigenvalues (observed 4.8; shear lowers the factor by 1.1e-3).
- Shift-and-invert on ``(K, -K_sigma)`` (a non-symmetric solve, the cross-check
  of ADR 0051, question 1) gives the same first factor.
- Tension: no positive factor, the negative ones flagged ``reversed``.
- ``K_sigma`` consistency (item 6): about a state ``u_0 = t w``, the Saint
  Venant-Kirchhoff tangent of the solid module minus the linear ``K`` and the
  initial-displacement stiffness ``K_u`` equals ``K_sigma`` to ``O(t^2)`` (observed
  slope 2), while without ``K_u`` the difference is ``O(t)`` (slope 1).
- Refusals: no geometric stiffness (heat), an unsupported body.
- ``pressure_direction: fixed``, a dead load (the other: ``test_solid_following_pressure.py``): a
  thin ring pressed from outside gives
  ``4 E' I / R^3``, not the 3 of a fluid, and the validation and the run say so.

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

E = 200e9  # Pa
H = 0.02  # m
L = 1.0  # m
SIGMA = 1e6  # Pa, the reference compression
EI = E * H**3 / 12  # N m^2 per metre of depth
P = SIGMA * H  # N per metre of depth

STRIP = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [column]
  boundaries: [left, right]
  source:
    primitive: rectangle
    size: [{length} m, {h} m]
    sides: {{left: xmin, right: xmax}}
mesh: {{max_size: {size} m}}
materials:
  steel:
    regions: column
    properties: {{youngs_modulus: {e} Pa, poissons_ratio: 0, density: 7850 kg/m^3}}
physics:
  solid:
    type: solid_mechanics_plane_stress
    discretization: {{degree: 2}}
    boundary_conditions:
{conditions}
studies:
  column:
    steps:
      - {{type: stationary}}
      - {{type: buckling, modes: {modes}{extra}}}
"""

FIXED_FREE = (
    "      - {type: fixed, boundaries: left}\n"
    "      - {type: traction, boundaries: right, traction_x: -1 MPa}"
)

PINNED_END = (
    "      - {type: prescribed_displacement, boundaries: left, displacement_y: 0 m}\n"
    "      - {type: traction, boundaries: left, traction_x: 1 MPa}\n"
    "      - {type: prescribed_displacement, boundaries: right, displacement_x: 0 m}"
)
"""A half column: the pinned end a loaded roller, symmetry at mid-span (``right``)."""


def _strip(
    name: str,
    size: float,
    conditions: str = FIXED_FREE,
    modes: int = 2,
    extra: str = "",
    length: float = L,
) -> str:
    return STRIP.format(
        name=name,
        length=length,
        h=H,
        size=size,
        e=E,
        conditions=conditions,
        modes=modes,
        extra=extra,
    )


def _run(path: Path, out: Path) -> Any:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    return report


def _rows(folder: Path, name: str) -> list[dict[str, str]]:
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        with (folder / f"{name}_eigenvalues.csv").open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    result: list[dict[str, str]] = comm.bcast(rows, root=0)
    return result


def test_fixed_free_column_against_euler(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    exact = math.pi**2 * EI / (4 * L**2 * P)
    factors = []
    for size in (0.02, 0.01, 0.005):
        name = f"fixed_free_{round(1 / size)}"
        report = _run(write_model(name, _strip(name, size)), shared_dir / name)
        modes = report.result.modes
        assert [m.kind for m in modes] == ["buckling"] * 2
        assert all(m.residual < 1e-6 and m.flag == "" for m in modes)
        factors.append([m.eigenvalue for m in modes])
    first = [f[0] for f in factors]
    print(
        f"fixed-free column: load factors {factors}; Euler {exact:.6f}; "
        f"relative {[(f - exact) / exact for f in first]}"
    )
    assert first[-1] == pytest.approx(exact, rel=1e-3)
    assert first[-1] < exact  # shear deformation lowers it
    assert factors[-1][1] / first[-1] == pytest.approx(9.0, rel=1e-2)
    steps = [abs(first[0] - first[1]), abs(first[1] - first[2])]
    print(
        f"fixed-free column: successive changes {steps}, rate {math.log2(steps[0] / steps[1]):.2f}"
    )
    assert steps[1] < steps[0] / 4  # converging; below h^4 (clamped corners)
    entry = report.manifest["modes"][0]
    assert entry["load_factor"] == first[-1] and entry["eigenvalue_unit"] == "1"
    [settings] = report.manifest["engine"]["eigensolver"]
    assert settings["problem"] == "buckling" and settings["step"] == 2
    rows = _rows(shared_dir / name, name)
    assert [r["kind"] for r in rows] == ["buckling", "buckling"]
    assert float(rows[0]["load_factor"]) == first[-1] and rows[0]["frequency_Hz"] == ""


def test_pinned_column_against_euler(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    exact = math.pi**2 * EI / (L**2 * P)
    factors = []
    for size in (0.01, 0.005, 0.0025):
        name = f"pinned_half_{round(1 / size)}"
        text = _strip(name, size, PINNED_END, length=L / 2)
        report = _run(write_model(name, text), shared_dir / name)
        modes = report.result.modes
        assert all(m.residual < 1e-6 and m.flag == "" for m in modes)
        factors.append([m.eigenvalue for m in modes])
    first = [f[0] for f in factors]
    steps = [abs(first[0] - first[1]), abs(first[1] - first[2])]
    rate = math.log2(steps[0] / steps[1])
    print(
        f"pinned column: load factors {factors}; Euler {exact:.6f}; "
        f"relative {[(f - exact) / exact for f in first]}; successive changes {steps}, "
        f"rate {rate:.2f}"
    )
    # shear lowers it by about 1.1e-3 at this slenderness (Engesser's 1 + pi^2 h^2 / (5 L^2)
    # gives 7.9e-4; the fixed-free column shows the same ratio, 2.8e-4 against 2.0e-4)
    assert first[-1] == pytest.approx(exact, rel=1.5e-3)
    assert first[-1] < exact
    assert factors[-1][1] / first[-1] == pytest.approx(9.0, rel=1e-2)  # symmetric: sin(3 pi x/L)
    assert rate > 3.5  # smooth modes: h^4 of P2


def test_tension_gives_reversed_factors_only(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    name = "tension"
    pulled = FIXED_FREE.replace("traction_x: -1 MPa", "traction_x: 1 MPa")
    report = _run(write_model(name, _strip(name, 0.02, pulled)), shared_dir / name)
    modes = report.result.modes
    print(f"column in tension: load factors {[m.eigenvalue for m in modes]}")
    assert modes and all(m.eigenvalue < 0 and m.flag == "reversed" for m in modes)
    assert modes[0].eigenvalue == pytest.approx(-(math.pi**2) * EI / (4 * L**2 * P), rel=2e-3)
    assert any("0 of 2 positive load factors" in n for n in report.result.info["notes"])


def test_stiffness_normalisation_and_shift_invert_cross_check(
    write_model: Callable[[str, str], Path],
) -> None:
    from dolfinx import fem
    from dolfinx.fem.petsc import assemble_matrix
    from petsc4py import PETSc
    from slepc4py import SLEPc

    from omphys.application.ports.eigen import EigenProblem, EigenRequest
    from omphys.domain.study import Normalization
    from omphys.infrastructure.fenicsx import FenicsxContext
    from omphys.infrastructure.fenicsx.eigen import SlepcEigenSolver, normalise_mode
    from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
    from omphys.interfaces.api import validate
    from omphys_solid.infrastructure.fenicsx import SOLID_PLANE_STRESS_FENICSX

    path = write_model("cross_check", _strip("cross_check", 0.01))
    report = validate(path)
    assert report.model is not None and report.document is not None
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    formulation = SOLID_PLANE_STRESS_FENICSX
    stationary, buckling = model.studies[0].steps
    context = FenicsxContext(model, mesh, setup, stationary)
    forms = formulation.stationary(context, setup)
    # the reference state: the stationary solution under the end compression
    from dolfinx.fem.petsc import LinearProblem

    state = LinearProblem(
        forms.a,
        forms.L,
        bcs=forms.bcs,
        petsc_options={"ksp_type": "preonly", "pc_type": "lu"},
        petsc_options_prefix="cross_check_state_",
    ).solve()
    context = FenicsxContext(model, mesh, setup, buckling)
    forms = formulation.stationary(context, setup)
    k_sigma = formulation.geometric_stiffness(context, setup, forms.space, state)
    a = assemble_matrix(fem.form(k_sigma), bcs=forms.bcs, diag=0.0)
    a.assemble()
    k = assemble_matrix(fem.form(forms.a), bcs=forms.bcs, diag=1.0)
    k.assemble()
    request = EigenRequest(4, 0.0, prefix="cross_check_", problem=EigenProblem.BUCKLING)
    pairs = SlepcEigenSolver().solve(a, k, request)
    lowest = min((-1 / mu for mu in pairs.values if mu < 0), default=math.inf)

    vector = pairs.vectors[int(min(range(4), key=lambda i: pairs.values[i]))]
    normalise_mode(vector, k, Normalization.STIFFNESS)
    product = k.createVecLeft()
    k.mult(vector, product)
    assert vector.dot(product) == pytest.approx(1.0, rel=1e-7)  # cancellation in phi^T K phi

    minus = a.copy()
    minus.scale(-1.0)
    eps = SLEPc.EPS().create(k.getComm())
    eps.setOperators(k, minus)
    eps.setProblemType(SLEPc.EPS.ProblemType.GNHEP)
    eps.setDimensions(1, PETSc.DECIDE, PETSc.DECIDE)
    eps.setTarget(0.5 * lowest)
    eps.setWhichEigenpairs(SLEPc.EPS.Which.TARGET_MAGNITUDE)
    eps.setTolerances(1e-12, 1000)
    transform = eps.getST()
    transform.setType(SLEPc.ST.Type.SINVERT)
    ksp = transform.getKSP()
    ksp.setType(PETSc.KSP.Type.PREONLY)
    ksp.getPC().setType(PETSc.PC.Type.LU)
    ksp.getPC().setFactorSolverType("mumps")
    eps.solve()
    assert eps.getConverged() >= 1
    crossed = float(complex(eps.getEigenvalue(0)).real)
    eps.destroy()
    print(
        f"buckling factor: K_sigma = mu K {lowest!r}, shift-and-invert (K, -K_sigma) {crossed!r}"
    )
    assert crossed == pytest.approx(lowest, rel=1e-8)


SVK = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [block]
  boundaries: [left]
  source:
    primitive: rectangle
    size: [1 m, 0.5 m]
    sides: {{left: xmin}}
mesh: {{max_size: 0.1 m}}
materials:
  steel:
    regions: block
    properties: {{youngs_modulus: 200 GPa, poissons_ratio: 0.3, density: 7850 kg/m^3}}
physics:
  solid:
    type: solid_mechanics
    discretization: {{degree: 2}}
{options}    boundary_conditions:
      - {{type: fixed, boundaries: left}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def test_geometric_stiffness_is_the_saint_venant_kirchhoff_tangent(
    write_model: Callable[[str, str], Path],
) -> None:
    import numpy as np
    import ufl
    from dolfinx import fem
    from dolfinx.fem.petsc import assemble_matrix
    from petsc4py import PETSc

    from omphys.infrastructure.fenicsx import FenicsxContext
    from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
    from omphys.interfaces.api import validate
    from omphys_solid.infrastructure.fenicsx import SOLID_FENICSX

    linear_path = write_model("svk_linear", SVK.format(name="svk_linear", options=""))
    svk_path = write_model(
        "svk_tangent",
        SVK.format(
            name="svk_tangent", options="    options: {material_model: saint_venant_kirchhoff}\n"
        ),
    )
    linear, svk = validate(linear_path), validate(svk_path)
    assert linear.model is not None and linear.document is not None and svk.model is not None
    mesh = GmshPrimitiveMesher().mesh(
        linear.model, linear.document.geometry.source, linear_path.parent
    )
    step = linear.model.studies[0].steps[0]
    formulation = SOLID_FENICSX
    lin_setup, svk_setup = linear.model.physics[0], svk.model.physics[0]
    lin_context = FenicsxContext(linear.model, mesh, lin_setup, step)
    svk_context = FenicsxContext(svk.model, mesh, svk_setup, svk.model.studies[0].steps[0])
    forms = formulation.stationary(lin_context, lin_setup)
    space = forms.space
    svk_forms = formulation.stationary(svk_context, svk_setup)
    u, v = ufl.TrialFunction(space), ufl.TestFunction(space)

    def assembled(form: Any) -> Any:
        matrix = assemble_matrix(fem.form(form))
        matrix.assemble()
        return matrix

    k = assembled(forms.a)
    size = k.norm(PETSc.NormType.FROBENIUS)
    lam, mu = formulation.lame(lin_context)

    def c(eps: Any) -> Any:
        return lam * ufl.tr(eps) * ufl.Identity(2) + 2 * mu * eps

    def shape(x: Any) -> Any:  # a smooth, generic displacement (m)
        return np.vstack((np.sin(1.3 * x[0]) * x[1] + 0.4 * x[0] ** 2, np.cos(x[0] + 2 * x[1])))

    without, with_ku = [], []
    amplitudes = (4e-3, 2e-3, 1e-3)
    for t in amplitudes:
        state = fem.Function(svk_forms.space)
        state.interpolate(lambda x, t=t: t * shape(x))
        residual = formulation.nonlinear(svk_context, svk_setup, state)
        assert residual is not None
        tangent = assembled(
            ufl.derivative(residual.form, state, ufl.TrialFunction(svk_forms.space))
        )
        reference = fem.Function(space)
        reference.interpolate(state)
        k_sigma = assembled(
            formulation.geometric_stiffness(lin_context, lin_setup, space, reference)
        )
        g0 = ufl.grad(reference)
        k_u = assembled(
            ufl.inner(c(ufl.sym(g0.T * ufl.grad(u))), ufl.sym(ufl.grad(v))) * ufl.dx
            + ufl.inner(c(ufl.sym(ufl.grad(u))), ufl.sym(g0.T * ufl.grad(v))) * ufl.dx
        )
        difference = tangent.copy()
        difference.axpy(-1.0, k, PETSc.Mat.Structure.DIFFERENT_NONZERO_PATTERN)
        difference.axpy(-1.0, k_sigma, PETSc.Mat.Structure.DIFFERENT_NONZERO_PATTERN)
        without.append(difference.norm(PETSc.NormType.FROBENIUS) / size)
        difference.axpy(-1.0, k_u, PETSc.Mat.Structure.DIFFERENT_NONZERO_PATTERN)
        with_ku.append(difference.norm(PETSc.NormType.FROBENIUS) / size)
    slopes = [math.log2(with_ku[i] / with_ku[i + 1]) for i in range(2)]
    first_order = [math.log2(without[i] / without[i + 1]) for i in range(2)]
    print(
        f"K_T - K - K_u - K_sigma: {with_ku}, slopes {slopes}; "
        f"without K_u: {without}, slopes {first_order}"
    )
    assert min(slopes) > 1.9
    assert all(abs(s - 1) < 0.1 for s in first_order)
    assert with_ku[-1] < 1e-2 * without[-1]


def test_a_physics_without_geometric_stiffness_is_refused(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = """\
schema_version: 1
name: heat_buckling
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {primitive: interval, size: [1 m], sides: {left: xmin, right: xmax}}
mesh: {max_size: 0.1 m}
materials:
  m: {regions: bar, properties: {thermal_conductivity: 1 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [left, right], temperature: 300 K}
studies:
  main: {steps: [{type: stationary}, {type: buckling}]}
"""
    report = run(write_model("heat_buckling", text), shared_dir / "heat_buckling")
    assert not report.ok
    text = " ".join(str(p) for p in report.problems)
    assert "needs a geometric stiffness, which heat_transfer does not offer" in text


def test_an_unsupported_body_is_refused(
    write_model: Callable[[str, str], Path], shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The eigenvalue step on its own: the step before it, and the validation, refuse it too."""
    import numpy as np
    from dolfinx import fem

    from omphys.domain.model import SimulationModel

    monkeypatch.setattr(SimulationModel, "_stands_alone", lambda *_: False)
    from omphys.application.ports.simulation import SimulationError
    from omphys.infrastructure.fenicsx import FenicsxContext
    from omphys.infrastructure.fenicsx.eigen import solve_modes
    from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
    from omphys.interfaces.api import validate
    from omphys_solid.infrastructure.fenicsx import SOLID_PLANE_STRESS_FENICSX

    free = "      - {type: traction, boundaries: right, traction_x: -1 MPa}"
    path = write_model("free_column", _strip("free_column", 0.05, free))
    report = validate(path)
    assert report.model is not None and report.document is not None
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    stationary, buckling = model.studies[0].steps
    space = SOLID_PLANE_STRESS_FENICSX.stationary(
        FenicsxContext(model, mesh, setup, stationary), setup
    ).space
    state = fem.Function(space)  # a uniform compression, as if it had been solved
    state.interpolate(lambda x: np.vstack((-SIGMA / E * x[0], 0 * x[0])))
    with pytest.raises(SimulationError, match="buckling needs a body supported against rigid"):
        solve_modes(
            SOLID_PLANE_STRESS_FENICSX,
            model,
            mesh,
            setup,
            buckling,
            shared_dir,
            "free_column_solid",
            ("column", 2),
            state=state,
        )


RING = """\
schema_version: 1
name: ring
geometry:
  space: 2d
  regions: [wall]
  boundaries: [cut_x, cut_y, outside]
  source:
    shapes:
      outer: {primitive: disk, radius: 102 mm, center: [0 mm, 0 mm]}
      inner: {primitive: disk, radius: 98 mm, center: [0 mm, 0 mm]}
      quarter: {primitive: rectangle, size: [120 mm, 120 mm]}
    regions: {wall: {intersection: [{difference: [outer, inner]}, quarter]}}
    boundaries: {cut_x: quarter.xmin, cut_y: quarter.ymin, outside: outer.outer}
mesh: {max_size: 4 mm, geometric_order: 2}
materials:
  steel: {regions: wall, properties: {youngs_modulus: 210 GPa, poissons_ratio: 0.3}}
physics:
  solid:
    type: solid_mechanics
    options: {pressure_direction: fixed}
    discretization: {degree: 2}
    boundary_conditions:
      - {type: prescribed_displacement, boundaries: cut_x, displacement_x: 0 m}
      - {type: prescribed_displacement, boundaries: cut_y, displacement_y: 0 m}
      - {type: pressure, boundaries: outside, pressure: 1 MPa}
studies:
  main: {steps: [{type: stationary}, {type: buckling, modes: 1}]}
output: {formats: []}
"""


def test_a_pressure_keeps_its_direction_and_the_run_says_so(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    report = run(write_model("ring", RING), shared_dir / "ring")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    factor = report.result.modes[0].eigenvalue
    thickness, radius = 4.0, 100.0  # mm
    unit = 210e3 / (1 - 0.3**2) * thickness**3 / 12 / radius**3  # E' I / R^3, MPa
    # The load is on the outer radius and presses the wall through: 1 + h / R in all.
    assert factor * (1 + thickness / radius) / unit == pytest.approx(4, rel=5e-3)
    notes = report.manifest["engine"]["notes"]
    said = [note for note in notes if "the pressure keeps its direction" in note]
    assert len(said) == 1, notes
    assert "pressure_direction: follows_surface" in said[0]
