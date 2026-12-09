"""The species formulation is importable and published without the FEM engine."""

from __future__ import annotations

from importlib.metadata import entry_points

import pytest

from omphys.domain.physics import BoundaryCondition, Parameters, PhysicsSetup
from omphys.domain.shared import Identifier, Quantity
from omphys_species.domain import SPECIES_TRANSPORT
from omphys_species.infrastructure.fenicsx import SPECIES_FENICSX, SpeciesFenicsxFormulation
from omphys_species.infrastructure.fenicsx.formulation import MOLAR_FLOW_UNITS, _guess


def test_published_formulation_follows_the_model_degree() -> None:
    assert isinstance(SPECIES_FENICSX, SpeciesFenicsxFormulation)
    assert SPECIES_FENICSX.degree is None

    class Context:
        degree = 2

    assert SPECIES_FENICSX.element_degree(Context()) == 2  # type: ignore[arg-type]
    assert SpeciesFenicsxFormulation(1).element_degree(Context()) == 1  # type: ignore[arg-type]


def test_fixed_degree_must_be_positive() -> None:
    with pytest.raises(ValueError, match="degree must be at least 1"):
        SpeciesFenicsxFormulation(0)


def test_entry_point_points_to_the_formulation() -> None:
    [ep] = [ep for ep in entry_points(group="omphys.fenicsx") if ep.name == "species_transport"]
    assert ep.load() is SPECIES_FENICSX


def test_axisymmetric_and_flow_units() -> None:
    assert SPECIES_FENICSX.supports_axisymmetric
    assert MOLAR_FLOW_UNITS == {"m^2": "mol/s", "m": "mol/(m*s)", "1": "mol/(m^2*s)"}
    for measure, unit in MOLAR_FLOW_UNITS.items():  # a flux density times the measure
        assert Quantity.of(1, f"mol/(m**2*s)*{measure.replace('^', '**')}").has_dimension_of(unit)


def test_newton_starts_from_the_mean_given_concentration() -> None:
    def condition(kind: str, boundary: str, **values: str) -> BoundaryCondition:
        parameters = Parameters.of({k: Quantity.parse(v) for k, v in values.items()})
        return BoundaryCondition(Identifier(kind), (Identifier(boundary),), parameters)

    setup = PhysicsSetup(
        Identifier("species"),
        SPECIES_TRANSPORT,
        boundary_conditions=(
            condition("concentration", "a", concentration="3 mol/m^3"),
            condition(
                "mass_transfer",
                "b",
                mass_transfer_coefficient="1 mm/s",
                external_concentration="1 mol/m^3",
            ),
            condition("outflow", "c"),
        ),
    )
    assert _guess(setup) == pytest.approx(2.0)
    assert _guess(PhysicsSetup(Identifier("s"), SPECIES_TRANSPORT)) == 0.0
