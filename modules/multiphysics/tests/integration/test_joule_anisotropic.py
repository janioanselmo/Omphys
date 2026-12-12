r"""Joule heating with an anisotropic conductivity (ADR 0048): the source is E . sigma E.

A 2 m x 1 m plate with ``V = G x`` held on every side (exact at P1), the
conductivity given by principal values (5 and 1 S/m) rotated by 30 deg, the
temperature held at 300 K: the Joule power density is
:math:`\nabla V \cdot \sigma \nabla V = \sigma_{xx} G^2` everywhere (not
:math:`\sigma_1 G^2` nor a trace), so the reported ``joule_power`` is
:math:`\sigma_{xx} G^2 A` to round-off.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

PLATE = """\
schema_version: 1
name: joule_aniso
geometry:
  space: 2d
  regions: [plate]
  boundaries: [sides]
  source:
    primitive: rectangle
    size: [2 m, 1 m]
    sides: {sides: [xmin, xmax, ymin, ymax]}
mesh: {max_size: 0.25 m}
materials:
  m:
    regions: plate
    orientation: {angle: 30 deg}
    properties:
      electrical_conductivity: {principal: ["5 S/m", "1 S/m"]}
      thermal_conductivity: 10 W/(m*K)
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: electric_potential, boundaries: sides, electric_potential: {expression: "3[V/m]*x"}}
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: sides, temperature: 300 K}
couplings:
  joule: {type: joule_heating, physics: {electric: electric, heat: heat}}
studies:
  main: {steps: [{type: stationary}]}
"""


def test_joule_power_is_e_sigma_e(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    report = run(write_model("joule_aniso", PLATE), shared_dir / "joule_aniso")
    assert report.ok, [str(p) for p in report.problems]
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    sigma_xx = 5 * c * c + 1 * s * s
    [entry] = report.result.info["coupling"]
    power = {q["region"]: q["value"] for q in entry["quantities"] if q["name"] == "joule_power"}
    assert power[None] == pytest.approx(sigma_xx * 3.0**2 * 2.0, rel=1e-9)
