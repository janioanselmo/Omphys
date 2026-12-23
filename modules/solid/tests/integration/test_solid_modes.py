"""Natural frequencies of linear elastic solids through ``omphys run`` (ADR 0028, items 1-3).

- Axial bar, fixed-free, in plane stress with rollers on its long sides and
  ``nu = 0`` (so its low modes are those of a 1D bar): ``f_j = (2j - 1) c / (4 L)``
  with ``c = sqrt(E / rho)``; the error falls as ``h^(2p)`` (P1 -> 2, P2 -> 4).
- The same bar free at both ends: a rigid mode at 0 Hz (flagged ``rigid``), then
  ``c / (2 L)``.
- Cantilever 1 m x 50 mm x 50 mm (3D, P2), clamped: the two equal first bending
  modes within 0.5 % of Euler-Bernoulli ``f = (1.8751^2 / (2 pi L^2)) sqrt(E I / (rho A))``
  and the second pair within 2 % of ``(4.6941 / 1.8751)^2`` times it (shear and
  rotary inertia lower it by about 1 % at L/h = 20).
- Mode shape: the first mode of the bar is ``sin(pi x / (2 L))`` once scaled to a
  largest value of 1, and ``phi^T M phi = 1`` with the mass normalisation.
- No mode near ``omega^2 = 1`` (a spurious mode of constrained rows, option D2).

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.application.ports.simulation import ModeSummary
from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

E = 200e9  # Pa
RHO = 7850.0  # kg/m^3
C = math.sqrt(E / RHO)  # m/s
L = 1.0  # m

BAR = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [bar]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [{length} m, 10 mm]
    sides: {{left: xmin, right: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: {h} m}}
materials:
  steel:
    regions: bar
    properties: {{youngs_modulus: {e} Pa, poissons_ratio: 0, density: {rho} kg/m^3}}
physics:
  solid:
    type: solid_mechanics_plane_stress
    discretization: {{degree: {degree}}}
    boundary_conditions:
{conditions}
studies:
  modes:
    steps:
      - {{type: eigenfrequency, modes: {modes}{extra}}}
"""

ROLLERS = (
    "      - {type: prescribed_displacement, boundaries: [bottom, top], displacement_y: 0 m}",
)
FIXED_FREE = (
    "      - {type: prescribed_displacement, boundaries: left, displacement_x: 0 m}",
    *ROLLERS,
)


def _bar(
    name: str,
    degree: int,
    h: float,
    modes: int,
    conditions: tuple[str, ...] = FIXED_FREE,
    extra: str = "",
) -> str:
    return BAR.format(
        name=name,
        length=L,
        h=h,
        e=E,
        rho=RHO,
        degree=degree,
        conditions="\n".join(conditions),
        modes=modes,
        extra=extra,
    )


def _modes(path: Path, out: Path) -> tuple[list[ModeSummary], dict[str, object]]:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    return list(report.result.modes), report.manifest


def _axial(j: int) -> float:
    return (2 * j - 1) * C / (4 * L)


@pytest.mark.parametrize(("degree", "rate"), [(1, 2.0), (2, 4.0)])
def test_fixed_free_bar_converges_at_h_to_the_2p(
    degree: int, rate: float, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    errors = []
    for cells in (10, 20, 40):
        name = f"bar_p{degree}_{cells}"
        modes, _ = _modes(write_model(name, _bar(name, degree, L / cells, 3)), shared_dir / name)
        assert all(m.residual < 1e-8 and not m.zero for m in modes)
        errors.append([abs(m.frequency - _axial(j)) / _axial(j) for j, m in enumerate(modes, 1)])  # type: ignore[operator]
    observed = [math.log2(errors[i][0] / errors[i + 1][0]) for i in range(2)]
    print(f"solid bar P{degree}: errors {errors}, rates {observed}")
    assert min(observed) > rate - 0.15
    assert errors[-1][0] < (1e-4 if degree == 1 else 1e-8)


def test_free_free_bar_has_a_rigid_mode(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    name = "bar_free"
    modes, manifest = _modes(
        write_model(name, _bar(name, 2, L / 20, 2, ROLLERS)), shared_dir / name
    )
    assert modes[0].zero and modes[0].frequency == 0.0
    assert modes[1].frequency == pytest.approx(C / (2 * L), rel=1e-5)
    entries = manifest["modes"]  # type: ignore[index]
    assert [e["rigid"] for e in entries] == [True, False]
    assert entries[1]["frequency_unit"] == "Hz"


def test_no_spurious_mode_from_the_constrained_rows(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    name = "bar_low_target"
    text = _bar(name, 1, L / 20, 3, extra=", around: 0.1 Hz")
    modes, _ = _modes(write_model(name, text), shared_dir / name)
    for j, mode in enumerate(modes, 1):
        assert mode.frequency == pytest.approx(_axial(j), rel=1e-2)


CANTILEVER = """\
schema_version: 1
name: cantilever_modes
geometry:
  space: 3d
  regions: [beam]
  boundaries: [clamped]
  source:
    primitive: box
    size: [1 m, 50 mm, 50 mm]
    sides: {clamped: xmin}
mesh: {max_size: 25 mm}
materials:
  steel:
    regions: beam
    properties: {youngs_modulus: 200 GPa, poissons_ratio: 0.3, density: 7850 kg/m^3}
physics:
  solid:
    type: solid_mechanics
    discretization: {degree: 2}
    boundary_conditions:
      - {type: fixed, boundaries: clamped}
studies:
  modes:
    steps:
      - {type: eigenfrequency, modes: 4, normalization: max}
"""


def test_cantilever_against_euler_bernoulli(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    side = 0.05
    first = 1.8751**2 / (2 * math.pi * L**2) * math.sqrt(E * side**2 / (12 * RHO))
    second = (4.6941 / 1.8751) ** 2 * first
    modes, _ = _modes(write_model("cantilever", CANTILEVER), shared_dir / "cantilever")
    frequencies = [m.frequency for m in modes]
    print(f"cantilever: {frequencies} Hz; Euler-Bernoulli {first:.4f}, {second:.4f} Hz")
    assert frequencies[0] == pytest.approx(first, rel=5e-3)
    assert frequencies[1] == pytest.approx(first, rel=5e-3)
    assert frequencies[2] == pytest.approx(second, rel=2e-2)
    assert frequencies[3] == pytest.approx(second, rel=2e-2)
    assert frequencies[2] < second  # Timoshenko: shear and rotary inertia lower it


def test_first_mode_shape_and_mass_normalisation(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    import numpy as np
    import ufl
    from dolfinx import fem
    from dolfinx.fem.petsc import assemble_matrix
    from mpi4py import MPI

    from omphys.application.ports.eigen import EigenRequest
    from omphys.domain.study import Eigenfrequency, Normalization
    from omphys.infrastructure.fenicsx import FenicsxContext
    from omphys.infrastructure.fenicsx.eigen import SlepcEigenSolver, normalise_mode
    from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
    from omphys.interfaces.api import validate
    from omphys_solid.infrastructure.fenicsx import SOLID_PLANE_STRESS_FENICSX

    path = write_model("bar_shape", _bar("bar_shape", 2, L / 20, 1))
    report = validate(path)
    assert report.model is not None and report.document is not None
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    step = model.studies[0].steps[0]
    assert isinstance(step, Eigenfrequency)
    context = FenicsxContext(model, mesh, model.physics[0], step)
    formulation = SOLID_PLANE_STRESS_FENICSX
    forms = formulation.stationary(context, model.physics[0])
    k = assemble_matrix(fem.form(forms.a), bcs=forms.bcs, diag=1.0)
    k.assemble()
    m = assemble_matrix(
        fem.form(formulation.mass(context, model.physics[0], forms.space)), bcs=forms.bcs, diag=0.0
    )
    m.assemble()
    pairs = SlepcEigenSolver().solve(k, m, EigenRequest(1, -1.0, prefix="shape_"))
    assert math.sqrt(pairs.values[0]) / (2 * math.pi) == pytest.approx(_axial(1), rel=1e-6)
    vector = pairs.vectors[0]

    normalise_mode(vector, m, Normalization.MASS)
    product = m.createVecLeft()
    m.mult(vector, product)
    assert vector.dot(product) == pytest.approx(1.0, rel=1e-10)

    normalise_mode(vector, m, Normalization.MAX)
    mode = fem.Function(forms.space)
    # not mode.x.petsc_vec, which waits for the cyclic collector: the form below holds mode
    mode.x.array[: vector.getLocalSize()] = vector.array_r
    mode.x.scatter_forward()
    x = ufl.SpatialCoordinate(context.mesh)
    exact = ufl.as_vector([ufl.sin(ufl.pi * x[0] / (2 * L)), 0])
    error = fem.assemble_scalar(fem.form(ufl.inner(mode - exact, mode - exact) * ufl.dx))
    size = fem.assemble_scalar(fem.form(ufl.inner(exact, exact) * ufl.dx))
    comm = context.mesh.comm
    relative = math.sqrt(comm.allreduce(error, op=MPI.SUM) / comm.allreduce(size, op=MPI.SUM))
    print(f"bar mode 1 shape: relative L2 error {relative:.2e}")
    assert relative < 1e-4
    owned = mode.x.array[: forms.space.dofmap.index_map.size_local * 2]
    high = comm.allreduce(float(np.max(owned, initial=-1.0)), op=MPI.MAX)
    assert high == pytest.approx(1.0, rel=1e-12)
