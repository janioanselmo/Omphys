"""Tests for the co-simulated step of a model and its external fields (ADR 0053)."""

from dataclasses import replace

import pytest

from omphys.domain.cosimulation import CoSimulation, CoSimulationInterface, ExternalField
from omphys.domain.expressions import Dependence, Expression, check
from omphys.domain.geometry import Boundary, Geometry, Region, Space
from omphys.domain.model import ModelValidationError, SimulationModel
from omphys.domain.physics import (
    BoundaryCondition,
    BoundaryConditionKind,
    BoundaryConditionType,
    FieldRank,
    FieldVariable,
    InitialCondition,
    Parameters,
    ParameterSpec,
    PhysicsInterface,
    PhysicsSetup,
    Source,
    SourceType,
)
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity, UnitError
from omphys.domain.study import Stationary, Study, TimeSpan, Transient


def i(name: str) -> Identifier:
    return Identifier(name)


def q(text: str) -> Quantity:
    return Quantity.parse(text)


VARIES = frozenset({Dependence.SPACE, Dependence.TIME})
TOY = PhysicsInterface(
    name=i("toy_heat"),
    variables=(FieldVariable(i("temperature"), "K"),),
    boundary_condition_types=(
        BoundaryConditionType(
            i("heat_flux"),
            BoundaryConditionKind.NEUMANN,
            (ParameterSpec(i("heat_flux"), "W/m**2", varies_in=VARIES),),
        ),
    ),
    source_types=(
        SourceType(
            i("heat_source"), (ParameterSpec(i("power_density"), "W/m**3", varies_in=VARIES),)
        ),
    ),
)
GEOMETRY = Geometry(
    Space.SOLID,
    regions=(Region(i("plate")), Region(i("base"))),
    boundaries=(
        Boundary(i("top")),
        Boundary(i("side")),
        Boundary(i("joint"), sides=(i("plate"), i("base"))),
    ),
)
STEP = Transient(TimeSpan(q("1 s"), q("0.1 s")))
FLUX = ExternalField(i("q_in"), "W/m^2")
INTERFACE = CoSimulationInterface(i("wet"), i("heat"), (i("top"),), (FLUX,))
SHARED = CoSimulation("other", i("main"), (INTERFACE,))


def read(text: str, shared: CoSimulation = SHARED) -> Expression:
    return Expression.parse(text).with_external(shared.external)


def condition(text: str = "2*q_in", boundary: str = "top") -> BoundaryCondition:
    return BoundaryCondition(
        i("heat_flux"), (i(boundary),), Parameters.of({"heat_flux": read(text)})
    )


def setup(*conditions: BoundaryCondition, interface: PhysicsInterface = TOY) -> PhysicsSetup:
    return PhysicsSetup(
        i("heat"),
        interface,
        boundary_conditions=conditions,
        initial_conditions=(InitialCondition(i("temperature"), q("300 K")),),
    )


def model(**changes: object) -> SimulationModel:
    values: dict[str, object] = {
        "name": i("shared"),
        "geometry": GEOMETRY,
        "materials": (),
        "physics": (setup(condition()),),
        "studies": (Study(i("main"), (STEP,)),),
        "co_simulation": SHARED,
        **changes,
    }
    return SimulationModel(**values)  # type: ignore[arg-type]


def problems(**changes: object) -> list[str]:
    with pytest.raises(ModelValidationError) as caught:
        model(**changes)
    return list(caught.value.problems)


def test_an_external_datum_varies_in_space_and_time_and_is_no_field() -> None:
    value = read("if(t < 1[s], -q_in, max(q_in, 5[W/m^2]))*x/1[m]")
    assert [d.name for d in value.external] == ["q_in", "q_in"]
    assert value.fields == ()
    assert value.depends_on() == VARIES
    assert check(value).dimension == q("1 W/m^2").dimension
    assert str(value) == "if(t < 1[s], -q_in, max(q_in, 5[W/m^2]))*x/1[m]"
    assert Expression.parse("q_in").depends_on() == {Dependence.FIELD}


def test_a_model_reads_external_data_on_its_interface() -> None:
    found = model()
    assert found.co_simulation is SHARED
    assert found.field_needs() == ()
    assert SHARED.physics == (i("heat"),)
    assert model(physics=(setup(),), co_simulation=None).co_simulation is None


def test_the_dimension_is_checked_where_it_is_read() -> None:
    wrong = replace(
        SHARED, interfaces=(replace(INTERFACE, reads=(ExternalField(i("q_in"), "K"),)),)
    )
    with pytest.raises(InvariantViolationError, match="heat_flux"):
        setup(
            BoundaryCondition(
                i("heat_flux"), (i("top"),), Parameters.of({"heat_flux": read("q_in", wrong)})
            )
        )
    assert any("declared in K" in p for p in problems(co_simulation=wrong))
    with pytest.raises(UnitError):
        ExternalField(i("a"), "nonsense")


def test_reads_outside_the_interface_are_refused() -> None:
    assert any(
        "given only on top" in p for p in problems(physics=(setup(condition(boundary="side")),))
    )
    source = Source(
        i("heat_source"), (i("plate"),), Parameters.of({"power_density": read("q_in/1[m]")})
    )
    volume = replace(setup(), sources=(source,))
    assert any("only a boundary condition" in p for p in problems(physics=(volume,)))
    assert any("no co-simulation interface" in p for p in problems(co_simulation=None))


def test_other_steps_may_not_read_external_data() -> None:
    first = Study(i("main"), (STEP, Transient(TimeSpan(q("2 s"), q("0.1 s"), q("1 s")))))
    assert any("only in the co-simulated step" in p for p in problems(studies=(first,)))


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"study": i("other")}, "unknown study other"),
        ({"step": 2}, "no step 2"),
        ({"interfaces": (replace(INTERFACE, boundaries=(i("lid"),)),)}, "unknown boundary lid"),
        ({"interfaces": (replace(INTERFACE, boundaries=(i("joint"),)),)}, "internal interface"),
        ({"interfaces": (replace(INTERFACE, physics=i("flow")),)}, "unknown physics flow"),
        ({"interfaces": (INTERFACE, INTERFACE)}, "wet is declared twice"),
        (
            {"interfaces": (INTERFACE, replace(INTERFACE, name=i("dry")))},
            "external field q_in is declared twice",
        ),
        (
            {
                "interfaces": (
                    replace(INTERFACE, reads=(FLUX, ExternalField(i("temperature"), "K"))),
                )
            },
            "temperature is taken",
        ),
        ({"interfaces": (replace(INTERFACE, reads=(FLUX, ExternalField(i("t"), "s"))),)}, "taken"),
    ],
)
def test_a_wrong_co_simulation_is_refused(changes: dict[str, object], message: str) -> None:
    assert any(message in p for p in problems(co_simulation=replace(SHARED, **changes)))  # type: ignore[arg-type]


def test_the_step_must_be_transient_and_solve_the_physics() -> None:
    other = replace(setup(), label=i("other"))
    both = (setup(condition()), other)
    step = replace(STEP, physics=(i("other"),))
    found = problems(physics=both, studies=(Study(i("main"), (step,)),))
    assert any("does not solve physics heat" in p for p in found)
    found = problems(studies=(Study(i("main"), (Stationary(),)),))
    assert any("needs a transient step" in p for p in found)


def test_axisymmetric_models_are_refused_and_a_vector_physics_may_read() -> None:
    flat = Geometry(Space.AXISYMMETRIC, (Region(i("plate")),), (Boundary(i("top")),))
    assert any("2d_axisymmetric" in p for p in problems(geometry=flat))
    vector = replace(TOY, variables=(FieldVariable(i("u"), "K", rank=FieldRank.VECTOR),))
    solid = replace(setup(), interface=vector, initial_conditions=())
    assert not any("vector" in p or "scalar" in p for p in problems(physics=(solid,)))


def test_interfaces_and_boundaries_are_required() -> None:
    with pytest.raises(InvariantViolationError, match="at least one interface"):
        CoSimulation("other", i("main"), ())
    with pytest.raises(InvariantViolationError, match="at least one boundary"):
        CoSimulationInterface(i("wet"), i("heat"), ())
