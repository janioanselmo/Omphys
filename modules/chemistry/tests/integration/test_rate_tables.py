"""Tabulated rate constants with a temperature that varies and leaves the tables (ADR 0064).

A bar with its ends at 900 K and 1200 K and the reactions of ``data/gas.yaml``, tabulated from
900 K to 1100 K: beyond 1100 K, a third of the bar, the rate constants keep their end value and
the run reports that length. The fragment and the coupling must give the same solution.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys_chemistry.domain import Variables, read_reactions
from omphys_chemistry.infrastructure.fragment import model_fragment

pytestmark = pytest.mark.integration

FILE = (Path(__file__).parents[1] / "data" / "gas_reactions.yml").read_text(encoding="utf-8")
FIELDS = {"A": "c_a", "B": "c_b", "D": "c_d"}


def _bar(way: str) -> dict[str, Any]:
    source = read_reactions(yaml.safe_load(FILE))
    if way == "sources":
        physics = yaml.safe_load(model_fragment(source, Variables(tuple(FIELDS.items()))))[
            "physics"
        ]
    else:
        physics = {f: {"type": "species_transport", "field": f} for f in FIELDS.values()}
    for (label, block), start in zip(physics.items(), (1.2e-5, 2.4e-6, 0.0), strict=True):
        block["initial"] = {label: f"{start} mol/m^3"}
        block["discretization"] = {"degree": 1, "quadrature_degree": 4}
    physics["heat"] = {
        "type": "heat_transfer",
        "initial": {"temperature": "1000 K"},
        "boundary_conditions": [
            {"type": "temperature", "boundaries": "cold", "temperature": "900 K"},
            {"type": "temperature", "boundaries": "hot", "temperature": "1200 K"},
        ],
    }
    model: dict[str, Any] = {
        "schema_version": 1,
        "name": f"bar_{way}",
        "geometry": {
            "space": "1d",
            "regions": ["bar"],
            "boundaries": ["cold", "hot"],
            "source": {
                "primitive": "interval",
                "size": ["30 mm"],
                "sides": {"cold": "xmin", "hot": "xmax"},
            },
        },
        "mesh": {"max_size": "1 mm"},
        "materials": {
            "gas": {
                "regions": "bar",
                "properties": {
                    "diffusivity": "1e-4 m^2/s",
                    "thermal_conductivity": "0.05 W/(m*K)",
                    "density": "0.4 kg/m^3",
                    "heat_capacity": "1100 J/(kg*K)",
                },
            }
        },
        "physics": physics,
        "studies": {
            "main": {
                "coupling_strategy": "monolithic",
                "steps": [
                    {"type": "stationary", "physics": ["heat"]},
                    {
                        "type": "transient",
                        "physics": list(FIELDS.values()),
                        "span": {"end": "0.01 s", "step": "0.001 s"},
                        "solver": {"relative_tolerance": 1e-11},
                    },
                ],
            }
        },
        "probes": {"p": {"line": {"from": ["1 mm"], "to": ["29 mm"], "points": 8}}},
        "output": {"formats": []},
    }
    if way == "coupling":
        model["couplings"] = {
            "kinetics": {
                "type": "reactions",
                "file": "reactions.yml",
                "physics": {"species": FIELDS, "temperature": "heat"},
            }
        }
    return model


def test_a_temperature_that_leaves_the_tables(solve: Callable[..., Any]) -> None:
    found = {way: solve(_bar(way), FILE) for way in ("sources", "coupling")}
    for field in FIELDS.values():
        assert found["coupling"].probes[field] == pytest.approx(
            found["sources"].probes[field], rel=1e-8
        )
    values = found["coupling"].probes["c_d"]
    assert max(values) > 1.05 * min(values), "the temperature matters"
    [entry] = found["coupling"].result.info["coupling"]
    [outside] = [
        q["value"]
        for q in entry["quantities"]
        if q["name"] == "outside_rate_tables" and q["region"] == "bar"
    ]
    print(f"length outside the tables: {outside} m; D along the bar: {values}")
    assert outside == pytest.approx(0.010, abs=1e-9)
