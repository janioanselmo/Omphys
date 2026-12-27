"""Translator: one test per row of ADR 0021's mapping table, warnings and errors."""

from __future__ import annotations

from typing import Any

import pytest

from omphys_freecad.translator import PhysicalGroup, Translation, fem_type, translate


def _plate(fc: Any, *extra: Any, solver: Any = None, **material: Any) -> Translation:
    """One box, one material, a hot face; ``extra`` constraints are added."""
    box = fc.Part("Box")
    members = [
        fc.mesh(box),
        fc.material(refs=[(box, ("Solid1",))], **material),
        fc.temperature("ConstraintTemperature", [(box, ("Face1",))], 373.15),
        *extra,
    ]
    return translate(members, solver or fc.solver(), name="Plate analysis")


def _physics(translation: Translation) -> dict[str, Any]:
    heat: dict[str, Any] = translation.model["physics"]["heat"]
    return heat


# ---------------------------------------------------------------------------- analysis, mesh


def test_a_steady_analysis_becomes_a_complete_model(fc: Any) -> None:
    result = _plate(fc)
    assert result.ok, result.errors
    assert result.warnings == ()
    model = result.model
    assert model["schema_version"] == 1
    assert model["name"] == "Plate_analysis"
    assert "Plate analysis" in model["description"]
    assert model["geometry"] == {
        "space": "3d",
        "regions": ["MaterialSolid"],
        "boundaries": ["ConstraintTemperature"],
        "source": {
            "mesh": "mesh.msh",
            "unit": "mm",
            "regions": {"MaterialSolid": "MaterialSolid"},
            "boundaries": {"ConstraintTemperature": "ConstraintTemperature"},
        },
    }
    assert model["studies"] == {"main": {"steps": [{"type": "stationary"}]}}
    assert _physics(result)["type"] == "heat_transfer"
    assert "discretization" not in _physics(result)


def test_groups_name_the_solids_and_faces_for_the_mesh_writer(fc: Any) -> None:
    assert _plate(fc).groups == (
        PhysicalGroup("MaterialSolid", 3, (("Box", "Solid1"),)),
        PhysicalGroup("ConstraintTemperature", 2, (("Box", "Face1"),)),
    )


def test_the_mesh_file_name_and_freecad_version_are_recorded(fc: Any) -> None:
    box = fc.Part()
    result = translate(
        [fc.mesh(box), fc.material()],
        fc.solver(),
        mesh_file="plate.msh",
        freecad_version="26.3.0",
    )
    assert result.model["geometry"]["source"]["mesh"] == "plate.msh"
    assert "FreeCAD 26.3.0" in result.model["description"]


@pytest.mark.parametrize("count", [0, 2])
def test_exactly_one_mesh_is_needed(fc: Any, count: int) -> None:
    box = fc.Part()
    members = [fc.mesh(box) for _ in range(count)] + [fc.material()]
    result = translate(members, fc.solver())
    assert not result.ok
    assert any("exactly one mesh" in error for error in result.errors)


def test_a_mesh_without_shape_is_an_error(fc: Any) -> None:
    mesh = fc.fem("Fem::FemMeshGmsh", "FEMMeshGmsh", python=True, Shape=None)
    result = translate([mesh, fc.material()], fc.solver())
    assert any("no shape" in error for error in result.errors)


def test_second_order_mesh_is_written_first_order_with_a_warning(fc: Any) -> None:
    box = fc.Part()
    result = translate([fc.mesh(box, ElementOrder="2nd"), fc.material()], fc.solver())
    assert result.ok
    assert any("first-order" in warning for warning in result.warnings)


# ---------------------------------------------------------------------------- materials


def test_material_card_maps_to_inline_properties_with_units_as_text(fc: Any) -> None:
    material = _plate(fc).model["materials"]["MaterialSolid"]
    assert material == {
        "regions": ["MaterialSolid"],
        "name": "Aluminium",
        "properties": {
            "thermal_conductivity": "237 W/m/K",
            "density": "2700 kg/m^3",
            "heat_capacity": "900 J/kg/K",
        },
    }


def test_material_without_references_takes_the_remaining_solids(fc: Any) -> None:
    box = fc.Part(count=3)
    steel = fc.material("Steel", refs=[(box, ("Solid2",))])
    rest = fc.material("Rest")
    result = translate([fc.mesh(box), steel, rest], fc.solver())
    assert result.ok, result.errors
    groups = {g.name: g for g in result.groups}
    assert groups["Steel"].references == (("Box", "Solid2"),)
    assert groups["Rest"].remaining
    assert groups["Rest"].references == (("Box", "Solid1"), ("Box", "Solid3"))


def test_a_solid_without_material_is_an_error(fc: Any) -> None:
    box = fc.Part(count=2)
    result = translate([fc.mesh(box), fc.material(refs=[(box, ("Solid1",))])], fc.solver())
    assert any("Box.Solid2" in error for error in result.errors)


def test_a_solid_with_two_materials_is_an_error(fc: Any) -> None:
    box = fc.Part()
    first = fc.material("A", refs=[(box, ("Solid1",))])
    second = fc.material("B", refs=[(box, ("Solid1",))])
    result = translate([fc.mesh(box), first, second], fc.solver())
    assert any("two materials" in error for error in result.errors)


def test_only_one_material_may_have_no_references(fc: Any) -> None:
    box = fc.Part(count=2)
    result = translate([fc.mesh(box), fc.material("A"), fc.material("B")], fc.solver())
    assert any("Only one material" in error for error in result.errors)


def test_no_material_is_an_error(fc: Any) -> None:
    result = translate([fc.mesh(fc.Part())], fc.solver())
    assert any("at least one material" in error for error in result.errors)


def test_thermal_conductivity_is_required(fc: Any) -> None:
    result = _plate(fc, card={"Density": "1 kg/m^3"})
    assert any("ThermalConductivity" in error for error in result.errors)


def test_transient_needs_density_and_specific_heat(fc: Any) -> None:
    solver = fc.solver(AnalysisType="Transient", EndTime=fc.Quantity(10, "s"))
    solver.TimeStep = fc.Quantity(1, "s")
    result = _plate(fc, fc.initial(), solver=solver, card={"ThermalConductivity": "1 W/m/K"})
    assert sum("transient analysis needs it" in error for error in result.errors) == 2


def test_face_references_of_a_material_are_ignored_with_a_warning(fc: Any) -> None:
    box = fc.Part()
    material = fc.material(refs=[(box, ("Solid1", "Face2"))])
    result = translate([fc.mesh(box), material], fc.solver())
    assert result.ok
    assert any("only solids" in warning for warning in result.warnings)


# ---------------------------------------------------------------------------- boundaries


def test_temperature_constraint_in_kelvin(fc: Any) -> None:
    conditions = _physics(_plate(fc))["boundary_conditions"]
    assert conditions == [
        {"type": "temperature", "boundaries": ["ConstraintTemperature"], "temperature": "373.15 K"}
    ]


def test_concentrated_heat_flux_is_not_supported(fc: Any) -> None:
    box = fc.Part()
    point = fc.temperature("ConstraintTemperature001", [(box, ("Face2",))], ConstraintType="Flux")
    result = _plate(fc, point)
    assert result.ok
    assert len(_physics(result)["boundary_conditions"]) == 1
    assert any("concentrated heat flux" in warning for warning in result.warnings)


def test_heat_flux_sign_is_copied_unchanged(fc: Any) -> None:
    # Sign convention, TO VERIFY with an analytic case run through FreeCAD (ADR 0021):
    # CalculiX (*DFLUX) and Elmer (Heat Flux) read a positive DistributedHeatFlux as heat
    # entering the body; Omphys's heat_flux is inward positive too, so no sign change.
    box = fc.Part()
    flux = fc.heat_flux(
        "ConstraintHeatflux",
        [(box, ("Face2",))],
        "Flux",
        DistributedHeatFlux=fc.Quantity(5000.0, "W/m^2"),
    )
    loss = fc.heat_flux(
        "ConstraintHeatflux001",
        [(box, ("Face3",))],
        "Flux",
        DistributedHeatFlux=fc.Quantity(-250.0, "W/m^2"),
    )
    conditions = _physics(_plate(fc, flux, loss))["boundary_conditions"]
    assert conditions[1] == {
        "type": "heat_flux",
        "boundaries": ["ConstraintHeatflux"],
        "heat_flux": "5000 W/m^2",
    }
    assert conditions[2]["heat_flux"] == "-250 W/m^2"


@pytest.mark.parametrize("kind", ["Flux", "DFlux"])
def test_heat_flux_reads_the_names_of_freecad_1_x(fc: Any, kind: str) -> None:
    # FreeCAD 1.1 (measured, 09/12/2026): type "DFlux", property DFlux; 26.3: "Flux",
    # DistributedHeatFlux.
    box = fc.Part()
    flux = fc.fem(
        "Fem::ConstraintHeatflux",
        "ConstraintHeatflux",
        References=[(box, ("Face2",))],
        ConstraintType=kind,
        DFlux=fc.Quantity(10.0, "W/m^2"),
    )
    assert _physics(_plate(fc, flux))["boundary_conditions"][1]["heat_flux"] == "10 W/m^2"


def test_convection_maps_film_coefficient_and_ambient_temperature(fc: Any) -> None:
    box = fc.Part()
    convection = fc.heat_flux(
        "ConstraintHeatflux",
        [(box, ("Face2", "Face3"))],
        "Convection",
        FilmCoef=fc.Quantity(25.0, "W/(m^2*K)"),
        AmbientTemp=fc.Quantity(293.15, "K"),
    )
    result = _plate(fc, convection)
    assert _physics(result)["boundary_conditions"][1] == {
        "type": "convection",
        "boundaries": ["ConstraintHeatflux"],
        "heat_transfer_coefficient": "25 W/(m^2*K)",
        "external_temperature": "293.15 K",
    }
    assert result.groups[-1].references == (("Box", "Face2"), ("Box", "Face3"))


def test_radiation_maps_emissivity_and_ambient_temperature(fc: Any) -> None:
    box = fc.Part()
    radiation = fc.heat_flux(
        "ConstraintHeatflux",
        [(box, ("Face2",))],
        "Radiation",
        Emissivity=0.8,
        AmbientTemp=fc.Quantity(300.0, "K"),
    )
    assert _physics(_plate(fc, radiation))["boundary_conditions"][1] == {
        "type": "radiation",
        "boundaries": ["ConstraintHeatflux"],
        "emissivity": 0.8,
        "ambient_temperature": "300 K",
    }


def test_cavity_radiation_is_not_supported(fc: Any) -> None:
    box = fc.Part()
    cavity = fc.heat_flux(
        "ConstraintHeatflux", [(box, ("Face2",))], "Radiation", CavityRadiation=True
    )
    result = _plate(fc, cavity)
    assert result.ok
    assert "ConstraintHeatflux" not in result.model["geometry"]["boundaries"]
    assert any("cavity" in warning for warning in result.warnings)


def test_a_constraint_without_faces_is_ignored_with_a_warning(fc: Any) -> None:
    box = fc.Part()
    edge = fc.heat_flux("ConstraintHeatflux", [(box, ("Edge1",))], "Flux")
    result = _plate(fc, edge)
    assert result.ok
    assert any("references no face" in warning for warning in result.warnings)


def test_a_face_in_two_constraints_is_reported(fc: Any) -> None:
    box = fc.Part()
    convection = fc.heat_flux("ConstraintHeatflux", [(box, ("Face1",))], "Convection")
    result = _plate(fc, convection)
    assert any("Box.Face1 is in several constraints" in w for w in result.warnings)


def test_references_may_name_a_single_element_as_text(fc: Any) -> None:
    box = fc.Part()
    flux = fc.heat_flux("ConstraintHeatflux", [(box, "Face4")], "Flux")
    assert _plate(fc, flux).groups[-1].references == (("Box", "Face4"),)


# ---------------------------------------------------------------------------- ignored members


def test_unsupported_constraints_become_warnings(fc: Any) -> None:
    box = fc.Part()
    rotation = fc.fem(
        "Fem::ConstraintPlaneRotation", "ConstraintPlaneRotation", References=[(box, ("Face1",))]
    )
    tie = fc.fem("Fem::ConstraintTie", "ConstraintTie", python=True)
    result = _plate(fc, rotation, tie)
    assert result.ok
    assert len(result.warnings) == 2
    assert all("not supported" in warning for warning in result.warnings)


def test_solvers_results_and_suppressed_objects_are_skipped_silently(fc: Any) -> None:
    box = fc.Part()
    others = [
        fc.fem("Fem::SolverCalculiX", "SolverCalculiX", python=True),
        fc.fem("Fem::EquationElmerHeat", "Heat", python=True),
        fc.fem("Fem::FemResultObject", "CCX_Results"),
        fc.fem("Fem::FemPostPipeline", "Pipeline"),
        fc.fem("App::TextDocument", "Notes"),
        fc.heat_flux("ConstraintHeatflux", [(box, ("Face2",))], "Flux", Suppressed=True),
    ]
    result = _plate(fc, *others)
    assert result.ok
    assert result.warnings == ()
    assert len(_physics(result)["boundary_conditions"]) == 1


def test_fem_type_prefers_the_proxy_type() -> None:
    from types import SimpleNamespace

    python_object = SimpleNamespace(
        TypeId="Fem::FeaturePython", Proxy=SimpleNamespace(Type="Fem::MaterialCommon")
    )
    assert fem_type(python_object) == "Fem::MaterialCommon"
    assert fem_type(SimpleNamespace(TypeId="Fem::ConstraintTemperature")) == (
        "Fem::ConstraintTemperature"
    )


# ---------------------------------------------------------------------------- initial value


def test_initial_temperature(fc: Any) -> None:
    assert _physics(_plate(fc, fc.initial(300.0)))["initial"] == {"temperature": "300 K"}


def test_transient_needs_an_initial_temperature(fc: Any) -> None:
    solver = fc.solver(
        AnalysisType="Transient", EndTime=fc.Quantity(10, "s"), TimeStep=fc.Quantity(1, "s")
    )
    result = _plate(fc, solver=solver)
    assert any("initial temperature" in error for error in result.errors)


def test_initial_temperature_per_region_and_final_temperature_are_reported(fc: Any) -> None:
    box = fc.Part()
    initial = fc.initial(300.0, References=[(box, ("Solid1",))], EnableFinalTemperature=True)
    second = fc.initial(310.0)
    result = _plate(fc, initial, second)
    assert _physics(result)["initial"] == {"temperature": "300 K"}
    assert len(result.warnings) == 3


# ---------------------------------------------------------------------------- body heat source


def test_dissipation_rate_times_density_gives_power_density(fc: Any) -> None:
    box = fc.Part()
    source = fc.body_heat(
        "ConstraintBodyHeatSource",
        [(box, ("Solid1",))],
        "Dissipation Rate",
        DissipationRate=fc.Quantity(10.0, "W/kg"),
    )
    assert _physics(_plate(fc, source))["sources"] == [
        {"type": "heat_source", "regions": ["MaterialSolid"], "power_density": "27000 W/m^3"}
    ]


def test_dissipation_rate_converts_common_density_units(fc: Any) -> None:
    source = fc.body_heat(
        "ConstraintBodyHeatSource", [], "Dissipation Rate", DissipationRate=fc.Quantity(2, "W/kg")
    )
    card = {"ThermalConductivity": "50 W/m/K", "Density": "7.85 g/cm^3"}
    power = _physics(_plate(fc, source, card=card))["sources"][0]["power_density"]
    assert power == "15700 W/m^3"


def test_dissipation_rate_keeps_an_unusual_density_unit_for_pint(fc: Any) -> None:
    source = fc.body_heat(
        "ConstraintBodyHeatSource", [], "Dissipation Rate", DissipationRate=fc.Quantity(2, "W/kg")
    )
    card = {"ThermalConductivity": "50 W/m/K", "Density": "1.5 lb/ft^3"}
    power = _physics(_plate(fc, source, card=card))["sources"][0]["power_density"]
    assert power == "3 W/kg*(lb/ft^3)"


def test_dissipation_rate_needs_a_density(fc: Any) -> None:
    source = fc.body_heat("ConstraintBodyHeatSource", [], "Dissipation Rate")
    result = _plate(fc, source, card={"ThermalConductivity": "50 W/m/K"})
    assert any("no Density" in error for error in result.errors)


def test_dissipation_rate_without_references_gives_one_source_per_material(fc: Any) -> None:
    box = fc.Part(count=2)
    copper = fc.material(
        "Copper",
        refs=[(box, ("Solid1",))],
        card={"ThermalConductivity": "400 W/m/K", "Density": "8900 kg/m^3"},
    )
    steel = fc.material(
        "Steel",
        refs=[(box, ("Solid2",))],
        card={"ThermalConductivity": "50 W/m/K", "Density": "7850 kg/m^3"},
    )
    source = fc.body_heat("Heat", [], "Dissipation Rate", DissipationRate=fc.Quantity(1.0, "W/kg"))
    result = translate([fc.mesh(box), copper, steel, source], fc.solver())
    assert result.ok, result.errors
    assert _physics(result)["sources"] == [
        {"type": "heat_source", "regions": ["Copper"], "power_density": "8900 W/m^3"},
        {"type": "heat_source", "regions": ["Steel"], "power_density": "7850 W/m^3"},
    ]


def test_total_power_over_the_volume_of_the_referenced_solids(fc: Any) -> None:
    box = fc.Part(solid_volume=1000.0)  # 1000 mm^3 = 1e-6 m^3
    source = fc.body_heat(
        "ConstraintBodyHeatSource",
        [(box, ("Solid1",))],
        "Total Power",
        TotalPower=fc.Quantity(5.0, "W"),
    )
    assert _physics(_plate(fc, source))["sources"] == [
        {"type": "heat_source", "regions": ["MaterialSolid"], "power_density": "5000000 W/m^3"}
    ]


def test_total_power_without_references_uses_the_whole_shape(fc: Any) -> None:
    box = fc.Part(count=2, solid_volume=500.0)
    source = fc.body_heat(
        "ConstraintBodyHeatSource", [], "Total Power", TotalPower=fc.Quantity(1.0, "W")
    )
    result = translate([fc.mesh(box), fc.material(), source], fc.solver())
    assert _physics(result)["sources"] == [
        {"type": "heat_source", "power_density": "1000000 W/m^3"}
    ]


def test_total_power_as_a_plain_number_is_in_freecad_internal_units(fc: Any) -> None:
    # FreeCAD's internal unit of power is kg*mm^2/s^3 = 1e-6 W.
    box = fc.Part(solid_volume=1000.0)
    source = fc.body_heat(
        "ConstraintBodyHeatSource", [(box, ("Solid1",))], "Total Power", TotalPower=5e6
    )
    power = _physics(_plate(fc, source))["sources"][0]["power_density"]
    assert power == "5000000 W/m^3"


def test_a_source_must_cover_whole_materials(fc: Any) -> None:
    box = fc.Part(count=2)
    material = fc.material(refs=[(box, ("Solid1", "Solid2"))])
    source = fc.body_heat("Heat", [(box, ("Solid1",))], "Total Power")
    result = translate([fc.mesh(box), material, source], fc.solver())
    assert any("whole materials" in error for error in result.errors)


# ---------------------------------------------------------------------------- amplitudes


def _transient(fc: Any, **props: Any) -> Any:
    values = {
        "AnalysisType": "Transient",
        "EndTime": fc.Quantity(600.0, "s"),
        "TimeStep": fc.Quantity(5.0, "s"),
    }
    values.update(props)
    return fc.solver(**values)


def test_amplitude_becomes_a_time_table_in_a_transient_analysis(fc: Any) -> None:
    box = fc.Part()
    flux = fc.heat_flux(
        "ConstraintHeatflux",
        [(box, ("Face2",))],
        "Flux",
        DistributedHeatFlux=fc.Quantity(1000.0, "W/m^2"),
        EnableAmplitude=True,
        AmplitudeValues=["0, 0", "60, 1", "120, 0.5"],
    )
    result = _plate(fc, flux, fc.initial(), solver=_transient(fc))
    assert result.ok, result.errors
    assert _physics(result)["boundary_conditions"][1]["heat_flux"] == {
        "table": {
            "time": ["0 s", "60 s", "120 s"],
            "value": ["0 W/m^2", "1000 W/m^2", "500 W/m^2"],
        }
    }


def test_amplitude_is_ignored_in_a_stationary_analysis(fc: Any) -> None:
    box = fc.Part()
    hot = fc.temperature("ConstraintTemperature001", [(box, ("Face2",))], EnableAmplitude=True)
    result = _plate(fc, hot)
    assert _physics(result)["boundary_conditions"][1]["temperature"] == "373.15 K"
    assert any("amplitude is ignored" in warning for warning in result.warnings)


def test_amplitude_on_convection_is_not_supported(fc: Any) -> None:
    box = fc.Part()
    convection = fc.heat_flux(
        "ConstraintHeatflux", [(box, ("Face2",))], "Convection", EnableAmplitude=True
    )
    result = _plate(fc, convection, fc.initial(), solver=_transient(fc))
    assert any("not supported for convection" in warning for warning in result.warnings)


def test_a_malformed_amplitude_is_an_error(fc: Any) -> None:
    box = fc.Part()
    flux = fc.heat_flux(
        "ConstraintHeatflux",
        [(box, ("Face2",))],
        "Flux",
        EnableAmplitude=True,
        AmplitudeValues=["0, 0", "0, 1"],
    )
    result = _plate(fc, flux, fc.initial(), solver=_transient(fc))
    assert any("AmplitudeValues" in error for error in result.errors)


# ---------------------------------------------------------------------------- solver object


def test_transient_solver_properties_make_a_transient_step(fc: Any) -> None:
    solver = _transient(fc, TimeScheme="Crank-Nicolson", OutputEvery=12, ElementDegree=2)
    result = _plate(fc, fc.initial(), solver=solver)
    assert result.ok, result.errors
    assert result.model["studies"]["main"]["steps"] == [
        {
            "type": "transient",
            "span": {"start": "0 s", "end": "600 s", "step": "5 s"},
            "scheme": "crank_nicolson",
            "output_every": 12,
        }
    ]
    assert _physics(result)["discretization"] == {"degree": 2}


@pytest.mark.parametrize(
    ("props", "message"),
    [
        ({"AnalysisType": "Frequency"}, "AnalysisType"),
        ({"ElementDegree": 4}, "ElementDegree"),
        ({"TimeScheme": "RK4"}, "TimeScheme"),
        ({"TimeStep": 0.0}, "TimeStep"),
    ],
)
def test_invalid_solver_properties_are_errors(
    fc: Any, props: dict[str, Any], message: str
) -> None:
    solver = _transient(fc, **props) if "AnalysisType" not in props else fc.solver(**props)
    result = _plate(fc, fc.initial(), solver=solver)
    assert any(message in error for error in result.errors)
