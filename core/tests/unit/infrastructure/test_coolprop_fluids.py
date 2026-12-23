"""CoolProp's values against published tables, and the files ``omphys fluid`` writes (ADR 0059).

The references are independent of CoolProp:

- IAPWS R6-95(2018), Table 7 (density 996.5560 kg/m^3 at 300 K and 0.0992418352 MPa) and Table 8
  (saturation at 450 K and 0.932203564 MPa): https://iapws.org/documents/release/IAPWS95-2018
- NIST Chemistry WebBook, water, isobar of 1 MPa (NIST's own program): the query is in
  ``NIST_WATER``. Read on 23/12/2026.
- Dry air at 0.101325 MPa: Lemmon et al., J. Phys. Chem. Ref. Data 29, 331 (2000),
  Table A2, p. 367, doi:10.1063/1.1285884. The table is in moles. The paper's molar mass
  is 28.9586 g/mol and CoolProp's 28.96546 g/mol, so the values per kilogram differ by
  0.024 %; the comparison uses CoolProp's, that is, it compares the molar values.
- Dry air at 0.1 MPa: Kadoya, Matsunaga and Nagashima, J. Phys. Chem. Ref. Data 14, 947
  (1985), Tables 8 and 12, doi:10.1063/1.555744: another correlation than CoolProp's,
  so the two agree within their uncertainties only.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.application.ports.fluids import FluidPropertyError
from omphys.domain.materials import Material, TabulatedModel
from omphys.domain.shared import Quantity
from omphys.infrastructure.fluids.coolprop_source import CoolPropFluid, CoolPropSource
from omphys.infrastructure.material_db import YamlMaterialLibrary
from omphys.interfaces.api import validate
from omphys.interfaces.fluids import fluid_material

CoolProp = pytest.importorskip("CoolProp")

CASE = (
    Path(__file__).parents[4]
    / "modules"
    / "heat"
    / "tests"
    / "integration"
    / "data"
    / "water_layer"
)
MADE_WITH = "CoolProp 8.1.0"
"""Version behind the files kept in the repository."""

NIST_WATER = (
    "https://webbook.nist.gov/cgi/fluid.cgi?Action=Data&Wide=on&ID=C7732185&Type=IsoBar&Digits=5"
    "&P=1&THigh=440&TLow=300&TInc=20&RefState=DEF&TUnit=K&PUnit=MPa&DUnit=kg%2Fm3&HUnit=kJ%2Fkg"
    "&WUnit=m%2Fs&VisUnit=Pa*s&STUnit=N%2Fm"
)
WATER_1_MPA = {  # K: kg/m^3, J/(kg*K), Pa*s, W/(m*K)
    300: (996.96, 4178.1, 0.00085366, 0.61000),
    340: (979.93, 4186.3, 0.00042186, 0.65764),
    380: (953.74, 4222.0, 0.00026282, 0.68000),
    440: (900.81, 4356.1, 0.00016305, 0.67684),
}
AIR_MOLAR_MASS = 28.96546e-3  # kg/mol, CoolProp's
AIR_1_ATM = {  # K: mol/dm^3, J/(mol*K)
    250: (0.048793, 29.13),
    300: (0.040634, 29.15),
    400: (0.030461, 29.38),
    600: (0.020303, 30.45),
    1000: (0.012183, 33.05),
}
AIR_KADOYA = {  # K: 1e-6 Pa*s, 1e-3 W/(m*K)
    250: (16.06, 22.41),
    300: (18.57, 26.23),
    400: (23.10, 33.28),
    500: (27.13, 39.71),
    600: (30.82, 45.73),
}
NAMES = ("density", "heat_capacity", "dynamic_viscosity", "thermal_conductivity")


def _fluid(name: str, pressure: str) -> CoolPropFluid:
    return CoolPropSource().fluid(name, Quantity.parse(pressure))


def _at(material: Material, name: str, temperature: float) -> float:
    model = material.get_property(name).model
    assert isinstance(model, TabulatedModel)
    return model.evaluate(Quantity(temperature, "K")).si_value


def test_water_density_and_saturation_match_the_iapws_tables() -> None:
    assert _fluid("Water", "0.0992418352 MPa").evaluate("density", 300.0) == pytest.approx(
        996.5560, rel=1e-7
    )
    saturation = _fluid("Water", "0.932203564 MPa").saturation
    assert saturation is not None
    assert saturation == pytest.approx((450.0, 450.0), abs=1e-6)


def test_the_boiling_point_is_the_one_in_the_coolprop_manual() -> None:
    saturation = _fluid("Water", "101325 Pa").saturation
    assert saturation is not None
    assert saturation[0] == pytest.approx(373.1242958476844, abs=1e-8)


@pytest.mark.parametrize("temperature", WATER_1_MPA)
def test_water_matches_the_nist_webbook(temperature: int) -> None:
    water = _fluid("Water", "1 MPa")
    found = [water.evaluate(name, float(temperature)) for name in NAMES]
    assert found == pytest.approx(WATER_1_MPA[temperature], rel=2e-5)


@pytest.mark.parametrize("temperature", AIR_1_ATM)
def test_air_matches_the_table_of_its_equation_of_state(temperature: int) -> None:
    air = _fluid("Air", "101325 Pa")
    density, heat_capacity = AIR_1_ATM[temperature]
    assert air.evaluate("density", float(temperature)) == pytest.approx(
        density * 1e3 * AIR_MOLAR_MASS, rel=5e-5
    )
    assert air.evaluate("heat_capacity", float(temperature)) == pytest.approx(
        heat_capacity / AIR_MOLAR_MASS, rel=2.5e-4
    )


@pytest.mark.parametrize("temperature", AIR_KADOYA)
def test_air_transport_agrees_with_another_correlation(temperature: int) -> None:
    air = _fluid("Air", "0.1 MPa")
    viscosity, conductivity = AIR_KADOYA[temperature]
    assert air.evaluate("dynamic_viscosity", float(temperature)) == pytest.approx(
        viscosity * 1e-6, rel=0.003
    )
    assert air.evaluate("thermal_conductivity", float(temperature)) == pytest.approx(
        conductivity * 1e-3, rel=0.01
    )


def test_the_file_interpolates_the_nist_table_within_its_tolerance(tmp_path: Path) -> None:
    written = fluid_material("Water", "1 MPa", ("290 K", "445 K"), library=tmp_path)
    material = YamlMaterialLibrary([tmp_path]).get(written.fluid.material.id)
    assert material == written.fluid.material, "the file reads back as the same material"
    for temperature, row in WATER_1_MPA.items():
        for name, value in zip(NAMES, row, strict=True):
            assert _at(material, name, temperature) == pytest.approx(value, rel=1.02e-3)


def test_the_reported_error_holds_on_a_dense_scan(tmp_path: Path) -> None:
    written = fluid_material("CO2", "20 MPa", ("290 K", "400 K"), library=tmp_path)
    assert str(written.fluid.material.id) == "fluids/carbondioxide"
    fluid = _fluid("CarbonDioxide", "20 MPa")
    for name, _, error in written.fluid.errors:
        assert error <= 1e-3
        for k in range(1101):
            t = 290 + k * 0.1
            exact = fluid.evaluate(name, t)
            assert abs(_at(written.fluid.material, name, t) / exact - 1) <= 1.02 * error


def test_the_same_input_gives_the_same_file_and_other_content_is_kept(tmp_path: Path) -> None:
    def write(high: str, folder: str, *, overwrite: bool = False) -> bytes:
        written = fluid_material(
            "Air", "1 atm", ("250 K", high), library=tmp_path / folder, overwrite=overwrite
        )
        return written.path.read_bytes()

    first = write("400 K", "a")
    assert first == write("400 K", "b") == write("400 K", "a")
    assert b"\r" not in first
    with pytest.raises(FluidPropertyError, match="exists with other content"):
        write("500 K", "a")
    assert (tmp_path / "a" / "fluids" / "air.yaml").read_bytes() == first
    assert write("500 K", "a", overwrite=True) != first


def test_the_heat_case_of_the_integration_tests_validates() -> None:
    report = validate(CASE / "model.yaml")
    assert report.ok, [str(p) for p in report.problems]


def test_the_file_records_its_origin(tmp_path: Path) -> None:
    written = fluid_material("R718", "1 atm", ("280 K", "370 K"), library=tmp_path)
    text = written.path.read_text(encoding="utf-8")
    assert f"Values: CoolProp {CoolProp.__version__}" in text
    assert 'omphys fluid "Water" --pressure "101325 Pa"' in text
    assert 'pressure: ["101325 Pa", "101325 Pa"]' in text
    material = written.fluid.material
    links = {str(p.name): material.get_reference(p.reference).doi for p in material.properties}
    assert links["density"] == links["heat_capacity"] == "10.1063/1.1461829"  # IAPWS-95
    assert links["dynamic_viscosity"] == "10.1063/1.3088050"
    assert links["thermal_conductivity"] == "10.1063/1.4738955"
    citation = material.get_reference("Wagner-JPCRD-2002").citation
    assert citation.startswith('W. Wagner, A. Pruß, "The IAPWS Formulation 1995')
    assert "10.1021/ie4033999" in citation  # CoolProp's own paper


@pytest.mark.parametrize(("name", "tolerance"), [("water_tabulated", 1e-3), ("water_fine", 1e-5)])
def test_the_files_in_the_repository_are_what_the_command_writes(
    name: str, tolerance: float, tmp_path: Path
) -> None:
    if f"CoolProp {CoolProp.__version__}" != MADE_WITH:
        pytest.skip(f"the files were made with {MADE_WITH}")
    kept = CASE / "materials" / "fluids" / f"{name}.yaml"
    written = fluid_material(
        "Water",
        "101325 Pa",
        ("280 K", "370 K"),
        tolerance=tolerance,
        properties=["thermal_conductivity", "density", "heat_capacity"],
        material_id=f"fluids/{kept.stem}",
        library=tmp_path,
    )
    assert written.path.read_text(encoding="utf-8") == kept.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("fluid", "pressure", "range_", "message"),
    [
        ("Water", "1 atm", ("20 degC", "120 degC"), r"changes phase at 373\.124 K"),
        ("Water", "1 atm", ("-10 degC", "20 degC"), r"from 273\.15.* K \(freezing included\)"),
        ("CO2", "8 MPa", ("290 K", "340 K"), "critical region"),
        ("Air", "1 atm", ("70 K", "300 K"), r"changes phase at 78\.903 K to 81\.72 K"),
        ("Water", "2 GPa", ("300 K", "400 K"), r"gives Water up to 1e\+09 Pa"),
        ("Watr", "1 atm", ("300 K", "400 K"), "did you mean Water"),
        ("Water&Ethanol", "1 atm", ("300 K", "310 K"), "no pure or pseudo-pure fluid"),
        ("Acetone", "1 atm", ("280 K", "300 K"), None),
    ],
)
def test_ranges_and_names_are_checked(
    fluid: str, pressure: str, range_: tuple[str, str], message: str | None, tmp_path: Path
) -> None:
    if message is None:  # CoolProp has no transport properties and no freezing curve for it
        written = fluid_material(fluid, pressure, range_, library=tmp_path)
        assert len(written.fluid.notes) == 3
        return
    with pytest.raises(FluidPropertyError, match=message):
        fluid_material(fluid, pressure, range_, library=tmp_path)
    assert not list(tmp_path.rglob("*.yaml"))


def test_a_gas_below_the_triple_pressure_has_no_phase_change(tmp_path: Path) -> None:
    written = fluid_material("Water", "500 Pa", ("280 K", "320 K"), library=tmp_path)
    assert "gas" in written.fluid.material.name
    # p M / (R T), to the 0.1 % a vapour this thin departs from an ideal gas
    assert _at(written.fluid.material, "density", 300.0) == pytest.approx(
        500 * 0.018015268 / (8.314462618 * 300), rel=1.5e-3
    )
