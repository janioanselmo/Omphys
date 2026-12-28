"""``mesh.optimize`` with ``mesh.adaptive`` (ADR 0062), against exact solutions in 3D.

Serial and ``mpirun -n 2``: the meshes differ, and both are held to the exact solution.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

import pytest

sys.path.insert(
    0, str(Path(__file__).resolve().parents[4] / "benchmarks" / "verification" / "adaptive_mesh")
)

from adaptive_cases import SOLID
from curved_cases import solve_curved
from transient_cases import GEOMETRY, model_text, solve_transient

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]


@pytest.fixture
def optimising(write_model: Write) -> Write:
    """Write a model with ``mesh.optimize``."""

    def write(name: str, text: str) -> Path:
        assert text.count("mesh: {") == 1
        return write_model(name, text.replace("mesh: {", "mesh: {optimize: true, "))

    return write


def test_fewer_unknowns_for_the_same_target(
    write_model: Write, optimising: Write, shared_dir: Path
) -> None:
    settings = "target_energy_error: 0.15, marking: 0.5"
    plain, manifest, _ = solve_curved(write_model, shared_dir / "plain", "shell", 1, 0.4, settings)
    assert "optimized_meshes" not in manifest["engine"]["adaptive"]
    better, manifest, flow = solve_curved(
        optimising, shared_dir / "better", "shell", 1, 0.4, settings
    )
    adaptive = manifest["engine"]["adaptive"]
    assert adaptive["target_reached"]
    assert adaptive["optimized_meshes"] == len(adaptive["rounds"]) - 1 > 0
    assert better.unknowns[-1] < 0.8 * plain.unknowns[-1]
    assert better.errors[-1] < 1.02 * plain.errors[-1]
    assert better.efficiency[-1] > plain.efficiency[-1]
    assert abs(flow) < 0.05
    assert manifest["mesh"]["quality"]["sicn"]["min"] > 0.3


def test_the_straight_mesh_is_improved_before_it_is_curved(
    optimising: Write, shared_dir: Path
) -> None:
    settings = "target_energy_error: 0.06, marking: 0.5"
    rounds, manifest, flow = solve_curved(
        optimising, shared_dir / "out", "shell", 2, 0.4, settings, order=2
    )
    assert manifest["engine"]["adaptive"]["optimized_meshes"] > 0
    assert all(0.85 < value < 1.05 for value in rounds.efficiency)
    assert abs(flow) < 5e-3


def test_in_a_transient_step(
    optimising: Write, shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every round marches the step from its start, so no field goes from mesh to mesh."""
    monkeypatch.setitem(GEOMETRY, "corner", SOLID)  # the L-shaped plate, extruded
    text = model_text(
        "corner",
        "span: {end: 0.1 s, step: 0.05 s}",
        1,
        0.5,
        "target_energy_error: 1e-6, max_rounds: 2, marking: 0.5",
    )
    rounds, manifest = solve_transient(optimising, shared_dir / "out", "corner", text)
    assert manifest["engine"]["adaptive"]["optimized_meshes"] == 2
    assert all(0.6 < value < 1.1 for value in rounds.efficiency)
    assert rounds.errors[-1] < rounds.errors[0]
