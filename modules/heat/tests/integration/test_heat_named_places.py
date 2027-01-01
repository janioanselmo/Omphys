"""The names of regions and boundaries beside the VTK files of a run, by the nodes that have them.

Each name must have the nodes of the field's own files that are in its place, and no other, on
every kind of geometry, on curved cells and on a mesh that was refined. Also run under
``mpirun -n 2``.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [{regions}]
  boundaries: [{boundaries}]
{geometry}
mesh: {{{mesh}}}
materials:
  a: {{regions: [{regions}], properties: {{thermal_conductivity: 1 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [{boundaries}], temperature: 300 K}}
    sources:
      - {{type: heat_source, regions: [{regions}], power_density: 1 W/m^3}}
studies:
  main: {{steps: [{{type: stationary}}]}}
output: {{formats: {formats}}}
"""

WALL = """\
  interfaces: {joint: {between: [left, right]}}
  source:
    primitive: interval
    layers: {left: 1 m, right: 2 m}
    sides: {hot: xmin, cold: xmax}"""
ROUND = """\
  interfaces: {{joint: {{between: [core, shell]}}}}
  source:
    shapes:
      large: {{primitive: {primitive}, radius: 1 m}}
      small: {{primitive: {primitive}, radius: 0.5 m}}
    regions: {{core: small, shell: {{difference: [large, small]}}}}
    boundaries: {{skin: large.outer}}"""
TUBE = """\
  source:
    shapes:
      low: {primitive: rectangle, origin: [1 m, 0 m], size: [1 m, 1 m]}
      high: {primitive: rectangle, origin: [1 m, 1 m], size: [1 m, 1 m]}
    regions: {low: low, high: high}
    boundaries: {bore: [low.xmin, high.xmin], base: low.ymin}"""
SQUARE = """\
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {walls: [xmin, xmax], base: ymin}"""

Where = Callable[[np.ndarray], np.ndarray]


def _x(points: np.ndarray) -> np.ndarray:
    return points[:, 0]


def _r(points: np.ndarray) -> np.ndarray:
    return np.linalg.norm(points, axis=1)


NEAR = 1e-9
ROUND_PLACES: dict[str, Where] = {
    "core": lambda p: _r(p) < 0.5 + NEAR,
    "shell": lambda p: _r(p) > 0.5 - NEAR,
    "skin": lambda p: _r(p) > 1 - NEAR,
    "joint": lambda p: abs(_r(p) - 0.5) < NEAR,
}
CASES: dict[str, tuple[dict[str, str], dict[str, Where]]] = {
    "interval": (
        {
            "space": "1d",
            "regions": "left, right",
            "boundaries": "hot, cold",
            "geometry": WALL,
            "mesh": "max_size: 0.25 m",
        },
        {
            "left": lambda p: _x(p) < 1 + NEAR,
            "right": lambda p: _x(p) > 1 - NEAR,
            "hot": lambda p: _x(p) < NEAR,
            "cold": lambda p: _x(p) > 3 - NEAR,
            "joint": lambda p: abs(_x(p) - 1) < NEAR,
        },
    ),
    "disk": (
        {
            "space": "2d",
            "regions": "core, shell",
            "boundaries": "skin",
            "geometry": ROUND.format(primitive="disk"),
            "mesh": "max_size: 0.2 m, geometric_order: 2",
        },
        ROUND_PLACES,
    ),
    "refined disk": (
        {
            "space": "2d",
            "regions": "core, shell",
            "boundaries": "skin",
            "geometry": ROUND.format(primitive="disk"),
            "mesh": (
                "max_size: 0.5 m, geometric_order: 2, "
                "adaptive: {target_energy_error: 1e-4, max_rounds: 2}"
            ),
        },
        ROUND_PLACES,
    ),
    "sphere": (
        {
            "space": "3d",
            "regions": "core, shell",
            "boundaries": "skin",
            "geometry": ROUND.format(primitive="sphere"),
            "mesh": "max_size: 0.4 m",
        },
        ROUND_PLACES,
    ),
    "tube": (
        {
            "space": "2d_axisymmetric",
            "regions": "low, high",
            "boundaries": "bore, base",
            "geometry": TUBE,
            "mesh": "max_size: 0.25 m",
        },
        {
            "low": lambda p: p[:, 1] < 1 + NEAR,
            "high": lambda p: p[:, 1] > 1 - NEAR,
            "bore": lambda p: _x(p) < 1 + NEAR,
            "base": lambda p: p[:, 1] < NEAR,
        },
    ),
    "square": (
        {
            "space": "2d",
            "regions": "plate",
            "boundaries": "walls, base",
            "geometry": SQUARE,
            "mesh": "max_size: 0.25 m",
        },
        {
            "walls": lambda p: (_x(p) < NEAR) | (_x(p) > 1 - NEAR),
            "base": lambda p: p[:, 1] < NEAR,
        },
    ),
}


def _nodes_of_the_files(folder: Path) -> np.ndarray:
    """Return the places that the pieces of the field have, each once."""
    found = []
    for piece in sorted(folder.glob("main_heat_p*_000000.vtu")):
        points = next(ET.parse(piece).getroot().iter("Points"))
        text = next(points.iter("DataArray")).text or ""
        found.append(np.array(text.split(), dtype=np.float64).reshape(-1, 3))
    return _sorted(np.concatenate(found))


def _sorted(points: np.ndarray) -> np.ndarray:
    return np.unique(np.round(points, 10) + 0.0, axis=0)


@pytest.mark.parametrize("case", CASES)
def test_each_name_has_the_nodes_that_are_in_its_place(
    case: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    values, places = CASES[case]
    case = case.replace(" ", "_")
    out = shared_dir / "out"
    report = run(write_model(case, MODEL.format(name=case, formats="vtk", **values)), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None

    file = out / f"{case}_names.npz"
    assert report.result.files[-1] == file
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    names = manifest["names"]
    assert names["file"] == str(file) == manifest["files"][-1]
    regions = names["regions"]
    sides = names["boundaries"] | names.get("interfaces", {})
    assert list(regions) == values["regions"].split(", ")
    assert list(names["boundaries"]) == values["boundaries"].split(", ")
    assert ("interfaces" in names) == ("joint" in places)

    nodes = _nodes_of_the_files(out)
    with np.load(file, allow_pickle=False) as data:
        kept = {name: data[name] for name in data.files}
    assert len(np.unique(kept["points"], axis=0)) == len(kept["points"])  # each node once
    if len(regions) == 1:
        assert not len(kept["region_nodes"])  # every node is in it
        regions = {}
    for kind, tags in (("region", regions), ("boundary", sides)):
        assert set(kept[f"{kind}_tags"]) == set(tags.values())
        for name, tag in tags.items():
            own = kept["points"][kept[f"{kind}_nodes"][kept[f"{kind}_tags"] == tag]]
            np.testing.assert_array_equal(_sorted(own), nodes[places[name](nodes)], err_msg=name)


@pytest.mark.parametrize("formats", ["xdmf", "[]"])
def test_without_vtk_there_is_no_file_of_names(
    formats: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    out = shared_dir / "out"
    text = MODEL.format(name="plain", formats=formats, **CASES["square"][0])
    report = run(write_model("plain", text), out)
    assert report.ok, [str(p) for p in report.problems]
    assert not (out / "plain_names.npz").exists()
    assert "names" not in json.loads((out / "manifest.json").read_text(encoding="utf-8"))
