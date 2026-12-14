"""Solve the heat plate case with scikit-fem, an independent open-source code (ADR 0054).

The problem of ``../model.yaml`` (README of the case): a steel plate
[0, 100] x [0, 50] x [0, 10] mm with a copper block [0, 20] x [0, 20] x [0, 10] mm, 5e6 W/m^3
in the copper, 20 degC on ``cold`` (x = 100 mm), convection h = 25 W/(m^2 K) to 20 degC on
``top`` (z = 10 mm), other faces insulated; stationary, then 300 s from 20 degC with
Crank-Nicolson (dt = 1 s, the first two steps as two backward Euler half-steps each, the
same scheme as Omphys).

The mesh is scikit-fem's own: a structured tetrahedral mesh (each hexahedron of a tensor
grid of size ``h`` cut into tetrahedra), whose grid lines fall on the copper block faces;
it shares nothing with the Gmsh mesh of Omphys. Lagrange P1 or P2.

Usage (Windows or Linux, no FEM stack of Omphys needed)::

    uv run --group reference python \
        benchmarks/validation/heat_plate_reference/reference_open/solve_skfem.py

writes ``results_skfem.json`` next to this script: for each run (element degree, mesh size)
the stationary point temperatures, the cut line, the largest temperature and the boundary
heat flows, and the transient point temperatures every 30 s and the flows over the last
step (consistent residual flows, as Omphys reports them).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import open_reference_tools as tools

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "results_skfem.json"

MM = 1e-3
LENGTH, WIDTH, HEIGHT, BLOCK = 100 * MM, 50 * MM, 10 * MM, 20 * MM
K_STEEL, RHO_STEEL, CP_STEEL = 44.5, 7850.0, 475.0
K_COPPER, RHO_COPPER, CP_COPPER = 400.0, 8960.0, 385.0
SOURCE = 5e6  # W/m^3 in the copper
H_TOP, T_AMBIENT = 25.0, 293.15  # W/(m^2 K), K
T_COLD = 293.15  # K
END, STEP, OUTPUT_EVERY = 300.0, 1.0, 30
STARTUP = 2  # Crank-Nicolson steps taken as two backward Euler half-steps each

POINTS = {
    "copper_centre": (10, 10, 5),
    "plate_middle": (60, 25, 5),
    "near_cold_face": (90, 25, 5),
    "top_far": (50, 40, 10),
}
LINE_X = np.linspace(0.0, 100.0, 101)  # cut line y = 10 mm, z = 5 mm

RUNS = [  # (degree, h in mm, transient?)
    (1, 5.0, False),
    (1, 2.5, True),
    (1, 1.25, True),
    (1, 0.625, False),
    (2, 5.0, True),
    (2, 2.5, True),
    (2, 1.25, True),
]


def mesh(h: float) -> Any:
    """Structured tetrahedral mesh of the plate, grid size ``h`` (mm), with tags."""
    from skfem import MeshTet

    def axis(length: float) -> np.ndarray:
        return np.linspace(0.0, length, round(length / (h * MM)) + 1)

    m = MeshTet.init_tensor(axis(LENGTH), axis(WIDTH), axis(HEIGHT))
    tol = 1e-9
    m = m.with_subdomains({"copper": lambda x: (x[0] < BLOCK) & (x[1] < BLOCK)})
    return m.with_boundaries(
        {
            "cold": lambda x: np.abs(x[0] - LENGTH) < tol,
            "top": lambda x: np.abs(x[2] - HEIGHT) < tol,
        }
    )


def solve(degree: int, h: float, transient: bool) -> dict[str, Any]:
    """One run: stationary and, if asked, transient."""
    from skfem import Basis, BilinearForm, ElementTetP1, ElementTetP2, FacetBasis, LinearForm
    from skfem.helpers import dot, grad

    timer = tools.Timer()
    m = mesh(h)
    element = ElementTetP2() if degree == 2 else ElementTetP1()
    basis = Basis(m, element)
    copper = m.subdomains["copper"]
    steel = np.setdiff1d(np.arange(m.nelements), copper)
    b_cu = basis.with_elements(copper)
    b_st = basis.with_elements(steel)
    top = FacetBasis(m, element, facets=m.boundaries["top"])

    @BilinearForm
    def laplace(u, v, w):  # type: ignore[no-untyped-def]
        return dot(grad(u), grad(v))

    @BilinearForm
    def mass(u, v, w):  # type: ignore[no-untyped-def]
        return u * v

    @LinearForm
    def unit(v, w):  # type: ignore[no-untyped-def]
        return v

    stiffness = (
        K_STEEL * laplace.assemble(b_st)
        + K_COPPER * laplace.assemble(b_cu)
        + H_TOP * mass.assemble(top)
    ).tocsr()
    capacity = (
        RHO_STEEL * CP_STEEL * mass.assemble(b_st) + RHO_COPPER * CP_COPPER * mass.assemble(b_cu)
    ).tocsr()
    load = SOURCE * unit.assemble(b_cu) + H_TOP * T_AMBIENT * unit.assemble(top)
    top_area_vector = unit.assemble(top)  # integral of each test function over top

    cold = basis.get_dofs("cold").all()
    free = np.setdiff1d(np.arange(basis.N), cold)
    fixed_values = np.full(cold.size, T_COLD)

    points = np.array(list(POINTS.values()), dtype=float).T * MM
    line = np.vstack([LINE_X, np.full_like(LINE_X, 10.0), np.full_like(LINE_X, 5.0)]) * MM
    probe_points = basis.probes(points)
    probe_line = basis.probes(line)

    def flows(residual: np.ndarray, temperature_mean: np.ndarray) -> dict[str, float]:
        cold_flow = -float(residual[cold].sum())  # leaving through cold
        top_flow = float(H_TOP * (top_area_vector @ (temperature_mean - T_AMBIENT)))
        return {"cold": cold_flow, "top": top_flow}

    # Stationary.
    steady = tools.Constrained(stiffness, free, cold).solver()(load, fixed_values)
    residual = stiffness @ steady - load
    result: dict[str, Any] = {
        "degree": degree,
        "h_mm": h,
        "elements": int(m.nelements),
        "unknowns": int(basis.N),
        "steady": {
            "points": dict(zip(POINTS, map(float, probe_points @ steady), strict=True)),
            "line": [float(v) for v in probe_line @ steady],
            "T_max": float(steady.max()),
            "heat_flow": flows(residual, steady),
        },
    }

    # Transient: theta scheme with the Rannacher start-up.
    if transient:
        solvers: dict[float, Any] = {}

        def advance(old: np.ndarray, dt: float, theta: float) -> np.ndarray:
            key = (dt, theta)
            if key not in solvers:
                solvers[key] = tools.Constrained(capacity / dt + theta * stiffness, free, cold)
                solvers[key] = solvers[key].solver()
            rhs = capacity @ old / dt - (1 - theta) * (stiffness @ old - load) + theta * load
            return np.asarray(solvers[key](rhs, fixed_values, old))

        t, temperature = 0.0, np.full(basis.N, T_AMBIENT)
        temperature[cold] = T_COLD
        history: dict[str, dict[str, float]] = {}
        steps = round(END / STEP)
        last_flows: dict[str, float] = {}
        for number in range(1, steps + 1):
            old = temperature
            if number <= STARTUP:
                half = advance(old, STEP / 2, 1.0)
                temperature = advance(half, STEP / 2, 1.0)
            else:
                temperature = advance(old, STEP, 0.5)
            t = number * STEP
            if number == steps:  # mean flow over the last (Crank-Nicolson) step
                mean = 0.5 * (old + temperature)
                residual = capacity @ (temperature - old) / STEP + stiffness @ mean - load
                last_flows = flows(residual, mean)
            if number % OUTPUT_EVERY == 0:
                values = probe_points @ temperature
                history[f"{t:.6g}"] = dict(zip(POINTS, map(float, values), strict=True))
        result["transient"] = {
            "points": history,
            "heat_flow_last_step": last_flows,
            "time_of_flow_s": END - STEP / 2,
        }
    result["elapsed_s"] = timer.elapsed()
    return result


def main(argv: list[str] | None = None) -> None:
    """Run every configuration (or the ones asked) and write the JSON file."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", nargs="*", help="runs to do, e.g. p2_h2.5 (default: all)")
    args = parser.parse_args(argv)
    data = tools.read_json(OUTPUT) if OUTPUT.exists() and args.only else {"runs": {}}
    data["code"] = "scikit-fem"
    data["versions"] = tools.versions()
    for degree, h, transient in RUNS:
        name = f"p{degree}_h{h:g}"
        if args.only and name not in args.only:
            continue
        print(f"{name} ...", flush=True)
        data["runs"][name] = solve(degree, h, transient)
        run = data["runs"][name]
        print(
            f"  {run['unknowns']} unknowns, {run['elapsed_s']} s, "
            f"flows {run['steady']['heat_flow']}",
            flush=True,
        )
        tools.write_json(OUTPUT, data)


if __name__ == "__main__":
    main()
