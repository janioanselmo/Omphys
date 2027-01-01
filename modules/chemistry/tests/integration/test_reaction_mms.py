"""Manufactured solutions for a reaction and its heat (ADR 0064, verification 3).

A reversible reaction ``2 A <=> B``, with a rate constant of Arrhenius and an equilibrium
constant that depends on the temperature, couples two concentrations and the temperature. The
reactions enter in both ways, as the sources that the command writes and through the coupling
``reactions``; the forcing that makes the chosen fields exact is written
by hand from the law of mass action and van 't Hoff's integrated equation, so a wrong rate would
not cancel. Every case of the coupling runs with both strategies; the sources, whose solution
``test_reactions_coupling.py`` compares with the coupling's, with ``monolithic`` only.

- Space (stationary): products of sines on a constant in the unit square and, for the coupling,
  the unit cube; a polynomial in r times a sine in z in a cylinder. The error is the L2 norm,
  integrated by the run itself. P1 -> 2, P2 -> 3.
- Time (interval, P2): fields of the second degree in x, so the elements add no error and what
  is left is that of the time scheme. Backward Euler -> 1, Crank-Nicolson -> 2. With adaptive
  steps (ADR 0023) the error follows the tolerance, to the power 1/2 and 2/3.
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
SPACES: dict[str, dict[str, Any]] = {
    "2d": {
        "primitive": "rectangle",
        "walls": ["xmin", "xmax", "ymin", "ymax"],
        "shape": "sin(pi*x/1[m])*sin(pi*y/1[m])",
        "laplacian": "-2*pi^2*sin(pi*x/1[m])*sin(pi*y/1[m])",
        "divisions": {1: (8, 16, 32), 2: (4, 8, 16)},
    },
    "3d": {
        "primitive": "box",
        "walls": ["xmin", "xmax", "ymin", "ymax", "zmin", "zmax"],
        "shape": "sin(pi*x/1[m])*sin(pi*y/1[m])*sin(pi*z/1[m])",
        "laplacian": "-3*pi^2*sin(pi*x/1[m])*sin(pi*y/1[m])*sin(pi*z/1[m])",
        "divisions": {1: (4, 8, 16), 2: (2, 4, 8)},
    },
    # (1 - r^2)^2 sin(pi z): zero on the walls, flat on the axis, which has no condition.
    "2d_axisymmetric": {
        "primitive": "rectangle",
        "walls": ["xmax", "ymin", "ymax"],
        "shape": "(1 - (r/1[m])^2)^2*sin(pi*z/1[m])",
        "laplacian": "(16*(r/1[m])^2 - 8 - pi^2*(1 - (r/1[m])^2)^2)*sin(pi*z/1[m])",
        "divisions": {1: (8, 16, 32), 2: (4, 8, 16)},
    },
}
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


@pytest.mark.parametrize(
    ("space", "way", "strategy"),
    [
        *(("2d", *way) for way in WAYS),
        *((space, *way) for space in ("3d", "2d_axisymmetric") for way in WAYS[:2]),
    ],
)
@pytest.mark.parametrize("degree", [1, 2])
def test_convergence_in_space(
    space: str,
    way: str,
    strategy: str,
    degree: int,
    solve: Callable[..., Any],
    physics_of: Callable[..., dict[str, Any]],
    coupling_of: Callable[..., Any],
) -> None:
    """Manufactured solution: the order of the elements, 0.3 off at most (measured 0.09)."""
    case = SPACES[space]
    shape, divisions = case["shape"], case["divisions"][degree]
    forcing = _forcing(shape, case["laplacian"], "1", "0")
    exact = {f: f"{BASE[f]!r}" for f in FIELDS}
    errors = []
    for n in divisions:
        physics, more, file = _written(way, physics_of, coupling_of)
        model = _model(
            f"space_{space}_{way}_{strategy}_p{degree}_{n}",
            physics,
            exact,
            forcing,
            degree,
            "walls",
        )
        model |= {
            **more,
            "geometry": {
                "space": space,
                "regions": ["body"],
                "boundaries": ["walls"],
                "source": {
                    "primitive": case["primitive"],
                    "size": ["1 m"] * (3 if space == "3d" else 2),
                    "sides": {"walls": case["walls"]},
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
    print(f"MMS space {space} {way} {strategy} P{degree}: rates {rates}, errors {errors}")
    assert all(rate == pytest.approx(degree + 1, abs=0.3) for rate in rates.values())


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
@pytest.mark.parametrize("rising", [False, True], ids=["stationary", "transient"])
def test_convergence_in_a_moving_medium(
    strategy: str,
    rising: bool,
    solve: Callable[..., Any],
    coupling_of: Callable[..., Any],
) -> None:
    """With streamline stabilisation: what reacts and its heat are in the residual it tests.

    Left out, the order is 2 with any degree. In the transient step the fields are linear in
    time, where backward Euler adds no error.
    """
    degree = 2
    case, speed = SPACES["2d"], 40.0  # m/s, along x: cell Péclet number from 0.9 to 3.5
    shape, slope = case["shape"], "pi*cos(pi*x/1[m])*sin(pi*y/1[m])"
    time, rise = ("(1 + 0.5*t/1[s])", "0.5") if rising else ("1", "0")
    storage = {"c_a": 1.0, "c_b": 1.0, "temperature": STORAGE}
    forcing = {
        f: f"{made} + ({speed * storage[f] * PART[f]!r})*({slope})*({time})"
        for f, made in _forcing(shape, case["laplacian"], time, rise).items()
    }
    exact = {f: f"{BASE[f]!r}" for f in FIELDS}
    step: dict[str, Any] = {"type": "stationary"}
    if rising:
        step = {
            "type": "transient",
            "scheme": "backward_euler",
            "span": {"end": "0.5 s", "step": "0.25 s"},
        }
    divisions, errors = (8, 16, 32), []
    for n in divisions:
        physics, more, file = _written("coupling", lambda *_, **__: {}, coupling_of)
        name = f"moving_{strategy}_{step['type']}_p{degree}_{n}"
        model = _model(name, physics, exact, forcing, degree, "walls")
        for block in model["physics"].values():
            field = block.get("field", "temperature")
            block["sources"].append(
                {
                    "type": "advection",
                    "velocity_x": f"{speed} m/s",
                    "streamline_stabilization": 1,
                }
            )
            start = f"({BASE[field]!r} + ({PART[field]!r})*{shape})*1[{UNIT[field]}]"
            block["initial"] = {field: {"expression": start}}
        model |= {
            **more,
            "geometry": {
                "space": "2d",
                "regions": ["body"],
                "boundaries": ["walls"],
                "source": {
                    "primitive": case["primitive"],
                    "size": ["1 m", "1 m"],
                    "sides": {"walls": case["walls"]},
                },
            },
            "mesh": {"max_size": f"{1 / n} m"},
            "studies": {"main": {"steps": [{**step, **_coupled(strategy)}]}},
            "output": {
                "formats": [],
                "region_integrals": {
                    f"error_{f}": {
                        "expression": f"({f}/1[{UNIT[f]}] - {BASE[f]!r}"
                        f" - ({PART[f]!r})*{shape}*{time})^2",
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
    print(f"MMS {name}: rates {rates}, errors {errors}")
    assert all(rate > degree + 0.75 for rate in rates.values())


def _error_in_time(
    name: str,
    strategy: str,
    written: tuple[dict[str, Any], dict[str, Any], str],
    step: dict[str, Any],
    solve: Callable[..., Any],
) -> tuple[dict[str, float], int]:
    """Largest error of each field at four points at the end, and the number of steps."""
    shape = "4*x/1[m]*(1 - x/1[m])"
    time, slope = f"cos({RATE}*t/1[s])", f"(-{RATE})*sin({RATE}*t/1[s])"
    points = [0.13, 0.38, 0.5, 0.71]
    physics, more, file = written
    exact = {f: f"{BASE[f]!r}" for f in FIELDS}
    model = _model(name, physics, exact, _forcing(shape, "-8", time, slope), 2, "ends")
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
        "studies": {"main": {"steps": [{"type": "transient", **step, **_coupled(strategy)}]}},
        "probes": {f"p{i}": {"point": [f"{x} m"]} for i, x in enumerate(points)},
    }
    solved = solve(model, file)
    size = math.cos(RATE * END)
    errors = {
        f: max(
            abs(value - BASE[f] - PART[f] * 4 * x * (1 - x) * size)
            for value, x in zip(solved.probes[f], points, strict=True)
        )
        for f in FIELDS
    }
    return errors, solved.result.info["time_steps"]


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
    steps, errors = [0.1, 0.05, 0.025], []
    for step in steps:
        name = f"time_{way}_{strategy}_{scheme}_{round(1 / step)}"
        span = {"scheme": scheme, "span": {"end": f"{END} s", "step": f"{step} s"}}
        written = _written(way, physics_of, coupling_of)
        errors.append(_error_in_time(name, strategy, written, span, solve)[0])
    rates = _rates(steps, errors)
    print(f"MMS time {way} {strategy} {scheme}: rates {rates}, errors {errors}")
    assert all(rate == pytest.approx(order, abs=0.2) for rate in rates.values())


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
@pytest.mark.parametrize(
    ("scheme", "tolerances", "order"),
    [("backward_euler", (1e-2, 1e-3, 1e-4), 1), ("crank_nicolson", (1e-5, 1e-6, 1e-7), 2)],
)
def test_the_error_follows_the_tolerance_of_adaptive_steps(
    strategy: str,
    scheme: str,
    tolerances: tuple[float, ...],
    order: int,
    solve: Callable[..., Any],
    physics_of: Callable[..., dict[str, Any]],
    coupling_of: Callable[..., Any],
) -> None:
    """Manufactured solution: a step of order p is ``~ tol^(1/(p + 1))``, ADR 0023."""
    errors, taken = [], []
    for tolerance in tolerances:
        name = f"adaptive_{strategy}_{scheme}_{tolerance:g}"
        step = {
            "scheme": scheme,
            "span": {"end": f"{END} s", "step": f"{END} s"},
            "adaptive": {"tolerance": tolerance},
        }
        written = _written("coupling", physics_of, coupling_of)
        error, count = _error_in_time(name, strategy, written, step, solve)
        errors.append(error)
        taken.append(count)
    rates = _rates(list(tolerances), errors)
    print(f"MMS adaptive {strategy} {scheme}: exponents {rates}, errors {errors}, steps {taken}")
    assert all(rate == pytest.approx(order / (order + 1), abs=0.1) for rate in rates.values())
    assert taken[0] < taken[1] < taken[2]
