"""Errors of the Gmsh adapters carry the key at fault and its line (RNF-11), without Gmsh.

These are the errors found while the source is checked; those found once Gmsh
builds the geometry are in ``tests/integration/test_gmsh_error_locations.py``.
The line expected is the one that ends with ``# <-``.
"""

from __future__ import annotations

import pickle
from pathlib import Path

import pytest
from typer.testing import CliRunner

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.gmsh.common import on_root
from omphys.infrastructure.gmsh.locations import in_source, located
from omphys.interfaces import api
from omphys.interfaces.cli.main import app

MODEL = """\
schema_version: 2
name: part
geometry:
  space: {space}
  regions: [{regions}]
  boundaries: [{boundaries}]
  source:
{source}
{mesh}
"""
PHYSICS = """\
materials:
  steel: {regions: [a], properties: {thermal_conductivity: 16 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [hot], temperature: 100 degC}
studies:
  main: {steps: [{type: stationary}]}
"""


def _write(
    folder: Path,
    source: str,
    space: str = "2d",
    regions: str = "a",
    boundaries: str = "hot",
    mesh: str = "",
) -> tuple[Path, int | None]:
    """Write a model file; return it and the number of its line marked ``# <-``."""
    lines = "\n".join(f"    {line}" for line in source.strip("\n").splitlines())
    text = MODEL.format(
        space=space, regions=regions, boundaries=boundaries, source=lines, mesh=mesh
    )
    for name in ("part.step", "part.brep", "part.stl", "part.msh"):
        (folder / name).touch()
    path = folder / "model.yaml"
    path.write_text(text + PHYSICS, encoding="utf-8")
    marked = [n for n, line in enumerate(text.splitlines(), start=1) if line.endswith("# <-")]
    return path, marked[0] if marked else None


BOX = "primitive: rectangle\nsize: [1 cm, 1 cm]\n"
DISKS = (
    "shapes:\n  big: {primitive: disk, radius: 2 cm}\n  hole: {primitive: disk, radius: 1 cm}\n"
)
RING = DISKS + "regions:\n  a: {difference: [big, hole]}\n"


@pytest.mark.parametrize(
    ("source", "options", "field", "message"),
    [
        # primitives
        (
            BOX + "sides:\n  hot: zmin  # <-",
            {},
            "sides.hot",
            "side zmin does not exist on a rectangle",
        ),
        (BOX + "sides:\n  hot:\n    - xmin\n    - top  # <-", {}, "sides.hot[1]", "side top"),
        (
            BOX + "sides:\n  hot: xmin\n  cold: xmin  # <-",
            {"boundaries": "hot, cold"},
            "sides.cold",
            "given to both hot and cold",
        ),
        (BOX + "sides:\n  hot: xmin\n  odd: xmax  # <-", {}, "sides.odd", "not declared: odd"),
        (
            BOX + "sides:  # <-\n  hto: xmin",
            {},
            "sides",
            "must name every declared boundary and nothing else (missing: hot; not declared: hto)",
        ),
        (BOX + "sides:\n  hot: middle  # <-", {}, "sides.hot", "Input should be 'xmin'"),
        (
            "primitive: rectangle\nsize:\n  - 1 cm\n  - 1 s  # <-\nsides: {hot: xmin}",
            {},
            "size[1]",
            "must have",
        ),
        (
            "primitive: rectangle\nsize: [1 cm, -1 cm]  # <-\nsides: {hot: xmin}",
            {},
            "size",
            "must be positive, got 1 cm, -1 cm",
        ),
        ("primitive: rectangle\nsize: [1 cm]  # <-\nsides: {hot: xmin}", {}, "size", "needs 2"),
        (
            "size: [1 cm, 1 cm]\nprimitive: box  # <-\nsides: {hot: xmin}",
            {},
            "primitive",
            "primitive box does not fit space 2d",
        ),
        (BOX + "origin: [0 m]  # <-\nsides: {hot: xmin}", {}, "origin", "needs 2 value(s)"),
        (
            BOX + "origin: [-1 m, 0 m]  # <-\nsides: {hot: xmin}",
            {"space": "2d_axisymmetric"},
            "origin[0]",
            "must lie at r >= 0",
        ),
        (BOX + "colour: red  # <-", {}, "colour", "Extra inputs"),
        (
            "primitive: interval\nlayers:\n  a: 1 cm\n  b: 0 m  # <-\nsides: {hot: xmin}",
            {"space": "1d", "regions": "a, b"},
            "layers.b",
            "must be a positive length",
        ),
        (
            "primitive: interval\nlayers: {b: 1 cm, a: 1 cm}  # <-\nsides: {hot: xmin}",
            {"space": "1d", "regions": "a, b"},
            "layers",
            "must follow the order",
        ),
        # round primitives, through the shapes
        (
            "primitive: disk\nradius: 1 cm\ninner_radius: 2 cm  # <-\nsides: {hot: outer}",
            {},
            "inner_radius",
            "must be below radius",
        ),
        ("primitive: disk\nradius: 1 cm\nsides:\n  hot: xmin  # <-", {}, "sides.hot", "side xmin"),
        (
            "primitive: disk\nradius: 1 cm\nheight: 1 cm  # <-\nsides: {hot: outer}",
            {},
            "height",
            "height does not apply",
        ),
        # shapes
        (
            "shapes:\n  big:\n    primitive: disk\n    radius: 0 m  # <-\nregions: {a: big}\n"
            "boundaries: {hot: big.outer}",
            {},
            "shapes.big.radius",
            "must be a positive length",
        ),
        (
            RING + "boundaries:\n  hot: big.xmin  # <-",
            {},
            "boundaries.hot",
            "a disk has no side 'xmin'",
        ),
        (
            RING + "boundaries:\n  hot:\n    - big.outer\n    - bag.outer  # <-",
            {},
            "boundaries.hot[1]",
            "unknown shape 'bag'",
        ),
        (
            DISKS + "regions:\n  a:\n    difference:\n      - big\n      - hoel  # <-\n"
            "boundaries: {hot: big.outer}",
            {},
            "regions.a.difference[1]",
            "unknown shape 'hoel'",
        ),
        (
            DISKS + "regions:\n  a: {minus: [big, hole]}  # <-\nboundaries: {hot: big.outer}",
            {},
            "regions.a",
            "an expression is a shape name",
        ),
        (
            DISKS
            + "regions: {a: big}\nboundaries:\n  hot:\n    - big.outer\n    - hole.outer  # <-",
            {},
            "boundaries.hot[1]",
            "a side of a shape that no region uses; use hole in a region",
        ),
        # CAD files
        ("cad: gone.step  # <-", {}, "cad", "file not found"),
        ("cad: part.dwg  # <-", {}, "cad", "unknown CAD format"),
        ("cad: part.step\nunit: mm  # <-", {}, "unit", "only for BREP files"),
        ("cad: part.brep\nunit: kg  # <-", {}, "unit", "must have"),
        (
            "cad: part.step\nboundaries:\n  hot: {plane: {x: 0 m}}  # <-",
            {},
            "boundaries.hot",
            "plane selects faces",
        ),
        (
            "cad: part.step\nboundaries:\n  hot: xmin\n  odd: ymin  # <-",
            {},
            "boundaries.odd",
            "names undeclared boundaries: odd",
        ),
        (
            "cad: part.step\nregions:\n  a: {bxo: [[0 m, 0 m], [1 m, 1 m]]}  # <-",
            {},
            "regions.a",
            "expected one of plane (3d), line (2d) or box, got bxo",
        ),
        # STL files
        (
            "cad:\n  - part.stl\n  - gone.stl  # <-\nunit: mm",
            {"space": "3d"},
            "cad[1]",
            "file not found",
        ),
        ("cad: gone.stl  # <-\nunit: mm", {"space": "3d"}, "cad", "file not found"),
        (
            "cad: part.stl\nunit: mm\nfeature_angle: 200 deg  # <-",
            {"space": "3d"},
            "feature_angle",
            "must lie between 0 and 180 deg",
        ),
        # mesh files
        ("mesh: gone.msh  # <-", {}, "mesh", "file not found"),
        ("mesh: part.cdb  # <-", {}, "mesh", "expected a mesh file .msh"),
        ("mesh: part.msh\nunit: s  # <-", {}, "unit", "unit"),
        (
            "mesh: part.msh\nregions:\n  a: g1\n  b: g2  # <-",
            {},
            "regions.b",
            "names undeclared regions: b",
        ),
    ],
)
def test_the_key_at_fault_is_located(
    source: str, options: dict[str, str], field: str, message: str, tmp_path: Path
) -> None:
    path, line = _write(tmp_path, source, **options)
    assert line is not None
    [problem] = api.preview(path, geometry_only=True).problems
    assert (problem.field, problem.line) == (f"geometry.source.{field}", line)
    assert message in problem.message
    assert problem.origin == str(path)


@pytest.mark.parametrize(
    ("source", "options", "field", "line", "message"),
    [
        ("cad: part.brep", {}, "geometry.source.unit", 7, "is required for BREP files"),
        ("cad: part.stl", {"space": "3d"}, "geometry.source.unit", 7, "is required for STL"),
        ("cad: part.step", {"space": "1d"}, "geometry.space", 4, "needs space 3d"),
        (BOX, {"regions": "a, b"}, "geometry.regions", 5, "a primitive is a single region"),
        ("colour: red", {}, "geometry.source", 7, "is required to build the geometry"),
        (
            "cad: part.stl\nunit: mm",
            {"space": "3d", "mesh": "mesh:\n  geometric_order: 2"},
            "mesh.geometric_order",
            11,
            "an STL surface is made of flat triangles",
        ),
    ],
)
def test_a_missing_key_or_another_block_is_located(
    source: str, options: dict[str, str], field: str, line: int, message: str, tmp_path: Path
) -> None:
    path, _ = _write(tmp_path, source, **options)
    [problem] = api.preview(path, geometry_only=True).problems
    assert (problem.field, problem.line) == (field, line)
    assert message in problem.message


def test_the_full_preview_the_quality_and_the_cli_show_the_same_location(tmp_path: Path) -> None:
    path, line = _write(tmp_path, BOX + "sides:\n  hot: top  # <-")
    [problem] = api.preview(path).problems
    assert (problem.field, problem.line) == ("geometry.source.sides.hot", line)
    [measured] = api.mesh_quality(path).problems
    assert measured == problem
    result = CliRunner().invoke(app, ["mesh", str(path), "--preview", str(tmp_path / "out.vtu")])
    assert result.exit_code != 0
    assert f"model.yaml:{line}: geometry.source.sides.hot: side top does not" in result.output


def test_the_message_does_not_repeat_the_key(tmp_path: Path) -> None:
    path, line = _write(tmp_path, "cad: gone.step  # <-")
    [problem] = api.preview(path, geometry_only=True).problems
    assert str(problem) == (
        f"{path}:{line}: geometry.source.cad: file not found: {tmp_path / 'gone.step'}"
    )


def test_a_parameter_is_located_where_it_is_used(tmp_path: Path) -> None:
    source = "primitive: rectangle\nsize: [1 cm, $height]  # <-\nsides: {hot: xmin}"
    path, line = _write(tmp_path, source, mesh="parameters: {height: 0 m}")
    [problem] = api.preview(path, geometry_only=True).problems
    assert (problem.field, problem.line) == ("geometry.source.size", line)


def test_an_index_is_kept_only_for_an_item_of_a_list() -> None:
    source = {"sides": {"one": "xmin", "two": ["xmin", "xmax"]}}
    assert in_source(source, "sides", "one", 0) == ("geometry", "source", "sides", "one")
    assert in_source(source, "sides", "two", 1) == ("geometry", "source", "sides", "two", 1)
    assert in_source(None, "cad", 0) == ("geometry", "source", "cad")


def test_located_keeps_a_location_already_known() -> None:
    with pytest.raises(SimulationError) as known, located(("a",)):
        raise SimulationError("bad", ("b",))
    with pytest.raises(SimulationError) as unknown, located(("a",)):
        raise SimulationError("bad")
    assert (known.value.location, unknown.value.location) == (("b",), ("a",))


def test_every_process_gets_the_location() -> None:
    class Other:
        """Rank 1 of a communicator whose rank 0 sent ``sent``."""

        rank = 1

        def bcast(self, _value: object, root: int) -> object:
            return ("bad side", ("geometry", "source"))

    with pytest.raises(SimulationError, match="bad side") as raised:
        on_root(Other(), lambda: None)
    assert raised.value.location == ("geometry", "source")
    copied = pickle.loads(pickle.dumps(raised.value))
    assert (str(copied), copied.location) == ("bad side", ("geometry", "source"))


@pytest.mark.parametrize("geometry_only", [False, True])
def test_a_shape_no_region_uses_is_a_warning(tmp_path: Path, geometry_only: bool) -> None:
    source = DISKS.rstrip("\n") + "  # <-\nregions: {a: big}\nboundaries: {hot: big.outer}"
    path, line = _write(tmp_path, source)
    if geometry_only:
        report = api.preview(path, geometry_only=True).validation
    else:
        report = api.validate(path)
    assert report.ok
    [warning] = report.warnings
    assert (warning.field, warning.line) == ("geometry.source.shapes.hole", line)
    assert warning.message.startswith("hole is not used by any region")


@pytest.mark.parametrize("geometry_only", [False, True])
def test_a_field_that_a_straight_primitive_ignores_is_a_warning(
    tmp_path: Path, geometry_only: bool
) -> None:
    path, line = _write(tmp_path, BOX + "radius: 1 cm  # <-\nsides: {hot: xmin}")
    if geometry_only:
        report = api.preview(path, geometry_only=True).validation
    else:
        report = api.validate(path)
    assert report.ok
    [warning] = report.warnings
    assert (warning.field, warning.line) == ("geometry.source.radius", line)
    assert warning.message == "radius does not apply to a rectangle and is ignored"


def test_shapes_used_deep_in_an_expression_give_no_warning(tmp_path: Path) -> None:
    source = (
        DISKS + "  pin: {primitive: disk, radius: 1 mm}\n"
        "regions:\n  a: {difference: [big, {union: [hole, pin]}]}\nboundaries: {hot: big.outer}"
    )
    path, _ = _write(tmp_path, source)
    assert api.validate(path).warnings == ()
