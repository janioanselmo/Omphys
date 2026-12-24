"""A boundary load given by an expression that is zero everywhere.

UFL simplifies its integral to a zero without the test function, and the heat flow through
the boundary failed with ``IndexError``. Such a load is the same as none.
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
name: zero_load
geometry:
  space: 2d
  regions: [plate]
  boundaries: [base, top]
  source: {{primitive: rectangle, size: [1 m, 1 m], sides: {{base: ymin, top: ymax}}}}
mesh: {{max_size: 0.5 m}}
materials:
  solid:
    regions: plate
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    initial: {{temperature: 300 K}}
    boundary_conditions:
      - {{type: temperature, boundaries: base, temperature: 300 K}}
      - {load}
    sources:
      - {{type: heat_source, regions: plate, power_density: 5 W/m^3}}
studies:
  main: {{steps: [{{{step}}}]}}
"""

ZERO_FLUX = "{type: heat_flux, boundaries: top, heat_flux: {expression: '0*x*1[W/m^3]'}}"
ZERO_CONVECTION = (
    "{type: convection, boundaries: top, external_temperature: 280 K, "
    "heat_transfer_coefficient: {expression: '1[W/(m^2*K)]*(-0.0)'}}"
)


@pytest.mark.parametrize("load", [ZERO_FLUX, ZERO_CONVECTION], ids=["flux", "convection"])
@pytest.mark.parametrize(
    "step",
    ["type: stationary", "type: transient, span: {end: 200 s, step: 50 s}"],
    ids=["stationary", "transient"],
)
def test_a_zero_load_is_no_load(
    load: str, step: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    path = write_model("zero", MODEL.format(load=load, step=step))
    report = run(path, shared_dir / "out")
    assert report.ok, report.problems
    assert report.result is not None
    flows = {str(q.boundary): q.value for q in report.result.boundary_quantities}
    # All the heat of the source (5 W per metre of depth) leaves through the base.
    assert flows["base"] == pytest.approx(5.0, rel=1e-3)
    assert flows["top"] == pytest.approx(0.0, abs=1e-9)
