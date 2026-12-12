"""An interval with a layer of a few nanometres meshes (a cell membrane between electrolytes).

Gmsh merges points closer than its geometry tolerance (1e-8 m by default): a 5 nm
layer collapsed to a point and Gmsh failed with "Could not create line". The
primitive mesher now lowers the tolerance below the smallest length.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.interfaces.api import validate

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")
pytest.importorskip("gmsh")

MODEL = """\
schema_version: 1
name: membrane
geometry:
  space: 1d
  regions: [left, membrane, right]
  boundaries: [anode, cathode]
mesh: {max_size: 50 nm}
materials:
  m: {regions: [left, membrane, right], properties: {thermal_conductivity: 1 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: anode, temperature: 300 K}
studies:
  main: {steps: [{type: stationary}]}
"""

SOURCE = {
    "primitive": "interval",
    "layers": {"left": "1 um", "membrane": "5 nm", "right": "1 um"},
    "sides": {"anode": "xmin", "cathode": "xmax"},
}


def test_a_layer_of_five_nanometres_is_meshed(tmp_path: Path) -> None:
    import numpy as np
    from mpi4py import MPI

    from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher

    path = tmp_path / "membrane.yaml"
    path.write_text(MODEL, encoding="utf-8")
    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    meshed = GmshPrimitiveMesher().mesh(report.model, SOURCE, tmp_path)
    handle = meshed.handle
    tags = handle.cell_tags
    assert tags is not None
    membrane = 2  # regions are tagged from 1 in the order of geometry.regions
    x = handle.mesh.geometry.x[:, 0]
    local = float(x.max(initial=-np.inf)) if x.size else -np.inf
    assert handle.mesh.comm.allreduce(local, op=MPI.MAX) == pytest.approx(2.005e-6, rel=1e-12)
    cells = handle.mesh.comm.allreduce(int(np.count_nonzero(tags.values == membrane)))
    assert cells >= 1
