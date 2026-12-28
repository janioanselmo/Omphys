"""A slow fluid of low viscosity in a wide cavity: the first factorisation fails (``direct``).

MUMPS runs out of the memory it estimated, because the velocity and the pressure differ by many
orders of magnitude; the solver then scales the two alike. Without inertia the velocity does not
depend on the viscosity and the pressure is proportional to it: the cavity with 1e-5 Pa s against
the same one with 100 Pa s, which needs nothing. Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from omphys.infrastructure.fenicsx import direct
from omphys.interfaces.api import RunReport

pytestmark = pytest.mark.integration

Solve = Callable[[str, str], tuple[RunReport, dict[str, Any]]]

SPEED = 1.0e-9  # m/s: a Reynolds number of 0.01 with the low viscosity
SIZE = 100.0  # m
MODEL = f"""\
schema_version: 1
name: cavity
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [{SIZE} m, {SIZE} m]
    sides: {{left: xmin, right: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: CELL m}}
MOREmaterials:
  m: {{regions: fluid, properties: {{density: 1 kg/m^3, dynamic_viscosity: MU Pa*s}}}}
physics:
  flow:
    type: laminar_flow
    options: {{inertia: "INERTIA"}}
    initial: {{velocity: 0 m/s}}
    boundary_conditions:
      - {{type: wall, boundaries: SIDES}}
      - {{type: wall, boundaries: top, wall_velocity_x: {{expression: "LID"}}}}
POINT
studies:
  main: {{steps: [STEP]}}
"""


def _model(viscosity: float, **changes: str) -> str:
    values = {
        "CELL": "17",
        "MORE": "",
        "INERTIA": "false",
        "SIDES": "[left, right, bottom]",
        "LID": f"{SPEED!r}[m/s]",
        "POINT": "",
        "STEP": "{type: stationary}",
    } | changes
    text = MODEL.replace("MU", repr(viscosity))
    for name, value in values.items():
        text = text.replace(name, value)
    return text


def _numbers(report: RunReport, viscosity: float) -> dict[str, float]:
    """Ranges of the fields and forces of the walls, over what the lid and the size give."""
    assert report.result is not None
    unit = {"velocity": SPEED, "pressure": SPEED * viscosity / SIZE}
    found = {}
    for f in report.result.fields:
        found[f"{f.name} min"] = f.minimum / unit[f.name]
        found[f"{f.name} max"] = f.maximum / unit[f.name]
    for q in report.result.boundary_quantities:
        if q.name.startswith("force"):
            found[f"{q.name} {q.boundary}"] = q.value / (SPEED * viscosity)
    return found


def _notes(report: RunReport) -> list[str]:
    return [n for n in report.manifest["engine"].get("notes", []) if "MUMPS" in n]


@pytest.mark.parametrize("inertia", ["false", "true"])
def test_a_wide_cavity(solve: Solve, inertia: str) -> None:
    found = []
    for viscosity in (100.0, 1.0e-5):
        report, _ = solve(f"{inertia}_{viscosity:g}", _model(viscosity, INERTIA=inertia))
        found.append(_numbers(report, viscosity))
        notes = _notes(report)
        assert len(notes) == (viscosity < 1)
        assert all("repeated with the fields scaled to the same size" in n for n in notes)
    print(f"cavities, inertia {inertia}: {found}")
    assert found[1] == pytest.approx(found[0], abs=1e-9 if inertia == "false" else 1e-1)
    assert found[1]["velocity max"] == pytest.approx(1.0, rel=1e-12)  # that of the lid


CASES = {
    "free level": {},
    "pressure point": {
        "POINT": "      - {type: pressure_point, boundaries: bottom, point_x: 0 m, point_y: 0 m, "
        "pressure: 3e-15 Pa}"
    },
    "periodic": {
        "MORE": "constraints:\n  sides: {type: periodic, source: left, target: right, "
        "translation: [100 m, 0 m]}\n",
        "SIDES": "bottom",
        "LID": f"{SPEED!r}[m/s]*(1 + sin(pi*x/50[m]))",
    },
    "transient": {
        "STEP": "{type: transient, scheme: backward_euler, span: {end: 3e9 s, step: 1e9 s}}"
    },
    "newton": {"INERTIA": "true"},
}


@pytest.mark.parametrize("case", CASES)
def test_scaled_or_with_more_memory(
    solve: Solve, case: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both ways past the failure give the same fields, forces and level of the pressure."""
    text = _model(1.0e-5, CELL="10", **CASES[case])
    scaled, _ = solve("scaled", text)
    [note] = _notes(scaled)
    assert "scaled to the same size" in note
    monkeypatch.setattr(direct, "block_scales", lambda matrix, sizes: [1.0] * len(sizes))
    larger, _ = solve("larger", text)
    [note] = _notes(larger)
    assert "with a margin of up to" in note
    found, expected = _numbers(scaled, 1.0e-5), _numbers(larger, 1.0e-5)
    print(f"{case}: largest difference {max(abs(found[k] - expected[k]) for k in found)}, {found}")
    assert found == pytest.approx(expected, rel=1e-8, abs=1e-8)
