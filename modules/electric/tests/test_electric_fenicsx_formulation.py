"""The electric formulation is importable and published without the FEM engine."""

from __future__ import annotations

from importlib.metadata import entry_points

import pytest

from omphys.domain.physics import BoundaryCondition, Parameters, PhysicsSetup
from omphys.domain.shared import Identifier, Quantity, si_symbol
from omphys_electric.domain import ELECTRIC_CURRENTS
from omphys_electric.infrastructure.fenicsx import ELECTRIC_FENICSX, ElectricFenicsxFormulation
from omphys_electric.infrastructure.fenicsx.formulation import CURRENT_UNITS, POWER_UNITS, _guess


def test_published_formulation_follows_the_model_degree() -> None:
    assert isinstance(ELECTRIC_FENICSX, ElectricFenicsxFormulation)
    assert ELECTRIC_FENICSX.degree is None

    class Context:
        degree = 3

    assert ELECTRIC_FENICSX.element_degree(Context()) == 3  # type: ignore[arg-type]
    assert ElectricFenicsxFormulation(2).element_degree(Context()) == 2  # type: ignore[arg-type]


def test_fixed_degree_must_be_positive() -> None:
    with pytest.raises(ValueError, match="degree must be at least 1"):
        ElectricFenicsxFormulation(0)


def test_entry_point_points_to_the_formulation() -> None:
    [ep] = [ep for ep in entry_points(group="omphys.fenicsx") if ep.name == "electric_currents"]
    assert ep.load() is ELECTRIC_FENICSX


def test_no_mass_and_current_units() -> None:
    plain = PhysicsSetup(Identifier("e"), ELECTRIC_CURRENTS)  # quasi-static: no mass
    assert ELECTRIC_FENICSX.mass(None, plain, None) is None  # type: ignore[arg-type]
    assert ELECTRIC_FENICSX.storage(None, plain, None) is None  # type: ignore[arg-type]
    assert ELECTRIC_FENICSX.supports_axisymmetric
    assert CURRENT_UNITS == {"m^2": "A", "m": "A/m", "1": "A/m^2"}
    assert POWER_UNITS == {"m^2": "W", "m": "W/m", "1": "W/m^2"}
    assert callable(ELECTRIC_FENICSX.contact)  # conditions that break the potential (ADR 0020)


def test_the_current_density_is_a_derived_field() -> None:
    # The backend writes what derived_fields returns (DerivedFields protocol); the field
    # itself is checked in tests/integration (bar, series, side by side, MMS rates).
    assert callable(getattr(ELECTRIC_FENICSX, "derived_fields", None))


def test_outputs_use_named_si_units() -> None:
    [potential] = ELECTRIC_CURRENTS.variables
    assert potential.si_unit == "kg*m**2/A/s**3"
    assert potential.si_symbol == "V"
    assert all(si_symbol(unit) == unit for unit in CURRENT_UNITS.values())
    assert all(si_symbol(unit) == unit for unit in POWER_UNITS.values())


def test_newton_starts_from_the_mean_given_potential() -> None:
    def condition(kind: str, boundary: str, **values: str) -> BoundaryCondition:
        parameters = Parameters.of({k: Quantity.parse(v) for k, v in values.items()})
        return BoundaryCondition(Identifier(kind), (Identifier(boundary),), parameters)

    setup = PhysicsSetup(
        Identifier("electric"),
        ELECTRIC_CURRENTS,
        boundary_conditions=(
            condition("electric_potential", "a", electric_potential="10 V"),
            condition("ground", "b"),
        ),
    )
    assert _guess(setup) == pytest.approx(5.0)
    assert _guess(PhysicsSetup(Identifier("e"), ELECTRIC_CURRENTS)) == 0.0


def test_vacuum_permittivity_is_codata() -> None:
    from omphys.domain.shared import Quantity
    from omphys_electric.infrastructure.fenicsx.formulation import VACUUM_PERMITTIVITY

    expected = Quantity.of(1, "vacuum_permittivity").si_value
    assert abs(VACUUM_PERMITTIVITY / expected - 1) < 1e-9
