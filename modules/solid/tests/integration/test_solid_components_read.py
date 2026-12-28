"""A solid's own displacement read by component, in a rate, an event and integrals (ADR 0063).

Without Poisson's effect the stretched bodies are strained uniformly, which the elements hold
exactly. Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import RunReport, run

pytestmark = pytest.mark.integration

BAR = """\
schema_version: 1
name: bar
geometry:
  space: 2d
  regions: [bar]
  boundaries: [left, right]
  source:
    primitive: rectangle
    size: [2 m, 0.5 m]
    sides: {left: xmin, right: xmax}
mesh: {max_size: 0.25 m}
materials:
  m: {regions: bar, properties: {youngs_modulus: 1 GPa, poissons_ratio: 0}}
physics:
  solid:
    type: solid_mechanics
    dynamics: quasi_static
    boundary_conditions:
      - {type: prescribed_displacement, boundaries: left, displacement_x: 0 m, displacement_y: 0 m}
      - {type: prescribed_displacement, boundaries: right,
         displacement_x: {expression: "2[mm/s]*t"}, displacement_y: 0 m}
probes: {middle: {point: [1 m, 0.25 m]}}
state_variables:
  slid: {physics: solid, unit: m*s, initial: 0 m*s, coupling: COUPLING, rate: displacement_x}
global_variables: {seen: {unit: m, initial: 0 m}, strain: {unit: "1", initial: 0}}
events:
  see: {physics: solid, at: {times: [0.5 s]}, set: seen, value: displacement_x, probe: middle}
  pull: {physics: solid, at: {times: [0.5 s]}, set: strain, value: "diff(displacement_x, x)",
         region: bar, aggregate: mean}
studies: {main: {steps: [{type: transient, span: {end: 1 s, step: 0.25 s}}]}}
output:
  formats: []
  region_aggregates: all
  region_integrals:
    moved: {expression: displacement_x}
    aside: {expression: displacement_y, operation: max}
    stretched: {expression: "diff(displacement_x, x)", operation: mean}
"""

RING = """\
schema_version: 1
name: ring
geometry:
  space: 2d_axisymmetric
  regions: [ring]
  boundaries: [inner, outer, ends]
  source:
    primitive: rectangle
    size: [1 m, 0.5 m]
    origin: [1 m, 0 m]
    sides: {inner: xmin, outer: xmax, ends: [ymin, ymax]}
mesh: {max_size: 0.25 m}
materials:
  m: {regions: ring, properties: {youngs_modulus: 1 GPa, poissons_ratio: 0}}
physics:
  solid:
    type: solid_mechanics
    boundary_conditions:
      - {type: prescribed_displacement, boundaries: inner, displacement_r: 1 mm}
      - {type: prescribed_displacement, boundaries: outer, displacement_r: 2 mm}
      - {type: prescribed_displacement, boundaries: ends, displacement_z: 0 m}
studies: {main: {steps: [{type: stationary}]}}
output:
  formats: []
  region_integrals:
    opened: {expression: displacement_r}
    wider: {expression: "diff(displacement_r, r)", operation: mean}
    lifted: {expression: displacement_z, operation: max}
"""


def _means(report: RunReport) -> dict[str, float]:
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    return {q.name: q.value for q in report.result.region_quantities if q.region is None}


@pytest.mark.parametrize("coupling", ["explicit", "implicit"])
def test_a_bar_pulled_at_one_end(
    coupling: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """The displacement is ``x t`` mm/s: its mean over time and space, by a rate, and its slope."""
    report = run(write_model("bar", BAR.replace("COUPLING", coupling)), shared_dir / "bar")
    found = _means(report)
    assert found["slid_mean"] == pytest.approx(0.5e-3, rel=1e-8)  # t^2/2 of the 1 mm/s in the mean
    assert found["moved"] == pytest.approx(1e-3 * 2 * 0.5, rel=1e-8)
    assert found["aside"] == pytest.approx(0, abs=1e-12)
    assert found["stretched"] == pytest.approx(1e-3, rel=1e-8)
    seen = {row["variable"]: row["value"] for row in report.manifest["engine"]["events"]}
    assert seen == pytest.approx({"seen": 0.5e-3, "strain": 0.5e-3}, rel=1e-8)


def test_a_ring_that_opens(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    """The displacement is ``r`` mm/m; the components are called by ``r`` and ``z``."""
    found = _means(run(write_model("ring", RING), shared_dir / "ring"))
    assert found["opened"] == pytest.approx(1e-3 * 2 * math.pi * 0.5 * (8 - 1) / 3, rel=1e-8)
    assert found["wider"] == pytest.approx(1e-3, rel=1e-8)
    assert found["lifted"] == pytest.approx(0, abs=1e-12)
