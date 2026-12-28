r"""Decay rates of a temperature carried by a flow (ADR 0051, note of 2026-12-27).

The matrix of ``rho c_p u . grad T - div(k grad T) = lambda rho c_p T`` is not symmetric:

- 1D, both ends fixed: ``T = exp(v x / 2 alpha) sin(n pi x / L)`` and
  ``lambda_n = alpha (n pi / L)^2 + v^2 / (4 alpha)``, all real; rates ``h^(2p)``, with and
  without streamline stabilisation.
- A disk in solid rotation with its rim fixed: ``J_m(j r / R) exp(i m theta)`` and
  ``lambda = alpha (j / R)^2 +- i m Omega``, ``J_m(j) = 0``: complex pairs whose two shapes
  are the mode a quarter of a period apart.
- A box with a flow along one axis: the repeated eigenvalues are all found.
- A periodic ring: ``lambda = alpha k^2 +- i k v``, and the uniform temperature at zero.
- Too much transport for double precision (``v L / alpha = 80``) is flagged, not hidden; a
  negligible velocity gives the numbers of none.

Each check holds under ``mpirun -n 2``.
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

ALPHA = 2.0  # m^2/s: k = 2 W/(m*K), rho c_p = 1 J/(m^3*K)

MODEL = """\
schema_version: 1
name: {name}
geometry:
{geometry}
mesh: {{max_size: {h} m{mesh}}}
materials:
  m:
    regions: body
    properties:
      thermal_conductivity: 2 W/(m*K)
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
{conditions}
    sources:
      - {{type: advection, {velocity}}}
studies:
  decay:
    steps:
      - {{type: eigenvalue, modes: {modes}{extra}}}
{more}"""

BAR = """\
  space: 1d
  regions: [body]
  boundaries: [ends]
  source: {primitive: interval, size: [1 m], sides: {ends: [xmin, xmax]}}"""
DISK = """\
  space: 2d
  regions: [body]
  boundaries: [rim]
  source: {primitive: disk, radius: 1 m, sides: {rim: outer}}"""
DUCT = """\
  space: 3d
  regions: [body]
  boundaries: [walls]
  source:
    primitive: box
    size: [1 m, 1 m, 1 m]
    sides: {walls: [xmin, xmax, ymin, ymax, zmin, zmax]}"""


def _solve(
    write_model: Callable[[str, str], Path],
    out: Path,
    name: str,
    geometry: str,
    velocity: str,
    *,
    h: float,
    degree: int = 2,
    modes: int = 4,
    held: str = "ends",
    **more: str,
) -> Any:
    conditions = f"      - {{type: temperature, boundaries: {held}, temperature: 300 K}}"
    text = MODEL.format(
        name=name,
        geometry=geometry,
        h=h,
        degree=degree,
        modes=modes,
        velocity=velocity,
        conditions=conditions if held else "      []",
        mesh=more.get("mesh", ""),
        extra=more.get("extra", ""),
        more=more.get("more", ""),
    )
    report = run(write_model(name, text), out / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    return report


def _values(report: Any) -> list[complex]:
    return [complex(m.eigenvalue, m.imaginary) for m in report.result.modes]


@pytest.mark.parametrize("stabilised", [0, 1])
@pytest.mark.parametrize("degree", [1, 2])
def test_fixed_bar_converges_at_h_to_the_2p(
    degree: int, stabilised: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    v = 10 * ALPHA  # v L / alpha = 10
    exact = [ALPHA * (n * math.pi) ** 2 + v**2 / (4 * ALPHA) for n in (1, 2, 3)]
    errors = []
    for cells in (20, 40, 80):
        report = _solve(
            write_model,
            shared_dir,
            f"carried_{degree}_{stabilised}_{cells}",
            BAR,
            f"velocity_x: {v} m/s, streamline_stabilization: {stabilised}",
            h=1 / cells,
            degree=degree,
            modes=3,
        )
        modes = report.result.modes
        assert all(m.imaginary == 0 and m.flag == "" and m.residual < 1e-7 for m in modes)
        errors.append([abs(m.eigenvalue / e - 1) for m, e in zip(modes, exact, strict=True)])
    rates = [math.log2(errors[1][i] / errors[2][i]) for i in range(3)]
    print(f"carried bar P{degree} s={stabilised}: errors {errors}, rates {rates}")
    [settings] = report.manifest["engine"]["eigensolver"]
    assert settings["problem"] == "non_symmetric"
    assert max(errors[-1]) < (1e-2 if degree == 1 else 1e-4)
    assert min(rates) > (1.8 if degree == 1 else 3.0 if stabilised else 3.8)


J_ZEROS = {
    0: (2.404825557695773, 5.520078110286311),
    1: (3.8317059702075125,),
    2: (5.135622301840683,),
}


def test_a_rotating_disk_has_complex_pairs(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    omega = 3.0  # rad/s
    exact = sorted(
        (
            complex(ALPHA * zero**2, sign * m * omega)
            for m, zeros in J_ZEROS.items()
            for zero in zeros
            for sign in ((1, -1) if m else (0,))
        ),
        key=lambda value: (value.real, -value.imag),
    )
    errors = []
    for h in (0.3, 0.15, 0.075):
        name = f"rotating_{round(1000 * h)}"
        report = _solve(
            write_model,
            shared_dir,
            name,
            DISK,
            f'velocity_x: {{expression: "-{omega}[1/s] * y"}}, '
            f'velocity_y: {{expression: "{omega}[1/s] * x"}}',
            h=h,
            modes=6,
            held="rim",
            mesh=", geometric_order: 2",
        )
        found = _values(report)
        assert len(found) == 6
        errors.append([abs(f - e) / abs(e) for f, e in zip(found, exact, strict=True)])
    rates = [math.log2(errors[1][i] / errors[2][i]) for i in range(6)]
    print(f"rotating disk: {found}, exact {exact}, errors {errors}, rates {rates}")
    assert max(errors[-1]) < 1e-4 and min(rates) > 3.4
    modes = report.result.modes
    assert [m.flag for m in modes] == ["", *["oscillating"] * 4, ""]
    assert modes[1].oscillation_frequency == pytest.approx(omega / (2 * math.pi), rel=1e-4)
    entry = report.manifest["modes"][2]
    assert entry["eigenvalue_imaginary"] == -modes[1].imaginary
    assert entry["decay_rate"] == entry["eigenvalue"] == modes[1].eigenvalue
    assert 0 < entry["eigenvalue_error"] < 1e-6
    rows = _table(shared_dir / name / f"{name}_eigenvalues.csv")
    assert float(rows[1]["eigenvalue_imaginary_1_s"]) == modes[1].imaginary
    assert float(rows[1]["oscillation_frequency_Hz"]) == modes[1].oscillation_frequency


def _table(path: Path) -> list[dict[str, str]]:
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    found: list[dict[str, str]] = comm.bcast(rows, root=0)
    return found


def test_a_pair_is_not_split(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    velocity = 'velocity_x: {expression: "-3[1/s] * y"}, velocity_y: {expression: "3[1/s] * x"}'
    report = _solve(write_model, shared_dir, "split", DISK, velocity, h=0.3, modes=2, held="rim")
    found = _values(report)
    assert len(found) == 3 and found[2] == found[1].conjugate()


@pytest.mark.parametrize("normalization", ["mass", "max"])
def test_the_two_shapes_of_a_pair(
    normalization: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """``K (a + i b) = lambda M (a + i b)`` for the shapes as written, and their scale."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from dolfinx import mesh as meshes
    from dolfinx.fem.petsc import assemble_matrix
    from mpi4py import MPI

    from omphys.application.ports.eigen import EigenProblem, EigenRequest
    from omphys.domain.study import Normalization
    from omphys.infrastructure.fenicsx.eigen import SlepcEigenSolver, normalise_pair

    domain = meshes.create_rectangle(MPI.COMM_WORLD, [[-1.0, -0.7], [1.0, 0.7]], [16, 12])
    space = fem.functionspace(domain, ("Lagrange", 2))
    u, v = ufl.TrialFunction(space), ufl.TestFunction(space)
    x = ufl.SpatialCoordinate(domain)
    turn = 20 * (x[0] * u.dx(1) - x[1] * u.dx(0))
    domain.topology.create_connectivity(1, 2)
    facets = meshes.exterior_facet_indices(domain.topology)
    bc = fem.dirichletbc(0.0, fem.locate_dofs_topological(space, 1, facets), space)
    a = assemble_matrix(
        fem.form((ufl.inner(ufl.grad(u), ufl.grad(v)) + turn * v) * ufl.dx), bcs=[bc], diag=1.0
    )
    a.assemble()
    b = assemble_matrix(fem.form(u * v * ufl.dx), bcs=[bc], diag=0.0)
    b.assemble()
    request = EigenRequest(4, -1e-3, prefix="pair_", problem=EigenProblem.NON_SYMMETRIC)
    pairs = SlepcEigenSolver().solve(a, b, request)
    first = next(i for i, value in enumerate(pairs.imaginary) if value > 0)
    value = complex(pairs.values[first], pairs.imaginary[first])
    assert pairs.values[first + 1] == pairs.values[first]
    assert pairs.imaginary[first + 1] == -pairs.imaginary[first]
    re, im = pairs.vectors[first], pairs.vectors[first + 1]
    shown = re.array_r.copy(), im.array_r.copy()
    normalise_pair((re, im), b, Normalization(normalization), shown)
    assert np.allclose(shown[0], re.array_r) and np.allclose(shown[1], im.array_r)

    def times(matrix: Any, vector: Any) -> Any:
        product = matrix.createVecLeft()
        matrix.mult(vector, product)
        return product.array.copy()

    comm = MPI.COMM_WORLD
    left = times(a, re) + 1j * times(a, im)
    right = value * (times(b, re) + 1j * times(b, im))
    gap, size = (
        math.sqrt(comm.allreduce(float((abs(w) ** 2).sum()))) for w in (left - right, right)
    )
    assert gap < 1e-8 * size
    mass = comm.allreduce(float(re.array @ times(b, re) + im.array @ times(b, im)))
    mode = re.array_r + 1j * im.array_r
    peak = comm.allreduce(float(abs(mode).max(initial=0.0)), op=MPI.MAX)
    # The domain is its own image by a half-turn, which changes the sign of this mode: its largest
    # value is at two nodes, and round-off says which one is made real and positive.
    largest = np.concatenate(comm.allgather(mode[abs(mode) > (1 - 1e-6) * peak]))
    assert any(abs(z.imag) < 1e-12 * peak and z.real > 0 for z in largest)
    assert (mass if normalization == "mass" else peak) == pytest.approx(1, rel=1e-12)


def test_the_repeated_eigenvalues_of_a_duct(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    v = 6 * ALPHA
    exact = sorted(
        ALPHA * math.pi**2 * (m * m + n * n + p * p) + v**2 / (4 * ALPHA)
        for m in range(1, 4)
        for n in range(1, 4)
        for p in range(1, 4)
    )
    found = {}
    for modes in (2, 3, 4, 7):
        report = _solve(
            write_model,
            shared_dir,
            f"duct_{modes}",
            DUCT,
            f"velocity_z: {v} m/s",
            h=0.2,
            modes=modes,
            held="walls",
        )
        values = _values(report)
        found[modes] = [z.real for z in values]
        # the copies of the irregular mesh, a little apart, may come as a complex pair
        assert max(abs(z.imag) for z in values) < 1e-4 * abs(values[1])
        assert not any(m.flag == "sensitive" for m in report.result.modes)
        assert len(values) in (modes, modes + 1)
        assert found[modes] == pytest.approx(exact[: len(values)], rel=4e-2)
    print(f"duct: {found}, exact {exact[:8]}")


def test_a_periodic_ring(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    pytest.importorskip("dolfinx_mpc")
    geometry = BAR.replace("[ends]", "[start, end]").replace(
        "{ends: [xmin, xmax]}", "{start: xmin, end: xmax}"
    )
    ring = (
        "constraints:\n  ring: {type: periodic, source: start, target: end, translation: [1 m]}\n"
    )
    v = 3.0
    report = _solve(
        write_model,
        shared_dir,
        "ring",
        geometry,
        f"velocity_x: {v} m/s",
        h=0.02,
        modes=5,
        held="",
        more=ring,
    )
    k = 2 * math.pi
    exact = [
        0,
        *(ALPHA * (n * k) ** 2 + sign * 1j * n * k * v for n in (1, 2) for sign in (1, -1)),
    ]
    found = _values(report)
    print(f"ring: {found}, exact {exact}")
    assert report.result.modes[0].zero
    assert found[1:] == pytest.approx(exact[1:], rel=1e-5)


def test_transport_beyond_double_precision_is_flagged(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    results = {}
    for peclet in (20, 40, 80):
        v = peclet * ALPHA
        report = _solve(
            write_model,
            shared_dir,
            f"far_{peclet}",
            BAR,
            f"velocity_x: {v} m/s",
            h=1 / 400,
            modes=3,
        )
        exact = [ALPHA * (n * math.pi) ** 2 + v**2 / (4 * ALPHA) for n in (1, 2, 3)]
        modes = report.result.modes
        results[peclet] = [
            (abs(m.eigenvalue / e - 1), m.error / abs(m.eigenvalue), m.flag)
            for m, e in zip(modes, exact, strict=False)
        ]
        noted = any("sensitive" in n for n in report.result.info.get("notes", ()))
        assert noted is any(m.flag == "sensitive" for m in modes)
    print(f"v L / alpha: (true error, estimate, flag) {results}")
    assert not any(flag for *_, flag in results[20])
    assert all(flag == "sensitive" for *_, flag in results[80])
    assert max(e for e, *_ in results[80]) > 1e-3  # and rightly so
    assert all(e < guess + 1e-4 for found in results.values() for e, guess, _ in found)


def test_a_negligible_velocity_changes_nothing(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    found = []
    for name, v in (("still", 0.0), ("creeping", 1e-12)):
        report = _solve(write_model, shared_dir, name, BAR, f"velocity_x: {v} m/s", h=0.05)
        assert all(m.imaginary is None for m in report.result.modes)
        assert "eigenvalue_imaginary" not in report.manifest["modes"][0]
        rows = _table(shared_dir / name / f"{name}_eigenvalues.csv")
        assert "eigenvalue_imaginary_1_s" not in rows[0]
        [settings] = report.manifest["engine"]["eigensolver"]
        assert settings["problem"] == "symmetric_definite"
        found.append([m.eigenvalue for m in report.result.modes])
    assert found[0] == pytest.approx(found[1], rel=1e-12)


@pytest.mark.parametrize(("stabilised", "speed"), [(0, 2), (1, 2), (0, 0.5)])
def test_cells_too_large_for_the_velocity_are_noted(
    stabilised: int, speed: float, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """With and without stabilisation the first rate is far off at a cell Péclet number of 2."""
    v = speed * 2 * ALPHA * 20
    velocity = f"velocity_x: {v} m/s, streamline_stabilization: {stabilised}"
    report = _solve(write_model, shared_dir, "coarse", BAR, velocity, h=0.05, degree=1, modes=3)
    [note] = [n for n in report.manifest["engine"]["notes"] if "Péclet" in n]
    assert f"largest cell Péclet number {speed:g} (rho c_p |u| h / 2k); SUPG " in note
    off = 1 - report.result.modes[0].eigenvalue / (ALPHA * math.pi**2 + v**2 / (4 * ALPHA))
    print(f"s = {stabilised}, cell Péclet number {speed}: {off}")
    assert ("the decay rates may be far off" in note) == (speed > 1)
    assert off > 0.1 if speed > 1 else abs(off) < 0.02


def test_local_axes_that_vary_are_noted(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """A note of the core on the material (ADR 0048), in a step without any advection."""
    text = MODEL.format(
        name="turned", geometry=DUCT, h=0.4, degree=1, modes=2, velocity="velocity_x: 0 m/s",
        conditions="      - {type: temperature, boundaries: walls, temperature: 300 K}",
        mesh="", extra="", more="",
    )  # fmt: skip
    axes = (
        "{principal: [2 W/(m*K), 1 W/(m*K), 1 W/(m*K)], orientation: "
        '{axes: {e1: ["1 + x/1[m]", 0, 0], e2: [0, 1, 0]}}}'
    )
    text = text.replace("thermal_conductivity: 2 W/(m*K)", f"thermal_conductivity: {axes}")
    text = text.replace("    sources:\n      - {type: advection, velocity_x: 0 m/s}\n", "")
    report = run(write_model("turned", text), shared_dir / "turned")
    assert report.ok, [str(p) for p in report.problems]
    [note] = [n for n in report.manifest["engine"]["notes"] if "local axes" in n]
    assert "of thermal_conductivity vary in space" in note
