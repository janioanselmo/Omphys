"""The natural modes of a solid with Rayleigh damping are the undamped ones, and the run says so.

Up to 1.3.1 they were given without a word (ADR 0051, note on damped modes).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [body]
  boundaries: [left]
  source: {{primitive: rectangle, size: [1 m, 0.2 m], sides: {{left: [xmin]}}}}
mesh: {{max_size: 0.1 m}}
materials:
  steel:
    regions: [body]
    properties: {{youngs_modulus: 200 GPa, poissons_ratio: 0.3, density: 7800 kg/m^3}}
physics:
  solid:
    type: solid_mechanics
{damping}    boundary_conditions: [{{type: fixed, boundaries: left}}]
studies:
  modes: {{steps: [{{type: eigenfrequency, modes: 2}}]}}
"""
STRONG = "    damping: {rayleigh: {mass: 1000 1/s}}\n"


def test_the_run_says_that_rayleigh_damping_is_not_used(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    reports = {}
    for name, damping in (("undamped", ""), ("rayleigh", STRONG)):
        text = MODEL.format(name=name, damping=damping)
        reports[name] = run(write_model(name, text), shared_dir / name)
        assert reports[name].ok, [str(p) for p in reports[name].problems]
    one, other = (
        [mode["frequency"] for mode in reports[name].manifest["modes"]] for name in reports
    )
    assert one == pytest.approx(other, rel=1e-9)
    said = {
        name: [n for n in report.manifest["engine"]["notes"] if "Rayleigh damping is not" in n]
        for name, report in reports.items()
    }
    assert not said["undamped"]
    assert len(said["rayleigh"]) == 1 and "undamped ones" in said["rayleigh"][0]
