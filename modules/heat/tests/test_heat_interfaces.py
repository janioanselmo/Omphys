"""Heat transfer conditions on interfaces between regions, validated in the domain (ADR 0020)."""

from __future__ import annotations

import pytest

from omphys.domain.expressions import Expression, ExpressionError
from omphys.domain.geometry import Boundary, Geometry, Region, Space
from omphys.domain.materials import ConstantModel, Material, MaterialId, Property, Reference
from omphys.domain.model import MaterialAssignment, ModelValidationError, SimulationModel
from omphys.domain.physics import BoundaryCondition, Parameters, ParameterValue, PhysicsSetup
from omphys.domain.shared import Identifier, Quantity
from omphys.domain.study import Stationary, Study
from omphys_heat.domain import HEAT_TRANSFER

i = Identifier

STEEL = Material(
    MaterialId("metals/steel"),
    "steel",
    (Property(i("thermal_conductivity"), ConstantModel(Quantity.parse("16 W/(m*K)")), i("b")),),
    (Reference(i("b"), "Author, Title, 2020."),),
)

GEOMETRY = Geometry(
    Space.PLANE,
    (Region(i("block")), Region(i("plate"))),
    (
        Boundary(i("cold")),
        Boundary(i("top")),
        Boundary(i("joint"), sides=(i("block"), i("plate"))),
    ),
)

FIXED = BoundaryCondition(
    i("temperature"), (i("cold"),), Parameters.of({"temperature": Quantity.parse("20 degC")})
)


def model(type_: str, boundary: str, flux: ParameterValue | None = None) -> SimulationModel:
    value = flux if flux is not None else Quantity.parse("500 W/m**2")
    condition = BoundaryCondition(i(type_), (i(boundary),), Parameters.of({"heat_flux": value}))
    return SimulationModel(
        i("case"),
        GEOMETRY,
        (MaterialAssignment(i("steel"), STEEL, GEOMETRY.region_names),),
        (PhysicsSetup(i("heat"), HEAT_TRANSFER, (), (FIXED, condition)),),
        (Study(i("main"), (Stationary(),)),),
    )


def test_surface_heat_source_on_an_interface() -> None:
    assert model("surface_heat_source", "joint").geometry.interface_names == (i("joint"),)


def test_surface_heat_source_may_vary_in_space() -> None:
    model("surface_heat_source", "joint", Expression.parse("500[W/m^2] * (1 + x / 1[m])"))


def test_surface_heat_source_is_refused_on_an_outer_boundary() -> None:
    with pytest.raises(ModelValidationError, match="top is an outer boundary"):
        model("surface_heat_source", "top")


def test_heat_flux_is_refused_on_an_interface() -> None:
    with pytest.raises(ModelValidationError, match="joint is an interface between two regions"):
        model("heat_flux", "joint")


def test_surface_heat_source_may_not_depend_on_temperature() -> None:
    # Declared varies_in space and time only: refused with the expression's column.
    flux = Expression.parse("temperature * 1[W/(m^2*K)]")
    with pytest.raises(ExpressionError, match="heat_flux cannot vary in field"):
        model("surface_heat_source", "joint", flux)
