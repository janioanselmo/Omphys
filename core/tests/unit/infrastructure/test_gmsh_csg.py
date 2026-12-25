"""geometry.source checks of shapes and booleans (ADR 0046); no Gmsh needed."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.domain.geometry import Space
from omphys.domain.model import SimulationModel
from omphys.infrastructure.gmsh.csg import (
    GmshCsgMesher,
    Shape,
    ShapeSource,
    build_shape,
    parse_csg_source,
)
from omphys.infrastructure.gmsh.mesher import builder_for
from omphys.infrastructure.gmsh.primitives import parse_source, round_geometry
from omphys.interfaces.api import model_schema, validate

TEMPLATE = """\
schema_version: 1
name: part
geometry:
  space: {space}
  regions: {regions}
  boundaries: [{boundaries}]
{interfaces}materials:
  steel: {{regions: {regions}, properties: {{thermal_conductivity: 16 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [{first}], temperature: 100 degC}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _model(
    tmp_path: Path,
    space: str = "3d",
    regions: str = "[shell]",
    boundaries: str = "inside, outside",
    interfaces: str = "",
) -> SimulationModel:
    path = tmp_path / "model.yaml"
    text = TEMPLATE.format(
        space=space,
        regions=regions,
        boundaries=boundaries,
        interfaces=interfaces,
        first=boundaries.split(",")[0],
    )
    path.write_text(text, encoding="utf-8")
    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    return report.model


SHELL: dict[str, Any] = {
    "shapes": {
        "ball": {"primitive": "sphere", "radius": "2 cm"},
        "hole": {"primitive": "sphere", "radius": "1 cm", "center": ["0 m", "0 m", "0 m"]},
    },
    "regions": {"shell": {"difference": ["ball", "hole"]}},
    "boundaries": {"inside": "hole.outer", "outside": ["ball.outer"]},
}


def test_valid_source(tmp_path: Path) -> None:
    csg = parse_csg_source(_model(tmp_path), SHELL)
    assert csg.regions == {"shell": ("difference", ("ball", "hole"))}
    assert csg.boundaries == {"inside": (("hole", "outer"),), "outside": (("ball", "outer"),)}
    assert csg.shapes["ball"] == Shape("sphere", (0.0, 0.0, 0.0), (), 0.02)
    assert isinstance(builder_for(SHELL), GmshCsgMesher)


def test_nested_expressions(tmp_path: Path) -> None:
    source = {
        "shapes": {
            "a": {"primitive": "box", "size": ["1 m", "1 m", "1 m"]},
            "b": {"primitive": "sphere", "radius": "60 cm"},
            "c": {"primitive": "cylinder", "radius": "1 cm", "height": "2 m", "axis": "x"},
        },
        "regions": {"shell": {"difference": [{"intersection": ["a", "b"]}, "c"]}},
        "boundaries": {"inside": "c.outer", "outside": ["a.zmax", "b.outer"]},
    }
    csg = parse_csg_source(_model(tmp_path), source)
    assert csg.regions["shell"] == ("difference", (("intersection", ("a", "b")), "c"))
    assert csg.shapes["c"].axis == 0


def _replace(**changes: Any) -> dict[str, Any]:
    return {**SHELL, **changes}


def test_a_shape_no_region_uses_is_kept_apart(tmp_path: Path) -> None:
    source = _replace(regions={"shell": "ball"}, boundaries={"outside": "ball.outer"})
    csg = parse_csg_source(_model(tmp_path, boundaries="outside"), source)
    assert list(csg.shapes) == ["ball"]
    assert list(csg.unused) == ["hole"]


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (None, "geometry.source is required"),
        (_replace(interfaces={}), "geometry.source.interfaces is not supported for shapes"),
        (_replace(colour="red"), "geometry.source.colour"),
        (_replace(regions={"shell": {"unoin": ["ball", "hole"]}}), r"regions.shell: an expr"),
        (_replace(regions={"shell": {"union": ["ball"]}}), "two or more expressions"),
        (_replace(regions={"shell": ["ball", "hole"]}), "regions.shell: an expression"),
        (
            _replace(regions={"shell": {"union": ["ball", {"difference": ["hole", 3]}]}}),
            r"regions.shell.union\[1\].difference\[1\]: an expression",
        ),
        (_replace(regions={"shell": {"union": ["ball", "bal"]}}), "unknown shape 'bal'"),
        (
            _replace(regions={"shell": "ball"}),
            "boundaries.inside: hole.outer is a side of a shape that no region uses",
        ),
        (
            _replace(regions={"shell": "ball", "other": "hole"}),
            r"name every declared region .*missing: -; not declared: other",
        ),
        (_replace(regions={}), "geometry.source.regions"),
        (
            _replace(boundaries={"inside": "hole.outer"}),
            r"every declared outer boundary .*missing: outside",
        ),
        (_replace(boundaries={"inside": "hole", "outside": "ball.outer"}), "must be shape.side"),
        (
            _replace(boundaries={"inside": "pit.outer", "outside": "ball.outer"}),
            "unknown shape 'pit'",
        ),
        (
            _replace(boundaries={"inside": "hole.top", "outside": "ball.outer"}),
            "a sphere has no side 'top'; sides of hole: outer",
        ),
        (
            _replace(boundaries={"inside": "hole.inner", "outside": "ball.outer"}),
            "a sphere has no side 'inner' here",
        ),
        (
            _replace(shapes={**SHELL["shapes"], "a.b": {"primitive": "sphere", "radius": "1 m"}}),
            "no dots",
        ),
    ],
)
def test_invalid_source(tmp_path: Path, source: dict[str, Any] | None, message: str) -> None:
    with pytest.raises(SimulationError, match=message):
        parse_csg_source(_model(tmp_path), source)


@pytest.mark.parametrize(
    ("shape", "space", "message"),
    [
        ({"primitive": "disk", "radius": "1 cm"}, Space.SOLID, "a disk is 2d and does not fit"),
        ({"primitive": "sphere"}, Space.SOLID, "a sphere takes radius .*; missing radius"),
        (
            {"primitive": "sphere", "radius": "1 cm", "height": "1 cm"},
            Space.SOLID,
            "height does not apply",
        ),
        ({"primitive": "sphere", "radius": "-1 cm"}, Space.SOLID, "radius must be a positive"),
        ({"primitive": "sphere", "radius": "1 s"}, Space.SOLID, "dimension of 'm'"),
        (
            {"primitive": "annulus", "inner_radius": "2 cm", "outer_radius": "1 cm"},
            Space.PLANE,
            "inner_radius .* must be below outer_radius",
        ),
        (
            {"primitive": "cylinder", "radius": "1 cm", "height": "0 m"},
            Space.SOLID,
            "height must be a positive",
        ),
        (
            {"primitive": "disk", "radius": "1 cm", "center": ["5 mm", "0 m"]},
            Space.AXISYMMETRIC,
            r"centred on the axis .* its centre is at r = 0.005 m",
        ),
        (
            {"primitive": "rectangle", "size": ["1 cm", "1 cm"], "origin": ["-1 mm", "0 m"]},
            Space.AXISYMMETRIC,
            "must lie at r >= 0",
        ),
        ({"primitive": "box", "size": ["1 cm", "1 cm"]}, Space.SOLID, "size needs 3 value"),
        ({"primitive": "box", "size": ["1 cm", "1 cm", "0 m"]}, Space.SOLID, "must be positive"),
        ({"primitive": "sphere", "radius": "1 cm", "center": [0, 0]}, Space.SOLID, "needs 3"),
    ],
)
def test_invalid_shape(shape: dict[str, Any], space: Space, message: str) -> None:
    with pytest.raises(SimulationError, match=message):
        build_shape(ShapeSource.model_validate(shape), space, "geometry.source.shapes.s")


def test_axisymmetric_disks() -> None:
    on_axis = {"primitive": "disk", "radius": "1 cm", "center": ["0 m", "2 cm"]}
    shape = build_shape(ShapeSource.model_validate(on_axis), Space.AXISYMMETRIC, "s")
    assert shape.half
    assert shape.sides == ("outer", "axis")
    off = {"primitive": "annulus", "inner_radius": "1 cm", "outer_radius": "2 cm"}
    off["center"] = ["2 cm", "0 m"]  # touching the axis is allowed: a torus without a hole
    shape = build_shape(ShapeSource.model_validate(off), Space.AXISYMMETRIC, "s")
    assert not shape.half
    assert shape.sides == ("inner", "outer")
    plane = build_shape(ShapeSource.model_validate(on_axis), Space.PLANE, "s")
    assert not plane.half


def test_sides_of_shapes() -> None:
    tol = 1e-9
    box = Shape("box", (0.0, 0.0, 0.0), (1.0, 2.0, 3.0))
    assert box.on_side("zmax", (0.5, 1.0, 3.0), tol)
    assert not box.on_side("zmax", (1.5, 1.0, 3.0), tol)  # in the plane, outside the face
    assert not box.on_side("zmin", (0.5, 1.0, 3.0), tol)
    rectangle = Shape("rectangle", (0.0, 0.0), (1.0, 1.0))
    assert rectangle.sides == ("xmin", "xmax", "ymin", "ymax")
    assert rectangle.on_side("xmax", (1.0, 0.5, 0.0), tol)
    sphere = Shape("sphere", (0.0, 0.0, 0.0), (), 2.0, 1.0)
    assert sphere.sides == ("inner", "outer")
    assert sphere.on_side("outer", (0.0, 2.0, 0.0), tol)
    assert sphere.on_side("inner", (0.0, 0.0, -1.0), tol)
    assert not sphere.on_side("inner", (0.0, 0.0, -2.0), tol)
    cylinder = Shape("cylinder", (0.0, 0.0, 1.0), (), 1.0, 0.5, 2.0, axis=2)
    assert cylinder.sides == ("bottom", "top", "inner", "outer")
    assert cylinder.on_side("outer", (1.0, 0.0, 2.0), tol)
    assert not cylinder.on_side("outer", (1.0, 0.0, 3.5), tol)  # beyond the top
    assert cylinder.on_side("top", (0.7, 0.0, 3.0), tol)
    assert not cylinder.on_side("top", (0.2, 0.0, 3.0), tol)  # in the bore
    assert cylinder.on_side("inner", (0.0, 0.5, 1.5), tol)
    half = Shape("disk", (0.0, 1.0), (), 1.0, half=True)
    assert half.on_side("axis", (0.0, 1.5, 0.0), tol)
    assert not half.on_side("axis", (0.0, 2.5, 0.0), tol)
    assert half.on_side("outer", (math.sqrt(0.5), 1 + math.sqrt(0.5), 0.0), tol)
    assert not half.on_side("outer", (-1.0, 1.0, 0.0), tol)  # the missing half


# --------------------------------------------------------------------------- round primitives


def test_round_primitive(tmp_path: Path) -> None:
    model = _model(tmp_path)
    source = {
        "primitive": "sphere",
        "inner_radius": "1 cm",
        "radius": "2 cm",
        "sides": {"inside": "inner", "outside": "outer"},
    }
    assert parse_source(model, source).primitive == "sphere"
    csg = round_geometry(model, parse_source(model, source))
    assert csg.regions == {"shell": "shell"}
    assert csg.boundaries == {"inside": (("shell", "inner"),), "outside": (("shell", "outer"),)}
    assert csg.source == "primitive"


def test_layered_disk(tmp_path: Path) -> None:
    model = _model(
        tmp_path,
        "2d_axisymmetric",
        "[core, skin]",
        "surface, cavity",
        "  interfaces:\n    contact: {between: [core, skin]}\n",
    )
    source = {
        "primitive": "disk",
        "inner_radius": "2 mm",
        "layers": {"core": "1 cm", "skin": "5 mm"},
        "sides": {"surface": "outer", "cavity": ["inner", "axis"]},
    }
    csg = round_geometry(model, parse_source(model, source))
    assert csg.regions == {
        "core": ("difference", ("core", "(hole)")),
        "skin": ("difference", ("skin", "core")),
    }
    assert csg.shapes["skin"].radius == pytest.approx(0.017)
    assert csg.shapes["core"].radius == pytest.approx(0.012)
    assert csg.shapes["(hole)"].radius == pytest.approx(0.002)
    assert all(shape.half for shape in csg.shapes.values())
    assert csg.boundaries["cavity"] == (("(hole)", "outer"), ("skin", "axis"))


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (
            {
                "primitive": "sphere",
                "radius": "1 cm",
                "sides": {"inside": "axis", "outside": "outer"},
            },
            "side axis does not exist on this sphere; use outer",
        ),
        (
            {
                "primitive": "sphere",
                "radius": "1 cm",
                "sides": {"inside": "outer", "outside": "outer"},
            },
            "side outer is given to both inside and outside",
        ),
        (
            {
                "primitive": "sphere",
                "radius": "1 cm",
                "size": ["1 m"],
                "sides": {"inside": "outer"},
            },
            "missing: outside",
        ),
        (
            {
                "primitive": "sphere",
                "size": ["1 m"],
                "sides": {"inside": "outer", "outside": "outer"},
            },
            "a sphere takes radius",
        ),
        (
            {
                "primitive": "sphere",
                "radius": "1 cm",
                "layers": {"shell": "1 cm"},
                "sides": {"inside": "outer", "outside": "outer"},
            },
            "exactly one of radius and layers",
        ),
        (
            {
                "primitive": "cylinder",
                "layers": {"shell": "1 cm"},
                "height": "1 cm",
                "sides": {"inside": "top", "outside": "bottom"},
            },
            "layers is only for the interval, disk and sphere primitives, not cylinder",
        ),
        (
            {
                "primitive": "disk",
                "radius": "1 cm",
                "sides": {"inside": "outer", "outside": "axis"},
            },
            "primitive disk does not fit space 3d",
        ),
    ],
)
def test_invalid_round_primitive(tmp_path: Path, source: dict[str, Any], message: str) -> None:
    with pytest.raises(SimulationError, match=message):
        parse_source(_model(tmp_path), source)


def test_layers_must_follow_the_regions_from_the_centre(tmp_path: Path) -> None:
    model = _model(tmp_path, "2d", "[core, skin]", "surface")
    source = {"primitive": "disk", "layers": {"skin": "1 cm", "core": "1 cm"}, "sides": {}}
    source["sides"] = {"surface": "outer"}
    with pytest.raises(SimulationError, match="from the centre outward; got skin, core"):
        parse_source(model, source)


def test_complete_schema_lists_the_csg_source() -> None:
    schema = model_schema(modules=True)
    assert "CsgSource" in schema["$defs"]
    assert "CsgExpression" in schema["$defs"]
    source = schema["$defs"]["GeometryDoc"]["properties"]["source"]
    assert {"$ref": "#/$defs/CsgSource"} in source["anyOf"]


def test_the_schema_says_which_primitives_take_each_field() -> None:
    fields = ShapeSource.model_json_schema()["properties"]
    assert fields["height"]["x-omphys-primitives"] == {
        "cylinder": "required",
        "extrude": "required",
    }
    assert fields["radius"]["x-omphys-primitives"] == dict.fromkeys(
        ("disk", "cylinder", "sphere"), "required"
    )
    assert fields["inner_radius"]["x-omphys-primitives"] == {
        "disk": "optional",
        "annulus": "required",
        "cylinder": "optional",
        "sphere": "optional",
    }
    assert "x-omphys-primitives" not in fields["primitive"]
