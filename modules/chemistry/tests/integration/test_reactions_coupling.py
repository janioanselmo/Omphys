"""The coupling ``reactions`` against the same reactions written as sources (ADR 0064).

The sources are those of the model fragment, verified against Cantera's reactor and by
manufactured solutions; the coupling must give the same solution and report what each reaction
did. The mechanism is ``data/liquid.yaml``: three reactions among E, P and Q.

- **Ball** (axisymmetric, transient): three shells, the temperature in all of them and the species
  in the two inner ones, so the reactions act in part of the regions and the fields live on
  different meshes. Both strategies. The rate of each reaction and the heat, per region, must be
  the integrals of the expressions, and close the balances of each species, each element and the
  heat at every step.
- **Contact** (interval): the temperature jumps across a contact resistance between two regions
  that react.
- **Catalyst** (interval): a species that no reaction changes, a temperature given as an
  expression, and a second step that solves one species with the others held.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys_chemistry.domain import (
    Arrhenius,
    Mechanism,
    Reaction,
    Species,
    Variables,
    read_reactions,
)
from omphys_chemistry.domain.rates import heat_source, reaction_rate

pytestmark = pytest.mark.integration

FILE = Path(__file__).parents[1] / "data" / "liquid_reactions.yml"
LIQUID = read_reactions(yaml.safe_load(FILE.read_text(encoding="utf-8"))).mechanism
FIELDS = Variables((("E", "c_e"), ("P", "c_p"), ("Q", "c_q")))
CARBON = {"c_e": 1, "c_p": 1, "c_q": 2}
START = {
    "c_e": "40[mol/m^3]*(1 + 0.5*{s})",
    "c_p": "5[mol/m^3]*(1 - 0.5*{s})",
    "c_q": "0[mol/m^3]",
    "temperature": "345[K] + 5[K]*{s}",
}
STORAGE = 2e4  # J/(m^3 K), small so that the heat matters
WAYS = ("sources", "coupling")


def _medium(regions: list[str]) -> dict[str, Any]:
    return {
        "medium": {
            "regions": regions,
            "properties": {
                "diffusivity": "1e-8 m^2/s",
                "thermal_conductivity": "0.01 W/(m*K)",
                "density": "1000 kg/m^3",
                "heat_capacity": f"{STORAGE / 1000} J/(kg*K)",
            },
        }
    }


def _step(strategy: str, end: float, step: float) -> dict[str, Any]:
    """Tight enough for both ways to reach the same discrete solution."""
    tight: dict[str, Any] = {
        "type": "transient",
        "span": {"end": f"{end} s", "step": f"{step} s"},
        "coupling_strategy": strategy,
        "solver": {"relative_tolerance": 1e-11},
    }
    if strategy == "segregated":
        tight["coupling"] = {"tolerance": 1e-11, "max_iterations": 100}
    return tight


def _complete(physics: dict[str, Any], shape: str, regions: list[str]) -> None:
    """Initial values and regions; the heat, which applies everywhere, reacts only in them."""
    for label, block in physics.items():
        field = block.get("field", "temperature")
        block["initial"] = {field: {"expression": START[field].format(s=shape)}}
        block["discretization"] = {"degree": 1, "quadrature_degree": 4}
        if label != "heat":
            block["regions"] = regions
        else:
            for source in block["sources"]:
                source["regions"] = regions


def _ball(name: str, regions: list[str], **rest: Any) -> dict[str, Any]:
    """A closed ball of 2 mm: two shells called ``regions`` and one around them."""
    return {
        "schema_version": 1,
        "name": name,
        "geometry": {
            "space": "2d_axisymmetric",
            "regions": [*regions, "shell"],
            "boundaries": ["skin"],
            "source": {
                "primitive": "disk",
                "layers": {
                    **dict(zip(regions, ("0.8 mm", "0.6 mm"), strict=True)),
                    "shell": "0.6 mm",
                },
                "sides": {"skin": "outer"},
            },
        },
        "mesh": {"max_size": "0.2 mm"},
        "materials": _medium([*regions, "shell"]),
        "probes": {"p": {"point": ["0.3 mm", "0.2 mm"]}},
        **rest,
    }


def _same(found: dict[str, dict[str, list[float]]], what: str) -> None:
    worst = {
        field: max(
            abs(a - b) / abs(b) for a, b in zip(values, found["sources"][field], strict=True)
        )
        for field, values in found["coupling"].items()
    }
    print(f"{what}: largest relative difference from the sources {worst}")
    assert set(worst) == set(found["sources"])
    assert all(value < 1e-9 for value in worst.values())


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
def test_same_solution_and_balances_in_a_ball(
    strategy: str,
    solve: Callable[..., Any],
    physics_of: Callable[..., dict[str, Any]],
    coupling_of: Callable[..., Any],
) -> None:
    coupled = coupling_of(LIQUID, FIELDS, heat=True)
    ways = {"sources": physics_of(LIQUID, FIELDS, heat=True), "coupling": coupled.physics}
    regions, end, step = ["core", "middle"], 2.0, 0.5
    texts = {
        f"r{n}": reaction_rate(LIQUID, reaction, FIELDS)
        for n, reaction in enumerate(LIQUID.reactions, start=1)
    }
    texts["q"] = heat_source(LIQUID, FIELDS).text
    integrals = {
        **{n: {"expression": t, "physics": "c_e", "regions": regions} for n, t in texts.items()},
        **{f"n_{f}": {"expression": f, "physics": f} for f in CARBON},
        "warm": {"expression": "temperature - 300[K]", "physics": "heat"},
    }
    probes, results = {}, {}
    for way, physics in ways.items():
        _complete(physics, "cos(pi*r/2[mm])*cos(pi*z/2[mm])", regions)
        found = solve(
            _ball(
                f"ball_{way}_{strategy}",
                regions,
                physics=physics,
                studies={"main": {"steps": [_step(strategy, end, step)]}},
                output={"formats": [], "region_integrals": integrals},
                **({"couplings": coupled.couplings} if way == "coupling" else {}),
            ),
            coupled.file,
        )
        probes[way], results[way] = found.probes, found.result
    _same(probes, f"ball {strategy}")

    result = results["coupling"]
    [entry] = result.info["coupling"]
    assert {q["coupling"] for q in entry["quantities"]} == {"kinetics"}
    reported = {(q["name"], q["region"]): q["value"] for q in entry["quantities"]}
    integrated = {(q.name, q.region): q.value for q in result.region_quantities}
    names = {f"reaction_rate_{n}": f"r{n}" for n in (1, 2, 3)} | {"reaction_heat": "q"}
    assert {name for name, _ in reported} == set(names)
    worst = 0.0
    for (name, region), value in reported.items():
        assert region in {"core", "middle", None}
        exact = integrated[names[name], region]
        worst = max(worst, abs(value / exact - 1))
    print(f"ball {strategy}: rates per region within {worst:.1e} of the integrals: {reported}")
    assert worst < 1e-10
    described = {q["name"]: (q.get("description"), q["unit"]) for q in entry["quantities"]}
    assert described["reaction_rate_2"] == ("E + P <=> Q", "mol/s")
    assert described["reaction_heat"] == (None, "W")

    # Balances of the whole run: backward Euler adds dt times the rate at the end of each step.
    series = entry["quantity_series"]
    assert series["times_s"][-1] == pytest.approx(end)
    totals = {s["name"]: s["values"] for s in series["series"] if s["region"] is None}
    made = {name: step * sum(values[-round(end / step) :]) for name, values in totals.items()}
    amounts = _amounts(solve, coupled, regions, integrals, strategy)
    extents = [made[f"reaction_rate_{n}"] for n in (1, 2, 3)]
    changes = {f: integrated[f"n_{f}", None] - amounts[f"n_{f}"] for f in CARBON}
    expected = dict.fromkeys(CARBON, 0.0)
    for reaction, extent in zip(LIQUID.reactions, extents, strict=True):
        for species, nu in reaction.net.items():
            expected[dict(FIELDS.concentrations)[species]] += nu * extent
    carbon = sum(CARBON[f] * amounts[f"n_{f}"] for f in CARBON)
    errors = {f: (changes[f] - expected[f]) / carbon for f in CARBON}
    lost = sum(CARBON[f] * changes[f] for f in CARBON) / carbon
    stored = STORAGE * (integrated["warm", None] - amounts["warm"])
    heat = stored / made["reaction_heat"] - 1
    print(f"ball {strategy}: species {errors}, carbon {lost:.1e}, heat {heat:.1e}")
    assert max(abs(changes[f]) for f in CARBON) > 0.05 * carbon  # the reactions did go on
    assert all(abs(e) < 1e-10 for e in errors.values())
    assert abs(lost) < 1e-10
    assert abs(heat) < 1e-9


def _amounts(
    solve: Callable[..., Any],
    coupled: Any,
    regions: list[str],
    integrals: dict[str, Any],
    strategy: str,
) -> dict[str, float]:
    """Totals of the discrete start: a step so short that nothing happens in it."""
    model = _ball(
        f"start_{strategy}",
        regions,
        physics=copy.deepcopy(coupled.physics),
        studies={"main": {"steps": [_step(strategy, 1e-14, 1e-14)]}},
        output={
            "formats": [],
            "region_integrals": {n: i for n, i in integrals.items() if n[0] in "nw"},
        },
    )
    result = solve(model).result
    return {q.name: q.value for q in result.region_quantities if q.region is None}


def _line(name: str, layers: dict[str, str], **rest: Any) -> dict[str, Any]:
    pair = list(layers)
    return {
        "schema_version": 1,
        "name": name,
        "geometry": {
            "space": "1d",
            "regions": pair,
            "boundaries": ["left", "right"],
            "interfaces": {"joint": {"between": pair}},
            "source": {
                "primitive": "interval",
                "layers": layers,
                "sides": {"left": "xmin", "right": "xmax"},
            },
        },
        "mesh": {"max_size": "0.05 mm"},
        "materials": _medium(pair),
        "output": {"formats": []},
        "probes": {"p": {"line": {"from": ["0.1 mm"], "to": ["0.9 mm"], "points": 5}}},
        **rest,
    }


def test_a_temperature_that_jumps_across_a_contact(
    solve: Callable[..., Any],
    physics_of: Callable[..., dict[str, Any]],
    coupling_of: Callable[..., Any],
) -> None:
    coupled = coupling_of(LIQUID, FIELDS, heat=True)
    ways = {"sources": physics_of(LIQUID, FIELDS, heat=True), "coupling": coupled.physics}
    layers = {"a": "0.4 mm", "b": "0.6 mm"}
    probes = {}
    for way, physics in ways.items():
        _complete(physics, "cos(pi*x/1[mm])", ["a", "b"])
        physics["heat"]["boundary_conditions"] = [
            {"type": "temperature", "boundaries": "left", "temperature": "360 K"},
            {"type": "temperature", "boundaries": "right", "temperature": "330 K"},
            {
                "type": "thermal_contact",
                "boundaries": "joint",
                "contact_resistance": "0.05 m^2*K/W",
            },
        ]
        more = {"couplings": coupled.couplings} if way == "coupling" else {}
        study = {"main": {"steps": [_step("segregated", 2.0, 0.5)]}}
        found = solve(
            _line(f"contact_{way}", layers, physics=physics, studies=study, **more), coupled.file
        )
        probes[way] = found.probes
    _same(probes, "contact")
    before, after = probes["coupling"]["temperature"][1:3]
    assert abs(after - before) > 1  # K, across the joint


CATALYSED = Mechanism(
    (
        Species("E", (("C", 1.0),)),
        Species("P", (("C", 1.0),)),
        Species("K", (("Pt", 1.0),)),
    ),
    (
        Reaction(
            "E + K => P + K",
            (("E", 1.0), ("K", 1.0)),
            (("P", 1.0), ("K", 1.0)),
            Arrhenius(1e6, 0.0, 5e4),
        ),
        Reaction("P => E", (("P", 1.0),), (("E", 1.0),), Arrhenius(1e5, 0.0, 4e4)),
    ),
)


def test_a_catalyst_a_given_temperature_and_a_held_species(
    solve: Callable[..., Any],
    physics_of: Callable[..., dict[str, Any]],
    coupling_of: Callable[..., Any],
) -> None:
    variables = Variables((("E", "c_e"), ("P", "c_p"), ("K", "c_k")))
    warm = "330[K] + 40[K]*x/1[mm]"
    coupled = coupling_of(CATALYSED, variables)
    coupled.couplings["kinetics"]["temperature"] = {"expression": warm}
    written = physics_of(CATALYSED, variables)
    for label in ("c_e", "c_p"):
        rate = written[label]["sources"][0]["production_rate"]
        rate["expression"] = rate["expression"].replace("temperature", f"({warm})")
    written["c_k"] = {"type": "species_transport", "field": "c_k"}
    probes = {}
    for way, physics in (("sources", written), ("coupling", coupled.physics)):
        for label, start in {"c_e": 40, "c_p": 5, "c_k": 2}.items():
            shape = f"{start}[mol/m^3]*(1 + 0.5*cos(pi*x/1[mm]))"
            physics[label]["initial"] = {label: {"expression": shape}}
            physics[label]["discretization"] = {"degree": 1, "quadrature_degree": 4}
        steps = [
            _step("monolithic", 1.0, 0.25),
            {**_step("monolithic", 1.0, 0.25), "physics": ["c_e"]},
        ]
        found = solve(
            _line(
                f"catalyst_{way}",
                {"a": "0.4 mm", "b": "0.6 mm"},
                physics=physics,
                studies={"main": {"steps": steps}},
                **({"couplings": coupled.couplings} if way == "coupling" else {}),
            ),
            coupled.file,
        )
        probes[way] = found.probes
    _same(probes, "catalyst")
