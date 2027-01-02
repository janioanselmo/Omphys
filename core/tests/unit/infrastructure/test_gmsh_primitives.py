"""geometry.source checks of the Gmsh primitive mesher (no Gmsh needed: they run before it)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from omphys.application.dto.convert import ROUND_FIELDS, STRAIGHT_PRIMITIVES
from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.infrastructure.gmsh.primitives import (
    PRIMITIVES_KEY,
    GmshPrimitiveMesher,
    PrimitiveSource,
    parse_source,
)
from omphys.interfaces.api import validate

TEMPLATE = """\
schema_version: 2
name: part
geometry: {{space: {space}, regions: {regions}, boundaries: [hot, cold]}}
{mesh}
materials:
  steel: {{regions: {regions}, properties: {{thermal_conductivity: 16 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [hot], temperature: 100 degC}}
      - {{type: temperature, boundaries: [cold], temperature: 0 degC}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _model(
    tmp_path: Path, space: str = "3d", regions: str = "[body]", mesh: str = ""
) -> SimulationModel:
    path = tmp_path / "model.yaml"
    path.write_text(TEMPLATE.format(space=space, regions=regions, mesh=mesh), encoding="utf-8")
    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    return report.model


BOX: dict[str, Any] = {
    "primitive": "box",
    "size": ["10 cm", "10 cm", "1 cm"],
    "sides": {"hot": "zmin", "cold": ["zmax"]},
}


def test_valid_source_accepts_a_single_side_as_text(tmp_path: Path) -> None:
    spec = parse_source(_model(tmp_path), BOX)
    assert spec.primitive == "box"
    assert spec.sides == {"hot": ["zmin"], "cold": ["zmax"]}


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (None, "geometry.source is required"),
        ({**BOX, "primitive": "torus"}, "geometry.source.primitive"),
        ({**BOX, "primitive": "sphere"}, "a sphere takes radius .*size does not apply"),
        ({**BOX, "colour": "red"}, "geometry.source.colour"),
        ({**BOX, "sides": {"hot": "zmin", "cold": "front"}}, "geometry.source.sides.cold"),
        ({**BOX, "sides": {"hot": "zmin", "cold": "top"}}, "side top does not exist on a box"),
        ({**BOX, "primitive": "rectangle"}, "primitive rectangle does not fit space 3d"),
        ({**BOX, "sides": {"hot": "zmin"}}, "missing: cold; not declared: -"),
        (
            {**BOX, "sides": {"hot": "zmin", "cold": "zmax", "side": "xmin"}},
            "missing: -; not declared: side",
        ),
        ({**BOX, "sides": {"hot": "zmin", "cold": ["zmax", "zmin"]}}, "side zmin is given to"),
    ],
)
def test_invalid_source(tmp_path: Path, source: dict[str, Any] | None, message: str) -> None:
    with pytest.raises(SimulationError, match=message.replace("(", r"\(")):
        parse_source(_model(tmp_path), source)


def test_side_must_exist_on_the_primitive(tmp_path: Path) -> None:
    source = {"primitive": "interval", "size": ["1 m"], "sides": {"hot": "xmin", "cold": "ymax"}}
    with pytest.raises(SimulationError, match="side ymax does not exist on a interval"):
        parse_source(_model(tmp_path, space="1d"), source)


def test_primitive_is_a_single_region(tmp_path: Path) -> None:
    model = _model(tmp_path, regions="[a, b]")
    with pytest.raises(SimulationError, match="single region, but the model declares 2"):
        parse_source(model, BOX)


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ({**BOX, "size": ["1 cm", "1 cm"]}, "size needs 3 value"),
        ({**BOX, "size": ["1 cm", "1 cm", "1 s"]}, "geometry.source.size"),
        ({**BOX, "origin": [0, 0]}, "origin needs 3 value"),
    ],
)
def test_mesher_checks_lengths(tmp_path: Path, source: dict[str, Any], message: str) -> None:
    with pytest.raises(SimulationError, match=message):
        GmshPrimitiveMesher().mesh(_model(tmp_path), source, tmp_path)


def test_mesher_rejects_hypercube_cells(tmp_path: Path) -> None:
    model = _model(tmp_path, mesh="mesh: {cell_shape: hypercube}")
    with pytest.raises(SimulationError, match="only simplex cells"):
        GmshPrimitiveMesher().mesh(model, BOX, tmp_path)


def test_mesher_accepts_second_order_cells(tmp_path: Path) -> None:
    model = _model(tmp_path, mesh="mesh: {geometric_order: 2}")
    assert GmshPrimitiveMesher().plan(model, BOX, tmp_path).dimension == 3


def test_axisymmetric_rectangle_must_lie_at_non_negative_radius(tmp_path: Path) -> None:
    model = _model(tmp_path, space="2d_axisymmetric")
    source = {
        "primitive": "rectangle",
        "size": ["1 cm", "5 cm"],
        "sides": {"hot": "xmax", "cold": "ymax"},
    }
    assert parse_source(model, {**source, "origin": ["2 mm", "0 m"]}).primitive == "rectangle"
    with pytest.raises(SimulationError, match=r"must lie at r >= 0 .* r = -0.001 m"):
        parse_source(model, {**source, "origin": ["-1 mm", "0 m"]})


@pytest.mark.parametrize("size", [["-2 cm", "5 cm"], ["0 m", "5 cm"]])
def test_primitive_sizes_must_be_positive(tmp_path: Path, size: list[str]) -> None:
    source = {"primitive": "rectangle", "size": size, "sides": {"hot": "xmax", "cold": "ymax"}}
    with pytest.raises(SimulationError, match="size must be positive"):
        parse_source(_model(tmp_path, space="2d_axisymmetric"), source)


# ------------------------------------------------------------- interval layers (ADR 0020, 6)

LAYERED = """\
schema_version: 2
name: wall
geometry:
  space: 1d
  regions: [copper, steel, brick]
  boundaries: [hot, cold]
{interfaces}materials:
  m: {{regions: [copper, steel, brick], properties: {{thermal_conductivity: 16 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [hot], temperature: 100 degC}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

LAYERS: dict[str, Any] = {
    "primitive": "interval",
    "layers": {"copper": "10 mm", "steel": "2 cm", "brick": "5 cm"},
    "sides": {"hot": "xmin", "cold": "xmax"},
}


def _layered(tmp_path: Path, interfaces: str = "") -> SimulationModel:
    path = tmp_path / "wall.yaml"
    path.write_text(LAYERED.format(interfaces=interfaces), encoding="utf-8")
    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    return report.model


def _without(source: dict[str, Any], key: str, **changes: Any) -> dict[str, Any]:
    return {**{k: v for k, v in source.items() if k != key}, **changes}


def test_layers_name_the_regions_in_order(tmp_path: Path) -> None:
    spec = parse_source(_layered(tmp_path), LAYERS)
    assert spec.size is None
    assert list(spec.layers or {}) == ["copper", "steel", "brick"]


def test_layers_with_interfaces_declared_in_the_model(tmp_path: Path) -> None:
    # Interfaces are not boundaries: sides name only the outer ones.
    interfaces = "  interfaces:\n    joint: {between: [copper, steel]}\n"
    spec = parse_source(_layered(tmp_path, interfaces), LAYERS)
    assert spec.sides == {"hot": ["xmin"], "cold": ["xmax"]}


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ({**LAYERS, "size": ["1 m"]}, "geometry.source: .*exactly one of size and layers"),
        (_without(LAYERS, "layers"), "exactly one of size and layers"),
        ({**LAYERS, "layers": {}}, "geometry.source.layers"),
        (
            {**LAYERS, "layers": {"copper": "1 mm", "steel": "1 mm"}},
            r"name every declared region .*missing: brick; not declared: -",
        ),
        (
            {**LAYERS, "layers": {"copper": "1 mm", "steel": "1 mm", "brick": "1 mm", "x": 1}},
            r"missing: -; not declared: x",
        ),
        (
            {**LAYERS, "layers": {"steel": "1 mm", "copper": "1 mm", "brick": "1 mm"}},
            r"order of geometry.regions \(copper, steel, brick\).*got steel, copper, brick",
        ),
        (
            {**LAYERS, "layers": {"copper": "0 mm", "steel": "1 mm", "brick": "1 mm"}},
            "layers.copper must be a positive length, got 0 mm",
        ),
        (
            {**LAYERS, "layers": {"copper": "1 mm", "steel": "-1 cm", "brick": "1 mm"}},
            "layers.steel must be a positive length",
        ),
        (
            {**LAYERS, "layers": {"copper": "1 mm", "steel": "1 s", "brick": "1 mm"}},
            "geometry.source.layers.steel",
        ),
        (
            {**LAYERS, "interfaces": {"joint": {"plane": {"x": "1 cm"}}}},
            "geometry.source.interfaces is not supported for primitives",
        ),
    ],
)
def test_invalid_layers(tmp_path: Path, source: dict[str, Any], message: str) -> None:
    with pytest.raises(SimulationError, match=message):
        parse_source(_layered(tmp_path), source)


def test_layers_only_on_an_interval(tmp_path: Path) -> None:
    source = _without(BOX, "size", layers={"a": "1 cm", "b": "1 cm"})
    with pytest.raises(
        SimulationError, match="only for the interval, disk and sphere primitives, not box"
    ):
        parse_source(_model(tmp_path, regions="[a, b]"), source)


def test_interval_without_layers_is_still_a_single_region(tmp_path: Path) -> None:
    source = _without(LAYERS, "layers", size=["1 m"])
    with pytest.raises(SimulationError, match="single region, but the model declares 3"):
        parse_source(_layered(tmp_path), source)


def test_a_field_of_a_round_primitive_does_not_stop_a_box(tmp_path: Path) -> None:
    """The validation warns of it; files with one were always accepted (ADR 0056)."""
    assert parse_source(_model(tmp_path), {**BOX, "radius": "1 cm"}).size == BOX["size"]


def test_the_warned_fields_are_those_that_the_schema_does_not_give() -> None:
    fields = PrimitiveSource.model_json_schema()["properties"]
    for kind in STRAIGHT_PRIMITIVES:
        ignored = {n for n, rule in fields.items() if kind not in rule.get(PRIMITIVES_KEY, [kind])}
        # The layers of a rectangle or a box are refused: they would take the place of its size.
        assert ignored - {"layers"} == set(ROUND_FIELDS)


def test_the_schema_says_which_primitives_take_each_field() -> None:
    fields = PrimitiveSource.model_json_schema()["properties"]
    assert fields["height"][PRIMITIVES_KEY] == {"cylinder": "required"}
    assert fields["size"][PRIMITIVES_KEY] == {
        "interval": "optional",  # or its layers
        "rectangle": "required",
        "box": "required",
    }
    assert set(fields["layers"][PRIMITIVES_KEY]) == {"interval", "disk", "sphere"}
    assert PRIMITIVES_KEY not in fields["sides"]
