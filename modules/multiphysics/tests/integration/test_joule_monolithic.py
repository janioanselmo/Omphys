"""The monolithic strategy for Joule heating (ADR 0018, item 3), against the segregated one.

- Kohlrausch bar (sigma linear in T between equipotential, isothermal electrodes;
  see ``test_joule_analytic``), 1D and 3D: both strategies give the same probes
  to round-off of the tolerances; Newton's method takes fewer iterations than
  the fixed point takes sweeps.
- Newton's method converges quadratically: the residual norms of the block
  system (PETSc's monitor of the group's SNES) shrink with local order near 2.
- Strong coupling (sigma rising with T, T - T0 up to 319 K): the segregated
  fixed point does not converge; the monolithic Newton's method does, in a
  few iterations, and the Kohlrausch relation still holds.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

T0, K = 300.0, 50.0  # K, W/(m K)

BAR = """\
schema_version: 1
name: kohlrausch
geometry:
  space: {space}
  regions: [bar]
  boundaries: [terminal, ground_end]
  source: {{primitive: {primitive}, size: {size}, sides: {{terminal: xmin, ground_end: xmax}}}}
mesh: {{max_size: {max_size} mm}}
materials:
  m:
    regions: bar
    properties:
      thermal_conductivity: 50 W/(m*K)
      electrical_conductivity:
        table: {{temperature: [300 K, {t1} K], value: [1e6 S/m, {s1} S/m]}}
physics:
  electric:
    type: electric_currents
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: terminal, electric_potential: {u} V}}
      - {{type: ground, boundaries: ground_end}}
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: temperature, boundaries: [terminal, ground_end], temperature: 300 K}}
couplings:
  joule: {{type: joule_heating, physics: {{electric: electric, heat: heat}}}}
studies:
  main:
    steps:
      - type: stationary
        coupling_strategy: {strategy}
        coupling: {{tolerance: 1e-11, max_iterations: {sweeps}}}
        solver: {{relative_tolerance: 1e-12}}
probes:
  quarter: {{point: [2.5 cm{rest}]}}
  middle: {{point: [5 cm{rest}]}}
"""

SPACES = {  # primitive, size, mesh size (mm), rest of a probe point
    "1d": ("interval", "[10 cm]", 1, ""),
    "3d": ("box", "[10 cm, 1 cm, 1 cm]", 2.5, ", 5 mm, 5 mm"),
}


def _bar(space: str, strategy: str, beta: float, u: float, sweeps: int = 60) -> str:
    primitive, size, max_size, rest = SPACES[space]
    t1 = 400.0 if beta < 0 else 1000.0  # the table must stay positive
    return BAR.format(
        space=space,
        primitive=primitive,
        size=size,
        max_size=max_size,
        rest=rest,
        t1=t1,
        s1=1e6 * (1 + beta * (t1 - T0)),
        u=u,
        strategy=strategy,
        sweeps=sweeps,
    )


def _kohlrausch(potential: float, beta: float, u: float) -> float:
    """T where the potential is V: k/(sigma0 beta) ln(1 + beta theta) = V (U - V) / 2."""
    return T0 + math.expm1(1e6 * beta * potential * (u - potential) / (2 * K)) / beta


def _solve(
    name: str,
    text: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> tuple[dict[str, tuple[float, float]], dict[str, object]]:
    """Run a bar; return (V, T) at each probe and the coupling report."""
    out = shared_dir / name
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    potentials = {r["probe"]: r for r in probe_rows(out / "main_electric_probes.csv")}
    temperatures = {r["probe"]: r for r in probe_rows(out / "main_heat_probes.csv")}
    values = {
        probe: (
            float(potentials[probe]["electric_potential [V]"]),
            float(temperatures[probe]["temperature [K]"]),
        )
        for probe in potentials
    }
    entry: dict[str, object] = report.result.info["coupling"][0]
    return values, entry


@pytest.mark.parametrize("space", sorted(SPACES))
def test_monolithic_equals_segregated_with_fewer_iterations(
    space: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    beta, u = -0.004, 0.15
    results = {}
    for strategy in ("segregated", "monolithic"):
        name = f"bar_{space}_{strategy}"
        results[strategy] = _solve(
            name, _bar(space, strategy, beta, u), write_model, shared_dir, probe_rows
        )
    (fixed, fixed_entry), (newton, newton_entry) = results["segregated"], results["monolithic"]
    print(f"bar {space}: segregated {fixed_entry}")
    print(f"bar {space}: monolithic {newton_entry}")
    assert newton_entry["strategy"] == "monolithic"
    assert "relaxation" not in newton_entry
    for probe, (v, t) in newton.items():
        v_fixed, t_fixed = fixed[probe]
        exact = _kohlrausch(v, beta, u)
        print(
            f"bar {space} {probe}: T monolithic {t:.12f} K, segregated {t_fixed:.12f} K, "
            f"Kohlrausch {exact:.12f} K"
        )
        assert v == pytest.approx(v_fixed, rel=1e-10, abs=1e-14)
        assert t - T0 == pytest.approx(t_fixed - T0, rel=1e-8)
        assert t - T0 == pytest.approx(exact - T0, rel=1e-6 if space == "1d" else 1e-4)
    iterations, sweeps = newton_entry["iterations"], fixed_entry["iterations"]
    assert isinstance(iterations, int) and isinstance(sweeps, int)
    assert 2 <= iterations <= 8
    assert iterations < sweeps
    residuals = newton_entry["residuals"]
    assert isinstance(residuals, dict)
    assert max(residuals.values()) <= 1e-12


def test_segregated_converges_with_an_iterative_linear_solver(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    """The Kohlrausch bar, segregated with ``linear_solver: iterative``, as with a direct one.

    Regression: the conjugate gradient stopped by the preconditioned residual,
    at 0 iterations once ``ksp_atol`` was met, so the potential's residual
    stalled at 2.7e-11 of its zero-field value against a tolerance of 1e-11.
    """
    beta, u = -0.004, 0.15
    direct = _solve(
        "bar_1d_segregated_direct",
        _bar("1d", "segregated", beta, u),
        write_model,
        shared_dir,
        probe_rows,
    )[0]
    text = _bar("1d", "segregated", beta, u).replace(
        "solver: {relative_tolerance: 1e-12}",
        "solver: {relative_tolerance: 1e-12, linear_solver: iterative}",
    )
    assert "linear_solver: iterative" in text
    iterative, entry = _solve(
        "bar_1d_segregated_iterative", text, write_model, shared_dir, probe_rows
    )
    print(f"segregated, iterative linear solver: {entry}")
    for probe, (v, t) in iterative.items():
        v_direct, t_direct = direct[probe]
        assert v == pytest.approx(v_direct, rel=1e-9)
        assert t - T0 == pytest.approx(t_direct - T0, rel=1e-8)
    residuals = entry["residuals"]
    assert isinstance(residuals, dict)
    assert max(residuals.values()) <= 1e-11


def test_newton_converges_quadratically(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
    capfd: pytest.CaptureFixture[str],
) -> None:
    from mpi4py import MPI
    from petsc4py import PETSc

    # The group's SNES has the prefix omphys_<stems>_monolithic_ (stems main_electric, main_heat).
    option = "omphys_main_electric_main_heat_monolithic_snes_monitor"
    PETSc.Options().setValue(option, "")
    try:
        capfd.readouterr()
        _solve(
            "bar_quadratic",
            _bar("1d", "monolithic", -0.004, 0.15),
            write_model,
            shared_dir,
            probe_rows,
        )
        printed = capfd.readouterr().out
    finally:
        PETSc.Options().delValue(option)
    found = [float(n) for n in re.findall(r"SNES Function norm ([0-9.eE+-]+)", printed)]
    norms: list[float] = MPI.COMM_WORLD.bcast(found, root=0)  # PETSc prints on rank 0
    print(f"monolithic Newton residual norms: {norms}")
    assert len(norms) >= 4
    # Local order log(r_k+1 / r_k) / log(r_k / r_k-1) over the iterations above round-off.
    floor = 1e-14 * norms[0]
    orders = [
        math.log(c / b) / math.log(b / a)
        for a, b, c in zip(norms, norms[1:], norms[2:], strict=False)
        if c > floor and b < a
    ]
    print(f"local orders: {[round(o, 2) for o in orders]}")
    assert max(orders[-2:]) >= 1.6, orders


def test_strong_coupling_needs_the_monolithic_strategy(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    # sigma0 beta U^2 / (8 k) = 2: T - T0 = (e^2 - 1) / beta = 319 K in the middle.
    beta, u = 0.02, 0.2
    report = run(
        write_model("strong_segregated", _bar("1d", "segregated", beta, u, sweeps=100)),
        shared_dir / "strong_segregated",
    )
    assert not report.ok
    problems = " ".join(str(p) for p in report.problems)
    print(f"strong coupling, segregated: {problems}")
    assert "the segregated loop did not converge in 100 iterations" in problems
    values, entry = _solve(
        "strong_monolithic",
        _bar("1d", "monolithic", beta, u),
        write_model,
        shared_dir,
        probe_rows,
    )
    print(f"strong coupling, monolithic: {entry}")
    assert isinstance(entry["iterations"], int)
    assert entry["iterations"] <= 15
    for probe, (v, t) in values.items():
        exact = _kohlrausch(v, beta, u)
        print(f"strong {probe}: V {v:.9f} V, T {t:.9f} K, Kohlrausch {exact:.9f} K")
        assert t - T0 == pytest.approx(exact - T0, rel=1e-4)
    assert values["middle"][1] - T0 == pytest.approx((math.e**2 - 1) / beta, rel=1e-4)


def test_the_iterative_linear_solver_works_on_the_block_system(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    # The block Jacobian is not symmetric: with conjugate gradients (the iterative linear
    # solver's Krylov method) the linear solve diverged (PETSc reason -3); GMRES is used.
    beta, u = -0.004, 0.15
    text = _bar("1d", "monolithic", beta, u).replace(
        "solver: {relative_tolerance: 1e-12}",
        "solver: {relative_tolerance: 1e-10, linear_solver: iterative}",
    )
    assert "linear_solver: iterative" in text
    values, entry = _solve("bar_iterative", text, write_model, shared_dir, probe_rows)
    print(f"monolithic, iterative linear solver: {entry}")
    assert isinstance(entry["iterations"], int)
    assert entry["iterations"] <= 8
    for probe, (v, t) in values.items():
        exact = _kohlrausch(v, beta, u)
        assert t - T0 == pytest.approx(exact - T0, rel=1e-6), probe
