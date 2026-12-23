"""Range checks and records of ``tabulate_fluid`` with a made-up fluid: no CoolProp (ADR 0059)."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from omphys.application.ports.fluids import FluidPropertyError
from omphys.application.use_cases.tabulate_fluid import FluidMaterial, tabulate_fluid
from omphys.domain.materials import Extrapolation, Reference, TabulatedModel
from omphys.domain.shared import DomainError, Identifier, Quantity, UnitError


@dataclass
class MadeUpFluid:
    """Boils at 400 K, critical at 600 K; ``density`` jumps at boiling."""

    name: str = "Made-Up (1)"
    source: str = "Table 1.0"
    temperature_limits: tuple[float, float] = (250.0, 1000.0)
    freezing_known: bool = True
    saturation: tuple[float, float] | None = (400.0, 400.0)
    critical_point: tuple[float, float] = (600.0, 300.0)
    lacks: tuple[str, ...] = ()
    fails: tuple[str, ...] = ()
    asked: list[float] = field(default_factory=list)

    def evaluate(self, name: str, temperature: float) -> float:
        if name in self.fails:
            raise FluidPropertyError(f"no solution for {name}")
        self.asked.append(temperature)
        if name == "density":
            if self.saturation is None:
                return 300.0 * 600.0 / temperature
            liquid = temperature < self.saturation[0]
            return 1000.0 - temperature if liquid else 300.0 / temperature
        return 1.0 + 1e-3 * temperature

    def reference(self, name: str) -> Reference | None:
        if name in self.lacks:
            return None
        return Reference(Identifier("somebody2000"), "Somebody, A table, 2000.")


@dataclass
class Source:
    state: MadeUpFluid

    def fluid(self, name: str, pressure: Quantity) -> MadeUpFluid:
        return self.state


def _make(
    low: str = "300 K",
    high: str = "390 K",
    state: MadeUpFluid | None = None,
    pressure: str = "1 bar",
    **options: object,
) -> FluidMaterial:
    return tabulate_fluid(
        "x",
        Quantity.parse(pressure),
        (Quantity.parse(low), Quantity.parse(high)),
        source=Source(state or MadeUpFluid()),
        **options,  # type: ignore[arg-type]
    )


def test_material_records_how_it_was_made() -> None:
    made = _make(tolerance=1e-4)
    material = made.material
    assert str(material.id) == "fluids/made_up__1"
    assert material.name == "Made-Up (1) (liquid, 100 kPa)"
    assert [str(n) for n in material.property_names] == [
        "thermal_conductivity",
        "density",
        "heat_capacity",
        "dynamic_viscosity",
    ]
    for prop in material.properties:
        assert isinstance(prop.model, TabulatedModel)
        assert prop.model.extrapolation is Extrapolation.CONSTANT  # as every table (ADR 0024)
        assert [str(r.variable) for r in prop.valid_for] == ["temperature", "pressure"]
        assert prop.valid_for[1].minimum.to("bar") == pytest.approx(1)
    assert len(material.references) == 1
    record = "\n".join(made.comments)
    for text in ("Table 1.0", "100000 Pa", "300 K", "390 K", "0.0001", "density: "):
        assert text in record
    assert made.notes == ()


def test_units_are_converted_at_the_boundary() -> None:
    made = _make("20 degC", "100 degC", pressure="1 atm")
    model = made.material.get_property("density").model
    assert isinstance(model, TabulatedModel)
    assert (model.points[0].si_value, model.points[-1].si_value) == (293.15, 373.15)
    assert "101325 Pa" in made.comments[0]


@pytest.mark.parametrize(
    ("low", "high", "advice"),
    [
        ("300 K", "500 K", "ask for 300 K to 399.99 K or 400.01 K to 500 K, one file each"),
        ("300 K", "400 K", "ask for 300 K to 399.99 K$"),
        ("400 K", "500 K", "ask for 400.01 K to 500 K$"),
    ],
)
def test_a_phase_change_is_refused_with_the_ranges_to_ask_for(
    low: str, high: str, advice: str
) -> None:
    state = MadeUpFluid()
    with pytest.raises(FluidPropertyError, match=r"changes phase at 400 K .*" + advice):
        _make(low, high, state)
    assert not state.asked, "nothing is evaluated across the phase change"


def test_the_glide_of_a_pseudo_pure_fluid_is_refused() -> None:
    with pytest.raises(FluidPropertyError, match=r"at 400 K to 410 K .* 410\.01 K to 420 K$"):
        _make("405 K", "420 K", MadeUpFluid(saturation=(400.0, 410.0)))


def test_each_side_of_the_phase_change_is_accepted() -> None:
    assert "liquid" in _make("300 K", "399.99 K").material.name
    assert "gas" in _make("400.01 K", "500 K").material.name


def test_the_critical_region_is_refused_by_temperature_and_density() -> None:
    # Above the critical pressure: 0.98 to 1.05 of 600 K, with the density near the critical one.
    dense = MadeUpFluid(saturation=None)
    with pytest.raises(FluidPropertyError, match=r"critical region between 588 K and 630 K"):
        _make("500 K", "700 K", dense)
    with pytest.raises(FluidPropertyError, match="ask for another range or pressure"):
        _make("595 K", "605 K", dense)
    assert "supercritical" in _make("500 K", "587.99 K", dense).material.name
    # The same temperatures at a low pressure: a thin gas, far from the critical density.
    assert "gas" in _make("500 K", "700 K").material.name


def test_the_formulation_limits_are_refused() -> None:
    with pytest.raises(FluidPropertyError, match=r"from 250 K \(freezing included\) to 1000 K"):
        _make("240 K", "300 K")
    with pytest.raises(FluidPropertyError, match="asked for 500 K to 1200 K"):
        _make("500 K", "1200 K")


def test_what_the_source_lacks_is_left_out_with_a_note_or_refused_when_asked_for() -> None:
    state = MadeUpFluid(lacks=("dynamic_viscosity",), freezing_known=False)
    made = _make(state=state)
    assert not made.material.has_property("dynamic_viscosity")
    assert len(made.notes) == 2
    assert any("freezes" in n for n in made.notes)
    assert any("no dynamic_viscosity" in n for n in made.notes)
    with pytest.raises(FluidPropertyError, match="has no dynamic_viscosity for Made-Up"):
        _make(state=state, properties=["dynamic_viscosity"])


def test_a_value_the_source_cannot_compute_says_how_to_go_on() -> None:
    state = MadeUpFluid(fails=("thermal_conductivity",))
    with pytest.raises(FluidPropertyError, match="to leave thermal_conductivity out"):
        _make(state=state)
    made = _make(state=state, properties=["density"])
    assert [str(n) for n in made.material.property_names] == ["density"]
    assert any("--property density" in c for c in made.comments)


@pytest.mark.parametrize(
    ("options", "error", "message"),
    [
        ({"pressure": "-1 bar"}, FluidPropertyError, "must be positive"),
        ({"pressure": "1 K"}, UnitError, "pressure must have the dimension"),
        ({"low": "1 m"}, UnitError, "temperature must have the dimension"),
        ({"low": "390 K", "high": "300 K"}, FluidPropertyError, "range is empty"),
        ({"tolerance": 1e-9}, FluidPropertyError, "tolerance must be within"),
        ({"properties": ["densty"]}, FluidPropertyError, "did you mean density"),
        ({"material_id": "a b"}, DomainError, "invalid material id"),
    ],
)
def test_bad_input_is_refused(
    options: dict[str, object], error: type[DomainError], message: str
) -> None:
    with pytest.raises(error, match=message):
        _make(**options)  # type: ignore[arg-type]
