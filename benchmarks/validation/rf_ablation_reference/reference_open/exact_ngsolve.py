r"""Solve with NGSolve the parts of the ablation that have an exact answer (ADR 0054).

It checks the reference itself, ``solve_ngsolve.py``; Omphys solves the same cases
(``../exact_*.yaml``) and ``compare.py`` sets both next to the exact values:

- ``tube``: a needle of infinite length, dry, in perfused tissue with constant properties: the
  electric field, the Joule heat and the bioheat equation together, stationary. The data are those
  of J. A. Lopez Molina, M. J. Rivera and E. Berjano, "Electrical-thermal analytical modeling of
  monopolar RF thermal ablation of biological tissues", Mathematical Biosciences and Engineering
  13(2):281-301, 2016, doi 10.3934/mbe.2015003 (section 3.2.1), with the far face at 60 mm
  instead of infinity;
- ``isothermal``: the liver around the needle of the example with sigma(T), both electrodes at
  37 degC, no blood and no metabolism, stationary. In any geometry the temperature is then a
  function of the potential alone (Kohlrausch 1900),
  ``k ln(1 + a (T - T0)) / (sigma_0 a) = V (U - V) / 2``;
- ``uniform``: tissue heated evenly at 2 MW/m^3 from 37 degC, with no conduction: the
  temperature, the damage and the perfusion that the damage stops, against the two ordinary
  differential equations integrated with 40 000 steps of Runge-Kutta;
- ``held``: tissue at 50 degC for 600 s: ``D = A exp(-E_a / (R T)) t``.

Run it as ``solve_ngsolve.py``; it writes ``results_exact.json``.
"""

from __future__ import annotations

import math
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import solve_ngsolve as reference
from solve_ngsolve import BODY, EXAMPLE, GAS, MM, Ablation, Case, tools

TUBE = Case(
    radius=60.0,
    needle=1.5,
    sigma=0.33,
    slope=0.0,
    conductivity=0.502,
    density=1060.0,
    heat_capacity=3600.0,
    perfusion=6.4e-3,
    blood=1000.0 * 4148.0,
    metabolic=0.0,
    # The current density at the needle, 1.9 mA/mm^2, for the tube between 1.5 and 60 mm.
    voltage=1.9e3 * 1.5e-3 * math.log(60.0 / 1.5) / 0.33,
)
TUBE_LENGTH = 10.0  # mm
TUBE_POINTS = {"needle": 1.5, "at_3mm": 3.0, "at_5mm": 5.0, "at_10mm": 10.0}  # mm
ISOTHERMAL = replace(EXAMPLE, perfusion=0.0, metabolic=0.0)
UNIFORM = replace(EXAMPLE, voltage=0.0, metabolic=2e6)
HELD = replace(EXAMPLE, voltage=0.0, metabolic=0.0, start=323.15, end=600.0)


def bessel(order: int, x: Any, kind: str) -> Any:
    """Return the modified Bessel functions I and K of order 0 or 1, from their integrals."""
    x = np.asarray(x, dtype=float)[..., None]
    if kind == "I":  # the trapezoidal rule converges exponentially on a full period
        angle = np.linspace(0.0, 2 * math.pi, 200, endpoint=False)
        return np.mean(np.exp(x * np.cos(angle)) * np.cos(order * angle), axis=-1)
    t, step = np.linspace(0.0, 12.0, 6001, retstep=True)
    values = np.exp(-x * np.cosh(t)) * np.cosh(order * t)
    return step * (values.sum(axis=-1) - 0.5 * values[..., 0])


def exact_tube(case: Case = TUBE) -> dict[str, float]:
    """Give the tube in closed form: variation of parameters on the modified Bessel equation."""
    inner, outer = case.needle * MM, case.radius * MM
    resistance = math.log(outer / inner) / (2 * math.pi * case.sigma * TUBE_LENGTH * MM)
    density = case.voltage * case.sigma / math.log(outer / inner)  # j r, A/m
    source = density**2 / (case.sigma * case.conductivity)  # the heat is k source / r^2
    m = math.sqrt(case.perfusion * case.blood / case.conductivity)
    nodes, weights = np.polynomial.legendre.leggauss(400)

    def integral(kind: str, r: float) -> float:
        half = 0.5 * math.log(r / inner)  # in ln r, where dr / r is the measure
        s = inner * np.exp(half * (nodes + 1.0))
        return float(half * np.sum(weights * bessel(0, m * s, kind)))

    ratio = float(bessel(1, m * inner, "I") / bessel(1, m * inner, "K"))  # no heat into the needle
    i_out, k_out = float(bessel(0, m * outer, "I")), float(bessel(0, m * outer, "K"))
    first = (i_out * integral("K", outer) - k_out * integral("I", outer)) / (i_out + ratio * k_out)

    def rise(r: float) -> float:
        i, k = float(bessel(0, m * r, "I")), float(bessel(0, m * r, "K"))
        return source * (i * (first - integral("K", r)) + k * (ratio * first + integral("I", r)))

    return {
        "current": case.voltage / resistance,
        "power": case.voltage**2 / resistance,
        **{f"T_{name}": BODY + rise(r * MM) for name, r in TUBE_POINTS.items()},
    }


def kohlrausch(potential: Any, case: Case = ISOTHERMAL) -> Any:
    """Temperature (K) where the potential is ``potential``, between electrodes at 37 degC."""
    potential = np.asarray(potential, dtype=float)
    exponent = potential * (case.voltage - potential) / 2 * case.sigma * case.slope
    return BODY + np.expm1(exponent / case.conductivity) / case.slope


def exact_uniform(case: Case = UNIFORM, steps: int = 40_000) -> dict[str, float]:
    """Runge-Kutta of order 4 for the temperature and the damage of evenly heated tissue."""
    capacity = case.density * case.heat_capacity

    def slope(state: tuple[float, float]) -> tuple[float, float]:
        rise, damage = state
        exchange = case.perfusion * case.blood * math.exp(-damage) * rise
        rate = math.exp(
            math.log(case.frequency_factor) - case.activation / GAS / (case.start + rise)
        )
        return (case.metabolic - exchange) / capacity, rate

    state, dt = (0.0, 0.0), case.end / steps
    for _ in range(steps):
        a = slope(state)
        b = slope((state[0] + dt / 2 * a[0], state[1] + dt / 2 * a[1]))
        c = slope((state[0] + dt / 2 * b[0], state[1] + dt / 2 * b[1]))
        d = slope((state[0] + dt * c[0], state[1] + dt * c[1]))
        state = (
            state[0] + dt / 6 * (a[0] + 2 * b[0] + 2 * c[0] + d[0]),
            state[1] + dt / 6 * (a[1] + 2 * b[1] + 2 * c[1] + d[1]),
        )
    return {"T": case.start + state[0], "D": state[1]}


def exact_held(case: Case = HELD) -> dict[str, float]:
    """Damage at a constant temperature."""
    return {"D": case.frequency_factor * math.exp(-case.activation / GAS / case.start) * case.end}


def tube_mesh(case: Case, max_size: float) -> Any:
    """Mesh of a tube of tissue around a needle that is bare all along (mm)."""
    from netgen.occ import MoveTo, OCCGeometry
    from ngsolve import Mesh

    tube = MoveTo(case.needle, 0).Rectangle(case.radius - case.needle, TUBE_LENGTH).Face()
    for edge in tube.edges:
        r = edge.center.x
        near, far = r < case.needle + 1e-9, r > case.radius - 1e-9
        edge.name = "tip" if near else "far" if far else "ends"
        if near:
            edge.maxh = case.needle
    return Mesh(OCCGeometry(tube, dim=2).GenerateMesh(maxh=max_size))


def solve_tube(order: int = 8) -> dict[str, float]:
    """Solve the infinite needle, stationary."""
    problem = Ablation(tube_mesh(TUBE, 8.0), order, TUBE)
    problem.storage.Set(0.0)
    problem.damage.vec[:] = 0.0
    problem.newton()
    middle = [TUBE_LENGTH / 2]
    return {
        "current": problem.current(),
        "power": problem.joule(),
        **{
            f"T_{name}": BODY + float(problem.sample(problem.rise, [r], middle)[0])
            for name, r in TUBE_POINTS.items()
        },
    }


def solve_isothermal(order: int = 6) -> dict[str, float]:
    """Solve the needle of the example between electrodes at one temperature, stationary."""
    problem = Ablation(reference.needle_mesh(6, 2.0), order, ISOTHERMAL, fixed="tip|far")
    problem.storage.Set(0.0)
    problem.newton()
    r, z = np.meshgrid(np.linspace(0.8, 19.9, 80), np.linspace(0.1, 39.9, 160))
    temperature = BODY + problem.sample(problem.rise, r, z)
    expected = kohlrausch(problem.sample(problem.voltage, r, z))
    return {
        "largest_error": float(np.abs(temperature - expected).max()),
        "T_max": float(temperature.max()),
    }


def solve_even(case: Case, steps: int) -> dict[str, float]:
    """Tissue at an even temperature: no electrode and no face held at a temperature."""
    problem = Ablation(tube_mesh(case, 8.0), 2, case, fixed="")
    for _ in range(steps):
        problem.march(case.end / steps)
    middle = [case.radius / 2], [TUBE_LENGTH / 2]
    return {
        "T": case.start + float(problem.sample(problem.rise, *middle)[0]),
        "D": math.exp(float(problem.sample(problem.log_damage(), *middle)[0])),
    }


def main() -> None:
    """Solve every case and write ``results_exact.json``."""
    cases: dict[str, tuple[dict[str, float], dict[str, Callable[[], dict[str, float]]]]] = {
        "tube": (exact_tube(), {"order 8": solve_tube}),
        "isothermal": (
            {"largest_error": 0.0, "T_max": float(kohlrausch(ISOTHERMAL.voltage / 2))},
            {"order 6": solve_isothermal},
        ),
        "uniform": (
            exact_uniform(),
            {f"{n} steps": lambda n=n: solve_even(UNIFORM, n) for n in (60, 120, 240)},
        ),
        "held": (exact_held(), {"60 steps": lambda: solve_even(HELD, 60)}),
    }
    data: dict[str, Any] = {"code": "NGSolve", "versions": tools.versions(tools.NGSOLVE_STACK)}
    data["cases"] = {
        name: {"exact": exact, "ngsolve": {label: run() for label, run in runs.items()}}
        for name, (exact, runs) in cases.items()
    }
    for name, case in data["cases"].items():
        print(name, case, flush=True)
    tools.write_json(Path(__file__).resolve().parent / "results_exact.json", data)


if __name__ == "__main__":
    main()
