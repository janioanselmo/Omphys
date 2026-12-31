"""A stationary solid gives the same with a density that nothing reads, or with none.

The rule that lets the model have it is in ``PhysicsInterface.may_read``; the solver refuses by
itself a table that some form does read.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")

MODEL = """\
schema_version: 1
name: loaded
geometry:
  space: 3d
  regions: [body]
  boundaries: [held, free]
  source: {primitive: box, size: [1 m, 0.2 m, 0.2 m], sides: {held: xmin, free: xmax}}
mesh: {max_size: 0.1 m}
materials:
  m:
    regions: body
    library: ceramics/alumina_995
    properties: {youngs_modulus: 370 GPa, poissons_ratio: 0.22}
physics:
  solid:
    type: solid_mechanics
    boundary_conditions:
      - {type: fixed, boundaries: held}
      - {type: pressure, boundaries: free, pressure: 1 MPa}
studies:
  main: {steps: [{type: stationary}]}
"""


def test_a_density_that_nothing_reads_changes_nothing(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    found = []
    for name, text in (
        ("table", MODEL),
        ("none", MODEL.replace("    library: ceramics/alumina_995\n", "")),
    ):
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, report.problems
        assert report.result is not None
        assert not report.result.warnings
        found.append({(f.physics, f.name): (f.minimum, f.maximum) for f in report.result.fields})
    assert found[0].keys() == found[1].keys()
    for key, limits in found[0].items():
        assert limits == pytest.approx(found[1][key], rel=1e-10, abs=1e-18), key
