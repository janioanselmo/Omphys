"""The error estimate of ``mesh.adaptive`` in each physics that takes it (ADR 0062).

A physics is refused unless its interface says ``adaptive_mesh=True``, and it may say so
only with a case here. ``quadrants`` has a jump of the coefficient between regions and a
singularity where they meet, ``u ~ r^(1/2)``: uniform meshes give a rate of 1/4. ``decay``
adds the reaction, and the velocity where the physics has one. Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

import pytest

pytest.importorskip("dolfinx")

sys.path.insert(
    0, str(Path(__file__).resolve().parents[3] / "benchmarks" / "verification" / "adaptive_mesh")
)

from adaptive_cases import PHYSICS, solve
from elastic_cases import TYPES

pytestmark = pytest.mark.integration


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """A folder seen by every MPI process."""
    from mpi4py import MPI

    return Path(MPI.COMM_WORLD.bcast(str(tmp_path), root=0))


@pytest.fixture
def write(folder: Path) -> Callable[[str, str], Path]:
    from mpi4py import MPI

    def once(name: str, text: str) -> Path:
        path = folder / f"{name}.yaml"
        if MPI.COMM_WORLD.rank == 0:
            path.write_text(text, encoding="utf-8")
        MPI.COMM_WORLD.barrier()
        return path

    return once


@pytest.mark.parametrize("physics", ["heat", "currents", "electrostatics", "species", "pde"])
def test_a_jump_of_the_coefficient(
    write: Callable[[str, str], Path], folder: Path, physics: str
) -> None:
    settings = "target_energy_error: 1e-3, max_cells: 1200"
    rounds, manifest = solve(write, folder / "out", "quadrants", physics, settings=settings)
    assert rounds.rate > 0.47
    assert all(0.65 < value < 1.15 for value in rounds.efficiency)
    assert set(manifest["mesh"]["quality"]["regions"]) == {"first", "second", "third", "fourth"}


@pytest.mark.parametrize("physics", ["bioheat", "species", "pde"])
def test_a_reaction_and_a_velocity(
    write: Callable[[str, str], Path], folder: Path, physics: str
) -> None:
    settings = "target_energy_error: 1e-3, max_cells: 1200"
    rounds, _ = solve(write, folder / "out", "decay", physics, settings=settings)
    assert rounds.rate > 0.45
    assert all(0.65 < value < 1.2 for value in rounds.efficiency)


@pytest.mark.parametrize("physics", ["currents", "electrostatics", "species", "pde"])
def test_part_of_the_regions(
    write: Callable[[str, str], Path], folder: Path, physics: str
) -> None:
    """With an insulated cut; heat transfer has more cases in its module."""
    settings = "target_energy_error: 1e-3, max_cells: 800"
    rounds, _ = solve(write, folder / "out", "cut", physics, settings=settings)
    assert rounds.rate > 0.47
    assert all(0.7 < value < 1.15 for value in rounds.efficiency)


def test_a_perfusion_in_part_of_the_regions(
    write: Callable[[str, str], Path], folder: Path
) -> None:
    settings = "target_energy_error: 1e-3, max_cells: 1200"
    rounds, _ = solve(write, folder / "out", "filled-decay", "bioheat", settings=settings)
    assert rounds.rate > 0.45
    assert all(0.65 < value < 1.2 for value in rounds.efficiency)


def test_every_physics_that_takes_it_has_a_case_here() -> None:
    """Refused unless verified: the flag and the cases go together.

    Those of elasticity are run by ``test_solid_adaptive_mesh.py``, in its module.
    """
    from omphys.domain.physics import ConfigurablePhysics
    from omphys.infrastructure.plugins import EntryPointPhysicsCatalog

    catalog = EntryPointPhysicsCatalog()
    found = {name: catalog.get(name) for name in catalog.names()}
    # a physics configured by the model has no flag before its configuration: it needs a case
    flagged = {
        name
        for name, physics in found.items()
        if isinstance(physics, ConfigurablePhysics) or physics.adaptive_mesh
    }
    assert flagged == {of.type for of in PHYSICS.values()} | set(TYPES)
