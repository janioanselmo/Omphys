"""Runs repeated in one Python process give back their meshes (and MPI communicators).

The mesh of a finished run stays in reference cycles of dolfinx and UFL objects, with 7
to 28 MPI communicators per run; MPICH has 2048 in all. The next mesh collects them.
"""

from __future__ import annotations

import gc
import weakref
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

WALL = """\
schema_version: 1
name: wall
geometry:
  space: 2d
  regions: [wall]
  boundaries: [hot, cold]
  source: {primitive: rectangle, size: [1 m, 1 m], sides: {hot: xmin, cold: xmax}}
mesh: {max_size: 0.25 m}
materials:
  m: {regions: wall, properties: {thermal_conductivity: 1 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: 400 K}
      - {type: temperature, boundaries: cold, temperature: 300 K}
studies:
  steady: {steps: [{type: stationary}]}
"""


def test_a_new_run_frees_the_mesh_of_the_one_before(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    path = write_model("wall", WALL)
    enabled = gc.isenabled()
    gc.disable()  # only the collection of the mesher may free them
    try:
        meshes = []
        for _ in range(3):
            report = run(path, shared_dir / "wall")
            assert report.ok, [str(p) for p in report.problems]
            assert report.mesh is not None
            meshes.append(weakref.ref(report.mesh.handle.mesh))
            del report
        assert [mesh() is None for mesh in meshes[:-1]] == [True, True]
    finally:
        if enabled:
            gc.enable()
