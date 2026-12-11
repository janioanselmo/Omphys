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
