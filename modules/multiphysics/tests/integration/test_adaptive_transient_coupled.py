"""One adaptive mesh for a transient step of several physics (ADR 0071), exact solutions.

Joule heating and thermal expansion whose fields are linear in time: the potential and the
displacement are quasi-static, the temperature is not, and each has its own error. The
whole study is in ``benchmarks/verification/adaptive_mesh/run_transient.py``. Serial and
``mpirun -n 2``.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(
    0, str(Path(__file__).resolve().parents[4] / "benchmarks" / "verification" / "adaptive_mesh")
)

from chain_cases import Chain, solve_chain_in_time

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
TWICE = "target_energy_error: 1e-6, max_rounds: 1, marking: 1"
CASES = {
    "joule": Chain("corner", timed="scheme: crank_nicolson"),
    "expansion": Chain("smooth", (1, 1, 1), timed="scheme: backward_euler"),
    "both-ways": Chain("corner", both_ways=True, timed="scheme: backward_euler"),
    "monolithic": Chain(
        "corner", both_ways=True, strategy="monolithic", timed="scheme: crank_nicolson"
    ),
}


def lasting(chain: Chain, end: float, step: float) -> Chain:
    return replace(chain, timed=f"{chain.timed}\nspan: {{end: {end} s, step: {step} s}}")


@pytest.mark.parametrize("name", CASES)
def test_every_physics_has_its_error(write_model: Write, shared_dir: Path, name: str) -> None:
    """The estimate follows the error of each physics, whatever the time step."""
    found = []
    for folder, end, step in (("long", 0.1, 0.05), ("tiny", 2e-5, 1e-5)):
        chain = lasting(CASES[name], end, step)
        rounds, manifest = solve_chain_in_time(
            write_model, shared_dir / folder, chain, 0.25, TWICE
        )
        assert set(rounds) == set(chain.exact())
        for of in rounds.values():
            assert of.steps == [2, 2]
            assert all(0.75 < value < 1.2 for value in of.efficiency)
            assert of.errors[1] < 0.7 * of.errors[0]
        last = manifest["engine"]["adaptive"]["rounds"][-1]
        assert set(last["physics"]) == set(rounds)
        assert last["estimated_relative_energy_error"] == max(
            entry["estimated_relative_energy_error"] for entry in last["physics"].values()
        )
        found.append([of.efficiency for of in rounds.values()])
    for long, tiny in zip(*found, strict=True):
        assert tiny == pytest.approx(long, rel=0.05)


def test_the_corner_takes_the_cells_with_steps_of_any_length(
    write_model: Write, shared_dir: Path
) -> None:
    """Joule heating with adaptive time steps; the potential is singular at the corner."""
    timed = "span: {end: 0.2 s, step: 0.1 s}\nadaptive: {tolerance: 1e-3}"
    chain = Chain("corner", timed=timed)
    refined, manifest = solve_chain_in_time(
        write_model, shared_dir / "a", chain, 0.25, "target_energy_error: 0.05"
    )
    assert manifest["engine"]["adaptive"]["target_reached"]
    once = "target_energy_error: 0.99"
    uniform, _ = solve_chain_in_time(write_model, shared_dir / "b", chain, 0.0625, once)
    potential, plain = refined["electric"], uniform["electric"]
    assert potential.steps[-1] == refined["heat"].steps[-1] > 2
    assert potential.unknowns[-1] < plain.unknowns[0] / 2
    assert potential.errors[-1] < 1.1 * plain.errors[0]
