"""A reversible reaction with diffusion, and what it must conserve (ADR 0064, verification 4).

**Slab.** ``A <=> B`` at a constant temperature in a slab of thickness L, with both
concentrations fixed at x = 0 and an impermeable face at x = L. With the net rate
``w = k (a - b/K)``, ``D_A a'' = w`` and ``D_B b'' = -w`` give ``w'' = m^2 w``,
``m^2 = k/D_A + k/(K D_B)``, so

    w = w0 cosh(m (L - x)) / cosh(m L),   a = a0 + (w - w0) / (m^2 D_A),
    b = b0 - (w - w0) / (m^2 D_B),        T = T0 + dH (w - w0) / (m^2 k_T),

and the flows through x = 0 follow from ``w0 tanh(m L) / m``.

**Closed box.** Three reactions among E, P and Q, one of them irreversible, with diffusion from
a non-uniform start and no flow through the walls. The amount of each element must not change,
and the heat stored must be minus the enthalpies of reaction times the extents, at every instant
and whatever the step.
"""

from __future__ import annotations

import csv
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

T0, P0 = 298.15, 1e5


def _thermo(enthalpy: float, entropy: float, heat_capacity: float = 0.0) -> NasaPolynomial:
    return NasaPolynomial.constant_heat_capacity(
        T0, enthalpy, entropy, heat_capacity, (200.0, 2000.0), P0
    )


def _line(size: float) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "geometry": {
            "space": "1d",
            "regions": ["slab"],
            "boundaries": ["surface", "centre"],
            "source": {
                "primitive": "interval",
                "size": ["1 mm"],
                "sides": {"surface": "xmin", "centre": "xmax"},
            },
        },
        "mesh": {"max_size": f"{size} mm"},
    }


# ---------------------------------------------------------------- slab

LENGTH, D_A, D_B = 1e-3, 1e-9, 4e-10  # m, m^2/s, m^2/s
A0, B0, CONDUCTIVITY, TEMPERATURE = 100.0, 10.0, 1e-3, 350.0  # mol/m^3, mol/m^3, W/(m K), K
FACTOR, ENERGY, DH, DS = 2e6, 6e4, -4e4, -110.0  # 1/s, J/mol, J/mol, J/(mol K)
PAIR = Mechanism(
    (
        Species("A", (("X", 1.0),), _thermo(0.0, 200.0, 50.0)),
        Species("B", (("X", 1.0),), _thermo(DH, 200.0 + DS, 50.0)),
    ),
    (
        Reaction(
            "A <=> B",
            (("A", 1.0),),
            (("B", 1.0),),
            Arrhenius(FACTOR, 0.0, ENERGY),
            reversible=True,
        ),
    ),
)


def test_reversible_reaction_in_a_slab(
    solve: Callable[[dict[str, Any]], Any], physics_of: Callable[..., dict[str, Any]]
) -> None:
    physics = physics_of(PAIR, Variables((("A", "c_a"), ("B", "c_b")), TEMPERATURE), heat=True)
    fixed = {"c_a": A0, "c_b": B0}
    for label, start in fixed.items():
        physics[label]["boundary_conditions"] = [
            {
                "type": "concentration",
                "boundaries": "surface",
                "concentration": f"{start} mol/m^3",
            }
        ]
    physics["c_b"]["sources"].append({"type": "diffusion", "diffusivity": f"{D_B} m^2/s"})
    physics["heat"]["boundary_conditions"] = [
        {"type": "temperature", "boundaries": "surface", "temperature": f"{TEMPERATURE} K"}
    ]
    for block in physics.values():
        block["discretization"] = {"degree": 2}
    depths = [0.0, 0.25, 0.5, 0.75, 1.0]
    found = solve(
        {
            "name": "slab",
            **_line(0.01),
            "materials": {
                "medium": {
                    "regions": "slab",
                    "properties": {
                        "diffusivity": f"{D_A} m^2/s",
                        "thermal_conductivity": f"{CONDUCTIVITY} W/(m*K)",
                    },
                }
            },
            "physics": physics,
            "studies": {
                "main": {
                    "coupling_strategy": "monolithic",
                    "steps": [
                        {"type": "stationary", "solver": {"relative_tolerance": 1e-11}},
                    ],
                }
            },
            "probes": {f"p{i}": {"point": [f"{x} mm"]} for i, x in enumerate(depths)},
        }
    )

    k = FACTOR * math.exp(-ENERGY / (GAS_CONSTANT * TEMPERATURE))
    equilibrium = math.exp(-(DH - TEMPERATURE * DS) / (GAS_CONSTANT * TEMPERATURE))
    m2 = k / D_A + k / (equilibrium * D_B)
    m, w0 = math.sqrt(m2), k * (A0 - B0 / equilibrium)
    change = [
        w0 * (math.cosh(m * (LENGTH - x * 1e-3)) / math.cosh(m * LENGTH) - 1) / m2 for x in depths
    ]
    exact = {
        "c_a": [A0 + d / D_A for d in change],
        "c_b": [B0 - d / D_B for d in change],
        "temperature": [TEMPERATURE + DH * d / CONDUCTIVITY for d in change],
    }
    uptake = w0 * math.tanh(m * LENGTH) / m  # mol/(m^2 s) of A into the slab
    flows = {
        (q.physics, q.name): q.value
        for q in found.result.boundary_quantities
        if q.boundary == "surface"
    }
    errors = {
        f: max(abs(v - e) for v, e in zip(found.probes[f], exact[f], strict=True)) for f in exact
    }
    print(f"slab: K {equilibrium:.4f}, m L {m * LENGTH:.3f}, errors {errors}, exact {exact}")
    print(f"slab: flows {flows}, uptake {uptake!r}, heat {-DH * uptake!r}")
    assert found.probes["c_a"] == pytest.approx(exact["c_a"], rel=1e-6)
    assert found.probes["c_b"] == pytest.approx(exact["c_b"], rel=1e-6)
    assert found.probes["temperature"] == pytest.approx(exact["temperature"], abs=1e-4)
    assert flows["c_a", "molar_flow"] == pytest.approx(-uptake, rel=1e-6)
    assert flows["c_b", "molar_flow"] == pytest.approx(uptake, rel=1e-6)
    assert flows["heat", "heat_flow"] == pytest.approx(-DH * uptake, rel=1e-6)


# ---------------------------------------------------------------- closed box

STORAGE = 2e6  # J/(m^3 K)
ENTHALPY = {"E": 0.0, "P": -3e4, "Q": -8e4}  # J/mol, constant
CARBON = {"E": 1.0, "P": 1.0, "Q": 2.0}
FIELD = {"E": "c_e", "P": "c_p", "Q": "c_q"}
NETWORK = Mechanism(
    (
        Species("E", (("C", 1.0),), _thermo(ENTHALPY["E"], 100.0)),
        Species("P", (("C", 1.0),), _thermo(ENTHALPY["P"], 20.0)),
        Species("Q", (("C", 2.0),), _thermo(ENTHALPY["Q"], 60.0)),
    ),
    (
        Reaction(
            "E <=> P",
            (("E", 1.0),),
            (("P", 1.0),),
            Arrhenius(1e6, 0.0, 5e4),
            reversible=True,
        ),
        Reaction(
            "E + P <=> Q",
            (("E", 1.0), ("P", 1.0)),
            (("Q", 1.0),),
            Arrhenius(1e-5, 1.2, 1.5e4),
            reversible=True,
        ),
        Reaction("2 P => Q", (("P", 2.0),), (("Q", 1.0),), Arrhenius(3e-5, 0.0, 0.0)),
    ),
)


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
def test_elements_and_heat_are_conserved_in_a_closed_box(
    strategy: str,
    solve: Callable[[dict[str, Any]], Any],
    physics_of: Callable[..., dict[str, Any]],
) -> None:
    from mpi4py import MPI

    physics = physics_of(NETWORK, Variables(tuple(FIELD.items())), heat=True)
    start = {
        "c_e": "500[mol/m^3]*(1 + 0.8*cos(pi*x/1[mm]))",
        "c_p": "100[mol/m^3]*(1 - 0.5*cos(pi*x/1[mm]))",
        "c_q": "0[mol/m^3]",
        "temperature": "320[K] + 10[K]*cos(pi*x/1[mm])",
    }
    for block in physics.values():
        field = block.get("field", "temperature")
        block["initial"] = {field: {"expression": start[field]}}
        block["discretization"] = {"degree": 1}
    integrals = {f: {"expression": f, "physics": f} for f in FIELD.values()}
    integrals["heat"] = {"expression": "temperature - 300[K]", "physics": "heat"}
    step: dict[str, Any] = {
        "type": "transient",
        "span": {"end": "400 s", "step": "20 s"},
        "coupling_strategy": strategy,
        "solver": {"relative_tolerance": 1e-10},
    }
    if strategy == "segregated":
        step["coupling"] = {"tolerance": 1e-10, "max_iterations": 100}
    found = solve(
        {
            "name": f"box_{strategy}",
            **_line(0.05),
            "materials": {
                "medium": {
                    "regions": "slab",
                    "properties": {
                        "diffusivity": "1e-9 m^2/s",
                        "thermal_conductivity": "0.5 W/(m*K)",
                        "density": "1000 kg/m^3",
                        "heat_capacity": f"{STORAGE / 1000} J/(kg*K)",
                    },
                }
            },
            "physics": physics,
            "studies": {"main": {"steps": [step]}},
            "output": {"formats": [], "region_integrals": integrals},
        }
    )
    series: dict[str, list[float]] = {name: [] for name in integrals}
    if MPI.COMM_WORLD.rank == 0:
        for file in sorted(found.folder.glob("*_regions.csv")):
            with file.open(encoding="utf-8", newline="") as stream:
                for row in csv.DictReader(stream):
                    if not row["region"]:
                        series[row["quantity"]].append(float(row["value"]))
    series = MPI.COMM_WORLD.bcast(series, root=0)
    assert {len(values) for values in series.values()} == {21}

    amounts = {s: series[f] for s, f in FIELD.items()}
    carbon = [sum(CARBON[s] * amounts[s][i] for s in FIELD) for i in range(21)]
    lost = max(abs(c - carbon[0]) for c in carbon) / carbon[0]
    stored = [STORAGE * (h - series["heat"][0]) for h in series["heat"]]
    released = [
        -sum(ENTHALPY[s] * (amounts[s][i] - amounts[s][0]) for s in FIELD) for i in range(21)
    ]
    unbalanced = max(abs(s - r) for s, r in zip(stored, released, strict=True)) / released[-1]
    print(
        f"closed box {strategy}: carbon {lost:.1e}, heat "
        f"{unbalanced:.1e}; amounts {[(s, a[0], a[-1]) for s, a in amounts.items()]}, "
        f"heat released {released[-1]:.4g} J/m^2, mean rise "
        f"{stored[-1] / STORAGE / LENGTH:.3f} K"
    )
    assert amounts["Q"][-1] > 0.05 * carbon[0]  # the reactions did go on
    assert lost < 1e-9
    assert unbalanced < 1e-9
