"""The solid formulation is importable and published without the FEM engine."""

from __future__ import annotations

from importlib.metadata import entry_points
from types import SimpleNamespace

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.domain.geometry import Space
from omphys.domain.physics import Parameters, PhysicsSetup
from omphys.domain.shared import Identifier, Quantity
from omphys.infrastructure.fenicsx import BoundaryReaction
from omphys_solid.domain import SOLID_MECHANICS, SOLID_MECHANICS_PLANE_STRESS
from omphys_solid.infrastructure.fenicsx import (
    SOLID_FENICSX,
    SOLID_PLANE_STRESS_FENICSX,
    SolidFenicsxFormulation,
)
from omphys_solid.infrastructure.fenicsx.formulation import (
    FORCE_UNITS,
    _check_axes,
    cauchy_components,
)


def _context(space: Space, measure: str = "m^2") -> SimpleNamespace:
    return SimpleNamespace(
        degree=2,
        model=SimpleNamespace(geometry=SimpleNamespace(space=space)),
        setup=SimpleNamespace(label="solid"),
        axisymmetric=space is Space.AXISYMMETRIC,
        dimension=3 if space is Space.SOLID else 2,
        boundary_measure_unit=measure,
    )


def test_published_formulations() -> None:
    assert isinstance(SOLID_FENICSX, SolidFenicsxFormulation)
    assert SOLID_FENICSX.degree is None and not SOLID_FENICSX.plane_stress
    assert SOLID_PLANE_STRESS_FENICSX.plane_stress
    assert SOLID_FENICSX.supports_axisymmetric
    assert not SOLID_PLANE_STRESS_FENICSX.supports_axisymmetric
    assert SOLID_FENICSX.element_degree(_context(Space.PLANE)) == 2  # type: ignore[arg-type]
    assert SolidFenicsxFormulation(1).element_degree(_context(Space.PLANE)) == 1  # type: ignore[arg-type]


def test_fixed_degree_must_be_positive() -> None:
    with pytest.raises(ValueError, match="degree must be at least 1"):
        SolidFenicsxFormulation(0)


@pytest.mark.parametrize(
    ("name", "formulation"),
    [
        ("solid_mechanics", SOLID_FENICSX),
        ("solid_mechanics_plane_stress", SOLID_PLANE_STRESS_FENICSX),
    ],
)
def test_entry_points_point_to_the_formulations(name: str, formulation: object) -> None:
    [ep] = [ep for ep in entry_points(group="omphys.fenicsx") if ep.name == name]
    assert ep.load() is formulation


def test_axes_by_space_and_plane_stress_only_in_plane_2d() -> None:
    assert SOLID_FENICSX.axes(_context(Space.SOLID)) == ("x", "y", "z")  # type: ignore[arg-type]
    assert SOLID_FENICSX.axes(_context(Space.AXISYMMETRIC)) == ("r", "z")  # type: ignore[arg-type]
    assert SOLID_PLANE_STRESS_FENICSX.axes(_context(Space.PLANE)) == ("x", "y")  # type: ignore[arg-type]
    with pytest.raises(SimulationError, match="plane stress is for plane 2d"):
        SOLID_PLANE_STRESS_FENICSX.axes(_context(Space.SOLID))  # type: ignore[arg-type]
    with pytest.raises(SimulationError, match="not 1d"):
        SOLID_FENICSX.axes(_context(Space.LINE))  # type: ignore[arg-type]


def test_reaction_forces_by_component() -> None:
    items = SOLID_FENICSX.boundary_quantities(_context(Space.SOLID), None, None)  # type: ignore[arg-type]
    assert items == [
        BoundaryReaction("reaction_force_x", "N", component=0, inward=True),
        BoundaryReaction("reaction_force_y", "N", component=1, inward=True),
        BoundaryReaction("reaction_force_z", "N", component=2, inward=True),
    ]
    plane = SOLID_PLANE_STRESS_FENICSX.boundary_quantities(
        _context(Space.PLANE, "m"),  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        None,
    )
    assert [(q.name, q.unit) for q in plane] == [
        ("reaction_force_x", "N/m"),
        ("reaction_force_y", "N/m"),
    ]
    assert FORCE_UNITS == {"m^2": "N", "m": "N/m"}


def test_components_outside_the_space_are_refused() -> None:
    p = Parameters.of({"traction_z": Quantity.of(1, "Pa"), "traction_x": Quantity.of(1, "Pa")})
    setup = SimpleNamespace(label="solid")
    with pytest.raises(SimulationError, match="gives traction_z"):
        _check_axes(setup, "boundary condition traction", p, "traction", ("x", "y"))  # type: ignore[arg-type]
    _check_axes(setup, "boundary condition traction", p, "traction", ("x", "y", "z"))  # type: ignore[arg-type]


def test_linear_elasticity_has_no_nonlinear_terms() -> None:
    setup = PhysicsSetup(Identifier("solid"), SOLID_MECHANICS)
    assert SOLID_FENICSX.nonlinear(None, setup, None) is None  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("choice", "hyperelastic"),
    [
        (None, False),
        ("linear_elastic", False),
        ("saint_venant_kirchhoff", True),
        ("neo_hookean", True),
        ("incompressible_neo_hookean", True),
    ],
)
def test_material_model_of_a_setup(choice: str | None, hyperelastic: bool) -> None:
    options = () if choice is None else ((Identifier("material_model"), choice),)
    setup = PhysicsSetup(Identifier("solid"), SOLID_MECHANICS, options=options)
    assert SOLID_FENICSX.material_model(setup) == (choice or "linear_elastic")
    assert SOLID_FENICSX.hyperelastic(setup) is hyperelastic
    plate = PhysicsSetup(Identifier("plate"), SOLID_MECHANICS_PLANE_STRESS)
    assert SOLID_PLANE_STRESS_FENICSX.material_model(plate) == "linear_elastic"


@pytest.mark.parametrize("choice", ["saint_venant_kirchhoff", "neo_hookean"])
def test_plane_stress_offers_the_compressible_hyperelastic_models(choice: str) -> None:
    options = ((Identifier("material_model"), choice),)
    plate = PhysicsSetup(Identifier("plate"), SOLID_MECHANICS_PLANE_STRESS, options=options)
    assert SOLID_PLANE_STRESS_FENICSX.material_model(plate) == choice
    assert SOLID_PLANE_STRESS_FENICSX.hyperelastic(plate)
    assert not SOLID_PLANE_STRESS_FENICSX.mixed(plate)


def test_cauchy_components_by_space() -> None:
    names = {
        space: list(cauchy_components(_context(space)))  # type: ignore[arg-type]
        for space in (Space.SOLID, Space.PLANE, Space.AXISYMMETRIC)
    }
    assert names[Space.AXISYMMETRIC] == ["rr", "zz", "rz", "hoop"]
    assert names[Space.PLANE] == ["xx", "yy", "xy", "zz"]
    assert names[Space.SOLID] == ["xx", "yy", "zz", "xy", "xz", "yz"]


@pytest.mark.parametrize(
    ("choice", "mixed"), [(None, False), ("displacement", False), ("mixed", True)]
)
def test_formulation_option_of_a_setup(choice: str | None, mixed: bool) -> None:
    options = () if choice is None else ((Identifier("formulation"), choice),)
    setup = PhysicsSetup(Identifier("solid"), SOLID_MECHANICS, options=options)
    assert SOLID_FENICSX.mixed(setup) is mixed
    plate = PhysicsSetup(Identifier("plate"), SOLID_MECHANICS_PLANE_STRESS)
    assert SOLID_PLANE_STRESS_FENICSX.mixed(plate) is False
