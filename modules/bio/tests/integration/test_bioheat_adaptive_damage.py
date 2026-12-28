"""An adaptive mesh with a perfusion that follows the damage (ADR 0071), exact solution.

The whole study is in ``benchmarks/verification/adaptive_mesh/run_damage.py``. Serial and
``mpirun -n 2``.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

import pytest

sys.path.insert(
    0, str(Path(__file__).resolve().parents[4] / "benchmarks" / "verification" / "adaptive_mesh")
)

from damage_cases import exact_lesion, solve_damage

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("feedback", ["exponential", "stasis"])
def test_the_mesh_follows_the_lesion(
    write_model: Callable[[str, str], Path], shared_dir: Path, feedback: str
) -> None:
    """The estimate is near the true error, and the lesion near the exact one."""
    rounds, manifest = solve_damage(
        write_model,
        shared_dir / "out",
        feedback,
        "scheme: crank_nicolson, span: {end: 10 s, step: 2 s}",
        settings="target_energy_error: 0.08",
    )
    assert manifest["engine"]["adaptive"]["target_reached"]
    assert all(0.7 < value < 1.2 for value in rounds.efficiency[1:])
    assert rounds.errors[-1] < 0.12 * rounds.norms[-1]
    assert rounds.unknowns[-1] < 1000  # a uniform mesh of 1935 has an error of 0.13
    lesion = [
        q["value"]
        for q in manifest["region_quantities"]
        if q["name"] == "lesion_volume" and q["region"] is None
    ]
    assert lesion[-1] == pytest.approx(exact_lesion(10.0), rel=0.2)
