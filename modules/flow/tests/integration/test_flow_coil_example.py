"""The example ``examples/flow/copper_coil`` on a coarser mesh, against a straight tube (README).

The heat into a laminar flow in a straight tube, from its inlet, is Hausen's correlation. The
bends of the coil stir the water, so it must leave warmer than that, and colder than the wall.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EXAMPLE = Path(__file__).parents[4] / "examples" / "flow" / "copper_coil" / "model.yaml"


def test_the_water_that_leaves_the_coil(shared_dir: Path) -> None:
    report = run(EXAMPLE, shared_dir / "out", parameters={"cell": "0.75 mm"})
    assert report.ok, [str(p) for p in report.problems]
    assert report.manifest is not None
    found = {
        (entry["name"], entry["boundary"]): entry["value"]
        for entry in report.manifest["boundary_quantities"]
    }
    density, conductivity, capacity = 996.0, 0.615, 4180.0
    speed, diameter = 0.033, 0.003
    flow = found["volumetric_flow", "outlet"]
    assert flow == pytest.approx(-found["volumetric_flow", "inlet"], rel=1e-6)
    half = speed * math.pi * diameter**2 / 8  # half of the tube, by symmetry
    assert flow == pytest.approx(half, rel=0.03)  # the round wall in flat facets

    length = 4 * 0.020 + 3 * math.pi * 0.0042
    peclet = density * capacity * speed * diameter / conductivity
    graetz = peclet * diameter / length
    nusselt = 3.66 + 0.0668 * graetz / (1 + 0.04 * graetz ** (2 / 3))
    straight = 40 - 20 * math.exp(-4 * nusselt * length / (peclet * diameter))
    assert straight == pytest.approx(33.2, abs=0.05)  # README
    leaves = found["enthalpy_flow", "outlet"] / (density * capacity * flow) - 273.15
    assert straight + 2 < leaves < 40
    assert leaves == pytest.approx(37.0, abs=0.5)  # README
