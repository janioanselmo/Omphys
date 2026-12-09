"""Identifier parameters, discretization sections and rule findings through ``validate_model``.

A toy physics stands in for the heat module (ADR 0022, PR 3); every problem is
checked with its file, line and field.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

from omphys.application.ports import SourceDocument
from omphys.application.use_cases import validate_model
from omphys.application.use_cases.run_model import _unsolved_conditions
from omphys.domain.geometry import Space
from omphys.domain.materials import Material, MaterialId
from omphys.domain.physics import (
    BoundaryConditionKind,
    BoundaryConditionType,
    DiscretizationSection,
    FieldVariable,
    Finding,
    ParameterKind,
    ParameterSpec,
    PhysicsInterface,
    PhysicsSetup,
    SettingsError,
    Severity,
)
from omphys.domain.shared import Identifier, Quantity, UnknownEntityError

i = Identifier


def read_block(raw: object) -> object:
    if not isinstance(raw, dict):
        raise SettingsError("expected a mapping")
    for key, value in raw.items():
        if key != "n":
            raise SettingsError(f"unknown setting {key!r}", (key,))
        if not isinstance(value, int):
            raise SettingsError("n must be a whole number", ("n",))
    return int(raw.get("n", 1))


def rules(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    for index, bc in enumerate(setup.boundary_conditions):
        if bc.type == i("glow"):
            group = bc.parameters.identifier("group") if "group" in bc.parameters else "none"
            yield Finding(f"group {group}", ("boundary_conditions", index), Severity.NOTE)
            if group == "none":
                yield Finding("no group", ("boundary_conditions", index), Severity.WARNING)


TOY = PhysicsInterface(
    i("toy"),
    (FieldVariable(i("temperature"), "K"),),
    (
        BoundaryConditionType(
            i("glow"),
            BoundaryConditionKind.ROBIN,
            (
                ParameterSpec(i("level"), "", minimum=Quantity.dimensionless(0)),
                ParameterSpec(i("group"), "", required=False, kind=ParameterKind.IDENTIFIER),
            ),
            unsolved="not yet (test)",
        ),
    ),
    discretization_sections=(DiscretizationSection(i("block"), read_block),),
    rules=(rules,),
)


class Catalog:
    def names(self) -> tuple[str, ...]:
        return ("toy",)

    def get(self, name: str) -> PhysicsInterface:
        if name != "toy":
            raise UnknownEntityError(f"unknown physics type {name!r}")
        return TOY


class Library:
    def get(self, material_id: MaterialId) -> Material:
        raise UnknownEntityError(str(material_id))


class Reader:
    def __init__(self, data: Any, lines: dict[tuple[str | int, ...], int]) -> None:
        self.data, self.lines = data, lines

    def read(self, path: Path) -> SourceDocument:
        return SourceDocument(self.data, str(path), self.lines)


def doc(bc: dict[str, Any], discretization: dict[str, Any] | None = None) -> dict[str, Any]:
    physics: dict[str, Any] = {"type": "toy", "boundary_conditions": [bc]}
    if discretization is not None:
        physics["discretization"] = discretization
    return {
        "schema_version": 1,
        "name": "m",
        "geometry": {"space": "2d", "regions": ["r"], "boundaries": ["wall"]},
        "physics": {"p": physics},
        "studies": {"s": {"steps": [{"type": "stationary"}]}},
    }


LINES = {
    ("physics", "p", "boundary_conditions", 0): 10,
    ("physics", "p", "boundary_conditions", 0, "group"): 13,
    ("physics", "p", "discretization", "block"): 20,
    ("physics", "p", "discretization", "block", "n"): 21,
}


def check(data: dict[str, Any]):  # type: ignore[no-untyped-def]
    return validate_model(Path("m.yaml"), Reader(data, LINES), Catalog(), Library())


def test_a_name_is_read_for_an_identifier_parameter() -> None:
    report = check(doc({"type": "glow", "boundaries": "wall", "level": 1, "group": "g1"}))
    assert report.ok, [str(p) for p in report.problems]
    assert report.model is not None
    [bc] = report.model.physics[0].boundary_conditions
    assert bc.parameters.identifier("group") == i("g1")
    assert [str(n) for n in report.notes] == [
        "m.yaml:10: physics.p.boundary_conditions[0]: physics p: group g1"
    ]


def test_a_bad_name_is_located() -> None:
    report = check(doc({"type": "glow", "boundaries": "wall", "level": 1, "group": 7}))
    assert [str(p) for p in report.problems] == [
        "m.yaml:13: physics.p.boundary_conditions[0].group: parameter group: expected a name "
        "(letters, digits, _ - .; starting with a letter), got 7"
    ]


def test_warnings_of_rules_reach_the_report() -> None:
    report = check(doc({"type": "glow", "boundaries": "wall", "level": 1}))
    assert report.ok
    assert [str(w) for w in report.warnings] == [
        "m.yaml:10: physics.p.boundary_conditions[0]: physics p: no group"
    ]


def test_an_unknown_type_is_reported_once_even_with_a_name() -> None:
    report = check(doc({"type": "glo", "boundaries": "wall", "group": "g1"}))
    [problem] = report.problems
    assert "has no boundary condition 'glo'" in str(problem)
    assert problem.line == 10


def test_a_section_is_read_by_the_physics() -> None:
    report = check(
        doc({"type": "glow", "boundaries": "wall", "level": 1}, {"degree": 1, "block": {"n": 3}})
    )
    assert report.ok, [str(p) for p in report.problems]
    assert report.model is not None
    assert report.model.physics[0].discretization.section("block") == 3


def test_section_errors_point_inside_the_block() -> None:
    report = check(doc({"type": "glow", "boundaries": "wall", "level": 1}, {"block": {"n": "x"}}))
    assert [str(p) for p in report.problems] == [
        "m.yaml:21: physics.p.discretization.block.n: n must be a whole number"
    ]


def test_run_refuses_unsolved_conditions() -> None:
    report = check(doc({"type": "glow", "boundaries": "wall", "level": 1}))
    assert report.model is not None
    [problem] = _unsolved_conditions(report.model)
    assert problem.message == (
        "physics p: boundary condition glow cannot be solved yet: not yet (test)"
    )
    assert problem.field == "physics.p.boundary_conditions[0]"


def test_json_schema_allows_section_blocks() -> None:
    from omphys.application.dto import ModelDoc

    schema = ModelDoc.model_json_schema()
    extra = schema["$defs"]["DiscretizationDoc"]["additionalProperties"]
    assert extra["type"] == "object"
