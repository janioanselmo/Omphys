r"""Solve the published ablations of Chang and Nguyen (2004) with NGSolve (ADR 0054).

I. A. Chang and U. D. Nguyen, "Thermal modeling of lesion growth with radiofrequency ablation
devices", BioMedical Engineering OnLine 3:27, 2004, doi 10.1186/1475-925X-3-27: liver around a
needle 1.5 mm across with 20 mm of bare tip, at a constant voltage for 15 minutes. The paper
prints the data, the highest temperatures (Table 1), the lesion volumes (Tables 4 and 5), and
lesions measured in excised porcine liver that starts at 22 degC (Table 8). Nothing here is
adjusted to them. What the paper does not say, and what is assumed: the shape of the needle's end
(flat), its height in the cylinder ("in the center": bare from 50 to 70 mm of 120 mm) and the size of
the pieces of liver (the cylinder of the calculations). Its perfusion stops with the damage as
exp(-D) (equation) or at D = 1 (text); here, exp(-D).

Run it as ``solve_ngsolve.py``; it writes ``results_published.json``.
"""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import solve_ngsolve as reference
from solve_ngsolve import Ablation, Case, tools

NORMALITY = 0.0111  # of the salt solution with the conductivity of liver, equation 4
AT_25 = NORMALITY * (10.394 - 2.3776 * NORMALITY + 0.68258 * NORMALITY**2)  # S/m
LINEAR = 1.962e-2 + 3.020e-5 * NORMALITY  # 1/K, in T - 25 degC
QUADRATIC = 8.08e-5 - 3.922e-5 * NORMALITY  # 1/K^2; the terms in NORMALITY^2 are below 1e-9
FACTOR = 1 + 12 * LINEAR + 144 * QUADRATIC  # from 25 to 37 degC
LIVER = Case(
    radius=60.0,
    height=120.0,
    tip=50.0,
    bare_end=70.0,
    sigma=AT_25 * FACTOR,
    slope=(LINEAR + 24 * QUADRATIC) / FACTOR,
    curvature=QUADRATIC / FACTOR,
    hottest=float("inf"),
    conductivity=0.502,
    density=1060.0,
    heat_capacity=3600.0,
    perfusion=6.4e-3,
    metabolic=0.0,
    blood=1000.0 * 4180.0,
    end=900.0,
)
CASES = {
    **{
        f"{volts}V_{name}": replace(LIVER, voltage=float(volts), perfusion=perfusion)
        for name, perfusion in (("no_blood", 0.0), ("blood", 6.4e-3))
        for volts in (20, 25, 30)
    },
    **{
        f"{volts}V_excised": replace(LIVER, voltage=float(volts), perfusion=0.0, start=295.15)
        for volts in (20, 25, 30)
    },
}
# name -> (order, levels of geometric refinement, sizes in mm far away and on the tip, steps)
RUNS = {"p4_n180": (4, 4, 8.0, 1.0, 180), "p5_n360": (5, 5, 6.0, 0.8, 360)}
CHECKED = ("25V_no_blood", "25V_blood", "30V_excised")  # also with the finer run


def solve(
    case: Case, order: int, levels: int, max_size: float, near: float, steps: int
) -> dict[str, float]:
    """Solve one ablation; the results at its end, in SI units."""
    problem = Ablation(reference.needle_mesh(levels, max_size, case, near), order, case)
    first = problem.current()
    for _ in range(steps):
        problem.march(case.end / steps)
    size = reference.lesion(problem)
    return {
        "T_max": reference.hottest(problem),
        "current_first": first,
        "current": problem.current(),
        "lesion_volume": size["volume"],
        "lesion_width": 2 * size["widest"],
        "lesion_depth": size["top"] - size["bottom"],
    }


def main() -> None:
    """Solve every case and write ``results_published.json``."""
    data: dict[str, Any] = {"code": "NGSolve", "versions": tools.versions(tools.NGSOLVE_STACK)}
    data["cases"] = {name: {} for name in CASES}
    for run, configuration in RUNS.items():
        for name, case in CASES.items():
            if run != "p4_n180" and name not in CHECKED:
                continue
            data["cases"][name][run] = solve(case, *configuration)
            print(run, name, data["cases"][name][run], flush=True)
            tools.write_json(Path(__file__).resolve().parent / "results_published.json", data)


if __name__ == "__main__":
    main()
