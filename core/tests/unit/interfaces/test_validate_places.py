"""``omphys validate`` refuses or points out values that make no sense, without the engine."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from omphys.application.use_cases.sweep_results import can_meet
from omphys.interfaces.api import ValidationReport, validate_text

EXAMPLES = Path(__file__).parents[4] / "examples"
SLAB = "thermal/copper_slab"
PROBE = "\nprobes:\n  p: {}\n\nstudies:"


def check(example: str, old: str, new: str) -> ValidationReport:
    """Validate an example after one change."""
    folder = EXAMPLES / example
    text = (folder / "model.yaml").read_text(encoding="utf-8")
    assert old in text
    return validate_text(text.replace(old, new, 1), folder)


def refused(example: str, old: str, new: str) -> tuple[tuple[object, ...], str]:
    """Return the place and the message of the one problem."""
    [problem] = check(example, old, new).problems
    assert problem.line is not None
    return problem.location, problem.message


@pytest.mark.parametrize("value", ["20 K", "banana", "convection", "true", ".inf", "3"])
def test_place_of_a_cad_boundary_is_a_length(value: str) -> None:
    location, message = refused("bio/rf_ablation", "{r: 20 mm}", f"{{r: {value}}}")
    assert location[:3] == ("geometry", "source", "boundaries")
    assert "length" in message
    assert "Selector" not in f"{location}{message}"


def test_side_of_a_cad_boundary_is_a_place() -> None:
    location, message = refused("bio/rf_ablation", "{line: {r: 20 mm}}", "{side: banana}")
    assert location == ("geometry", "source", "boundaries", "side")
    assert message == "expected one of plane (3d), line (2d) or box, got side"


@pytest.mark.parametrize(
    ("old", "new", "place"),
    [
        ("schema_version: 1", "schema_version: true", ("schema_version",)),
        ("output_every: 12", "output_every: true", ("output_every",)),
        ("reference: incropera", "reference: ''", ("thermal_conductivity", "reference")),
        ("regions: [slab]", "regions: [3x]", ("geometry", "regions", 0)),
        ("[hot_face, cold_face]", "[hot_face, 3x]", ("geometry", "boundaries", 1)),
        ("401 W/(m*K)", "[1, 2]", ("thermal_conductivity", "value")),
        ("size: [10 cm, 10 cm, 1 cm]", "null: 1", ("geometry", "source", "null")),
        ("schema_version: 1", "null: 1\nschema_version: 1", ("null",)),
    ],
)
def test_wrong_value_is_refused_at_its_place(
    old: str, new: str, place: tuple[object, ...]
) -> None:
    location, message = refused(SLAB, old, new)
    assert location[-len(place) :] == place
    assert "Keys should be" not in message


@pytest.mark.parametrize(
    ("probe", "place"),
    [
        ("{point: [10 m, 1 mm, 1 mm]}", ("point", 0)),
        ("{line: {from: [0 m, 0 m, 0 m], to: [0 m, 0 m, 2 cm], points: 5}}", ("line", "to", 2)),
        (
            "{line: {from: [0 m, 0 m, 0 m], to: [0 m, 0 m, 1 cm], points: 1000000000}}",
            ("line", "points"),
        ),
    ],
)
def test_probe_that_no_run_can_take_is_refused(probe: str, place: tuple[object, ...]) -> None:
    location, _ = refused(SLAB, "\nstudies:", PROBE.format(probe))
    assert location == ("probes", "p", *place)


def test_probe_on_the_corner_is_inside() -> None:
    report = check(SLAB, "\nstudies:", PROBE.format("{point: [10 cm, 10 cm, 1 cm]}"))
    assert report.ok


SHAPES = """\
schema_version: 1
name: plate
geometry:
  space: 2d
  regions: [plate]
  boundaries: [hot]
  source:
    shapes:
      sheet: {primitive: rectangle, size: [4 cm, 3 cm]}
      arm: {primitive: rectangle, size: [1 cm, 1 cm], move: [6 cm, 0 cm]}
      far: {primitive: disk, radius: 5 mm, center: [20 cm, 1 cm]}
    regions: {plate: {union: [sheet, arm]}}
    boundaries: {hot: sheet.xmin}
materials:
  steel: {regions: plate, properties: {thermal_conductivity: 50 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions: [{type: temperature, boundaries: hot, temperature: 300 K}]
studies:
  s: {steps: [{type: stationary}]}
probes:
  p: {point: [POINT, 5 mm]}
"""


@pytest.mark.parametrize(("x", "inside"), [("6.5 cm", True), ("8 cm", False), ("20 cm", False)])
def test_probe_is_compared_with_the_shapes_in_use(x: str, inside: bool) -> None:
    report = validate_text(SHAPES.replace("POINT", x))
    assert [p.location for p in report.problems] == (
        [] if inside else [("probes", "p", "point", 0)]
    )


def test_one_solid_is_not_in_two_regions() -> None:
    folder = EXAMPLES / "thermal/layered_plate"
    text = (folder / "model.yaml").read_text(encoding="utf-8")
    block = yaml.safe_load(text)
    regions = block["geometry"]["source"]["regions"]
    first, second = list(regions)[:2]
    regions[second] = regions[first]
    [problem] = validate_text(yaml.safe_dump(block), folder).problems
    assert problem.location == ("geometry", "source", "regions", second)
    assert f"is in both regions {first} and {second}" in problem.message


@pytest.mark.parametrize(
    ("example", "old", "new", "place"),
    [
        (SLAB, "max_size: 5 mm", "max_size: 1 nm", ("mesh", "max_size")),
        (SLAB, "{end: 10 min, step: 5 s}", "{end: 300 s, step: 1e-9 s}", ("span", "step")),
        ("thermal/fin_sweep", '"probe.tip.*"', '"probe.tpi.*"', ("sweep", "results", 0)),
    ],
)
def test_suspect_value_is_a_warning(
    example: str, old: str, new: str, place: tuple[object, ...]
) -> None:
    before = len(check(example, old, old).warnings)
    report = check(example, old, new)
    assert report.ok
    assert len(report.warnings) == before + 1
    assert any(w.location[-len(place) :] == place for w in report.warnings)


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        ("*tip*", "probe.tip.heat.*", True),
        ("probe.t?p.heat.x", "probe.tip.heat.*", True),
        ("mesh.cells", "mesh.cells", True),
        ("mesh.cell", "mesh.cells", False),
        ("nothing", "probe.tip.heat.*", False),
    ],
)
def test_two_patterns_can_meet(first: str, second: str, expected: bool) -> None:
    assert can_meet(first, second) is expected
    assert can_meet(second, first) is expected


def test_name_that_the_step_file_does_not_have() -> None:
    location, message = refused(
        "thermal/layered_plate", "insulation: Insulation", "insulation: X9"
    )
    assert location == ("geometry", "source", "regions", "insulation")
    assert message == "nothing in layers.step is named X9"


@pytest.mark.parametrize(
    "source", ["cad: gone.step", "unit: mm\n    cad: gone.stl", "mesh: gone.msh"]
)
def test_places_are_read_even_without_the_file(source: str) -> None:
    folder = EXAMPLES / "thermal/layered_plate"
    text = (folder / "model.yaml").read_text(encoding="utf-8")
    text = text.replace("cad: layers.step", source).replace("{z: 0 m}", "{z: convection}")
    [problem] = validate_text(text, folder).problems
    assert problem.location[:4] == ("geometry", "source", "boundaries", "heated")
    assert "length" in problem.message
