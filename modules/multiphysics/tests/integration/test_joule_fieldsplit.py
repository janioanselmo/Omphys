"""Field-split preconditioning of the monolithic Joule block system (ADR 0018, 2026-12-09).

The Kohlrausch bar of ``test_joule_monolithic`` in 3D (sigma linear in T,
P2 potential and temperature), solved monolithic with ``linear_solver:
fieldsplit`` of every type: the probes equal those of the direct solver to
the solver tolerance; the manifest records the solver and its iterations;
the linear iterations per Newton iteration stay bounded when the mesh is
refined. Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

T0 = 300.0  # K

BAR = """\
schema_version: 1
name: kohlrausch
geometry:
  space: 3d
  regions: [bar]
  boundaries: [terminal, ground_end]
  source:
    primitive: box
    size: [10 cm, 1 cm, 1 cm]
    sides: {{terminal: xmin, ground_end: xmax}}
mesh: {{max_size: {max_size} mm}}
materials:
  m:
    regions: bar
    properties:
      thermal_conductivity: 50 W/(m*K)
      electrical_conductivity:
        table: {{temperature: [300 K, 400 K], value: [1e6 S/m, 6e5 S/m]}}
physics:
  electric:
    type: electric_currents
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: terminal, electric_potential: 0.15 V}}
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
    coupling_strategy: monolithic
    steps:
      - type: stationary
        solver: {solver}
probes:
  quarter: {{point: [2.5 cm, 5 mm, 5 mm]}}
  middle: {{point: [5 cm, 5 mm, 5 mm]}}
"""


def _solve(
    name: str,
    solver: str,
    max_size: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> tuple[dict[str, tuple[float, float]], dict[str, Any]]:
    """Run the bar; return (V, T) at each probe and the coupling report."""
    out = shared_dir / name
    text = BAR.format(solver=solver, max_size=max_size)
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
    entry: dict[str, Any] = report.result.info["coupling"][0]
    return values, entry


@pytest.mark.parametrize("split_type", ["multiplicative", "additive", "schur"])
def test_fieldsplit_gives_the_direct_answer(
    split_type: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    tolerance = "relative_tolerance: 1e-10"
    direct, direct_entry = _solve(
        f"direct_{split_type}",
        f"{{{tolerance}}}",
        5,
        write_model,
        shared_dir,
        probe_rows,
    )
    assert direct_entry["linear_solver"]["type"] == "direct"
    solver = f"{{linear_solver: fieldsplit, {tolerance}, fieldsplit: {{type: {split_type}}}}}"
    split, entry = _solve(
        f"fieldsplit_{split_type}", solver, 5, write_model, shared_dir, probe_rows
    )
    linear = entry["linear_solver"]
    print(f"fieldsplit {split_type}: {linear}; direct: {direct_entry['linear_solver']}")
    assert linear["type"] == "fieldsplit"
    assert linear["krylov"] == "fgmres"
    assert linear["fieldsplit_type"] == split_type
    assert linear["blocks"] == {"electric": "hypre", "heat": "hypre"}
    assert linear["newton_iterations"] == entry["iterations"] <= 8
    assert linear["linear_iterations"] > linear["newton_iterations"]
    for probe, (v, t) in split.items():
        v_direct, t_direct = direct[probe]
        print(f"{probe}: T fieldsplit {t:.12f} K, direct {t_direct:.12f} K")
        assert v == pytest.approx(v_direct, rel=1e-8, abs=1e-12)
        assert t - T0 == pytest.approx(t_direct - T0, rel=1e-7)


def test_linear_iterations_stay_bounded_under_refinement(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    solver = "{linear_solver: fieldsplit, relative_tolerance: 1e-10}"
    per_newton = []
    for max_size in (5, 2.5):
        _, entry = _solve(
            f"refined_{max_size}", solver, max_size, write_model, shared_dir, probe_rows
        )
        per_newton.append(entry["linear_solver"]["linear_iterations_per_newton"])
    print(f"linear iterations per Newton iteration, 5 mm and 2.5 mm: {per_newton}")
    assert per_newton[1] <= 1.5 * per_newton[0] + 3
