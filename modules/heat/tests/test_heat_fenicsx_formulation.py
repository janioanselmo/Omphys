"""The heat formulation is importable and published without the FEM engine."""

from __future__ import annotations

from importlib.metadata import entry_points

import pytest

from omphys_heat.infrastructure.fenicsx import HEAT_FENICSX, HeatFenicsxFormulation


def test_published_formulation_follows_the_model_degree() -> None:
    assert isinstance(HEAT_FENICSX, HeatFenicsxFormulation)
    assert HEAT_FENICSX.degree is None  # the model's discretization.degree (ADR 0017)

    class Context:
        degree = 3

    assert HEAT_FENICSX.element_degree(Context()) == 3  # type: ignore[arg-type]
    assert HeatFenicsxFormulation(2).element_degree(Context()) == 2  # type: ignore[arg-type]


def test_fixed_degree_must_be_positive() -> None:
    assert HeatFenicsxFormulation(2).degree == 2
    with pytest.raises(ValueError, match="degree must be at least 1"):
        HeatFenicsxFormulation(0)


def test_entry_point_points_to_the_formulation() -> None:
    [ep] = [ep for ep in entry_points(group="omphys.fenicsx") if ep.name == "heat_transfer"]
    assert ep.load() is HEAT_FENICSX


def test_heat_flow_unit_follows_the_boundary_measure() -> None:
    from omphys_heat.infrastructure.fenicsx.formulation import HEAT_FLOW_UNITS

    assert callable(HEAT_FENICSX.boundary_quantities)
    assert HEAT_FLOW_UNITS == {"m^2": "W", "m": "W/m", "1": "W/m^2"}


def test_outputs_use_named_si_units() -> None:
    from omphys.domain.shared import si_symbol
    from omphys_heat.domain import HEAT_TRANSFER
    from omphys_heat.infrastructure.fenicsx.formulation import HEAT_FLOW_UNITS

    [temperature] = HEAT_TRANSFER.variables
    assert temperature.si_symbol == "K"
    assert all(si_symbol(unit) == unit for unit in HEAT_FLOW_UNITS.values())


def test_a_peclet_number_that_cannot_be_evaluated_is_said_to_be_so() -> None:
    """External data (ADR 0053) are gone after the solve: no number, and the warning stays."""
    from types import SimpleNamespace

    from omphys.domain.expressions import Expression
    from omphys.domain.physics import Parameters
    from omphys.domain.shared import Identifier, Quantity

    velocity = Expression.parse("wind").with_external({"wind": Quantity.of(1, "m/s").dimension})
    parameters = Parameters(((Identifier("velocity_x"), velocity),))
    source = SimpleNamespace(type="advection", parameters=parameters)
    context = SimpleNamespace(
        model=SimpleNamespace(regions_of=lambda setup: ()),
        material_reads=lambda name: frozenset({"temperature", "t"}),
        fields={},
        state_fields={},
        global_fields={},
        step=None,  # not stationary: SUPG is off by default with data that change in time
        notes=[],
    )
    interface = SimpleNamespace(variables=())
    setup = SimpleNamespace(label="heat", sources=(source,), interface=interface)
    assert HEAT_FENICSX.scalar_quantities(context, setup, None) == []  # type: ignore[arg-type]
    [note] = context.notes
    assert "Péclet number not evaluated (it reads wind, not kept after the solve)" in note
    assert "SUPG off: the solution may oscillate" in note
