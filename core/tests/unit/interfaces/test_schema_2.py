"""Schema version 2 of the model files (ADR 0091): angles with their unit, solids of degree 2.

A file of version 1 gives the same model as before, to the last bit, and ``omphys migrate``
writes in it the values that it left out.
"""

from __future__ import annotations

import math
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys.application.dto.angle_units import write_angle_units
from omphys.application.dto.convert import constant_angle
from omphys.application.dto.migration import (
    MigrationChain,
    MigrationError,
    Migrator,
    ModuleSchema,
    SchemaMigrations,
    check_examples,
    put_after,
)
from omphys.application.dto.parameters import resolve_parameters
from omphys.application.dto.schema import ExpressionDoc
from omphys.application.ports.module_source import DiscoveredModule
from omphys.domain.materials import Angle2D, PrincipalModel
from omphys.domain.physics import Rotation
from omphys.infrastructure.io.yaml_rewriter import RuamelRewriter
from omphys.infrastructure.plugins import entry_points as entry_points_module
from omphys.infrastructure.plugins import migrations as plugins
from omphys.infrastructure.plugins import physics_catalog
from omphys.interfaces.api import earlier_version, migrate, migrate_text, validate_text
from omphys.interfaces.documents import schema_migrations

MODEL = """\
schema_version: {version}
name: ply
parameters: {{n: 6, tilt: 0.7, turn: 30 deg}}
geometry:
  space: 2d
  regions: [a]
  boundaries: [hot, low, high]
materials:
  ply:
    regions: a
    orientation: {{angle: {angle}}}  # of the plies
    properties:
      thermal_conductivity: {{principal: [5 W/(m*K), 1 W/(m*K)]}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: hot, temperature: 100 degC}}
constraints:
  sector:
    type: periodic
    source: low
    target: high
    rotation: {{angle: {angle}, center: [0 m, 0 m]}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""
SOLID = """\
schema_version: {version}
name: beam
geometry: {{space: 3d, regions: [a], boundaries: [wall, tip]}}
materials:
  steel: {{regions: a, properties: {{youngs_modulus: 200 GPa, poissons_ratio: 0.3}}}}
physics:
  # the beam
  beam:
    type: solid_mechanics  # elastic
    # its supports
    boundary_conditions:
      - {{type: fixed, boundaries: wall}}

  # nothing else
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _angles(version: int, angle: str) -> tuple[float, float]:
    report = validate_text(MODEL.format(version=version, angle=angle))
    assert report.ok, report.problems
    assert report.model is not None
    [entry] = report.model.materials
    [prop] = entry.material.properties
    transform = report.model.constraints[0].transform
    assert isinstance(prop.model, PrincipalModel)
    assert isinstance(prop.model.orientation, Angle2D)
    assert isinstance(transform, Rotation)
    found = prop.model.orientation.angle
    return found.si_value, transform.angle.si_value  # type: ignore[union-attr]


def _degree(text: str) -> int:
    report = validate_text(text)
    assert report.ok, report.problems
    assert report.model is not None
    return report.model.physics[0].discretization.degree


# --------------------------------------------------------------------------- angles


@pytest.mark.parametrize("angle", ["45", "'45'", "0.7853981633974483", "-1e-3", "$tilt"])
def test_an_angle_without_a_unit_is_refused_at_its_place(angle: str) -> None:
    report = validate_text(MODEL.format(version=2, angle=angle))
    assert [p.location for p in report.problems] == [
        ("materials", "ply", "orientation", "angle"),
        ("constraints", "sector", "rotation", "angle"),
    ]
    assert all("an angle needs one, as in" in p.message for p in report.problems)
    assert report.problems[0].line == 11


@pytest.mark.parametrize(
    ("angle", "radians"),
    [
        ("45", 45.0),
        ("'45'", 45.0),
        ("0.7853981633974483", 0.7853981633974483),
        ("1e-3", 1e-3),
        ("45 %", 0.45),
        ("$tilt", 0.7),
        ("$(tilt/3)", 0.7 / 3),
        ("$(2*pi/n)", 2 * 3.141592653589793 / 6),
    ],
)
def test_version_1_reads_radians_and_says_so(angle: str, radians: float) -> None:
    old = MODEL.format(version=1, angle=angle)
    assert _angles(1, angle) == (radians, radians)
    [warning] = validate_text(old).warnings
    assert "written for schema version 1, read as version 2" in warning.message
    assert "materials.ply.orientation.angle" in warning.message
    new = migrate_text(old)
    assert new.ok
    assert " # of the plies\n" in new.after
    again = validate_text(new.after)
    assert again.ok, again.problems
    assert again.warnings == ()
    assert again.model == validate_text(old).model


@pytest.mark.parametrize("angle", ["30 deg", "0.5 rad", "$turn", "$(2*turn)"])
def test_an_angle_with_its_unit_is_left_as_it_is(angle: str) -> None:
    old = MODEL.format(version=1, angle=angle)
    assert migrate_text(old).after == MODEL.format(version=2, angle=angle)
    assert _angles(1, angle) == _angles(2, angle)


def test_an_expression_is_in_radians_in_both_versions() -> None:
    angle = "{expression: 2*pi/n}"
    assert _angles(1, angle) == _angles(2, angle) == pytest.approx((1.0471975512,) * 2)
    assert migrate_text(MODEL.format(version=1, angle=angle)).after.count(angle) == 2


def test_the_angle_of_a_rotation_is_the_same_everywhere() -> None:
    text = MODEL.format(version=2, angle="{expression: 'atan2(y, x)'}")
    [problem] = validate_text(text).problems
    assert problem.location == ("constraints", "sector", "rotation", "angle")
    assert "must be a constant" in problem.message


def test_the_three_angles_and_a_property_of_its_own() -> None:
    document: dict[str, Any] = {
        "materials": {
            "ply": {
                "orientation": {"angles": ["10 deg", 20, "pi/4"]},
                "properties": {"k": {"principal": [1, 2], "orientation": {"angle": 90}}},
            }
        }
    }
    notes = write_angle_units(document)
    assert document["materials"]["ply"] == {
        "orientation": {"angles": ["10 deg", "20 rad", "pi/4"]},
        "properties": {"k": {"principal": [1, 2], "orientation": {"angle": "90 rad"}}},
    }
    assert notes == [
        "materials.ply.orientation.angles[1]: 20 is now 20 rad (1145.92 deg)",
        "materials.ply.properties.k.orientation.angle: 90 is now 90 rad (5156.62 deg)",
    ]


@pytest.mark.parametrize(
    "document",
    [
        {},
        {"materials": None, "constraints": []},
        {"materials": {"a": 1, "b": {"orientation": 45, "properties": [1]}}},
        {"materials": {"a": {"orientation": {"angle": True, "angles": "x"}}}},
        {"materials": {"a": {"orientation": {"angle": "$gone"}}}, "parameters": [1]},
        {"materials": {"a": {"orientation": {"angle": "$(1 +"}}}},
        {"constraints": {"a": {"rotation": None}, "b": {"rotation": {}}}},
    ],
)
def test_what_is_malformed_is_left_to_the_check(document: dict[str, Any]) -> None:
    before = repr(document)
    assert write_angle_units(document) == []
    assert repr(document) == before


# --------------------------------------------------------------------------- solids


def test_a_solid_without_a_degree() -> None:
    old = SOLID.format(version=1)
    assert _degree(old) == 1
    assert _degree(SOLID.format(version=2)) == 2
    assert [w.message.split(";")[0] for w in validate_text(old).warnings] == [
        "written for schema version 1, read as version 2",
        "written for schema version 1 of module solid, read as version 2",
    ]


def test_migrate_writes_the_degree_that_the_solid_had(tmp_path: Path) -> None:
    path = tmp_path / "model.yaml"
    path.write_text(SOLID.format(version=1), encoding="utf-8", newline="\n")
    report = migrate(path)
    assert report.ok, report.problems
    written = path.read_text(encoding="utf-8")
    assert written == SOLID.format(version=2).replace(
        "  # elastic\n", "  # elastic\n    discretization: {degree: 1}\n"
    )  # without `schemas`: version 2 of the file implies that of the module
    assert _degree(written) == 1
    assert not migrate(path).needed


def test_the_module_may_be_named_and_wins() -> None:
    named = SOLID.format(version=2) + "schemas: {solid: 1}\n"
    assert _degree(named) == 1
    after = migrate_text(named).after
    assert after.endswith("schemas: {solid: 2}\n")
    assert _degree(after) == 1
    assert _degree(SOLID.format(version=1) + "schemas: {solid: 2}\n") == 2


def test_a_block_that_another_physics_shares_changes_in_the_solid_only() -> None:
    text = """\
schema_version: 1
physics:
  flow:
    type: laminar_flow
    discretization: &same {quadrature_degree: 4}
  solid:
    type: solid_mechanics
    discretization: *same
"""
    data = {**schema_migrations_of(text)}
    assert data["physics"]["flow"]["discretization"] == {"quadrature_degree": 4}
    assert data["physics"]["solid"]["discretization"] == {"quadrature_degree": 4, "degree": 1}
    assert migrate_text(text).ok


def schema_migrations_of(text: str) -> dict[str, Any]:
    import yaml

    data: dict[str, Any] = yaml.safe_load(text)
    schema_migrations().upgrade(data)
    return data


# --------------------------------------------------------------------------- versions


class _Modules:
    """One module at version 3, whose first step came with version 2 of the core."""

    def schemas(self, named: object = ()) -> dict[str, ModuleSchema]:
        def step(source: int, core: int | None) -> Migrator:
            def note(document: Any) -> list[str]:
                document["steps"] = [*document.get("steps", ()), source]
                return []

            return Migrator("demo", source, "x", note, core=core)

        return {"demo": ModuleSchema("demo", 3, (step(1, 2), step(2, None)), frozenset({"t"}))}


@pytest.mark.parametrize(
    ("version", "named", "steps"),
    [(1, None, [1, 2]), (2, None, [2]), (2, 1, [1, 2]), (1, 2, [2]), (2, 3, None)],
)
def test_the_version_of_the_file_implies_that_of_a_module(
    version: int, named: int | None, steps: list[int] | None
) -> None:
    document: dict[str, Any] = {"schema_version": version, "physics": {"a": {"type": "t"}}}
    if named is not None:
        document["schemas"] = {"demo": named}
    SchemaMigrations(modules=_Modules()).upgrade(document)
    assert document.get("steps") == steps
    assert document["schemas"] == {"demo": 3}  # version 2 of the core implies only 2


def test_a_chain_without_steps_of_the_core_implies_version_1() -> None:
    assert MigrationChain("demo", 1).implied_by(2) == 1


def test_every_published_migrator_has_passing_examples() -> None:
    published = [m for ep in entry_points(group="omphys.migrations") for m in ep.load()]
    assert published
    assert [line for m in published for line in check_examples(m)] == []


@pytest.mark.parametrize("after", ["a", "b"])
def test_a_block_goes_after_a_key_in_both_kinds_of_mapping(after: str) -> None:
    def change(document: Any) -> None:
        put_after(document, after, "new", {"x": 1})

    plain = {"a": 1, "b": 2}
    change(plain)
    assert list(plain) == (["a", "new", "b"] if after == "a" else ["a", "b", "new"])
    text = "a: 1\n# of b\nb: 2\n"
    line = "new: {x: 1}\n"
    expected = f"a: 1\n{line}# of b\nb: 2\n" if after == "a" else text + line
    assert RuamelRewriter().rewrite(text, change) == expected


@pytest.mark.parametrize(
    ("written", "now"),
    [
        (40, "40 deg"),
        (12.5, "12.5 deg"),
        ("0.7", "0.7 rad"),  # a text was read in radians
        ("30 deg", "30 deg"),
        ("$n", {"expression": "n*(pi/180)"}),
        ("$(2*n)", {"expression": "(2*n)*(pi/180)"}),
        ("$(180/pi*atan2(1, 1))", {"expression": "(180/pi*atan2(1, 1))*(pi/180)"}),
        ("$(40[deg])", "$(40[deg])"),
        ("$turn", "$turn"),
        ("$(pi/4)", "$(pi/4)"),  # refused before, as it is now
        ("$(atan2(1, 1))", "$(atan2(1, 1))"),
        ("$quarter", "$quarter"),
    ],
)
def test_the_feature_angle_of_an_stl_file_was_in_degrees(written: object, now: object) -> None:
    parameters = {"n": 40, "turn": "30 deg", "quarter": "$(pi/4)"}
    document = {
        "parameters": parameters,
        "geometry": {"source": {"cad": "a.stl", "feature_angle": written}},
    }
    notes = write_angle_units(document)
    assert document["geometry"]["source"]["feature_angle"] == now  # type: ignore[index]
    assert len(notes) == (written != now)


def test_the_feature_angle_is_the_same_to_the_last_bit() -> None:
    """Version 1 had ``math.radians(number)``."""
    for number in [*(i / 10 for i in range(1, 1800)), *range(1, 180), 1e-3, 33.333333333333336]:
        # A number near pi or 180/pi in a calculation was refused, as one in radians.
        for given in (number, "$n", *(("$(1*n)",) if number > 60 else ())):
            source: dict[str, Any] = {"feature_angle": given}
            document = {"parameters": {"n": number}, "geometry": {"source": source}}
            write_angle_units(document)
            read = resolve_parameters(document).data["geometry"]["source"]["feature_angle"]
            read = ExpressionDoc.model_validate(read) if isinstance(read, dict) else read
            assert constant_angle(read).si_value == math.radians(number), (number, given)


# --------------------------------------------------------------------------- what is not installed


def _without_solid(monkeypatch: pytest.MonkeyPatch) -> None:
    """Take out the module of the solid: its types and its migrators."""
    real = plugins.entry_points
    for module in (plugins, entry_points_module, physics_catalog):
        monkeypatch.setattr(
            module,
            "entry_points",
            lambda group: [e for e in real(group=group) if not e.value.startswith("omphys_solid")],
        )


def test_a_model_of_a_module_that_is_not_installed_keeps_its_version(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _without_solid(monkeypatch)
    old = SOLID.format(version=1)
    report = migrate_text(old)
    assert report.after == old and report.needed
    [problem] = report.problems
    assert "the type solid_mechanics (physics.beam)" in problem.message
    assert problem.location == ("physics", "beam", "type") or problem.line
    file = tmp_path / "beam.yaml"
    file.write_text(old, encoding="utf-8", newline="")
    whole = migrate(file)  # it checks the model, which needs the module
    assert not whole.ok and whole.written is None
    assert file.read_text(encoding="utf-8") == old


def test_a_module_that_does_not_load_keeps_the_version_of_its_models() -> None:
    class Broken:
        def discover(self) -> list[DiscoveredModule]:
            return [DiscoveredModule("solid = omphys_solid.manifest:MANIFEST", None, ("no",))]

    migrations = SchemaMigrations(modules=plugins.EntryPointModuleSchemas(Broken()))
    document = {"schema_version": 1, "physics": {"a": {"type": "solid_mechanics"}}}
    with pytest.raises(MigrationError, match="module solid cannot be used: no"):
        migrations.upgrade(document)
    migrations.upgrade({"schema_version": 1, "physics": {"a": {"type": "heat_transfer"}}})


@pytest.mark.parametrize(
    ("text", "earlier"),
    [
        (SOLID.format(version=1), True),
        (SOLID.format(version=2), False),
        (SOLID.format(version=1) + "broken: [\n", True),
        (SOLID.format(version=2) + "broken: [\n", False),
        ("schema_version: 2\nschemas: {solid: 1}\n", True),
        ("schema_version: 9\n", False),
        ("uq_version: 1\n", False),
    ],
)
def test_the_version_of_a_text_is_told_even_of_a_broken_one(text: str, earlier: bool) -> None:
    assert earlier_version(text) is earlier


def test_a_map_merged_into_another_physics_keeps_that_as_it_was() -> None:
    old = (
        "schema_version: 1\nphysics:\n  beam:  # the beam\n    type: solid_mechanics\n"
        "    discretization: &d {quadrature_degree: 4}\n  flow:\n    type: laminar_flow\n"
        "    discretization: {<<: *d}  # its own\n"
    )
    report = migrate_text(old)
    assert report.ok, report.problems
    data = yaml.safe_load(report.after)["physics"]
    assert data["beam"]["discretization"] == {"quadrature_degree": 4, "degree": 1}
    assert data["flow"]["discretization"] == {"quadrature_degree": 4}
    assert "# the beam" in report.after and "# its own" in report.after


def test_a_solid_merged_into_another_physics_keeps_that_as_it_was() -> None:
    old = (
        "schema_version: 1\nphysics:\n  beam: &b\n    type: solid_mechanics\n    regions: [a]\n"
        "  flow:\n    <<: *b\n    type: laminar_flow\n"
    )
    report = migrate_text(old)
    assert report.ok, report.problems
    assert yaml.safe_load(report.after)["physics"] == {
        "beam": {"type": "solid_mechanics", "regions": ["a"], "discretization": {"degree": 1}},
        "flow": {"type": "laminar_flow", "regions": ["a"]},
    }
