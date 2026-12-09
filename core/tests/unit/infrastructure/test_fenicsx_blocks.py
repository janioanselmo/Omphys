"""Parts of the block machinery for broken fields (ADR 0020, J2) that do not need dolfinx."""

from __future__ import annotations

from omphys.domain.physics import (
    BoundaryCondition,
    BoundaryConditionKind,
    BoundaryConditionType,
    FieldVariable,
    Parameters,
    ParameterSpec,
    PhysicsInterface,
    PhysicsSetup,
    Placement,
)
from omphys.domain.shared import Identifier, Quantity
from omphys.infrastructure.fenicsx.blocks import add_forms, contact_interfaces

i = Identifier

TOY = PhysicsInterface(
    name=i("toy"),
    variables=(FieldVariable(i("temperature"), "K"),),
    boundary_condition_types=(
        BoundaryConditionType(
            i("contact"),
            BoundaryConditionKind.CONTACT,
            (ParameterSpec(i("resistance"), "m**2*K/W"),),
            placement=Placement.INTERFACE,
        ),
        BoundaryConditionType(
            i("fixed"),
            BoundaryConditionKind.DIRICHLET,
            (ParameterSpec(i("temperature"), "K"),),
            placement=Placement.ANY,
        ),
    ),
    material_properties=(ParameterSpec(i("thermal_conductivity"), "W/(m*K)"),),
)


def _contact(*names: str) -> BoundaryCondition:
    value = Parameters.of({"resistance": Quantity.parse("1e-4 m**2*K/W")})
    return BoundaryCondition(i("contact"), tuple(i(n) for n in names), value)


def test_contact_interfaces_in_condition_order_without_repeats() -> None:
    fixed = BoundaryCondition(
        i("fixed"), (i("cold"),), Parameters.of({"temperature": Quantity.parse("300 K")})
    )
    setup = PhysicsSetup(i("heat"), TOY, (), (fixed, _contact("bc", "ab"), _contact("cd")))
    assert contact_interfaces(setup) == (i("bc"), i("ab"), i("cd"))


def test_a_setup_without_contact_has_no_contact_interface() -> None:
    assert contact_interfaces(PhysicsSetup(i("heat"), TOY, (), ())) == ()


def test_add_forms_skips_missing_terms() -> None:
    assert add_forms(None, None) is None
    assert add_forms(None, 2, None, 3) == 5
