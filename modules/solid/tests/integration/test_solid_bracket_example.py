"""The example ``examples/solid/bracket_with_hole`` against Heywood's fit (README).

The stress beside a hole ``d`` in a plate of width ``W`` that is pulled is ``K F / (W t)`` with
``K = (2 + (1 - d/W)^3) / (1 - d/W)``, within about 2 % of Howland's values.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EXAMPLE = Path(__file__).parents[4] / "examples" / "solid" / "bracket_with_hole" / "model.yaml"


def test_the_stress_beside_the_hole(
    shared_dir: Path, probe_rows: Callable[[Path], list[dict[str, str]]]
) -> None:
    width, thickness, diameter, force = 0.040, 0.005, 0.012, 5000.0
    report = run(EXAMPLE, shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    plain = 1 - diameter / width
    by_hand = (2 + plain**3) / plain * force / (width * thickness)
    assert by_hand == pytest.approx(83.7e6, abs=5e4)  # README
    rows = probe_rows(shared_dir / "out" / "steady_solid_von_mises_stress_probes.csv")
    stress = {row["probe"]: float(row["von_mises_stress [Pa]"]) for row in rows}
    assert stress["beside_the_hole"] == pytest.approx(by_hand, rel=0.01)  # the fit: about 2 %
    assert stress["beside_the_hole"] == pytest.approx(83.9e6, rel=5e-3)  # README
    held = [
        e["value"]
        for e in report.manifest["boundary_quantities"]
        if (e["name"], e["boundary"]) == ("reaction_force_x", "held")
    ]
    assert held == pytest.approx([-force / thickness], rel=1e-8)  # per metre of thickness
