"""Cross-comparison with COMSOL of the radiant oven warming up (ADR 0022, test 13).

Runs ``examples/thermal/radiant_oven/warm_up.yaml`` (P2, 10 mm, one patch per facet,
Crank-Nicolson with 30 s steps, two hours from 20 degC) and compares it with the COMSOL 6.4
table stored in ``benchmarks/validation/radiant_oven_comsol/reference/comsol/results``,
read with the case's own ``compare_transient.py``. The reference is COMSOL's finest mesh
(2.5 mm, relative tolerance 1e-6). Measured on 2026-12-09 (case README), Omphys on this
10 mm mesh - COMSOL: temperatures within 0.06 K every 15 min, except the middle of the top
wall, 0.23 K at 7200 s (Omphys's own change from 10 to 5 mm there; on 2.5 mm the two codes
differ by at most 0.01 K); boundary flows and net radiation within 0.14 W/m (of up to
1929 W/m). COMSOL's own spread: 0.03 K and 0.14 W/m between its meshes, 0.19 K and
1.3 W/m between time tolerances 1e-6 and 1e-4. The tolerances below are about twice that.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

ROOT = Path(__file__).parents[4]
CASE = ROOT / "benchmarks" / "validation" / "radiant_oven_comsol"
MODEL = ROOT / "examples" / "thermal" / "radiant_oven" / "warm_up.yaml"
TEMPERATURE_TOLERANCE = 0.12  # K
WALL_TOP_TOLERANCE = 0.45  # K, wall_top_mid on the 10 mm mesh (0.23 K measured)
FLOW_TOLERANCE = 0.3  # W/m


def _compare() -> ModuleType:
    """Import the case's ``compare_transient.py`` (a script, not a package)."""
    spec = importlib.util.spec_from_file_location(
        "radiant_oven_compare_transient", CASE / "compare_transient.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_radiant_oven_warm_up_matches_comsol(shared_dir: Path) -> None:
    compare = _compare()
    results = shared_dir / "warm_up"
    report = run(MODEL, results)
    assert report.ok, [str(p) for p in report.problems]
    values = compare.omphys_values(report, results)

    # Temperatures every 15 min (the heater warms from 293 to about 616 K).
    for time in compare.TIMES:
        reference = compare.comsol_at(time)
        for probe, column in compare.PROBES:
            tolerance = WALL_TOP_TOLERANCE if probe == "wall_top_mid" else TEMPERATURE_TOLERANCE
            assert values[f"{probe}@{time:g}"] == pytest.approx(
                reference[column], abs=tolerance
            ), (probe, time)

    # Boundary flows: Crank-Nicolson's mean over the last step, at its middle (7185 s).
    middle = compare.comsol_at(7185.0)
    for comsol, boundary in compare.FLOWS:
        assert values[f"heat_flow:{boundary}"] == pytest.approx(
            middle[f"flux_{comsol}_W_per_m"], abs=FLOW_TOLERANCE
        ), boundary

    # Net radiation at the end; the closed enclosure's sums to zero.
    end = compare.comsol_at(7200.0)
    radiating = compare.FLOWS[: compare.RADIATING]
    for comsol, boundary in radiating:
        assert values[f"net_radiation:{boundary}"] == pytest.approx(
            end[f"flux_{comsol}_W_per_m"], abs=FLOW_TOLERANCE
        ), boundary
    total = sum(values[f"net_radiation:{b}"] for _, b in radiating)
    assert total == pytest.approx(0.0, abs=1e-8)
