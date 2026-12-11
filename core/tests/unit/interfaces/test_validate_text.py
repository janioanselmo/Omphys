"""``api.validate_text`` and the location of every kind of problem (ADR 0036, M0 PR 2)."""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.interfaces.api import validate, validate_text

ROOT = Path(__file__).parents[4]
EXAMPLES = sorted((ROOT / "examples").rglob("model.yaml"))
SLAB = ROOT / "examples" / "thermal" / "copper_slab" / "model.yaml"


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.parent.name)
def test_every_example_validates_as_text(path: Path) -> None:
    report = validate_text(path.read_text(encoding="utf-8"), path.parent, origin=str(path))
    assert report.ok, [str(p) for p in report.problems]
    assert report.origin == str(path)


def _slab(old: str, new: str) -> str:
    text = SLAB.read_text(encoding="utf-8")
    assert old in text, old
    return text.replace(old, new, 1)


def _line_of(text: str, fragment: str) -> int:
    return next(i for i, line in enumerate(text.splitlines(), start=1) if fragment in line)


# (name, old, new, expected field, fragment on the expected line, message fragment)
CASES = [
    (
        "repeated key",
        "mesh:\n",
        "mesh:\n  max_size: 1 mm\n",
        "mesh.max_size",
        "max_size: 5 mm",
        "appears twice",
    ),
    (
        "unknown key",
        "output_every: 12",
        "output_every: 12\n        bogus: 1",
        "studies.warm_up.steps[0].bogus",
        "bogus: 1",
        "Extra inputs",
    ),
    (
        "unknown unit",
        "401 W/(m*K)",
        "401 W/(m*Kx)",
        "materials.copper.properties.thermal_conductivity",
        "thermal_conductivity:",
        "unknown unit",
    ),
    (
        "property of the wrong dimension",
        "401 W/(m*K)",
        "401 m",
        "materials.copper.properties.thermal_conductivity",
        "thermal_conductivity:",
        "thermal_conductivity",
    ),
    (
        "property a transient step needs",
        "      density: {value: 8933 kg/m^3, reference: incropera}\n",
        "",
        "materials.copper.properties.density",
        "properties:",  # absent from the file: the line of the closest parent
        "lacks density",
    ),
    (
        "unknown condition type",
        "type: convection",
        "type: convectionx",
        "physics.heat.boundary_conditions[1].type",
        "type: convectionx",
        "no boundary condition 'convectionx'",
    ),
    (
        "unknown parameter",
        "external_temperature: 20 degC",
        "external_temperature: 20 degC\n        colour: 1 K",
        "physics.heat.boundary_conditions[1].colour",
        "colour: 1 K",
        "unknown parameters colour",
    ),
    (
        "missing parameter",
        "        external_temperature: 20 degC\n",
        "",
        "physics.heat.boundary_conditions[1]",
        "- type: convection",
        "missing parameters external_temperature",
    ),
    (
        "value out of bounds",
        "25 W/(m^2*K)",
        "-25 W/(m^2*K)",
        "physics.heat.boundary_conditions[1].heat_transfer_coefficient",
        "heat_transfer_coefficient:",
        "at least 0",
    ),
    (
        "unknown boundary",
        "boundaries: hot_face",
        "boundaries: hot_facex",
        "physics.heat.boundary_conditions[0].boundaries",
        "hot_facex",
        "unknown boundary hot_facex",
    ),
    (
        "unknown physics type",
        "type: heat_transfer",
        "type: heat_transferx",
        "physics.heat.type",
        "type: heat_transferx",
        "unknown physics type",
    ),
    (
        "element degree not offered",
        "    initial: {temperature: 20 degC}",
        "    initial: {temperature: 20 degC}\n    discretization: {degree: 7}",
        "physics.heat.discretization.degree",
        "degree: 7",
        "element degree 7",
    ),
    (
        "unknown option",
        "    initial: {temperature: 20 degC}",
        "    initial: {temperature: 20 degC}\n    options: {foo: bar}",
        "physics.heat.options.foo",
        "foo: bar",
        "no option foo",
    ),
    (
        "unknown initial field",
        "initial: {temperature: 20 degC}",
        "initial: {pressure: 20 degC}",
        "physics.heat.initial.pressure",
        "pressure: 20 degC",
        "no field 'pressure'",
    ),
    (
        "unknown region of a material",
        "regions: slab",
        "regions: slabx",
        "materials.copper.regions",
        "regions: slabx",
        "unknown region slabx",
    ),
    (
        "unknown library material",
        "  copper:\n    regions: slab\n",
        "  copper:\n    library: nope/missing\n    regions: slab\n",
        "materials.copper",
        "  copper:",
        "unknown material 'nope/missing'",
    ),
    (
        "unknown model parameter",
        "max_size: 5 mm",
        "max_size: $nope",
        "mesh.max_size",
        "max_size: $nope",
        "unknown parameter 'nope'",
    ),
    (
        "unknown physics in a step",
        "output_every: 12",
        "output_every: 12\n        physics: [nope]",
        "studies.warm_up.steps[0].physics",
        "physics: [nope]",
        "unknown physics nope",
    ),
    (
        "probe with too few coordinates",
        "studies:",
        "probes:\n  p: {point: [1 m]}\nstudies:",
        "probes.p.point",
        "p: {point: [1 m]}",
        "needs 3 coordinate",
    ),
    (
        "unknown coupling type",
        "studies:",
        "couplings:\n  c: {type: nope, physics: {a: heat}}\nstudies:",
        "couplings.c.type",
        "c: {type: nope",
        "unknown coupling type",
    ),
    (
        "coupling role not bound",
        "studies:",
        "couplings:\n  c: {type: joule_heating, physics: {heat: heat}}\nstudies:",
        "couplings.c.physics",
        "c: {type: joule_heating",
        "role electric is not bound",
    ),
]


@pytest.mark.parametrize(
    ("old", "new", "field", "on_line", "message"),
    [case[1:] for case in CASES],
    ids=[case[0] for case in CASES],
)
def test_problems_point_to_the_value_at_fault(
    old: str, new: str, field: str, on_line: str, message: str
) -> None:
    text = _slab(old, new)
    report = validate_text(text, SLAB.parent, origin="model.yaml")
    assert not report.ok
    located = [p for p in report.problems if message in p.message]
    assert located, [str(p) for p in report.problems]
    problem = located[0]
    assert problem.field == field
    assert problem.line == _line_of(text, on_line)
    assert problem.origin == "model.yaml"


@pytest.mark.parametrize(
    ("old", "new", "fragment", "column"),
    [
        ("regions: [slab]", "regions: [slab", "boundaries:", 13),
        ("  max_size: 5 mm", "\tmax_size: 5 mm", "max_size: 5 mm", 1),
    ],
    ids=["unclosed bracket", "tab"],
)
def test_yaml_errors_have_line_and_column(old: str, new: str, fragment: str, column: int) -> None:
    text = _slab(old, new)
    [problem] = validate_text(text).problems
    assert problem.message.startswith("invalid YAML")
    assert problem.line == _line_of(text, fragment)
    assert problem.column == column


def test_an_empty_text_is_at_its_start() -> None:
    [problem] = validate_text("   \n").problems
    assert (problem.message, problem.line, problem.column) == ("the file is empty", 1, 1)


def test_text_and_file_give_the_same_problems(tmp_path: Path) -> None:
    text = _slab("25 W/(m^2*K)", "-25 W/(m^2*K)")
    path = tmp_path / "model.yaml"
    path.write_text(text, encoding="utf-8")
    from_file = validate(path).problems
    from_text = validate_text(text, tmp_path, origin=str(path)).problems
    assert from_text == from_file


def test_library_materials_are_found_from_the_base_folder(tmp_path: Path) -> None:
    folder = tmp_path / "materials" / "test"
    folder.mkdir(parents=True)
    at = "reference: r, valid_for: {temperature: [300 K, 300 K]}"
    (folder / "gold.yaml").write_text(
        "schema_version: 1\nid: test/gold\nname: Gold\nproperties:\n"
        f"  thermal_conductivity: {{value: 317 W/(m*K), {at}}}\n"
        f"  density: {{value: 19300 kg/m^3, {at}}}\n"
        f"  heat_capacity: {{value: 129 J/(kg*K), {at}}}\n"
        "references:\n  r: {citation: a handbook}\n",
        encoding="utf-8",
    )
    text = _slab(
        "  copper:\n    regions: slab\n", "  copper:\n    library: test/gold\n    regions: slab\n"
    )
    elsewhere = tmp_path / "other"
    elsewhere.mkdir()
    assert validate_text(text, tmp_path).ok
    assert not validate_text(text, elsewhere).ok
