"""Participation factors and effective modal masses (ADR 0051, verification item 7).

For the mode ``phi`` (``phi^T M phi = 1``) and the rigid translation ``r_d``,
``Gamma_d = phi^T M r_d`` and the effective mass is ``Gamma_d^2``.

- All the modes of a small mesh: the effective masses sum to ``r_d^T M r_d`` to
  1e-10, supported or free, plane, axisymmetric and 3D, also under a prestress.
- Axial bar, fixed-free: ``Gamma_j^2 / m = 8 / (pi^2 (2j - 1)^2)``; the
  error falls as ``h^(2p)``, like that of the eigenvalues.
- Cantilever, ``L/h = 50``: 61.31, 18.83, 6.47 and 3.31 % of the mass across the
  beam (Euler-Bernoulli), and their cumulative sum.
- Square section (3D): each pair of equal frequencies is compared by its sum.
- Free body: the rigid modes carry the whole mass, the elastic ones none.
- The scale (``normalization``) changes nothing and the sign of a mode only that
  of its participation factor; a buckling step has no modal mass.

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import itertools
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

RHO = 7850.0  # kg/m^3

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [body]
  boundaries: [{names}]
  source:
    primitive: {primitive}
    size: [{size}]
    sides: {{{sides}}}
mesh: {{max_size: {h} m}}
materials:
  steel:
    regions: body
    properties: {{youngs_modulus: 200 GPa, poissons_ratio: {nu}, density: {rho} kg/m^3}}
physics:
  solid:
    type: {physics}
    discretization: {{degree: {degree}}}
{conditions}
studies:
  modes:
    steps:
{steps}
"""

SIDES_2D = {"left": "xmin", "right": "xmax", "bottom": "ymin", "top": "ymax"}
CLAMPED = ("{type: fixed, boundaries: left}",)
BAR = (
    "{type: prescribed_displacement, boundaries: left, displacement_x: 0 m}",
    "{type: prescribed_displacement, boundaries: [bottom, top], displacement_y: 0 m}",
)


def _model(
    name: str,
    size: tuple[float, ...],
    h: float,
    modes: int,
    conditions: tuple[str, ...] = CLAMPED,
    *,
    degree: int = 2,
    space: str = "2d",
    physics: str = "solid_mechanics_plane_stress",
    nu: float = 0.0,
    extra: str = "",
    before: tuple[str, ...] = (),
) -> str:
    sides = SIDES_2D if len(size) == 2 else {"left": "xmin", "right": "xmax"}
    steps = (*before, f"{{type: eigenfrequency, modes: {modes}{extra}}}")
    listed = "\n".join(f"      - {c}" for c in conditions)
    return MODEL.format(
        name=name,
        space=space,
        names=", ".join(sides),
        primitive="rectangle" if len(size) == 2 else "box",
        size=", ".join(f"{s} m" for s in size),
        sides=", ".join(f"{k}: {v}" for k, v in sides.items()),
        h=h,
        nu=nu,
        rho=RHO,
        physics=physics,
        degree=degree,
        conditions=f"    boundary_conditions:\n{listed}" if conditions else "",
        steps="\n".join(f"      - {s}" for s in steps),
    )


@pytest.fixture
def solve(write_model: Callable[[str, str], Path], shared_dir: Path) -> Callable[..., Any]:
    """Run a model and return its report."""

    def run_it(name: str, *args: Any, **options: Any) -> Any:
        report = run(write_model(name, _model(name, *args, **options)), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        return report

    return run_it


def _natural(report: Any) -> list[Any]:
    return [m for m in report.result.modes if m.kind == "eigenfrequency"]


def _sums(modes: list[Any]) -> list[float]:
    count = len(modes[0].modal_mass.directions)
    return [math.fsum(m.modal_mass.effective[d] for m in modes) for d in range(count)]


def _bending_shares(count: int) -> list[float]:
    """Effective mass over mass of the Euler-Bernoulli cantilever: ``4 (s_n / b_n)^2``."""
    shares = []
    for n in range(1, count + 1):
        low, high = (n - 1) * math.pi, n * math.pi
        rising = math.cos(low) * math.cosh(low) + 1 < 0
        for _ in range(200):
            b = (low + high) / 2
            if (math.cos(b) * math.cosh(b) + 1 < 0) == rising:
                low = b
            else:
                high = b
        s = (math.sinh(b) - math.sin(b)) / (math.cosh(b) + math.cos(b))
        shares.append(4 * (s / b) ** 2)
    return shares


def _shares(modes: list[Any], direction: int) -> list[float]:
    return [m.modal_mass.effective[direction] / m.modal_mass.total for m in modes]


PULLED = (*CLAMPED, "{type: traction, boundaries: right, traction_x: 100 MPa}")
ALL_MODES: dict[str, tuple[tuple[float, ...], dict[str, Any]]] = {
    "plane_clamped": ((0.2, 0.1), {}),
    "plane_free": ((0.2, 0.1), {"conditions": ()}),
    "axisymmetric": ((0.2, 0.1), {"space": "2d_axisymmetric", "physics": "solid_mechanics"}),
    "solid_3d": ((0.2, 0.1, 0.1), {"space": "3d", "physics": "solid_mechanics", "nu": 0.3}),
    "prestressed": (
        (0.2, 0.1),
        {
            "conditions": PULLED,
            "before": ("{type: stationary}",),
            "extra": ", prestress: previous",
        },
    ),
}


def _free_dofs(report: Any, clamped: bool, dimension: int) -> int:
    """Degrees of freedom of a P1 displacement off the face ``x = 0`` (``clamped``)."""
    import numpy as np
    from mpi4py import MPI

    geometry = report.mesh.handle.mesh.geometry
    x = geometry.x[: geometry.index_map().size_local, 0]
    free = np.count_nonzero(x > 1e-9) if clamped else len(x)
    return dimension * int(MPI.COMM_WORLD.allreduce(int(free), op=MPI.SUM))


@pytest.mark.parametrize("name", ALL_MODES)
def test_all_the_modes_sum_to_the_free_mass(name: str, solve: Callable[..., Any]) -> None:
    size, options = ALL_MODES[name]
    first = solve(f"{name}_one", size, 0.1, 1, degree=1, **options)
    clamped = options.get("conditions") != ()
    count = _free_dofs(first, clamped, len(size))
    modes = _natural(solve(name, size, 0.1, count, degree=1, **options))
    assert len(modes) == count
    modal = modes[0].modal_mass
    sums = _sums(modes)
    print(f"{name}: {count} modes, sums {sums}, {modal}")
    assert sums == pytest.approx(modal.free, rel=1e-10)
    volume = math.prod(size)
    if name == "axisymmetric":  # a disc: one full revolution, along its axis only
        volume = math.pi * size[0] ** 2 * size[1]
        assert modal.directions == ("z",)
    else:
        assert modal.directions == ("x", "y", "z")[: len(size)]
    assert modal.unit == ("kg/m" if options.get("space", "2d") == "2d" else "kg")
    assert modal.total == pytest.approx(RHO * volume, rel=1e-12)
    if clamped:
        assert all(f < 0.97 * modal.total for f in modal.free)
    else:
        assert modal.free == pytest.approx([modal.total] * len(size), rel=1e-12)


def test_fixed_free_bar_converges_to_the_analytic_shares(solve: Callable[..., Any]) -> None:
    exact = [8 / (math.pi * (2 * j - 1)) ** 2 for j in (1, 2, 3)]
    for degree in (1, 2):
        errors = []
        for cells in (10, 20, 40):
            name = f"bar_mass_p{degree}_{cells}"
            modes = _natural(solve(name, (1.0, 0.01), 1 / cells, 3, BAR, degree=degree))
            errors.append([abs(s - e) / e for s, e in zip(_shares(modes, 0), exact, strict=True)])
        rates = [math.log2(errors[i][0] / errors[i + 1][0]) for i in range(2)]
        print(f"bar P{degree}: relative errors of the effective mass {errors}, rates {rates}")
        assert min(rates) > 2 * degree - 0.15
        assert errors[-1][0] < (1e-3 if degree == 1 else 1e-7)


SLENDER = (1.0, 0.02)


def test_cantilever_shares_against_euler_bernoulli(
    solve: Callable[..., Any], shared_dir: Path
) -> None:
    from mpi4py import MPI

    exact = _bending_shares(10)
    assert exact[0] == pytest.approx(0.6131, abs=5e-5)
    report = solve("beam_mass", SLENDER, 0.01, 12)
    modes = _natural(report)
    shares = _shares(modes, 1)
    bending = [s for m, s in zip(modes, shares, strict=True) if m.modal_mass.effective[0] < 1e-6]
    cumulative = [math.fsum(bending[: n + 1]) for n in range(len(bending))]
    print(f"cantilever: shares {bending}, Euler-Bernoulli {exact}, cumulative {cumulative}")
    assert bending[0] == pytest.approx(exact[0], rel=1e-3)
    assert bending[1] == pytest.approx(exact[1], rel=5e-3)
    assert bending[2:4] == pytest.approx(exact[2:4], rel=2e-2)
    # the cumulative sum rises to the free mass as the Euler-Bernoulli one does
    assert all(b > a for a, b in itertools.pairwise(cumulative))
    assert cumulative[-1] < modes[0].modal_mass.free[1] / modes[0].modal_mass.total
    for n, value in enumerate(cumulative):
        assert value == pytest.approx(math.fsum(exact[: n + 1]), abs=5e-3)

    entry = report.manifest["modes"][0]
    assert entry["effective_mass_y"] == modes[0].modal_mass.effective[1]
    assert (entry["mass_unit"], entry["participation_unit"]) == ("kg/m", "(kg/m)^0.5")
    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        table = shared_dir / "beam_mass" / "beam_mass_eigenvalues.csv"
        with table.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    row = comm.bcast(rows, root=0)[0]
    assert float(row["effective_mass_y"]) == entry["effective_mass_y"]
    assert float(row["total_mass"]) == entry["total_mass"] == pytest.approx(RHO * 0.02)
    assert row["effective_mass_z"] == ""


def test_a_repeated_frequency_is_compared_by_the_sum_of_its_modes(
    solve: Callable[..., Any],
) -> None:
    """Square section, ``L/h = 20``: any two orthogonal directions span each pair."""
    exact = _bending_shares(2)
    report = solve(
        "square_mass", (1.0, 0.05, 0.05), 0.025, 4, space="3d", physics="solid_mechanics", nu=0.3
    )
    modes = _natural(report)
    pairs = [_sums(modes[:2]), _sums(modes[2:])]
    total = modes[0].modal_mass.total
    print(f"square section: pairs {[[v / total for v in p] for p in pairs]}, beam {exact}")
    assert total == pytest.approx(RHO * 0.05**2, rel=1e-10)
    for pair, share, tolerance in zip(pairs, exact, (2e-3, 2e-2), strict=True):
        assert pair[0] < 1e-6 * total
        assert pair[1] == pytest.approx(share * total, rel=tolerance)
        assert pair[2] == pytest.approx(share * total, rel=tolerance)


def test_rigid_modes_carry_the_whole_mass_of_a_free_body(solve: Callable[..., Any]) -> None:
    modes = _natural(solve("free_mass", (1.0, 0.1), 0.05, 6, ()))
    rigid, elastic = [m for m in modes if m.zero], [m for m in modes if not m.zero]
    total = modes[0].modal_mass.total
    print(f"free body: rigid {_sums(rigid)}, elastic {_sums(elastic)}, total {total}")
    assert len(rigid) == 3  # two translations and a rotation, in any combination
    assert _sums(rigid) == pytest.approx([total, total], rel=1e-8)
    assert max(_sums(elastic)) < 1e-8 * total


def test_scale_and_step_type(solve: Callable[..., Any]) -> None:
    conditions = (*CLAMPED, "{type: traction, boundaries: right, traction_x: -1 MPa}")
    before = (
        "{type: stationary}",
        "{type: buckling, modes: 1}",
        "{type: eigenfrequency, modes: 2, normalization: max}",
    )
    report = solve("scale_mass", SLENDER, 0.02, 2, conditions, before=before)
    buckled = report.result.modes[0]
    assert buckled.kind == "buckling" and buckled.modal_mass is None
    assert "total_mass" not in report.manifest["modes"][0]
    largest, mass = _natural(report)[:2], _natural(report)[2:]
    for a, b in zip(largest, mass, strict=True):
        assert a.modal_mass.effective[1] == pytest.approx(b.modal_mass.effective[1], rel=1e-8)
        assert a.modal_mass.participation[1] == pytest.approx(
            b.modal_mass.participation[1], rel=1e-8
        )


def test_the_sign_of_a_mode_is_only_that_of_its_participation_factor() -> None:
    import numpy as np
    from petsc4py import PETSc

    from omphys.infrastructure.fenicsx.eigen import ModalMasses

    matrix = PETSc.Mat().createDense((2, 2), array=np.diag([2.0, 8.0]), comm=PETSc.COMM_SELF)
    matrix.assemble()
    modal = object.__new__(ModalMasses)  # the arithmetic only, without a model
    modal.matrix, modal.unit, modal.directions = matrix, "kg", ["x"]
    modal.products = [PETSc.Vec().createWithArray(np.array([2.0, 8.0]), comm=PETSc.COMM_SELF)]
    modal.free, modal.total = [10.0], 12.0
    found = [
        modal.of(PETSc.Vec().createWithArray(np.array([0.0, scale]), comm=PETSc.COMM_SELF))
        for scale in (1.0, -3.0, 0.0)
    ]
    assert [f.participation[0] for f in found] == pytest.approx([8**0.5, -(8**0.5), 0.0])
    assert [f.effective[0] for f in found] == pytest.approx([8.0, 8.0, 0.0])


def test_no_petsc_object_waits_for_the_cyclic_collector(solve: Callable[..., Any]) -> None:
    """One left behind is freed at a different moment on each process, which can hang MPI."""
    import gc

    from petsc4py import PETSc

    def alive() -> int:
        return sum(isinstance(item, PETSc.Object) for item in gc.get_objects())

    gc.collect()
    before = alive()
    gc.disable()
    try:
        solve("collected", (0.2, 0.1), 0.1, 2, degree=1)
        assert alive() == before
    finally:
        gc.enable()
