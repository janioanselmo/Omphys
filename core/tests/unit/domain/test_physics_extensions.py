"""Identifier parameters, discretization sections, physics rules and ``with_essential``.

The small core extensions ADR 0022 needs (answer 3), tested with a toy physics:
the core must not ship concrete physics.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from omphys.domain.expressions import Dependence
from omphys.domain.geometry import Boundary, Geometry, Region, Space
from omphys.domain.materials import ConstantModel, Material, MaterialId, Property, Reference
from omphys.domain.model import MaterialAssignment, ModelValidationError, SimulationModel
from omphys.domain.physics import (
    BoundaryCondition,
    BoundaryConditionKind,
    BoundaryConditionType,
    Discretization,
    DiscretizationSection,
    FieldVariable,
    Finding,
    ParameterKind,
    Parameters,
    ParameterSpec,
    PhysicsInterface,
    PhysicsSetup,
    SettingsError,
    Severity,
    check_parameters,
)
from omphys.domain.shared import (
    Identifier,
    InvariantViolationError,
    Quantity,
    UnitError,
    UnknownEntityError,
)
from omphys.domain.study import Stationary, Study

i = Identifier
GROUP = ParameterSpec(i("group"), "", required=False, kind=ParameterKind.IDENTIFIER)
LEVEL = ParameterSpec(i("level"), "K")


# ----------------------------------------------------------------- identifier parameters


def test_identifier_spec_takes_a_name_only() -> None:
    assert GROUP.is_identifier
    assert not LEVEL.is_identifier
    GROUP.check(i("oven"))
    with pytest.raises(InvariantViolationError, match="group must be a name"):
        GROUP.check(Quantity.parse("3 K"), context="toy")
    with pytest.raises(UnitError, match="level must be a value with a unit, got the name oven"):
        LEVEL.check(i("oven"))


@pytest.mark.parametrize(
    ("unit", "extra", "word"),
    [
        ("K", {}, "unit"),
        ("", {"minimum": Quantity.dimensionless(0)}, "minimum"),
        ("", {"varies_in": frozenset({Dependence.SPACE})}, "varies_in"),
    ],
)
def test_identifier_spec_takes_no_unit_or_bounds(
    unit: str, extra: dict[str, object], word: str
) -> None:
    with pytest.raises(InvariantViolationError, match=f"takes no {word}"):
        ParameterSpec(i("g"), unit, kind=ParameterKind.IDENTIFIER, **extra)  # type: ignore[arg-type]


def test_parameters_keep_names_apart_from_values() -> None:
    params = Parameters.of({"level": Quantity.parse("300 K"), "group": i("oven")})
    assert params.items == ((i("level"), Quantity.parse("300 K")),)
    assert params.labels == ((i("group"), i("oven")),)
    assert params.names == (i("group"), i("level"))
    assert len(params) == 2
    assert "group" in params
    assert params.identifier("group") == i("oven")
    assert params.get("level") == Quantity.parse("300 K")
    with pytest.raises(InvariantViolationError, match="is a name, not a value"):
        params.value("group")
    with pytest.raises(InvariantViolationError, match="is a value, not a name"):
        params.identifier("level")
    with pytest.raises(UnknownEntityError, match="no parameter 'other'"):
        params.identifier("other")
    with pytest.raises(InvariantViolationError, match="more than once"):
        Parameters(((i("group"), Quantity.parse("1 K")),), ((i("group"), i("x")),))


def test_check_parameters_checks_names_too() -> None:
    check_parameters(Parameters.of({"level": Quantity.parse("1 K")}), (LEVEL, GROUP), context="c")
    given = Parameters.of({"level": Quantity.parse("1 K"), "group": i("g")})
    check_parameters(given, (LEVEL, GROUP), context="c")
    with pytest.raises(InvariantViolationError, match="unknown parameters group"):
        check_parameters(given, (LEVEL,), context="c")


def test_a_material_property_is_never_an_identifier() -> None:
    with pytest.raises(InvariantViolationError, match="must be a quantity: group"):
        PhysicsInterface(i("toy"), (FieldVariable(i("t"), "K"),), material_properties=(GROUP,))


# ----------------------------------------------------------------- discretization sections


def read_block(raw: object) -> object:
    if not isinstance(raw, dict) or not isinstance(raw.get("n", 1), int):
        raise SettingsError("n must be a whole number", ("n",))
    return ("block", raw.get("n", 1))


BLOCK = DiscretizationSection(i("block"), read_block)


def test_discretization_holds_sections_sorted() -> None:
    d = Discretization(2, ((i("zeta"), 1), (i("block"), 2)))
    assert d.sections == ((i("block"), 2), (i("zeta"), 1))
    assert d.section("block") == 2
    assert d.section("other") is None
    assert str(d) == "P2"
    with pytest.raises(InvariantViolationError, match="more than once"):
        Discretization(1, ((i("block"), 1), (i("block"), 2)))


def test_the_physics_lists_its_sections() -> None:
    toy = PhysicsInterface(
        i("toy"), (FieldVariable(i("t"), "K"),), discretization_sections=(BLOCK,)
    )
    assert toy.discretization_section("block") is BLOCK
    with pytest.raises(InvariantViolationError, match="available: degree, block"):
        toy.discretization_section("other")
    with pytest.raises(InvariantViolationError, match="no discretization setting 'block'"):
        PhysicsSetup(
            i("p"),
            PhysicsInterface(i("bare"), (FieldVariable(i("t"), "K"),)),
            discretization=Discretization(1, ((i("block"), 1),)),
        )
    with pytest.raises(InvariantViolationError, match="repeats discretization sections"):
        PhysicsInterface(
            i("toy"), (FieldVariable(i("t"), "K"),), discretization_sections=(BLOCK, BLOCK)
        )


def test_settings_error_carries_its_path() -> None:
    with pytest.raises(SettingsError) as error:
        read_block({"n": "x"})
    assert error.value.path == ("n",)
    assert isinstance(error.value, InvariantViolationError)


# ----------------------------------------------------------------- rules and with_essential


FIXED = BoundaryConditionType(
    i("fixed"), BoundaryConditionKind.DIRICHLET, (ParameterSpec(i("value"), "K"),)
)
FLUX = BoundaryConditionType(
    i("flux"), BoundaryConditionKind.NEUMANN, (ParameterSpec(i("q"), "W/m**2"),)
)
GLOW = BoundaryConditionType(
    i("glow"), BoundaryConditionKind.ROBIN, (GROUP,), with_essential=True, unsolved="later"
)


def glow_rules(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    for index, bc in enumerate(setup.boundary_conditions):
        if bc.type != i("glow"):
            continue
        if space is Space.LINE:
            yield Finding("no glow in 1D", ("boundary_conditions", index, "type"))
        yield Finding("glowing", ("boundary_conditions", index), Severity.NOTE)
        if "group" not in bc.parameters:
            yield Finding("no group", ("boundary_conditions", index), Severity.WARNING)


TOY = PhysicsInterface(
    i("toy"),
    (FieldVariable(i("t"), "K"),),
    (FIXED, FLUX, GLOW),
    material_properties=(ParameterSpec(i("k"), "W/(m*K)"),),
    rules=(glow_rules,),
)


def test_an_essential_type_cannot_set_with_essential() -> None:
    with pytest.raises(InvariantViolationError, match="sets no with_essential"):
        BoundaryConditionType(i("x"), BoundaryConditionKind.DIRICHLET, (), with_essential=True)


def conditions(*bcs: tuple[str, dict[str, object]]) -> tuple[BoundaryCondition, ...]:
    return tuple(
        BoundaryCondition(i(kind), (i("wall"),), Parameters.of(params))  # type: ignore[arg-type]
        for kind, params in bcs
    )


def test_with_essential_shares_a_boundary_with_a_fixed_value() -> None:
    fixed = ("fixed", {"value": Quantity.parse("1 K")})
    PhysicsSetup(i("p"), TOY, (), conditions(fixed, ("glow", {})))
    with pytest.raises(InvariantViolationError, match=r"essential condition fixed and also flux$"):
        PhysicsSetup(
            i("p"),
            TOY,
            (),
            conditions(fixed, ("glow", {}), ("flux", {"q": Quantity.parse("1 W/m**2")})),
        )


def model(space: Space, *bcs: tuple[str, dict[str, object]]) -> SimulationModel:
    material = Material(
        MaterialId("m"),
        "m",
        (Property(i("k"), ConstantModel(Quantity.parse("1 W/(m*K)")), i("r")),),
        (Reference(i("r"), "Ref."),),
    )
    geometry = Geometry(space, (Region(i("body")),), (Boundary(i("wall")),))
    return SimulationModel(
        i("case"),
        geometry,
        (MaterialAssignment(i("m"), material, (i("body"),)),),
        (PhysicsSetup(i("p"), TOY, (), conditions(*bcs)),),
        (Study(i("s"), (Stationary(),)),),
    )


def test_rules_report_located_findings() -> None:
    found = model(Space.PLANE, ("glow", {})).findings()
    assert [(f.severity, f.message, f.path) for f in found] == [
        (Severity.NOTE, "physics p: glowing", ("physics", "p", "boundary_conditions", 0)),
        (Severity.WARNING, "physics p: no group", ("physics", "p", "boundary_conditions", 0)),
    ]
    assert (
        model(Space.PLANE, ("glow", {"group": i("a")})).findings()[-1].message.endswith("glowing")
    )


def test_rule_errors_make_the_model_invalid() -> None:
    with pytest.raises(ModelValidationError) as error:
        model(Space.LINE, ("glow", {}))
    assert error.value.problems == ("physics p: no glow in 1D",)
    assert error.value.paths == (("physics", "p", "boundary_conditions", 0, "type"),)
