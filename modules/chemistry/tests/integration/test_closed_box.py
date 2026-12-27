"""Kinetics in a closed box against Cantera's reactor (ADR 0064, verification 2).

An insulated region with uniform concentrations solves ``dc/dt = omega(c)``: the equation of
Cantera's ``IdealGasReactor`` at constant volume with the energy equation off. The reactions
are what the command writes, sources or a file for the coupling ``reactions``, and the
difference from the reactor must fall at the order of the time scheme: 1 for backward Euler, 2
for Crank-Nicolson.

- ``liquid``: three reactions among three species. The fragment, the reaction file and the
  reactor's result are in ``data``; ``test_closed_box_reference.py`` checks them wherever
  Cantera is installed.
- ``hydrogen``: the 23 elementary reactions of Cantera's ``h2o2.yaml`` among its 10 species, at
  1500 K. It needs Cantera next to the engine, and is skipped without it.
- ``gas``: rate constants of pressure and collision partners (ADR 0064, decision 5), one
  reaction of each law, at 1000 K and 1 atm, against the reactor at constant pressure. Stored
  files, as ``liquid``. The species are diluted to a mole fraction of 1e-6, where the fixed
  bath of the file is true to that part.
- ``published``: parts of mechanisms that come with Cantera, diluted in the same way: hydrogen and
  oxygen, with third bodies and falloff, and ammonia with nitrogen oxides, with P-log rates. They
  need Cantera next to the engine.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys_chemistry.domain import Conditions, Variables, field_name
from omphys_chemistry.infrastructure.cantera_reader import read_mechanism
from omphys_chemistry.infrastructure.fragment import model_fragment, reaction_file

pytestmark = pytest.mark.integration

DATA = Path(__file__).parents[1] / "data"
SCHEMES = [("backward_euler", 1), ("crank_nicolson", 2)]


def _model(
    name: str,
    physics: dict[str, Any],
    start: dict[str, float],
    scheme: str,
    end: float,
    steps: int,
) -> dict[str, Any]:
    """A box of two cells with every species, those that do not react included."""
    for label, value in start.items():
        block = physics.setdefault(label, {"type": "species_transport", "field": label})
        block["initial"] = {label: f"{value!r} mol/m^3"}
    return {
        "schema_version": 1,
        "name": name,
        "geometry": {
            "space": "1d",
            "regions": ["box"],
            "boundaries": ["ends"],
            "source": {
                "primitive": "interval",
                "size": ["1 mm"],
                "sides": {"ends": ["xmin", "xmax"]},
            },
        },
        "mesh": {"max_size": "0.5 mm"},
        "materials": {"medium": {"regions": "box", "properties": {"diffusivity": "1e-4 m^2/s"}}},
        "physics": physics,
        "studies": {
            "main": {
                "coupling_strategy": "monolithic",
                "steps": [
                    {
                        "type": "transient",
                        "scheme": scheme,
                        "span": {"end": f"{end!r} s", "step": f"{end / steps!r} s"},
                        "output_every": steps,
                        "solver": {"relative_tolerance": 1e-10},
                    }
                ],
            }
        },
        "probes": {"p0": {"point": ["0.4 mm"]}},
        "output": {"formats": []},
    }


def _check(
    name: str,
    order: int,
    divisions: tuple[int, ...],
    run: Callable[[int], dict[str, list[float]]],
    exact: dict[str, float],
) -> None:
    total = sum(exact.values())
    errors = []
    for steps in divisions:
        found = run(steps)
        errors.append(max(abs(found[f][0] - value) for f, value in exact.items()) / total)
    rates = [math.log(a / b) / math.log(2) for a, b in pairwise(errors)]
    print(f"closed box {name}: rates {rates}, errors relative to the total {errors}")
    assert rates[-1] == pytest.approx(order, abs=0.1)


@pytest.mark.parametrize("way", ["sources", "coupling"])
@pytest.mark.parametrize(("scheme", "order"), SCHEMES)
def test_liquid_against_the_reactor(
    scheme: str, order: int, way: str, solve: Callable[..., Any]
) -> None:
    fragment = (DATA / "liquid_fragment.yaml").read_text(encoding="utf-8")
    reactor = json.loads((DATA / "liquid_reactor.json").read_text(encoding="utf-8"))
    start = {field_name(s): c for s, c in reactor["initial_mol_m3"].items()}
    exact = {field_name(s): c for s, c in reactor["final_mol_m3"].items()}
    file = (DATA / "liquid_reactions.yml").read_text(encoding="utf-8")
    kinetics = {
        "type": "reactions",
        "file": "reactions.yml",
        "temperature": f"{reactor['temperature_K']} K",
        "physics": {"species": {s: field_name(s) for s in reactor["initial_mol_m3"]}},
    }

    def run(steps: int) -> dict[str, list[float]]:
        physics = yaml.safe_load(fragment)["physics"] if way == "sources" else {}
        name = f"liquid_{way}_{scheme}_{steps}"
        model = _model(name, physics, start, scheme, reactor["time_s"], steps)
        if way == "coupling":
            model["couplings"] = {"kinetics": kinetics}
        found: dict[str, list[float]] = solve(model, file).probes
        return found

    _check(f"liquid {way} {scheme}", order, (20, 40, 80), run, exact)


@pytest.mark.parametrize(("scheme", "order"), SCHEMES)
def test_rates_of_pressure_against_the_reactor(
    scheme: str, order: int, solve: Callable[..., Any]
) -> None:
    reactor = json.loads((DATA / "gas_reactor.json").read_text(encoding="utf-8"))
    file = (DATA / "gas_reactions.yml").read_text(encoding="utf-8")
    start = {field_name(s): c for s, c in reactor["initial_mol_m3"].items()}
    exact = {field_name(s): c for s, c in reactor["final_mol_m3"].items()}
    run = _coupled(f"gas_{scheme}", file, start, scheme, reactor["temperature_K"], solve)
    _check(
        f"gas {scheme}", order, (40, 80, 160), lambda steps: run(reactor["time_s"], steps), exact
    )


def _coupled(
    name: str,
    file: str,
    start: dict[str, float],
    scheme: str,
    temperature: float,
    solve: Callable[..., Any],
) -> Callable[[float, int], dict[str, list[float]]]:
    """Run the box with the reaction file: end (s) and steps to final values."""
    species = yaml.safe_load(file)["species"]

    def run(end: float, steps: int) -> dict[str, list[float]]:
        model = _model(f"{name}_{steps}", {}, start, scheme, end, steps)
        model["couplings"] = {
            "kinetics": {
                "type": "reactions",
                "file": "reactions.yml",
                "temperature": f"{temperature} K",
                "physics": {"species": {s: field_name(s) for s in species}},
            }
        }
        found: dict[str, list[float]] = solve(model, file).probes
        return found

    return run


PUBLISHED = {
    # mechanism: species that react, their mole fractions, bath, pressure (atm),
    # temperature (K) and end (s)
    "h2o2.yaml": (
        ("H", "O", "OH", "H2O", "H2O2"),
        {"H": 1e-6, "O": 5e-7, "OH": 2e-6},
        (("AR", 0.6), ("N2", 0.4)),
        10.0,
        900.0,
        1e-3,
    ),
    "example_data/ammonia-CO-H2-Alzueta-2023.yaml": (
        ("H", "OH", "HNO", "HONO", "HNO2"),
        {"H": 5e-7, "OH": 1e-6, "HNO": 1e-6, "HNO2": 1e-6},
        (("N2", 1.0),),
        1.0,
        1000.0,
        2e-2,
    ),
}


@pytest.mark.parametrize("mechanism", list(PUBLISHED))
def test_published_mechanisms_against_the_reactor(
    mechanism: str, solve: Callable[..., Any]
) -> None:
    ct = pytest.importorskip("cantera")
    names, start, bath, atmospheres, temperature, end = PUBLISHED[mechanism]
    pressure = atmospheres * ct.one_atm
    source = read_mechanism(
        mechanism,
        names,
        drop_others=True,
        conditions=Conditions(pressure, bath),
        temperatures=(temperature - 50, temperature + 50),
        tolerance=1e-5,
    )
    laws = {r.law for r in source.mechanism.reactions}
    assert laws & {"falloff-Troe", "pressure-dependent-Arrhenius"}
    whole = ct.Solution(mechanism)
    gone = list(source.dropped)
    kept = []
    for reaction in whole.reactions():
        if reaction.equation in gone:
            gone.remove(reaction.equation)
        else:
            kept.append(reaction)
    gas = ct.Solution(thermo="ideal-gas", kinetics="gas", species=whole.species(), reactions=kept)
    gas.TPX = temperature, pressure, {**dict(bath), **start}

    def concentrations() -> dict[str, float]:
        found = dict(zip(gas.species_names, gas.concentrations, strict=True))
        return {field_name(s): 1e3 * float(found[s]) for s in names}

    initial = concentrations()
    reactor = ct.IdealGasConstPressureReactor(gas, energy="off", clone=False)
    network = ct.ReactorNet([reactor])
    network.rtol, network.atol, network.max_steps = 1e-11, 1e-24, 1_000_000
    network.advance(end)
    label = Path(mechanism).stem.split("-")[0]
    # As sources at a constant temperature the tables are numbers, which compiles far faster.
    variables = Variables(tuple((s, field_name(s)) for s in names), temperature)
    fragment = model_fragment(source, variables)

    def run(steps: int) -> dict[str, list[float]]:
        physics = yaml.safe_load(fragment)["physics"]
        name = f"{label}_{steps}"
        found: dict[str, list[float]] = solve(
            _model(name, physics, initial, "crank_nicolson", end, steps)
        ).probes
        return found

    _check(label, 2, (20, 40, 80), run, concentrations())


@pytest.mark.parametrize(
    ("scheme", "order", "way"),
    [
        ("backward_euler", 1, "sources"),
        ("crank_nicolson", 2, "sources"),
        ("crank_nicolson", 2, "coupling"),
    ],
)
def test_hydrogen_and_oxygen_against_the_reactor(
    scheme: str, order: int, way: str, solve: Callable[..., Any], shared_dir: Path
) -> None:
    ct = pytest.importorskip("cantera")
    from mpi4py import MPI

    whole = ct.Solution("h2o2.yaml")
    gas = ct.Solution(
        name="elementary",
        thermo="ideal-gas",
        kinetics="gas",
        species=whole.species(),
        reactions=[
            r
            for r in whole.reactions()
            if r.reaction_type == "Arrhenius"
            or (r.third_body.name != "M" and r.third_body.mass_action)
        ],
    )
    path = shared_dir / "elementary.yaml"
    if MPI.COMM_WORLD.rank == 0:
        gas.write_yaml(path)
    MPI.COMM_WORLD.barrier()
    names, temperature, end = gas.species_names, 1500.0, 2e-5
    gas.TPX = temperature, ct.one_atm, "H2:0.2, O2:0.1, H:0.02, O:0.01, OH:0.01, H2O:0.1, N2:0.56"
    start = {field_name(s): 1e3 * float(c) for s, c in zip(names, gas.concentrations, strict=True)}
    network = ct.ReactorNet([ct.IdealGasReactor(gas, energy="off", clone=False)])
    network.rtol, network.atol, network.max_steps = 1e-12, 1e-22, 1_000_000
    network.advance(end)
    exact = {field_name(s): 1e3 * float(c) for s, c in zip(names, gas.concentrations, strict=True)}
    variables = Variables(tuple((s, field_name(s)) for s in names), temperature)
    source = read_mechanism(path, names)
    fragment, file = model_fragment(source, variables), reaction_file(source)
    kinetics = {
        "type": "reactions",
        "file": "reactions.yml",
        "temperature": f"{temperature} K",
        "physics": {"species": {s.name: field_name(s.name) for s in source.reacting}},
    }

    def run(steps: int) -> dict[str, list[float]]:
        physics = yaml.safe_load(fragment)["physics"] if way == "sources" else {}
        model = _model(f"hydrogen_{way}_{scheme}_{steps}", physics, start, scheme, end, steps)
        if way == "coupling":
            model["couplings"] = {"kinetics": kinetics}
        found: dict[str, list[float]] = solve(model, file).probes
        return found

    _check(f"hydrogen {way} {scheme}", order, (40, 80, 160), run, exact)
