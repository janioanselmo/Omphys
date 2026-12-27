"""Adaptive mesh between curved walls (ADR 0062), against exact solutions.

The nodes that refinement adds go onto the walls; on the chords of the first mesh the error
would stop falling. The whole study is in ``benchmarks/verification/adaptive_mesh``.
Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

import pytest

sys.path.insert(
    0, str(Path(__file__).resolve().parents[4] / "benchmarks" / "verification" / "adaptive_mesh")
)

from curved_cases import solve_curved

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
SETTINGS = "target_energy_error: 1e-4, max_cells: {}, marking: {}"


@pytest.mark.parametrize(
    ("case", "degree", "cells", "efficiency"),
    [
        ("ring", 1, 5000, (0.8, 1.1)),
        ("ring", 2, 2500, (0.45, 0.9)),
        ("layers", 1, 5000, (0.7, 1.1)),
    ],
)
def test_the_best_rate_is_reached_between_circles(
    write_model: Write,
    shared_dir: Path,
    case: str,
    degree: int,
    cells: int,
    efficiency: tuple[float, float],
) -> None:
    """The interface between the two materials of ``layers`` is a circle too."""
    rounds, manifest, flow = solve_curved(
        write_model, shared_dir / "out", case, degree, settings=SETTINGS.format(cells, 0.5)
    )
    assert rounds.rate > 0.94 * degree / 2
    assert all(efficiency[0] < value < efficiency[1] for value in rounds.efficiency)
    assert abs(flow) < {1: 2e-3, 2: 2e-4}[degree]
    curved = manifest["engine"]["adaptive"]["curved_sides"]
    assert curved["nodes_moved"] > 50
    assert curved["nodes_left"] == 0
    assert 0 < curved["largest_gap_m"] < 0.02
    [note] = [n for n in manifest["engine"]["notes"] if "curved sides" in n]
    assert "stay off" not in note


def test_on_the_chords_the_error_stops_falling(write_model: Write, shared_dir: Path) -> None:
    """What the nodes on the walls are for: the same run, without moving them."""
    settings = SETTINGS.format(2500, 0.5)
    chords, _, flow = solve_curved(
        write_model, shared_dir / "out", "ring", 2, settings=settings, chords=True
    )
    assert chords.rate < 0.1
    assert chords.efficiency[-1] < 0.1  # and the estimate does not see it
    assert abs(flow) > 1e-2


def test_uniform_refinement_loses_half_an_order_in_p2(
    write_model: Write, shared_dir: Path
) -> None:
    """Straight cells inside a circle: 3/4 instead of 1, with the nodes on the circle or not."""
    rounds, _, _ = solve_curved(
        write_model, shared_dir / "out", "ring", 2, settings=SETTINGS.format(5000, 1)
    )
    assert 0.7 < rounds.rate < 0.85


@pytest.mark.parametrize("case", ["pipe", "shell"])
def test_in_3d(write_model: Write, shared_dir: Path, case: str) -> None:
    settings = SETTINGS.format(20000, 0.5)
    rounds, manifest, flow = solve_curved(
        write_model, shared_dir / "out", case, size=0.4, settings=settings
    )
    assert rounds.rate > 0.33
    assert all(0.7 < value < 1.0 for value in rounds.efficiency)
    assert abs(flow) < 0.03
    assert manifest["mesh"]["quality"]["sicn"]["min"] > 0.1
