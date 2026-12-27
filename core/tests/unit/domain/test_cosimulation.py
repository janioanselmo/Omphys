"""Tests for the co-simulated step of a model and its external fields (ADR 0053)."""

from dataclasses import replace

import pytest

from omphys.domain.cosimulation import (
    CoSimulation,
    CoSimulationInterface,
    CoSimulationKeys,
    ExternalField,
    FlagSpec,
    SettingKind,
    SettingSpec,
)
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


# ------------------------------------------------------- interfaces of regions (ADR 0065)

POWER = ExternalField(i("q_cell"), "W/m^3")
CELL = CoSimulationInterface(i("cell"), i("heat"), (), (POWER,), regions=(i("plate"),))
CELLS = CoSimulation("other", i("main"), (CELL,))


def heated(text: str = "q_cell", *regions: str) -> PhysicsSetup:
    source = Source(
        i("heat_source"),
        tuple(i(r) for r in regions or ("plate",)),
        Parameters.of({"power_density": read(text, CELLS)}),
    )
    return replace(setup(), sources=(source,))


def test_a_source_reads_the_scalar_of_an_interface_of_regions() -> None:
    found = model(physics=(heated(),), co_simulation=CELLS)
    assert found.co_simulation is CELLS
    assert CELL.on_regions and not INTERFACE.on_regions
    assert CELLS.external == {"q_cell": q("1 W/m^3").dimension}
    both = replace(CELLS, interfaces=(CELL, INTERFACE))
    physics = (replace(heated(), boundary_conditions=(condition(),)),)
    assert model(physics=physics, co_simulation=both)


def test_an_interface_is_on_boundaries_or_on_regions() -> None:
    with pytest.raises(InvariantViolationError, match="boundaries and regions"):
        CoSimulationInterface(i("cell"), i("heat"), (i("top"),), regions=(i("plate"),))
    with pytest.raises(InvariantViolationError, match="at least one boundary or region"):
        CoSimulationInterface(i("cell"), i("heat"), ())


def test_an_interface_of_regions_is_allowed_on_axisymmetric_models() -> None:
    flat = Geometry(Space.AXISYMMETRIC, (Region(i("plate")),), (Boundary(i("top")),))
    assert model(geometry=flat, physics=(heated(),), co_simulation=CELLS)
    both = replace(CELLS, interfaces=(CELL, INTERFACE))
    physics = (replace(heated(), boundary_conditions=(condition(),)),)
    found = problems(geometry=flat, physics=physics, co_simulation=both)
    assert any("interface wet: an interface of boundaries is not available" in p for p in found)
    assert not any("interface cell" in p for p in found)


def test_only_a_source_in_the_regions_reads_their_scalar() -> None:
    def found(physics: PhysicsSetup, shared: CoSimulation = CELLS) -> list[str]:
        return problems(physics=(physics,), co_simulation=shared)

    assert any("given only on plate" in p for p in found(heated("q_cell", "base")))
    assert any("given only on plate" in p for p in found(heated("q_cell", "plate", "base")))
    flux = BoundaryCondition(
        i("heat_flux"), (i("top"),), Parameters.of({"heat_flux": read("q_cell*1[m]", CELLS)})
    )
    on_boundary = replace(setup(), boundary_conditions=(flux,))
    assert any("reads q_cell; only a source may" in p for p in found(on_boundary))
    wrong = replace(CELLS, interfaces=(replace(CELL, reads=(ExternalField(i("q_cell"), "W"),)),))
    assert any("declared in W" in p for p in found(heated(), wrong))


@pytest.mark.parametrize(
    ("interfaces", "message"),
    [
        ((replace(CELL, regions=(i("lid"),)),), "unknown region lid; regions: plate, base"),
        (
            (CELL, replace(CELL, name=i("twin"), reads=())),
            "interface twin: region plate already is in interface cell",
        ),
        ((replace(CELL, physics=i("flow")),), "unknown physics flow"),
    ],
)
def test_a_wrong_interface_of_regions_is_refused(
    interfaces: tuple[CoSimulationInterface, ...], message: str
) -> None:
    found = problems(physics=(heated(),), co_simulation=replace(CELLS, interfaces=interfaces))
    assert any(message in p for p in found)


def test_the_physics_must_be_solved_in_the_regions_of_the_interface() -> None:
    elsewhere = replace(setup(), regions=(i("base"),))
    found = problems(physics=(elsewhere,), co_simulation=CELLS)
    assert any("physics heat is not solved in region plate" in p for p in found)


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"default": "a"}, "only an optional key"),
        ({"required": False, "choices": ("a", "b"), "default": "c"}, "'c' is not a value"),
        ({"minimum": 0.0}, "bounds are for numbers"),
        ({"kind": SettingKind.NUMBER, "choices": ("a",)}, "choices for texts"),
        ({"settings": (SettingSpec(i("scheme")),)}, "only a choice"),
    ],
)
def test_a_key_that_contradicts_itself_is_refused(options: dict, message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        SettingSpec(i("key"), **options)


def test_what_a_declared_key_takes() -> None:
    count = SettingSpec(i("n"), kind=SettingKind.INTEGER, minimum=2)
    assert [count.takes(v) for v in (2, 1, 2.5, True, "2", None)] == [True] + [False] * 5
    share = SettingSpec(i("x"), kind=SettingKind.NUMBER, minimum=0, maximum=1)
    assert [share.takes(v) for v in (0, 0.5, 1.1, float("nan"))] == [True, True, False, False]
    assert SettingSpec(i("t")).takes("any") and not SettingSpec(i("t")).takes(1)


def test_a_type_declares_each_key_once_and_none_of_the_core() -> None:
    key = SettingSpec(i("mesh"))
    for wrong in (
        {"block": (key, key)},
        {"interface": (SettingSpec(i("read")),)},
        {"read_flags": (FlagSpec(i("unit")),)},
        {"flux_forms": (FlagSpec(i("nodal")), FlagSpec(i("nodal")))},
    ):
        with pytest.raises(InvariantViolationError, match="declared twice"):
            CoSimulationKeys(**wrong)
