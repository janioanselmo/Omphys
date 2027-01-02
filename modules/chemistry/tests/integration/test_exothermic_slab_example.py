"""The example ``examples/multiphysics/exothermic_slab`` against an independent solution.

At a steady state each flux is the same reaction integrated from the centre, so, whatever the
kinetics (the enthalpy of reaction dH being constant),

    D_E (c_E0 - c_E) = D_P (c_P - c_P0) = k_T (T - T_0) / (-dH).

With these two relations one equation is left, ``D_E c_E'' = r(c_E)``, solved here by the
shooting method: a fourth-order Runge-Kutta march from the centre, whose concentration is found
by bisection. The model with the coupling ``reactions`` must give the same, and as the rate and the
heat of the whole slab the flows at its surface.
"""

from __future__ import annotations

import csv
import math
import shutil
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EXAMPLE = Path(__file__).parents[4] / "examples" / "multiphysics" / "exothermic_slab"

GAS_CONSTANT = 8.31446261815324
D_E, D_P, CONDUCTIVITY, LENGTH = 1e-6, 8e-7, 0.3, 2e-3
SURFACE, HOT = 100.0, 500.0  # mol/m^3 of E, K
FACTOR, ENERGY, DH, DS = 2e6, 6e4, -6e4, -110.0


def _state(c: float) -> tuple[float, float, float]:
    """Concentrations and temperature where that of E is ``c``."""
    used = D_E * (SURFACE - c)
    return c, used / D_P, HOT - DH * used / CONDUCTIVITY


def _rate(c: float) -> float:
    e, p, t = _state(c)
    equilibrium = math.exp(-DH / (GAS_CONSTANT * t) + DS / GAS_CONSTANT)
    return FACTOR * math.exp(-ENERGY / (GAS_CONSTANT * t)) * (e - p / equilibrium)


def _march(centre: float, steps: int = 2000) -> tuple[list[float], float]:
    """Concentration of E from the centre to the surface, and its slope there."""
    h, c, slope = LENGTH / steps, centre, 0.0
    values = [c]
    for _ in range(steps):
        k1, m1 = slope, _rate(c) / D_E
        k2, m2 = slope + h / 2 * m1, _rate(c + h / 2 * k1) / D_E
        k3, m3 = slope + h / 2 * m2, _rate(c + h / 2 * k2) / D_E
        k4, m4 = slope + h * m3, _rate(c + h * k3) / D_E
        c += h / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
        slope += h / 6 * (m1 + 2 * m2 + 2 * m3 + m4)
        values.append(c)
    return values, slope


def _exact() -> tuple[list[tuple[float, float, float]], float]:
    """State at five depths from the surface, and the uptake of E in mol/(m^2 s)."""
    # Between equilibrium at the surface temperature, or below, and no reaction at all.
    low, high = 0.0, SURFACE
    for _ in range(60):
        middle = (low + high) / 2
        if _march(middle)[0][-1] < SURFACE:
            low = middle
        else:
            high = middle
    values, slope = _march((low + high) / 2)
    return [_state(values[-1 - 500 * n]) for n in range(5)], D_E * slope


def _rows(path: Path) -> list[dict[str, str]]:
    from mpi4py import MPI

    rows = None
    if MPI.COMM_WORLD.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    result: list[dict[str, str]] = MPI.COMM_WORLD.bcast(rows, root=0)
    return result


@pytest.mark.parametrize("name", ["model.yaml", "model_coupling.yaml"])
def test_the_example_matches_the_shooting_solution(name: str, shared_dir: Path) -> None:
    from mpi4py import MPI

    path = shared_dir / name
    if MPI.COMM_WORLD.rank == 0:
        shutil.copy(EXAMPLE / name, path)
        shutil.copy(EXAMPLE / "reactions.yml", shared_dir)
    MPI.COMM_WORLD.barrier()
    report = run(path, shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    columns = {"c_e": "c_e [mol/m**3]", "c_p": "c_p [mol/m**3]", "heat": "temperature [K]"}
    found = {
        label: [
            float(row[column]) for row in _rows(shared_dir / "out" / f"steady_{label}_probes.csv")
        ]
        for label, column in columns.items()
    }
    flows = {
        (q.physics, q.name): q.value
        for q in report.result.boundary_quantities
        if q.boundary == "surface"
    }
    exact, uptake = _exact()
    print(f"exothermic slab: {found}, flows {flows}; exact {exact}, uptake {uptake!r}")
    assert found["c_e"] == pytest.approx([s[0] for s in exact], rel=1e-6)
    assert found["c_p"] == pytest.approx([s[1] for s in exact], rel=1e-6, abs=1e-9)
    assert found["heat"] == pytest.approx([s[2] for s in exact], abs=1e-5)
    assert flows["c_e", "molar_flow"] == pytest.approx(-uptake, rel=1e-6)
    assert flows["c_p", "molar_flow"] == pytest.approx(uptake, rel=1e-6)
    assert flows["heat", "heat_flow"] == pytest.approx(-DH * uptake, rel=1e-6)
    if name == "model_coupling.yaml":
        [entry] = report.result.info["coupling"]
        made = {q["name"]: q["value"] for q in entry["quantities"] if q["region"] is None}
        assert made["reaction_rate_1"] == pytest.approx(uptake, rel=1e-6)
        assert made["reaction_heat"] == pytest.approx(-DH * uptake, rel=1e-6)
        # c_p has next to no residual at zero fields: relative to that one, it was 1.5e15
        assert all(value <= entry["tolerance"] for value in entry["residuals"].values())
