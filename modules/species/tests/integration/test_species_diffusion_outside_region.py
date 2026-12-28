"""A ``diffusion`` source whose value does not exist outside its regions.

Two layers of 1 m in series; the source gives ``D0 / (1 + x)`` in the first, over the constant of
its material, and the second has ``2 D0``. The species crosses ``int((1 + x)) = 1.5`` and ``0.5``
(over ``D0``), so at ``x`` it has done the part ``f(x) = (x + x^2 / 2) / 2`` of its way, then
``3/4 + (x - 1) / 4``: exact with P2. The value is given as

- ``D0 T0 / T`` with ``T = T0 (1 + x)``, solved in the first layer only: zero in the other;
- ``D0 / (2.5 - (sqrt(1.5 - x))^2)``, with no value in the last half metre;
- the first one over a second layer that is anisotropic, ``2 D0`` along x;
- ``D0 T0 / T c0 / c``, in Newton's residual: ``ln c`` rises as ``J (x + x^2 / 2)`` in the first
  layer, and ``c`` as ``J (x - 1) / 2`` in the second.

They hold under ``mpirun -n 2``.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

OF_T = "1[m^2/s]*300[K]/temperature"
OF_X = "1[m^2/s]/(2.5 - sqrt((1.5[m] - x)/1[m])^2)"
ANISOTROPIC = {"principal": ["2 m^2/s", "5 m^2/s"]}


def _model(space: str, given: str, second: Any, size: str) -> str:
    """Return the two layers, the species in both and the temperature in the first."""
    if space == "1d":
        source: dict[str, Any] = {
            "primitive": "interval",
            "layers": {"one": "1 m", "two": "1 m"},
            "sides": {"start": "xmin", "end": "xmax"},
        }
        at: list[str] = []
    else:
        sheet = {"primitive": "rectangle", "size": ["1 m", "0.5 m"]}
        source = {
            "shapes": {"p": sheet, "q": {**sheet, "origin": ["1 m", "0 m"]}},
            "regions": {"one": "p", "two": "q"},
            "boundaries": {"start": "p.xmin", "end": "q.xmax"},
        }
        at = ["0.2 m"]

    def held(kind: str, first: str, last: str, boundary: str) -> list[dict[str, Any]]:
        return [
            {"type": kind, "boundaries": "start", kind: first},
            {"type": kind, "boundaries": boundary, kind: last},
        ]

    model = {
        "schema_version": 1,
        "name": "layers",
        "geometry": {
            "space": space,
            "regions": ["one", "two"],
            "boundaries": ["start", "end"],
            "interfaces": {"middle": {"between": ["one", "two"]}},
            "source": source,
        },
        "mesh": {"max_size": size},
        "materials": {
            "m_one": {
                "regions": "one",
                "properties": {"thermal_conductivity": "1 W/(m*K)", "diffusivity": "7 m^2/s"},
            },
            "m_two": {"regions": "two", "properties": {"diffusivity": second}},
        },
        "physics": {
            "heat": {
                "type": "heat_transfer",
                "regions": ["one"],
                "boundary_conditions": held("temperature", "300 K", "600 K", "middle"),
            },
            "species": {
                "type": "species_transport",
                "discretization": {"degree": 2},
                "boundary_conditions": held("concentration", "1 mol/m^3", "2 mol/m^3", "end"),
                "sources": [
                    {"type": "diffusion", "regions": "one", "diffusivity": {"expression": given}}
                ],
            },
        },
        "studies": {"main": {"steps": [{"type": "stationary"}]}},
        "probes": {"line": {"line": {"from": ["0 m", *at], "to": ["2 m", *at], "points": 9}}},
    }
    return json.dumps(model)


def _series(x: float) -> float:
    return 1 + ((x + x * x / 2) / 2 if x <= 1 else 0.75 + (x - 1) / 4)


def _with_concentration(x: float) -> float:
    """``c(2 m) = exp(1.5 J) + J / 2 = 2`` gives ``J``, by Newton's method."""
    flow = 0.0
    for _ in range(50):
        top = math.exp(1.5 * flow)
        flow -= (top + flow / 2 - 2) / (1.5 * top + 0.5)
    first = min(x, 1.0)
    return math.exp(flow * (first + first * first / 2)) + flow * max(x - 1, 0) / 2


@pytest.mark.parametrize(
    ("space", "given", "second", "size", "exact"),
    [
        ("1d", OF_T, "2 m^2/s", "0.25 m", _series),
        ("1d", OF_X, "2 m^2/s", "0.25 m", _series),
        ("2d", OF_T, ANISOTROPIC, "0.25 m", _series),
        ("1d", f"{OF_T}*1[mol/m^3]/concentration", "2 m^2/s", "0.02 m", _with_concentration),
    ],
    ids=["temperature", "coordinates", "anisotropic", "concentration"],
)
def test_the_value_is_read_in_the_regions_of_the_source_only(
    space: str,
    given: str,
    second: Any,
    size: str,
    exact: Callable[[float], float],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    text = _model(space, given, second, size)
    report = run(write_model("layers", text), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    rows = probe_rows(shared_dir / "out" / "main_species_probes.csv")
    assert len(rows) == 9
    for row in rows:
        found = float(row["concentration [mol/m**3]"])
        assert found == pytest.approx(exact(float(row["x [m]"])), abs=1e-8)
