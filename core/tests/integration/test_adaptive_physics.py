"""The error estimate of ``mesh.adaptive`` in each physics that takes it (ADR 0062).

A physics is refused unless its interface says ``adaptive_mesh=True``, and it may say so
only with a case here. ``quadrants`` has a jump of the coefficient between regions and a
singularity where they meet, ``u ~ r^(1/2)``: uniform meshes give a rate of 1/4. ``decay``
adds the reaction, and the velocity where the physics has one. For a transient step
(ADR 0071, ``adaptive_transient=True``) the same fields grow with the time, linearly, and the
estimate may not depend on the time step. Serial and ``mpirun -n 2``.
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
from transient_cases import solve_field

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


IN_TIME = [
    ("quadrants", "species"),
    ("decay", "bioheat"),
    ("quadrants", "pde"),
    ("quadrants", "pde-quasi-static"),
    ("cut", "currents"),
    ("quadrants", "electrostatics"),
    ("filled", "heat"),
]


@pytest.mark.parametrize(("case", "physics"), IN_TIME)
def test_in_a_transient_step(
    write: Callable[[str, str], Path], folder: Path, case: str, physics: str
) -> None:
    """The steps follow the field exactly, so all of the error is that of the mesh."""
    found = []
    spans = [("long", 0.1, 0.05), ("tiny", 2e-5, 1e-5)]
    if not PHYSICS[physics].source:  # quasi-static: the length of the step is not in the equation
        spans = spans[:1]
    for name, end, step in spans:
        rounds, _ = solve_field(
            write,
            folder / name,
            case,
            physics,
            f"span: {{end: {end} s, step: {step} s}}",
            size=0.25,
            settings="target_energy_error: 1e-6, max_rounds: 1, marking: 1",
        )
        assert rounds.steps == [2, 2]
        assert all(0.7 < value < 1.05 for value in rounds.efficiency)
        assert rounds.errors[1] < 0.75 * rounds.errors[0]
        found.append(rounds.efficiency)
    assert found[-1] == pytest.approx(found[0], rel=0.1)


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
    in_time = {
        name
        for name, physics in found.items()
        if isinstance(physics, ConfigurablePhysics) or physics.adaptive_transient
    }
    assert in_time == {PHYSICS[physics].type for _, physics in IN_TIME} | set(TYPES)
