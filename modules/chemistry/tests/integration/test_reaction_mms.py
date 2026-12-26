"""Manufactured solutions for a reaction and its heat (ADR 0064, verification 3).

A reversible reaction ``2 A <=> B``, with a rate constant of Arrhenius and an equilibrium
constant that depends on the temperature, couples two concentrations and the temperature. The
reactions enter in both ways, as the sources that the command writes and through the coupling
``reactions``; the forcing that makes the chosen fields exact is written
by hand from the law of mass action and van 't Hoff's integrated equation, so a wrong rate would
not cancel. Every case of the coupling runs with both strategies; the sources, whose solution
``test_reactions_coupling.py`` compares with the coupling's, with ``monolithic`` only.

- Space (unit square, stationary): products of sines on a constant; the error is the L2 norm,
  integrated by the run itself. P1 -> 2, P2 -> 3.
- Time (interval, P2): fields of the second degree in x, so the elements add no error and what
  is left is that of the time scheme. Backward Euler -> 1, Crank-Nicolson -> 2.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import pytest

from omphys_chemistry.domain import (
    GAS_CONSTANT,
    Arrhenius,
    Mechanism,
    NasaPolynomial,
    Reaction,
    Species,
    Variables,
)

pytestmark = pytest.mark.integration

WAYS = [("coupling", "segregated"), ("coupling", "monolithic"), ("sources", "monolithic")]
FIELDS = ("c_a", "c_b", "temperature")

# Thermodynamic data at T0 (J/mol, J/(mol K)) and constants of the rate.
T0, P0 = 298.15, 1e5
H_A, S_A, CP_A = 0.0, 100.0, 30.0
H_B, S_B, CP_B = -3e4, 126.0, 45.0
FACTOR, ENERGY = 20.0, 2e4  # m^3/(mol s), J/mol

# Diffusivities, m^2/s; conductivity, W/(m K); heat capacity per volume, J/(m^3 K).
D_A, D_B, CONDUCTIVITY, STORAGE = 1.0, 0.5, 5e3, 5e3

# Value of each field where it is uniform, and size of the part that varies.
BASE = {"c_a": 10.0, "c_b": 5.0, "temperature": 400.0}
PART = {"c_a": 4.0, "c_b": -2.0, "temperature": 40.0}
UNIT = {"c_a": "mol/m^3", "c_b": "mol/m^3", "temperature": "K"}
SOURCE = {"c_a": "mol/(m^3*s)", "c_b": "mol/(m^3*s)", "temperature": "W/m^3"}
RATE = 1.5  # 1/s, of the oscillation in time
END = 0.8  # s


def _thermo(enthalpy: float, entropy: float, heat_capacity: float) -> NasaPolynomial:
    return NasaPolynomial.constant_heat_capacity(
        T0, enthalpy, entropy, heat_capacity, (200.0, 2000.0), P0
    )


MECHANISM = Mechanism(
    (
        Species("A", (("X", 1.0),), _thermo(H_A, S_A, CP_A)),
        Species("B", (("X", 2.0),), _thermo(H_B, S_B, CP_B)),
    ),
    (
        Reaction(
            "2 A <=> B",
            (("A", 2.0),),
            (("B", 1.0),),
            Arrhenius(FACTOR, 0.0, ENERGY),
            reversible=True,
        ),
    ),
)
VARIABLES = Variables((("A", "c_a"), ("B", "c_b")))

DH0, DS0, DCP = H_B - 2 * H_A, S_B - 2 * S_A, CP_B - 2 * CP_A


def _forcing(shape: str, laplacian: str, time: str, time_slope: str) -> dict[str, str]:
    """Sources, as pure numbers in SI, that make ``base + part * shape * time`` exact."""
    a, b, t = (f"({BASE[f]!r} + ({PART[f]!r})*({shape})*({time}))" for f in FIELDS)
    enthalpy = f"({DH0!r} + ({DCP!r})*({t} - {T0}))"
    entropy = f"({DS0!r} + ({DCP!r})*log({t}/{T0}))"
    rt = f"({GAS_CONSTANT!r}*{t})"
    # Equilibrium constant in concentrations, m^3/mol: b / a^2 at equilibrium.
    constant = f"(exp(-({enthalpy} - {t}*{entropy})/{rt})*{rt}/{P0})"
    rate = f"({FACTOR}*exp(-{ENERGY}/{rt})*({a}^2 - {b}/{constant}))"
    made = {"c_a": f"-2*{rate}", "c_b": rate, "temperature": f"-({enthalpy})*{rate}"}
    storage = {"c_a": 1.0, "c_b": 1.0, "temperature": STORAGE}
    transport = {"c_a": D_A, "c_b": D_B, "temperature": CONDUCTIVITY}
    return {
        f: f"({storage[f] * PART[f]!r})*({shape})*({time_slope})"
        f" - ({transport[f] * PART[f]!r})*({laplacian})*({time}) - ({made[f]})"
        for f in FIELDS
    }


def _model(
    name: str,
    physics: dict[str, Any],
    exact: dict[str, str],
    forcing: dict[str, str],
    degree: int,
    walls: str,
) -> dict[str, Any]:
    """The reactions with the forcing, the exact values on the walls and the data."""
    for block in physics.values():
        field = block.get("field", "temperature")
        kind, parameter = (
            ("heat_source", "power_density")
            if field == "temperature"
            else ("species_source", "production_rate")
        )
        made = f"({forcing[field]})*1[{SOURCE[field]}]"
        if block["sources"]:  # one source of each kind per physics: added to the reactions
            [reactions] = block["sources"]
            assert reactions["type"] == kind
            made = f"{reactions[parameter]['expression']} + {made}"
        block["sources"] = [{"type": kind, parameter: {"expression": made}}]
        # The degree estimated from exponentials of quotients is far above what the error needs.
        block["discretization"] = {"degree": degree, "quadrature_degree": 8}
        value = {"expression": f"({exact[field]})*1[{UNIT[field]}]"}
        condition = "temperature" if field == "temperature" else "concentration"
        block["boundary_conditions"] = [{"type": condition, "boundaries": walls, condition: value}]
    physics["c_b"]["sources"].append({"type": "diffusion", "diffusivity": f"{D_B} m^2/s"})
    return {
        "schema_version": 1,
        "name": name,
        "materials": {
            "medium": {
                "regions": "body",
                "properties": {
                    "diffusivity": f"{D_A} m^2/s",
                    "thermal_conductivity": f"{CONDUCTIVITY} W/(m*K)",
                    "density": "1000 kg/m^3",
                    "heat_capacity": f"{STORAGE / 1000} J/(kg*K)",
                },
            }
        },
        "physics": physics,
    }


def _written(
    way: str, physics_of: Callable[..., dict[str, Any]], coupling_of: Callable[..., Any]
) -> tuple[dict[str, Any], dict[str, Any], str]:
    """The physics, what else the model has and the text of the reaction file."""
    if way == "sources":
        return physics_of(MECHANISM, VARIABLES, heat=True), {}, ""
    coupled = coupling_of(MECHANISM, VARIABLES, heat=True)
    return coupled.physics, {"couplings": coupled.couplings}, coupled.file


def _coupled(strategy: str) -> dict[str, Any]:
    """Settings tight enough for both strategies to give the same discrete solution."""
    return {
        "coupling_strategy": strategy,
        "solver": {"relative_tolerance": 1e-9},
        **(
            {"coupling": {"tolerance": 1e-10, "max_iterations": 100}}
            if strategy == "segregated"
            else {}
        ),
    }


def _rates(steps: list[float], errors: list[dict[str, float]]) -> dict[str, float]:
    """Order between the two finest runs."""
    ratio = math.log(steps[-2] / steps[-1])
    return {f: math.log(errors[-2][f] / errors[-1][f]) / ratio for f in FIELDS}


@pytest.mark.parametrize(("way", "strategy"), WAYS)
@pytest.mark.parametrize(("degree", "divisions"), [(1, (8, 16, 32)), (2, (4, 8, 16))])
def test_convergence_in_space(
    way: str,
    strategy: str,
    degree: int,
    divisions: tuple[int, ...],
    solve: Callable[..., Any],
    physics_of: Callable[..., dict[str, Any]],
    coupling_of: Callable[..., Any],
) -> None:
    shape = "sin(pi*x/1[m])*sin(pi*y/1[m])"
    forcing = _forcing(shape, f"-2*pi^2*{shape}", "1", "0")
    exact = {f: f"{BASE[f]!r}" for f in FIELDS}
    errors = []
    for n in divisions:
        physics, more, file = _written(way, physics_of, coupling_of)
        model = _model(
            f"space_{way}_{strategy}_p{degree}_{n}",
            physics,
            exact,
            forcing,
            degree,
            "walls",
        )
        model |= {
            **more,
            "geometry": {
                "space": "2d",
                "regions": ["body"],
                "boundaries": ["walls"],
                "source": {
                    "primitive": "rectangle",
                    "size": ["1 m", "1 m"],
                    "sides": {"walls": ["xmin", "xmax", "ymin", "ymax"]},
                },
            },
            "mesh": {"max_size": f"{1 / n} m"},
            "studies": {"main": {"steps": [{"type": "stationary", **_coupled(strategy)}]}},
            "output": {
                "formats": [],
                "region_integrals": {
                    f"error_{f}": {
                        "expression": f"({f}/1[{UNIT[f]}] - {BASE[f]!r}"
                        f" - ({PART[f]!r})*{shape})^2",
                        "physics": "heat" if f == "temperature" else f,
                    }
                    for f in FIELDS
                },
            },
        }
        integrals = {
            q.name: q.value
            for q in solve(model, file).result.region_quantities
            if q.region is None
        }
        errors.append({f: math.sqrt(integrals[f"error_{f}"]) for f in FIELDS})
    rates = _rates([1 / n for n in divisions], errors)
    print(f"MMS space {way} {strategy} P{degree}: rates {rates}, errors {errors}")
    assert all(rate == pytest.approx(degree + 1, abs=0.3) for rate in rates.values())


@pytest.mark.parametrize(("way", "strategy"), WAYS)
@pytest.mark.parametrize(("scheme", "order"), [("backward_euler", 1), ("crank_nicolson", 2)])
def test_convergence_in_time(
    way: str,
    strategy: str,
    scheme: str,
    order: int,
    solve: Callable[..., Any],
    physics_of: Callable[..., dict[str, Any]],
    coupling_of: Callable[..., Any],
) -> None:
    shape = "4*x/1[m]*(1 - x/1[m])"
    time, slope = f"cos({RATE}*t/1[s])", f"(-{RATE})*sin({RATE}*t/1[s])"
    forcing = _forcing(shape, "-8", time, slope)
    exact = {f: f"{BASE[f]!r}" for f in FIELDS}
    points = [0.13, 0.38, 0.5, 0.71]
    steps, errors = [0.1, 0.05, 0.025], []
    for step in steps:
        physics, more, file = _written(way, physics_of, coupling_of)
        model = _model(
            f"time_{way}_{strategy}_{scheme}_{round(1 / step)}",
            physics,
            exact,
            forcing,
            2,
            "ends",
        )
        for block in model["physics"].values():
            field = block.get("field", "temperature")
            start = f"({BASE[field]!r} + ({PART[field]!r})*{shape})*1[{UNIT[field]}]"
            block["initial"] = {field: {"expression": start}}
        model |= {
            **more,
            "geometry": {
                "space": "1d",
                "regions": ["body"],
                "boundaries": ["ends"],
                "source": {
                    "primitive": "interval",
                    "size": ["1 m"],
                    "sides": {"ends": ["xmin", "xmax"]},
                },
            },
            "mesh": {"max_size": "0.1 m"},
            "studies": {
                "main": {
                    "steps": [
                        {
                            "type": "transient",
                            "scheme": scheme,
                            "span": {"end": f"{END} s", "step": f"{step} s"},
                            **_coupled(strategy),
                        }
                    ]
                }
            },
            "probes": {f"p{i}": {"point": [f"{x} m"]} for i, x in enumerate(points)},
        }
        found = solve(model, file).probes
        size = math.cos(RATE * END)
        errors.append(
            {
                f: max(
                    abs(value - BASE[f] - PART[f] * 4 * x * (1 - x) * size)
                    for value, x in zip(found[f], points, strict=True)
                )
                for f in FIELDS
            }
        )
    rates = _rates(steps, errors)
    print(f"MMS time {way} {strategy} {scheme}: rates {rates}, errors {errors}")
    assert all(rate == pytest.approx(order, abs=0.2) for rate in rates.values())
