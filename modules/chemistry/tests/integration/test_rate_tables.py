"""Tabulated rate constants with a temperature that varies and leaves the tables (ADR 0064).

A bar with its ends at 900 K and 1200 K and the reactions of ``data/gas.yaml``, tabulated from
900 K to 1100 K: beyond 1100 K, a third of the bar, the rate constants keep their end value and
the run reports that length and warns. The fragment and the coupling must give the same solution.

Then a bar whose end goes from 1000 K to a peak and back within one transient step, with outputs
only at the start and the end, when every point is inside the tables: only the warning says that
the temperature left them.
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
    # The temperature is the result of the first step; the second one reads the tables.
    [warning] = found["coupling"].result.warnings
    assert (warning.step, warning.physics, warning.coupling) == (2, "heat", "kinetics")
    assert (warning.minimum, warning.maximum) == pytest.approx((900.0, 1200.0), rel=1e-12)
    assert found["sources"].result.warnings == ()


def _pulse(name: str, role: str, peak: str, regions: list[str]) -> dict[str, Any]:
    """The bar in two regions; its cold end goes to ``peak`` in 5 ms and back in 5 ms."""
    model = _bar("coupling")
    model["name"] = name
    model["geometry"] |= {
        "regions": ["near", "far"],
        "interfaces": {"middle": {"between": ["near", "far"]}},
    }
    model["geometry"]["source"] = {
        "primitive": "interval",
        "layers": {"near": "10 mm", "far": "20 mm"},
        "sides": {"cold": "xmin", "hot": "xmax"},
    }
    model["materials"]["gas"]["regions"] = ["near", "far"]
    driven, still = model["physics"]["heat"]["boundary_conditions"]
    driven["temperature"] = {"expression": f"1000[K] + ({peak} - 1000[K])*sin(pi*t/10[ms])"}
    still["temperature"] = "1000 K"
    model["couplings"]["kinetics"] |= {
        "physics": {"species": FIELDS, role: "heat"},
        "regions": regions,
    }
    step = model["studies"]["main"]["steps"][1]
    step |= {"physics": [*FIELDS.values(), "heat"], "output_every": 10}
    step["scheme"] = "backward_euler"
    model["studies"]["main"]["steps"] = [step]
    return model


BOTH = ["near", "far"]


@pytest.mark.parametrize(
    ("name", "role", "peak", "regions", "leaves"),
    [
        ("pulse_heat", "heat", "1200[K]", BOTH, True),
        ("pulse_low", "heat", "1050[K]", BOTH, False),
        ("pulse_elsewhere", "temperature", "1200[K]", ["far"], False),
    ],
)
def test_a_temperature_that_leaves_the_tables_between_outputs(
    solve: Callable[..., Any], name: str, role: str, peak: str, regions: list[str], leaves: bool
) -> None:
    solved = solve(_pulse(name, role, peak, regions), FILE)
    [entry] = solved.result.info["coupling"]
    [outside] = [
        q["values"]
        for q in entry["quantity_series"]["series"]
        if q["name"] == "outside_rate_tables" and q["region"] is None
    ]
    assert outside == [0.0, 0.0], "inside the tables at both output instants"
    if not leaves:
        assert solved.result.warnings == ()
        return
    [warning] = solved.result.warnings
    print(f"{name}: {warning.minimum} K to {warning.maximum} K")
    assert (warning.study, warning.step, warning.physics) == ("main", 1, "heat")
    assert (warning.coupling, warning.material) == ("kinetics", "")
    assert (warning.property, warning.regions) == ("rate_constants", ("near", "far"))
    assert (warning.field, warning.unit, warning.kind) == ("temperature", "K", "extrapolated")
    assert warning.limits == (900.0, 1100.0)
    # The nodal minimum: a fast rise undershoots the 1000 K a little on this coarse mesh.
    assert warning.minimum == pytest.approx(1000.0, abs=5.0)
    assert warning.maximum == pytest.approx(1200.0, rel=1e-9)
