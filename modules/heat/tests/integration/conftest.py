"""Fixtures for the heat integration tests; they also run under ``mpirun -n 2``."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

pytest.importorskip("dolfinx")


@pytest.fixture
def shared_dir(tmp_path: Path) -> Path:
    """A folder seen by every MPI process (rank 0's ``tmp_path``)."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    return Path(comm.bcast(str(tmp_path) if comm.rank == 0 else None, root=0))


@pytest.fixture
def write_model(shared_dir: Path) -> Callable[[str, str], Path]:
    """Write a model file once (rank 0) and return its path on every process."""
    from mpi4py import MPI

    def write(name: str, text: str) -> Path:
        path = shared_dir / f"{name}.yaml"
        if MPI.COMM_WORLD.rank == 0:
            path.write_text(text, encoding="utf-8")
        MPI.COMM_WORLD.barrier()
        return path

    return write


Box = tuple[str, tuple[float, float, float], tuple[float, float, float]]
"""A named box: CAD name, origin and size, in mm."""


def write_step(path: Path, boxes: list[Box]) -> Path:
    """Write boxes to a STEP file (in mm) whose products carry the boxes' names.

    Gmsh does not write entity names to STEP, so the product names it writes
    (``Open CASCADE STEP translator <version> <k>`` for one solid or the
    assembly, ``... <k>.<n>`` for its n-th part; ``k`` grows with each file
    written in the process) are replaced in the file text, as a CAD
    program would have written them. An empty name keeps Gmsh's default.
    """
    import re

    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        # OpenCASCADE keeps the unit of the last import in the process (m, after the CAD
        # mesher ran); without this the boxes would be written as metres.
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
        for _, origin, size in boxes:
            gmsh.model.occ.addBox(*origin, *size)
        gmsh.model.occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()
    # Part n of an assembly is "<k>.<n>"; a lone solid is "<k>" (as is an assembly, kept).
    names = {str(n): name for n, (name, _, _) in enumerate(boxes, start=1)}
    lone = boxes[0][0] if len(boxes) == 1 else ""

    def rename(match: re.Match[str]) -> str:
        part = match.group(1)
        name = lone if part is None else names[part]
        return f"'{name}'" if name else match.group(0)

    text = path.read_text(encoding="utf-8")
    pattern = r"'Open CASCADE STEP translator [0-9.]+ \d+(?:\.(\d+))?'"
    path.write_text(re.sub(pattern, rename, text), encoding="utf-8")
    return path


@pytest.fixture
def step_file(shared_dir: Path) -> Callable[[str, list[Box]], Path]:
    """Write a STEP file once (rank 0) and return its path on every process."""
    from mpi4py import MPI

    def write(name: str, boxes: list[Box]) -> Path:
        path = shared_dir / f"{name}.step"
        if MPI.COMM_WORLD.rank == 0:
            write_step(path, boxes)
        MPI.COMM_WORLD.barrier()
        return path

    return write
