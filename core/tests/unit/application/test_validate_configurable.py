"""A physics configured by the model's ``equation`` block (ADR 0026, I2), via ``validate_model``.

A toy configurable physics stands in for the ``pde`` module: its field and
unit come from the block; problems are located inside the block.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports import SourceDocument
from omphys.application.use_cases import validate_model
from omphys.application.use_cases.list_modules import list_interfaces
from omphys.domain.expressions import Expression
from omphys.domain.geometry import Space
from omphys.domain.materials import Material, MaterialId
from omphys.domain.physics import (
    BoundaryConditionKind,
    BoundaryConditionType,
    ConfigurablePhysics,
    ConfiguredPhysics,
    EquationBlock,
    FieldVariable,
    ParameterSpec,
    PhysicsInterface,
    SettingsError,
)
from omphys.domain.shared import Identifier, InvariantViolationError, UnknownEntityError

i = Identifier


def configure(block: EquationBlock, space: Space) -> ConfiguredPhysics:
    field = block.get("field")
    unit = block.get("unit")
    if not isinstance(field, str):
        raise SettingsError("field must be a name", ("field",))
    if not isinstance(unit, str):
        raise SettingsError("unit must be a text", ("unit",))
    regions = block.get("regions") or ()
    assert isinstance(regions, tuple)
    interface = PhysicsInterface(
        i("toy"),
        (FieldVariable(i(field), unit),),
        (
            BoundaryConditionType(
                i("fixed"), BoundaryConditionKind.DIRICHLET, (ParameterSpec(i(field), unit),)
            ),
        ),
    )
    named = tuple((i(str(r)), ("equation", "regions", n)) for n, r in enumerate(regions))
    return ConfiguredPhysics(interface, {"space": space, "rate": block.get("rate")}, named)


TOY = ConfigurablePhysics(i("toy"), configure, "a toy")
FIXED = PhysicsInterface(i("fixed_type"), (FieldVariable(i("v"), "V"),))


class Catalog:
    def names(self) -> tuple[str, ...]:
        return ("fixed_type", "toy")

    def get(self, name: str) -> PhysicsInterface | ConfigurablePhysics:
        if name == "toy":
            return TOY
        if name == "fixed_type":
            return FIXED
        raise UnknownEntityError(f"unknown physics type {name!r}")


class NoCouplings:
    def names(self) -> tuple[str, ...]:
        return ()

    def get(self, name: str) -> Any:
        raise UnknownEntityError(name)


class Library:
    def get(self, material_id: MaterialId) -> Material:
        raise UnknownEntityError(str(material_id))


class Reader:
    def __init__(self, data: Any) -> None:
        self.data = data

    def read(self, path: Path) -> SourceDocument:
        return SourceDocument(self.data, str(path), {})


def doc(physics: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "name": "m",
        "geometry": {"space": "2d", "regions": ["a", "b"], "boundaries": ["wall"]},
        "physics": {"p": physics},
        "studies": {"s": {"steps": [{"type": "stationary"}]}},
    }


def check(physics: dict[str, Any]):  # type: ignore[no-untyped-def]
    return validate_model(Path("m.yaml"), Reader(doc(physics)), Catalog(), Library())


GOOD = {
    "type": "toy",
    "equation": {"field": "c", "unit": "mol/m^3", "rate": {"expression": "2[1/s]*x/1[m]"}},
    "boundary_conditions": [{"type": "fixed", "boundaries": "wall", "c": "1 mol/m^3"}],
}


def test_the_interface_and_the_specification_come_from_the_block() -> None:
    report = check(GOOD)
    assert report.ok, [str(p) for p in report.problems]
    [setup] = report.model.physics
    assert setup.interface.variable("c").unit == "mol/m^3"
    assert setup.specification["space"] is Space.PLANE
    assert isinstance(setup.specification["rate"], Expression)


def test_configure_errors_point_inside_the_block() -> None:
    report = check({**GOOD, "equation": {"field": 3, "unit": "K"}})
    [problem] = report.problems
    assert problem.field == "physics.p.equation.field"
    assert problem.message == "field must be a name"


def test_a_bad_expression_in_the_block_is_located() -> None:
    report = check(
        {**GOOD, "equation": {"field": "c", "unit": "K", "rate": {"expression": "2 +"}}}
    )
    [problem] = report.problems
    assert problem.field == "physics.p.equation.rate"


def test_a_configurable_physics_needs_its_block() -> None:
    report = check({"type": "toy"})
    [problem] = report.problems
    assert "needs an 'equation' block" in problem.message


def test_other_physics_take_no_block() -> None:
    report = check({"type": "fixed_type", "equation": {"x": 1}})
    [problem] = report.problems
    assert problem.field == "physics.p.equation"
    assert "takes no 'equation' block" in problem.message


def test_regions_named_in_the_block_are_checked() -> None:
    report = check({**GOOD, "equation": {**GOOD["equation"], "regions": ["a", "nowhere"]}})
    [problem] = report.problems
    assert "unknown region nowhere" in problem.message
    assert problem.field == "physics.p.equation.regions[1]"
    report = check({**GOOD, "regions": ["a"], "equation": {**GOOD["equation"], "regions": ["b"]}})
    [problem] = report.problems
    assert "outside the physics regions" in problem.message


def test_the_interface_must_carry_the_physics_name() -> None:
    wrong = ConfigurablePhysics(
        i("other"), lambda block, space: ConfiguredPhysics(FIXED, None), "renamed"
    )
    with pytest.raises(InvariantViolationError, match="names must match"):
        wrong.configured(EquationBlock(), Space.PLANE)


def test_equation_block_keys_are_unique() -> None:
    block = EquationBlock.of({"a": 1, "b": "x"})
    assert block.keys == ("a", "b") and "a" in block and len(block) == 2
    assert block.get("z") is None
    with pytest.raises(InvariantViolationError):
        EquationBlock((("a", 1), ("a", 2)))


def test_listing_shows_a_configurable_physics() -> None:
    report = list_interfaces(Catalog(), NoCouplings())
    assert report.ok
    assert TOY in report.physics


def test_a_configurable_physics_names_its_field_in_the_block_not_with_field() -> None:
    report = check({**GOOD, "field": "d"})
    [problem] = report.problems
    assert problem.field == "physics.p.field"
    assert "equation" in problem.message
