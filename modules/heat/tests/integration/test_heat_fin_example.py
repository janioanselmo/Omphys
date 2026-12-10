"""The example ``examples/thermal/fin_sweep`` against the fin formula (README).

A straight fin with a convective tip, swept over the heat transfer coefficient
(``omphys sweep``, ADR 0031). The 1D fin formula ignores the temperature drop
across the 2 mm thickness (Biot number h d / (2 k) at most 5e-4), so the 2D
model matches it to a few millikelvin at the tip and 1e-4 in the base's heat flow.
"""

from __future__ import annotations

import math
import shutil
from pathlib import Path

import pytest

from omphys.interfaces.api import sweep

pytestmark = pytest.mark.integration

EXAMPLE = Path(__file__).parents[4] / "examples" / "thermal" / "fin_sweep" / "model.yaml"


def test_fin_sweep_matches_the_fin_formula(shared_dir: Path) -> None:
    from mpi4py import MPI

    k, length, d, t_base, t_air = 200.0, 0.1, 0.002, 373.15, 293.15
    path = shared_dir / "model.yaml"
    if MPI.COMM_WORLD.rank == 0:
        shutil.copy(EXAMPLE, path)
    MPI.COMM_WORLD.barrier()
    report = sweep(path, shared_dir / "out")
    assert report.ok, report.problems
    assert len(report.points) == 5
    for point in report.summary["points"]:
        h = point["parameters"]["h"]["value"]
        m = math.sqrt(2 * h / (k * d))
        b = h / (m * k)
        c, s = math.cosh(m * length), math.sinh(m * length)
        tip = t_air + (t_base - t_air) / (c + b * s)
        flow = k * d * m * (t_base - t_air) * (s + b * c) / (c + b * s)
        results = point["results"]
        print(f"fin h={h}: {results}; tip {tip!r}, flow {flow!r}")
        assert results["probe.tip.heat.temperature"]["value"] == pytest.approx(tip, abs=1e-2)
        assert results["boundary.heat.heat_flow.base"]["value"] == pytest.approx(-flow, rel=2e-4)
