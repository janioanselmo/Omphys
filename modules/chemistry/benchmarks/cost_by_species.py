"""Cost of a reacting model as the number of species grows (ADR 0064, "to be measured").

Each case is a square with P1 elements and three steps of backward Euler, run twice in processes
of its own: first with an empty cache of compiled forms, then with it full. The difference is the
first compilation. Two mechanisms:

- ``chain``: ``S1 <=> S2 <=> ... <=> Sn``, where a species reads its neighbours only;
- ``network``: the reactions of ``gri30.yaml`` (Cantera's copy of GRI-Mech 3.0) with an
  Arrhenius rate and no third body, among its first n species that such reactions change; almost
  every species reads many others. It needs Cantera.

The reactions enter as the sources of the model fragment or, with ``--coupling``, through the
coupling ``reactions``, which also reports the rate of each one per region.

Usage, in an environment with the engine (and Cantera for ``network``)::

    python modules/chemistry/benchmarks/cost_by_species.py chain 5 monolithic --coupling
"""

from __future__ import annotations

import argparse
import json
import math
import os
import resource
import subprocess
import sys
import tempfile
import time
from itertools import pairwise
from pathlib import Path
from typing import Any

import yaml

from omphys_chemistry.domain import (
    Arrhenius,
    Mechanism,
    MechanismFile,
    NasaPolynomial,
    Reaction,
    Species,
    Variables,
    field_name,
)
from omphys_chemistry.infrastructure.cantera_reader import read_mechanism
from omphys_chemistry.infrastructure.fragment import model_fragment, reaction_file

TEMPERATURE = 1500.0  # K


def _chain(n: int) -> MechanismFile:
    thermo = NasaPolynomial.constant_heat_capacity(298.15, 0.0, 100.0, 30.0, (200, 3000), 1e5)
    names = [f"S{i + 1}" for i in range(n)]
    reactions = tuple(
        Reaction(f"{a} <=> {b}", ((a, 1.0),), ((b, 1.0),), Arrhenius(1e4, 0.0, 1e4), True)
        for a, b in pairwise(names)
    )
    species = tuple(Species(name, (("X", 1.0),), thermo) for name in names)
    return MechanismFile(Mechanism(species, reactions), "chain", "gas", "0" * 64, "none")


def _network(n: int, folder: Path) -> MechanismFile:
    import cantera as ct

    whole = ct.Solution("gri30.yaml")
    kept = [r for r in whole.reactions() if r.reaction_type == "Arrhenius" and not r.orders]
    used = {name for r in kept for name in (*r.reactants, *r.products)}
    names = [s for s in whole.species_names if s in used][:n]
    path = folder / "network.yaml"
    ct.Solution(
        name="network",
        thermo="ideal-gas",
        kinetics="gas",
        species=whole.species(),
        reactions=kept,
    ).write_yaml(path)
    return read_mechanism(path, names, drop_others=True)


def _model(
    source: MechanismFile, strategy: str, cells: int, linear_solver: str, *, coupling: bool
) -> dict[str, Any]:
    names = [s.name for s in source.mechanism.species]
    variables = Variables(tuple((s, field_name(s)) for s in names), TEMPERATURE)
    physics = {} if coupling else yaml.safe_load(model_fragment(source, variables))["physics"]
    kinetics = {
        "type": "reactions",
        "file": "reactions.yml",
        "temperature": f"{TEMPERATURE} K",
        "physics": {"species": {s.name: field_name(s.name) for s in source.reacting}},
    }
    for i, name in enumerate(names):
        label = field_name(name)
        block = physics.setdefault(label, {"type": "species_transport", "field": label})
        level = 1.0 / (1 + i % 5)
        block["initial"] = {
            label: {"expression": f"{level!r}[mol/m^3]*(1 + 0.5*cos(pi*x/1[mm])*cos(pi*y/1[mm]))"}
        }
        block["discretization"] = {"degree": 1, "quadrature_degree": 4}
    return {
        "schema_version": 1,
        "name": "cost",
        "geometry": {
            "space": "2d",
            "regions": ["body"],
            "boundaries": ["walls"],
            "source": {
                "primitive": "rectangle",
                "size": ["1 mm", "1 mm"],
                "sides": {"walls": ["xmin", "xmax", "ymin", "ymax"]},
            },
        },
        "mesh": {"max_size": f"{1 / cells} mm"},
        "materials": {"medium": {"regions": "body", "properties": {"diffusivity": "1e-4 m^2/s"}}},
        "physics": physics,
        **({"couplings": {"kinetics": kinetics}} if coupling else {}),
        "studies": {
            "main": {
                "coupling_strategy": strategy,
                "steps": [
                    {
                        "type": "transient",
                        "span": {"end": "3e-7 s", "step": "1e-7 s"},
                        "solver": {"linear_solver": linear_solver},
                    }
                ],
            }
        },
        "output": {"formats": []},
    }


def _solve(path: Path) -> None:
    """Run the model in this process and print what it cost."""
    from omphys.interfaces.api import run

    began = time.perf_counter()
    report = run(path, path.parent / "out")
    seconds = time.perf_counter() - began
    problems = [str(p) for p in report.problems]
    # The processor time, compiler included, tells the work from other programs' load.
    used = [resource.getrusage(who) for who in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN)]
    found: dict[str, Any] = {
        "ok": report.ok,
        "seconds": round(seconds, 1),
        "cpu_seconds": round(sum(u.ru_utime + u.ru_stime for u in used), 1),
        "problems": problems,
    }
    if report.result is not None:
        found["iterations"] = report.result.info["coupling"][0]["iterations"]
    found["peak_mb"] = round(used[0].ru_maxrss / 1024)
    print("RESULT " + json.dumps(found))


def main() -> None:
    """Write the model of a case and run it twice."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("mechanism", choices=["chain", "network", "solve"])
    parser.add_argument("species")
    parser.add_argument("strategy", nargs="?", default="monolithic")
    parser.add_argument("--cells", type=int, default=40)
    parser.add_argument("--linear-solver", default="direct")
    parser.add_argument("--coupling", action="store_true")
    given = parser.parse_args()
    if given.mechanism == "solve":
        _solve(Path(given.species))
        return
    n = int(given.species)
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        source = _chain(n) if given.mechanism == "chain" else _network(n, folder)
        path = folder / "model.yaml"
        text = yaml.safe_dump(
            _model(
                source,
                given.strategy,
                given.cells,
                given.linear_solver,
                coupling=given.coupling,
            ),
            width=math.inf,
        )
        path.write_text(text, encoding="utf-8")
        (folder / "reactions.yml").write_text(reaction_file(source), encoding="utf-8")
        results = []
        for _ in ("empty cache", "full cache"):
            done = subprocess.run(
                [sys.executable, __file__, "solve", str(path)],
                capture_output=True,
                text=True,
                env={**os.environ, "XDG_CACHE_HOME": str(folder / "cache")},
                check=False,
            )
            lines = [x for x in done.stdout.splitlines() if x.startswith("RESULT ")]
            results.append(json.loads(lines[-1][7:]) if lines else {"ok": False})
        print(
            json.dumps(
                {
                    "mechanism": given.mechanism,
                    "species": n,
                    "reactions": len(source.mechanism.reactions),
                    "written_as": "coupling" if given.coupling else "sources",
                    "strategy": given.strategy,
                    "linear_solver": given.linear_solver,
                    "cells": given.cells,
                    "model_kb": round(len(text) / 1024),
                    "compiled_objects": len(list((folder / "cache").rglob("*.so"))),
                    # What the compiler gets, the same whatever else the machine does.
                    "c_code_kb": round(
                        sum(p.stat().st_size for p in (folder / "cache").rglob("*.c")) / 1024
                    ),
                    "first": results[0],
                    "second": results[1],
                }
            )
        )


if __name__ == "__main__":
    main()
