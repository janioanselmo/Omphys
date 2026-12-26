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

from omphys_chemistry.domain import Variables, field_name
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
