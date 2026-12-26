"""Conduction in a part whose sizes are cells of a FreeCAD document (ADR 0067 §2).

FreeCAD recomputes the part, so the tests are skipped where it is not installed, unless
``OMPHYS_FREECADCMD`` names it (the weekly FreeCAD job). Also under ``mpirun -n 2``.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.infrastructure.freecad.document import FreeCadError
from omphys.infrastructure.freecad.recompute import EXECUTABLE_VARIABLE, find_freecad
from omphys.interfaces.api import run, sweep

pytestmark = pytest.mark.integration

if not os.environ.get(EXECUTABLE_VARIABLE):
    try:
        find_freecad()
    except FreeCadError as missing:
        pytest.skip(str(missing), allow_module_level=True)

DATA = Path(__file__).parents[4] / "core" / "tests" / "data" / "freecad"
CONDUCTIVITY = 2.0
AREA = 20e-3 * 5e-3
RESISTANCE = 1e-3

MODEL = """\
schema_version: 1
name: bar
parameters: {{length: 40 mm, radius: 3 mm, hot: 400 K}}
sweep: {{parameters: {swept}}}
geometry:
  space: 3d
  regions: {regions}
  boundaries: [heated, cooled]
  interfaces: {interfaces}
  source: {source}
mesh: {{max_size: 4 mm}}
materials:
  foam: {{regions: {regions}, properties: {{thermal_conductivity: 2 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions: {conditions}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

HOT: dict[str, Any] = {"type": "temperature", "boundaries": "heated", "temperature": "$hot"}
COLD: dict[str, Any] = {"type": "temperature", "boundaries": "cooled", "temperature": "300 K"}


def _bar(swept: dict[str, list[str]]) -> str:
    """Write the foam alone: a bar between the plane x = 0 and the binder of its other end."""
    source = {
        "freecad": str(DATA / "part.FCStd"),
        "regions": {"foam": "Foam"},
        "boundaries": {"heated": {"plane": {"x": "0 mm"}}, "cooled": "Cooled"},
        "cells": {"width": "$length", "hole_radius": "$radius"},
    }
    return MODEL.format(
        swept=json.dumps(swept),
        regions="[foam]",
        interfaces="{}",
        source=json.dumps(source),
        conditions=json.dumps([HOT, COLD]),
    )


def _flow(manifest: Any, boundary: str) -> float:
    values = {  # an interface has one for each direction
        abs(float(entry["value"]))
        for entry in manifest["boundary_quantities"]
        if entry["boundary"] == boundary and entry["name"] == "heat_flow"
    }
    return max(values)


def test_a_sweep_of_a_length_has_the_flows_of_the_wall(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """``k A (T1 - T2) / L``, exact for linear elements; equal sizes are recomputed once."""
    swept = {"length": ["40 mm", "50 mm", "25 mm"], "hot": ["400 K", "350 K"]}
    report = sweep(write_model("bar", _bar(swept)), shared_dir / "bar")
    assert report.ok, [str(p) for p in report.problems]
    assert len(report.points) == 6
    for point in report.points:
        values = {name: value.si_value for name, value in point.task.point.values}
        assert point.manifest is not None
        exact = CONDUCTIVITY * AREA * (values["hot"] - 300) / values["length"]
        assert _flow(point.manifest, "cooled") == pytest.approx(exact, rel=1e-8)
        geometry = point.manifest["geometry"]
        assert ("recomputed_with" in geometry) is (values["length"] != 0.04)
        assert geometry["cells"]["width"]["in_file"] == "40 mm"
        assert len(geometry["sha256"]) == 64


def test_a_geometry_that_fails_fails_its_point_only(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = _bar({"length": ["40 mm", "-5 mm", "50 mm"]})
    report = sweep(write_model("bad", text), shared_dir / "bad")
    assert [point.ok for point in report.points] == [True, False, True]
    [problem] = report.points[1].problems
    assert "with width = -5 mm: part.FCStd: Foam could not be computed by FreeCAD" in problem


def test_a_contact_follows_the_part(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """What enters the plate crosses the contact, less the hole, and leaves the foam."""
    source = {
        "freecad": str(DATA / "part.FCStd"),
        "regions": {"plate": "Plate", "foam": "Foam"},
        "boundaries": {"heated": "Heated", "cooled": "Cooled"},
        "interfaces": {"contact": "Contact"},
        "cells": {"width": "$length", "hole_radius": "$radius"},
    }
    contact = {
        "type": "thermal_contact",
        "boundaries": "contact",
        "contact_resistance": f"{RESISTANCE} m^2*K/W",
    }
    text = MODEL.format(
        swept='{"radius": ["3 mm", "4 mm"]}',
        regions="[plate, foam]",
        interfaces="{contact: {between: [plate, foam]}}",
        source=json.dumps(source),
        conditions=json.dumps([HOT, COLD, contact]),
    )
    report = run(
        write_model("stack", text),
        shared_dir / "stack",
        parameters={"length": "60 mm", "radius": "4 mm"},  # as --set
    )
    assert report.ok, [str(p) for p in report.problems]
    geometry = report.manifest["geometry"]
    hole = 3.141592653589793 * 4e-3**2
    area = geometry["interfaces"]["contact"]["area_m2"]
    assert area == pytest.approx(60e-3 * 20e-3 - hole, rel=1e-2)  # the mesh makes it a polygon
    flows = [_flow(report.manifest, name) for name in ("heated", "contact", "cooled")]
    assert flows == pytest.approx([flows[0]] * 3, rel=1e-8)
