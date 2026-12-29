"""The shipped material library (``data/materials``): every file loads and is traceable (RNF-04).

Each file is read through the core reader; the tests then check that every property has the
expected dimension, a plausible sign, a validity range and a reference with a link.
"""

import math
from pathlib import Path

import pytest

from omphys.domain.materials import ConstantModel, Material, MaterialId
from omphys.domain.shared import Quantity
from omphys.infrastructure.material_db import YamlMaterialLibrary

LIBRARY = Path(__file__).resolve().parents[4] / "data" / "materials"

UNITS = {
    "thermal_conductivity": "W/(m*K)",
    "density": "kg/m^3",
    "heat_capacity": "J/(kg*K)",
    "electrical_conductivity": "S/m",
    "youngs_modulus": "Pa",
    "poissons_ratio": "",
    "thermal_expansion_coefficient": "1/K",
    "diffusivity": "m^2/s",
    "dynamic_viscosity": "Pa*s",
    "blood_perfusion_rate": "1/s",
    "metabolic_heat": "W/m^3",
    "damage_frequency_factor": "1/s",
    "damage_activation_energy": "J/mol",
}
"""Property names the library may use, with their dimension (those the physics modules read)."""

VARIABLES = {"temperature": "K", "pressure": "Pa", "frequency": "Hz"}

IDS = sorted(
    path.relative_to(LIBRARY).with_suffix("").as_posix()
    for path in LIBRARY.rglob("*.yaml")
    if not path.name.startswith("_")
)


def _load(material_id: str) -> Material:
    return YamlMaterialLibrary([LIBRARY]).get(MaterialId(material_id))


def _values(material: Material, name: str) -> tuple[Quantity, ...]:
    model = material.get_property(name).model
    return (model.value,) if isinstance(model, ConstantModel) else model.values


def test_library_has_the_initial_materials() -> None:
    expected = {
        "metals/copper",
        "metals/aluminium_6061_t6",
        "metals/stainless_steel_aisi_304",
        "metals/titanium_ti6al4v",
        "metals/carbon_steel_aisi_1020",
        "ceramics/borosilicate_glass",
        "ceramics/alumina_995",
        "polymers/pdms_sylgard_184",
        "polymers/pmma",
        "fluids/water",
        "fluids/air",
        "bio/muscle",
        "bio/fat",
        "bio/skin",
        "bio/blood",
        "bio/liver",
    }
    assert expected <= set(IDS)


@pytest.mark.parametrize("material_id", IDS)
def test_material_loads_with_units_ranges_and_references(material_id: str) -> None:
    material = _load(material_id)
    assert material.description.strip()
    for prop in material.properties:
        name = str(prop.name)
        assert name in UNITS, f"{material_id}: unknown property {name}"
        for value in _values(material, name):
            assert value.has_dimension_of(UNITS[name]), f"{material_id}: {name} = {value}"
            assert value.si_value > 0, f"{material_id}: {name} must be positive"
        assert prop.valid_for, f"{material_id}: {name} has no validity range"
        for validity in prop.valid_for:
            variable = str(validity.variable)
            assert variable in VARIABLES, f"{material_id}: {name} valid for {variable}?"
            assert validity.minimum.has_dimension_of(VARIABLES[variable])
        reference = material.get_reference(prop.reference)
        assert reference.link, f"{material_id}: reference {reference.key} needs a DOI or URL"
        assert len(reference.citation) > 40, f"{material_id}: citation of {reference.key}"
    if material.has_property("poissons_ratio"):
        assert all(0 < nu.si_value < 0.5 for nu in _values(material, "poissons_ratio"))
    unused = {str(r.key) for r in material.references} - {
        str(p.reference) for p in material.properties
    }
    assert not unused, f"{material_id}: unused references {unused}"


@pytest.mark.parametrize("material_id", IDS)
def test_tabulated_values_stay_within_their_validity_range(material_id: str) -> None:
    material = _load(material_id)
    for prop in material.properties:
        model = prop.model
        if isinstance(model, ConstantModel):
            continue
        (validity,) = [r for r in prop.valid_for if r.variable == model.variable]
        assert validity.contains(model.points[0])
        assert validity.contains(model.points[-1])


def test_water_at_300_k_matches_the_nist_table() -> None:
    water = _load("fluids/water")
    conductivity = water.get_property("thermal_conductivity").model
    assert not isinstance(conductivity, ConstantModel)
    k = conductivity.evaluate(Quantity.of(305, "K"))
    assert k.to("W/(m*K)") == pytest.approx((0.60950 + 0.62427) / 2)


@pytest.mark.parametrize(
    ("material_id", "log10_a", "activation_energy"),
    [("bio/skin", 98.49, 6.27e5), ("bio/liver", 39.87, 2.577e5)],
)
def test_arrhenius_damage_parameters_load_in_range(
    material_id: str, log10_a: float, activation_energy: float
) -> None:
    """A and E_a of the tissues that have them (Henriques 1947; Kim, Jacques et al. 1996)."""
    material = _load(material_id)
    (a,) = _values(material, "damage_frequency_factor")
    (e_a,) = _values(material, "damage_activation_energy")
    assert math.log10(a.to("1/s")) == pytest.approx(log10_a, abs=0.01)
    assert e_a.to("J/mol") == pytest.approx(activation_energy)
    # The pairs of Ye and De (2017, Table 8) sit in 1e2-1e3 kJ/mol and 1e45-1e125 1/s;
    # Chang and Nguyen's liver pair (2004) too.
    assert 1e5 < e_a.to("J/mol") < 1e6
    assert 30 < math.log10(a.to("1/s")) < 130


def test_aisi_1020_matches_its_sources() -> None:
    steel = _load("metals/carbon_steel_aisi_1020")
    at_100 = Quantity.of(100, "degC")
    at_20 = Quantity.of(20, "degC")

    def value(name: str, temperature: Quantity, unit: str) -> float:
        model = steel.get_property(name).model
        if isinstance(model, ConstantModel):
            return model.value.to(unit)
        return model.evaluate(temperature).to(unit)

    assert value("thermal_conductivity", at_100, "W/(m*K)") == pytest.approx(51.1)
    assert value("electrical_conductivity", at_100, "S/m") == pytest.approx(1 / 0.219e-6, rel=1e-3)
    assert value("heat_capacity", at_100, "J/(kg*K)") == pytest.approx(496)
    assert value("thermal_expansion_coefficient", at_20, "1/K") == pytest.approx(11.9e-6)
    assert value("youngs_modulus", at_20, "GPa") == pytest.approx(212)
    assert value("poissons_ratio", at_20, "") == pytest.approx(0.285)
    assert value("density", at_20, "kg/m^3") == pytest.approx(7850)


RANGES = {
    # field: property: (lowest, highest) in SI, wide on purpose: they catch slips of digits
    # and units, not fine differences between grades.
    "metals": {
        "thermal_conductivity": (5, 450),
        "density": (1600, 23000),
        "heat_capacity": (100, 1200),
        "electrical_conductivity": (3e5, 7e7),
        "youngs_modulus": (10e9, 450e9),
        "poissons_ratio": (0.2, 0.46),
        "thermal_expansion_coefficient": (4e-6, 35e-6),
    },
    "ceramics": {
        "thermal_conductivity": (0.8, 250),
        "density": (2000, 6500),
        "heat_capacity": (400, 1400),
        "electrical_conductivity": (1e-20, 1),
        "youngs_modulus": (50e9, 450e9),
        "poissons_ratio": (0.1, 0.35),
        "thermal_expansion_coefficient": (0.3e-6, 12e-6),
    },
    "semiconductors": {
        "thermal_conductivity": (20, 500),
        "density": (2000, 7000),
        "heat_capacity": (200, 1000),
        "thermal_expansion_coefficient": (1e-6, 10e-6),
    },
    "electronics": {
        "thermal_conductivity": (0.1, 10),
        "youngs_modulus": (5e9, 50e9),
        "poissons_ratio": (0.05, 0.45),
        "thermal_expansion_coefficient": (5e-6, 80e-6),
    },
    "construction": {
        "thermal_conductivity": (0.015, 8),
        "density": (10, 3200),
        "heat_capacity": (600, 2500),
        "thermal_expansion_coefficient": (3e-6, 40e-6),
    },
    "polymers": {
        "thermal_conductivity": (0.1, 0.6),
        "density": (850, 2300),
        "heat_capacity": (800, 2500),
        "electrical_conductivity": (1e-20, 1e-6),
        "youngs_modulus": (1e5, 6e9),
        "poissons_ratio": (0.25, 0.4999),
        "thermal_expansion_coefficient": (30e-6, 400e-6),
    },
    "fluids": {
        "thermal_conductivity": (0.01, 15),
        "density": (0.04, 14000),
        "heat_capacity": (100, 6000),
        "dynamic_viscosity": (5e-6, 2),
        "thermal_expansion_coefficient": (1e-6, 5e-3),
    },
    "bio": {
        "thermal_conductivity": (0.1, 0.7),
        "density": (200, 2100),
        "heat_capacity": (1000, 4200),
        "electrical_conductivity": (1e-4, 3),
        "blood_perfusion_rate": (1e-5, 0.1),
        "metabolic_heat": (10, 1e5),
    },
}

DIFFUSIVITY = {
    # thermal diffusivity k / (rho c_p) in m^2/s, by field
    "metals": (2e-6, 2e-4),
    "ceramics": (3e-7, 1.5e-4),
    "semiconductors": (1e-5, 5e-4),
    "construction": (1e-7, 2e-6),
    "polymers": (5e-8, 3e-7),
    "fluids": (5e-8, 1e-3),
    "bio": (5e-8, 3e-7),
}


def _at(material: Material, name: str, kelvin: float) -> float:
    """The SI value at a temperature, held at the ends of the table."""
    model = material.get_property(name).model
    if isinstance(model, ConstantModel):
        return model.value.si_value
    lowest, highest = model.points[0].si_value, model.points[-1].si_value
    return model.evaluate(Quantity.of(min(max(kelvin, lowest), highest), "K")).si_value


@pytest.mark.parametrize("material_id", IDS)
def test_values_are_physical_for_their_field(material_id: str) -> None:
    """A slip of a digit or of a unit takes a value out of the range of its class."""
    material = _load(material_id)
    field = material_id.split("/")[0]
    for prop in material.properties:
        name = str(prop.name)
        if name.startswith("damage_"):
            continue  # checked in test_arrhenius_damage_parameters_load_in_range
        lowest, highest = RANGES[field][name]
        for value in _values(material, name):
            assert lowest <= value.si_value <= highest, f"{material_id}: {name} = {value}"


@pytest.mark.parametrize("material_id", IDS)
def test_thermal_diffusivity_is_coherent(material_id: str) -> None:
    """k, density and heat capacity come from different sources: together they must make sense."""
    material = _load(material_id)
    names = ("thermal_conductivity", "density", "heat_capacity")
    if not all(material.has_property(name) for name in names):
        pytest.skip("not every property of the diffusivity is in the file")
    k, rho, c_p = (_at(material, name, 300.0) for name in names)
    lowest, highest = DIFFUSIVITY[material_id.split("/")[0]]
    assert lowest <= k / (rho * c_p) <= highest, f"{material_id}: {k / (rho * c_p):.2e} m^2/s"


@pytest.mark.parametrize("material_id", [i for i in IDS if i.startswith("metals/")])
def test_metals_follow_the_wiedemann_franz_law(material_id: str) -> None:
    """k / (sigma T) is near 2.44e-8 W*Ohm/K^2.

    The lattice carries part of the heat in poor conductors: about 4e-8 in stainless steels and
    up to 4.7e-8 in nickel superalloys near room temperature. Pure metals stay close to the law.
    """
    material = _load(material_id)
    if not material.has_property("electrical_conductivity"):
        pytest.skip("no electrical conductivity in the file")
    (validity,) = material.get_property("electrical_conductivity").valid_for
    for kelvin in {validity.minimum.si_value, validity.maximum.si_value}:
        k = _at(material, "thermal_conductivity", kelvin)
        lorenz = k / (_at(material, "electrical_conductivity", kelvin) * kelvin)
        assert 1.9e-8 <= lorenz <= 5e-8, f"{material_id}: {lorenz:.2e} at {kelvin:.0f} K"
