"""Cross-comparison of the heat flow through an interface with a reference (ADR 0020).

Runs ``benchmarks/validation/heat_interface_reference/model.yaml`` (P2, 4 mm, stationary
and 300 s of warm-up) and compares the manifest with an independent reference solution,
read with the case's own ``compare.py`` from the private tables ``reference/*.local.csv``
(not distributed: the test is skipped without them). The reference is its finest mesh; its
interface flow is the copper's energy balance (source minus the convective flow through
its top face, minus the heat stored in it). Measured on 2026-12-08 (case README), Omphys -
reference: interface flow +1.3e-4 W stationary and +1.0e-4 W at 299.5 s (the reference's
own mesh spread 6.7e-5 and 1.0e-4 W); ``cold`` and ``top`` 1.5e-4 and 2.2e-4 W. The
tolerances below are about twice that.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from omphys.interfaces.api import run

CASE = Path(__file__).parents[4] / "benchmarks" / "validation" / "heat_interface_reference"
TABLES = ("stationary", "transient")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not all((CASE / "reference" / f"{table}.local.csv").is_file() for table in TABLES),
        reason="private reference tables not available (reference/*.local.csv)",
    ),
]

FLOW_TOLERANCE = 3e-4  # W, of about 20 W
# K. steel_corner is 1 mm from the re-entrant edge of the steel, where the 4 mm mesh is
# coarse: Omphys P2 is 0.20 K above the reference there (0.02 K on the 2 mm mesh).
POINT_TOLERANCE = {
    "copper_centre": 0.03,
    "copper_corner": 0.005,
    "steel_corner": 0.3,
    "plate_middle": 0.002,
}


def _compare() -> ModuleType:
    """Import the case's ``compare.py`` (a script, not a package)."""
    spec = importlib.util.spec_from_file_location("heat_interface_compare", CASE / "compare.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


def test_interface_flow_matches_reference(shared_dir: Path) -> None:
    compare = _compare()
    report = run(CASE / "model.yaml", shared_dir / "heat_interface_reference")
    assert report.ok, [str(p) for p in report.problems]
    finest, _ = compare.stationary_reference()
    flows = report.manifest["boundary_quantities"]

    def flow(boundary: str, time: float | None, sides: tuple[str, str] | None = None) -> float:
        (value,) = (
            e["value"]
            for e in flows
            if e["boundary"] == boundary
            and e.get("time") == time
            and (e.get("from"), e.get("to")) == (sides or (None, None))
        )
        return float(value)

    # Stationary: the heat crossing from copper into steel (about 19.33 W of the 20 W).
    into_steel = flow("joint", None, ("copper", "steel"))
    into_copper = flow("joint", None, ("steel", "copper"))
    assert into_steel == pytest.approx(finest["joint_balance_W"], abs=FLOW_TOLERANCE)
    assert into_steel + into_copper == pytest.approx(0.0, abs=1e-9)  # perfect contact
    assert flow("cold", None) + flow("top", None) == pytest.approx(20.0, abs=1e-8)
    for boundary in ("cold", "top"):
        reference = finest[f"heat_flow_{boundary}_W"]
        assert flow(boundary, None) == pytest.approx(reference, abs=FLOW_TOLERANCE)

    # Transient: Crank-Nicolson reports the mean flow of the last step at 299.5 s.
    found = compare.transient_reference(299.5)
    assert found is not None
    at_end = found[0]
    joint = at_end["joint_balance_W"]
    assert flow("joint", 299.5, ("copper", "steel")) == pytest.approx(joint, abs=FLOW_TOLERANCE)
    assert flow("joint", 299.5, ("steel", "copper")) == pytest.approx(-joint, abs=FLOW_TOLERANCE)
    for boundary in ("cold", "top"):
        reference = at_end[f"heat_flow_{boundary}_W"]
        assert flow(boundary, 299.5) == pytest.approx(reference, abs=FLOW_TOLERANCE)

    # Stationary temperature on both sides of the interface.
    probes = {
        e["probe"]: e["value"]
        for e in report.manifest["probes"]
        if e["study"] == "steady" and e["kind"] == "point"
    }
    for name, tolerance in POINT_TOLERANCE.items():
        assert probes[name] == pytest.approx(finest[f"T_{name}_K"], abs=tolerance), name
