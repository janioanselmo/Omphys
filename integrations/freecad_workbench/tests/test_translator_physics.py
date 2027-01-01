"""Translator: solid mechanics, electric currents, couplings and the solver's choices."""

from __future__ import annotations

from typing import Any

import pytest

from omphys_freecad.translator import Translation, translate

STEEL = {
    "Name": "Steel",
    "YoungsModulus": "200000 MPa",
    "PoissonRatio": "0.3",
    "Density": "7900 kg/m^3",
    "ThermalConductivity": "50 W/m/K",
    "SpecificHeat": "500 J/kg/K",
    "ThermalExpansionCoefficient": "0.000012 m/m/K",
}
COPPER = {
    "Name": "Copper",
    "ThermalConductivity": "398.0 W/m/K",
    "Density": "8960 kg/m^3",
    "SpecificHeat": "385.0 J/kg/K",
    "YoungsModulus": "119 GPa",
    "PoissonRatio": "0.343",
    "ThermalExpansionCoefficient": "16.5 µm/m/K",
    "ElectricalConductivity": "59.59 MS/m",
}


def _run(fc: Any, *constraints: Any, card: dict[str, str] | None = None, **solver: Any) -> Any:
    """A box with one material (steel by default) and the given constraints."""
    box = fc.Part("Box")
    members = [
        fc.mesh(box),
        fc.material(refs=[(box, ("Solid1",))], card=dict(card or STEEL)),
        *(constraint(box) if callable(constraint) else constraint for constraint in constraints),
    ]
    return translate(members, fc.solver(**solver), name="Analysis")


def _fixed(fc: Any) -> Any:
    return lambda box: fc.fixed("ConstraintFixed", [(box, ("Face1",))])


def _conditions(result: Translation, label: str) -> list[dict[str, Any]]:
    conditions: list[dict[str, Any]] = result.model["physics"][label]["boundary_conditions"]
    return conditions


# ---------------------------------------------------------------------------- solid


def test_mechanical_constraints_make_a_solid_mechanics_model(fc: Any) -> None:
    result = _run(fc, _fixed(fc))
    assert result.ok, result.errors
    assert result.physics == ("solid",)
    assert result.couplings == ()
    assert result.model["physics"] == {
        "solid": {
            "type": "solid_mechanics",
            "discretization": {"degree": 1},
            "boundary_conditions": [{"type": "fixed", "boundaries": ["ConstraintFixed"]}],
        }
    }
    assert result.model["materials"]["MaterialSolid"]["properties"] == {
        "youngs_modulus": "200000 MPa",
        "poissons_ratio": "0.3",
        "density": "7900 kg/m^3",
    }
    assert "couplings" not in result.model
    assert result.model["studies"] == {"main": {"steps": [{"type": "stationary"}]}}
    assert result.describe() == "Omphys physics: solid (solid_mechanics)"


@pytest.mark.parametrize("key", ["YoungsModulus", "PoissonRatio"])
def test_the_solid_needs_youngs_modulus_and_poisson_ratio(fc: Any, key: str) -> None:
    card = {k: v for k, v in STEEL.items() if k != key}
    result = _run(fc, _fixed(fc), card=card)
    assert any(f"has no {key}" in error for error in result.errors)


def test_solid_options_are_written_only_when_not_the_default(fc: Any) -> None:
    old = _run(fc, _fixed(fc))  # a document made before the properties existed
    defaults = _run(
        fc,
        _fixed(fc),
        MaterialModel="linear_elastic",
        Formulation="displacement",
        StressField="continuous",
    )
    assert defaults.model == old.model
    assert "options" not in old.model["physics"]["solid"]
    chosen = _run(fc, _fixed(fc), MaterialModel="neo_hookean", StressField="discontinuous")
    assert chosen.ok, chosen.errors
    assert chosen.model["physics"]["solid"]["options"] == {
        "material_model": "neo_hookean",
        "stress_field": "discontinuous",
    }


def test_an_unknown_solid_option_is_an_error(fc: Any) -> None:
    result = _run(fc, _fixed(fc), MaterialModel="ogden")
    assert any("MaterialModel 'ogden' is not one of" in error for error in result.errors)


@pytest.mark.parametrize("key", ["YoungsModulus", "PoissonRatio"])
def test_a_hyperelastic_material_says_what_its_card_lacks(fc: Any, key: str) -> None:
    card = {k: v for k, v in STEEL.items() if k != key}
    result = _run(fc, _fixed(fc), card=card, MaterialModel="neo_hookean")
    assert f"Material MaterialSolid has no {key}; MaterialModel neo_hookean needs it." in (
        result.errors
    )


def test_an_incompressible_material_asks_for_the_mixed_formulation(fc: Any) -> None:
    model = {"MaterialModel": "incompressible_neo_hookean"}
    (error,) = _run(fc, _fixed(fc), ElementDegree="2", **model).errors
    assert "set the solver's Formulation to mixed and its ElementDegree to 2" in error
    (error,) = _run(fc, _fixed(fc), Formulation="mixed", **model).errors
    assert "set the solver's ElementDegree to 2" in error
    result = _run(fc, _fixed(fc), Formulation="mixed", ElementDegree="2", **model)
    assert result.ok, result.errors
    assert result.model["physics"]["solid"]["options"] == {
        "material_model": "incompressible_neo_hookean",
        "formulation": "mixed",
    }


def test_extra_yaml_may_still_choose_the_mixed_formulation(fc: Any) -> None:
    line = "physics: {solid: {options: {formulation: mixed}, discretization: {degree: 2}}}"
    result = _run(fc, _fixed(fc), MaterialModel="incompressible_neo_hookean", ExtraYaml=[line])
    assert result.ok, result.errors
    assert result.model["physics"]["solid"]["options"]["formulation"] == "mixed"


def test_solid_options_do_not_reach_the_other_physics(fc: Any) -> None:
    result = _run(fc, *_terminals(fc), card=COPPER, MaterialModel="neo_hookean")
    assert result.ok, result.errors
    assert "options" not in result.model["physics"]["electric"]


def _loads(fc: Any, **amplitude: Any) -> list[Any]:
    def loads(kind: str) -> Any:
        def build(box: Any) -> Any:
            if kind == "displacement":
                obj = fc.displacement("Move", [(box, ("Face2",))], x=1.0, y=2.0)
            elif kind == "force":
                obj = fc.force("Push", [(box, ("Face3",))], 100.0, (0.0, 0.6, 0.8))
            else:
                obj = fc.pressure("Press", [(box, ("Face4",))], 1.0e5, reversed_=True)
            for key, value in amplitude.items():
                setattr(obj, key, value)
            return obj

        return build

    return [_fixed(fc), *(loads(kind) for kind in ("displacement", "force", "pressure"))]


def _transient(fc: Any) -> dict[str, Any]:
    return {
        "AnalysisType": "Transient",
        "EndTime": fc.Quantity(10.0, "s"),
        "TimeStep": fc.Quantity(1.0, "s"),
    }


def test_mechanical_amplitudes_become_time_tables_in_a_transient_analysis(fc: Any) -> None:
    rows = {"EnableAmplitude": True, "AmplitudeValues": ["0, 0", "5, 1", "10, 0.5"]}
    result = _run(fc, *_loads(fc, **rows), **_transient(fc))
    assert result.ok, result.errors
    assert not result.warnings

    def table(*values: str) -> dict[str, Any]:
        return {"table": {"time": ["0 s", "5 s", "10 s"], "value": list(values)}}

    _, move, push, press = _conditions(result, "solid")
    assert move["displacement_x"] == table("0 m", "0.001 m", "0.0005 m")
    assert move["displacement_y"] == table("0 m", "0.002 m", "0.001 m")
    assert push["traction_y"] == table("0 Pa", "600000 Pa", "300000 Pa")
    assert push["traction_z"] == table("0 Pa", "800000 Pa", "400000 Pa")
    assert press["pressure"]["table"]["value"][1:] == ["-100000 Pa", "-50000 Pa"]


@pytest.mark.parametrize("analysis", ["Stationary", "Eigenfrequency"])
def test_a_mechanical_amplitude_is_ignored_once_without_time(fc: Any, analysis: str) -> None:
    plain = _run(fc, *_loads(fc), AnalysisType=analysis)
    result = _run(fc, *_loads(fc, EnableAmplitude=True), AnalysisType=analysis)
    assert result.model == plain.model
    ignored = [w for w in result.warnings if "amplitude is ignored" in w]
    assert [w.split(":")[0] for w in ignored] == ["Move", "Push", "Press"]


def test_a_disabled_mechanical_amplitude_changes_nothing(fc: Any) -> None:
    rows = {"EnableAmplitude": False, "AmplitudeValues": ["0, 0", "5, 1"]}
    plain = _run(fc, *_loads(fc), **_transient(fc))
    assert _run(fc, *_loads(fc, **rows), **_transient(fc)).model == plain.model


def test_a_malformed_mechanical_amplitude_is_one_error_per_load(fc: Any) -> None:
    rows = {"EnableAmplitude": True, "AmplitudeValues": ["0, 0"]}
    result = _run(fc, *_loads(fc, **rows), **_transient(fc))
    assert len(result.errors) == 3
    assert all("AmplitudeValues" in error for error in result.errors)


def test_displacement_by_component_leaves_the_free_ones_out(fc: Any) -> None:
    roller = lambda box: fc.displacement("ConstraintDisplacement", [(box, ("Face1",))], x=0.0)  # noqa: E731
    pulled = lambda box: fc.displacement(  # noqa: E731
        "ConstraintDisplacement001", [(box, ("Face2",))], x=0.5, z=-0.25
    )
    result = _run(fc, roller, pulled)
    assert result.ok, result.errors
    assert _conditions(result, "solid") == [
        {
            "type": "prescribed_displacement",
            "boundaries": ["ConstraintDisplacement"],
            "displacement_x": "0 m",
        },
        {
            "type": "prescribed_displacement",
            "boundaries": ["ConstraintDisplacement001"],
            "displacement_x": "0.0005 m",
            "displacement_z": "-0.00025 m",
        },
    ]
    assert any("rigid body" in warning for warning in result.warnings) is False


def test_a_displacement_with_every_component_free_is_ignored(fc: Any) -> None:
    free = lambda box: fc.displacement("ConstraintDisplacement", [(box, ("Face1",))])  # noqa: E731
    result = _run(fc, _fixed(fc), free)
    assert any("every component is free" in warning for warning in result.warnings)
    assert "ConstraintDisplacement" not in result.model["geometry"]["boundaries"]


def test_a_displacement_formula_is_an_error(fc: Any) -> None:
    formula = lambda box: fc.displacement(  # noqa: E731
        "ConstraintDisplacement", [(box, ("Face1",))], y=0.0, hasYFormula=True
    )
    result = _run(fc, formula)
    assert any("formula" in error for error in result.errors)


def test_rotations_and_flow_surface_force_are_reported(fc: Any) -> None:
    rotation = lambda box: fc.displacement(  # noqa: E731
        "ConstraintDisplacement", [(box, ("Face1",))], x=0.0, rotxFree=False
    )
    fsi = lambda box: fc.displacement(  # noqa: E731
        "ConstraintDisplacement001", [(box, ("Face2",))], x=0.0, useFlowSurfaceForce=True
    )
    result = _run(fc, _fixed(fc), rotation, fsi)
    assert any("rotations act on beams and shells" in w for w in result.warnings)
    assert any("flow surface force" in w for w in result.warnings)


def test_force_is_spread_over_the_total_area_of_its_faces(fc: Any) -> None:
    # 1000 N along -z over two faces of 200 and 300 mm^2: 2 MPa on both.
    box = fc.Part("Box", areas={"Face2": 200.0, "Face3": 300.0})
    members = [
        fc.mesh(box),
        fc.material(refs=[(box, ("Solid1",))], card=dict(STEEL)),
        fc.fixed("ConstraintFixed", [(box, ("Face1",))]),
        fc.force("ConstraintForce", [(box, ("Face2", "Face3"))], 1000.0, (0.0, 0.0, -1.0)),
    ]
    result = translate(members, fc.solver())
    assert result.ok, result.errors
    assert _conditions(result, "solid")[1] == {
        "type": "traction",
        "boundaries": ["ConstraintForce"],
        "traction_z": "-2000000 Pa",
    }


def test_force_direction_is_normalised_and_split_into_components(fc: Any) -> None:
    force = lambda box: fc.force("ConstraintForce", [(box, ("Face2",))], 100.0, (3.0, 4.0, 0.0))  # noqa: E731
    result = _run(fc, _fixed(fc), force)
    # 100 N over 100 mm^2 = 1 MPa along (0.6, 0.8, 0).
    assert _conditions(result, "solid")[1] == {
        "type": "traction",
        "boundaries": ["ConstraintForce"],
        "traction_x": "600000 Pa",
        "traction_y": "800000 Pa",
    }


def test_a_force_on_an_edge_is_an_error(fc: Any) -> None:
    edge = lambda box: fc.force("ConstraintForce", [(box, ("Edge1",))], 10.0, (0.0, 0.0, 1.0))  # noqa: E731
    result = _run(fc, _fixed(fc), edge)
    assert any("on faces only" in error and "Box.Edge1" in error for error in result.errors)


def test_a_force_as_a_plain_number_is_in_freecad_internal_units(fc: Any) -> None:
    box = fc.Part("Box")
    force = fc.force("ConstraintForce", [(box, ("Face2",))], 0.0, (1.0, 0.0, 0.0))
    force.Force = 5000.0  # mN, FreeCAD's internal unit (kg*mm/s^2): 5 N
    members = [fc.mesh(box), fc.material(card=dict(STEEL)), fc.fixed("F", [(box, ("Face1",))])]
    result = translate([*members, force], fc.solver())
    assert _conditions(result, "solid")[1]["traction_x"] == "50000 Pa"


@pytest.mark.parametrize(("reversed_", "value"), [(False, "2000000 Pa"), (True, "-2000000 Pa")])
def test_pressure_keeps_freecads_sign_and_reversed_flips_it(
    fc: Any, reversed_: bool, value: str
) -> None:
    pressure = lambda box: fc.pressure(  # noqa: E731
        "ConstraintPressure", [(box, ("Face2",))], 2.0e6, reversed_
    )
    result = _run(fc, _fixed(fc), pressure)
    assert _conditions(result, "solid")[1] == {
        "type": "pressure",
        "boundaries": ["ConstraintPressure"],
        "pressure": value,
    }


def test_self_weight_is_gravity_and_needs_the_density(fc: Any) -> None:
    result = _run(fc, _fixed(fc), fc.self_weight(9.81, (0.0, -2.0, 0.0)))
    assert result.ok, result.errors
    assert result.model["physics"]["solid"]["sources"] == [
        {"type": "gravity", "acceleration_y": "-9.81 m/s^2"}
    ]
    card = {k: v for k, v in STEEL.items() if k != "Density"}
    result = _run(fc, _fixed(fc), fc.self_weight(), card=card)
    assert any("has no Density; self weight needs it" in e for e in result.errors)


def test_a_solid_without_support_is_reported(fc: Any) -> None:
    force = lambda box: fc.force("ConstraintForce", [(box, ("Face2",))], 1.0, (1.0, 0.0, 0.0))  # noqa: E731
    result = _run(fc, force)
    assert any("rigid body" in warning for warning in result.warnings)


def test_other_mechanical_constraints_are_warnings(fc: Any) -> None:
    others = [
        fc.fem("Fem::ConstraintPlaneRotation", "ConstraintPlaneRotation"),
        fc.fem("Fem::ConstraintContact", "ConstraintContact"),
        fc.fem("Fem::ConstraintSpring", "ConstraintSpring"),
        fc.fem("Fem::ConstraintCentrif", "ConstraintCentrif", python=True),
    ]
    result = _run(fc, _fixed(fc), *others)
    assert result.ok
    assert sum("is not supported by Omphys" in w for w in result.warnings) == 4


def test_eigenfrequency_writes_the_modes_and_needs_the_density(fc: Any) -> None:
    result = _run(fc, _fixed(fc), AnalysisType="Eigenfrequency", EigenmodesCount=4)
    assert result.ok, result.errors
    assert result.model["studies"]["main"]["steps"] == [{"type": "eigenfrequency", "modes": 4}]
    card = {k: v for k, v in STEEL.items() if k != "Density"}
    result = _run(fc, _fixed(fc), AnalysisType="Eigenfrequency", card=card)
    assert any("an Eigenfrequency analysis needs it" in e for e in result.errors)


def test_eigenfrequency_solves_the_solid_only(fc: Any) -> None:
    hot = lambda box: fc.temperature("ConstraintTemperature", [(box, ("Face2",))])  # noqa: E731
    result = _run(fc, _fixed(fc), hot, AnalysisType="Eigenfrequency")
    assert result.ok, result.errors
    assert result.physics == ("solid",)
    assert any("Eigenfrequency analysis solves the solid only" in w for w in result.warnings)
    result = _run(fc, _fixed(fc), AnalysisType="Eigenfrequency", Physics="heat")
    assert any("for solid mechanics" in error for error in result.errors)


def test_solid_offers_degrees_one_and_two(fc: Any) -> None:
    for degree in (1, 2):  # written always: the default of the file is not that of the solver
        model = _run(fc, _fixed(fc), ElementDegree=str(degree)).model
        assert model["physics"]["solid"]["discretization"] == {"degree": degree}
    result = _run(fc, _fixed(fc), ElementDegree="3")
    assert any("solid mechanics offers" in error for error in result.errors)


# ---------------------------------------------------------------------------- electric


def _terminals(fc: Any) -> list[Any]:
    return [
        lambda box: fc.potential("ConstraintElectrostaticPotential", [(box, ("Face1",))], 0.01),
        lambda box: fc.potential("ConstraintElectrostaticPotential001", [(box, ("Face2",))], 0.0),
    ]


def test_potentials_make_an_electric_currents_model(fc: Any) -> None:
    result = _run(fc, *_terminals(fc), card=COPPER)
    assert result.ok, result.errors
    assert result.physics == ("electric",)
    assert result.model["physics"]["electric"] == {
        "type": "electric_currents",
        "boundary_conditions": [
            {
                "type": "electric_potential",
                "boundaries": ["ConstraintElectrostaticPotential"],
                "electric_potential": "0.01 V",
            },
            {
                "type": "electric_potential",
                "boundaries": ["ConstraintElectrostaticPotential001"],
                "electric_potential": "0 V",
            },
        ],
    }
    assert result.model["materials"]["MaterialSolid"]["properties"] == {
        "electrical_conductivity": "59.59 MS/m"
    }


def test_freecad_26_calls_the_potential_constraint_electromagnetic(fc: Any) -> None:
    potential = lambda box: fc.potential(  # noqa: E731
        "ConstraintElectromagnetic",
        [(box, ("Face1",))],
        1.0,
        type_id="Fem::ConstraintElectromagnetic",
        FarField=False,
    )
    result = _run(fc, potential, card=COPPER)
    assert result.ok, result.errors
    assert _conditions(result, "electric")[0]["electric_potential"] == "1 V"


def test_electric_currents_need_a_conductivity(fc: Any) -> None:
    result = _run(fc, *_terminals(fc))
    assert any("has no ElectricalConductivity" in error for error in result.errors)


def test_electric_currents_need_a_potential(fc: Any) -> None:
    feed = lambda box: fc.current_density("ConstraintCurrentDensity", [(box, ("Face1",))], 1e6)  # noqa: E731
    result = _run(fc, feed, card=COPPER)
    assert any("at least one electric potential" in error for error in result.errors)


def test_normal_current_density_keeps_its_sign(fc: Any) -> None:
    feed = lambda box: fc.current_density("ConstraintCurrentDensity", [(box, ("Face3",))], 2.5e6)  # noqa: E731
    result = _run(fc, *_terminals(fc)[1:], feed, card=COPPER)
    assert result.ok, result.errors
    assert _conditions(result, "electric")[1] == {
        "type": "normal_current_density",
        "boundaries": ["ConstraintCurrentDensity"],
        "current_density": "2500000 A/m^2",
    }


def test_unsupported_electric_options_are_warnings(fc: Any) -> None:
    neumann = lambda box: fc.potential(  # noqa: E731
        "ConstraintElectrostaticPotential002",
        [(box, ("Face3",))],
        0.0,
        BoundaryCondition="Neumann",
    )
    disabled = lambda box: fc.potential(  # noqa: E731
        "ConstraintElectrostaticPotential003", [(box, ("Face4",))], 0.0, PotentialEnabled=False
    )
    infinity = lambda box: fc.potential(  # noqa: E731
        "ConstraintElectrostaticPotential004", [(box, ("Face5",))], 0.0, ElectricInfinity=True
    )
    custom = lambda box: fc.current_density(  # noqa: E731
        "ConstraintCurrentDensity", [(box, ("Face6",))], 1.0, mode="Custom"
    )
    result = _run(fc, *_terminals(fc), neumann, disabled, infinity, custom, card=COPPER)
    assert result.ok, result.errors
    text = " ".join(result.warnings)
    for expected in ("electrostatics", "not enabled", "ElectricInfinity", "Normal mode"):
        assert expected in text
    assert len(_conditions(result, "electric")) == 3


# ---------------------------------------------------------------------------- couplings


def _heated(fc: Any) -> list[Any]:
    return [
        lambda box: fc.temperature("ConstraintTemperature", [(box, ("Face2",))], 400.0),
        fc.initial(293.15),
    ]


def test_thermal_and_mechanical_constraints_couple_by_thermal_expansion(fc: Any) -> None:
    result = _run(fc, _fixed(fc), *_heated(fc))
    assert result.ok, result.errors
    assert result.physics == ("heat", "solid")
    assert result.couplings == ("thermal_expansion",)
    assert result.model["couplings"] == {
        "expansion": {
            "type": "thermal_expansion",
            "physics": {"heat": "heat", "solid": "solid"},
            "reference_temperature": "293.15 K",
        }
    }
    assert result.model["studies"]["main"]["coupling_strategy"] == "segregated"
    properties = result.model["materials"]["MaterialSolid"]["properties"]
    assert properties["thermal_expansion_coefficient"] == "0.000012 m/m/K"
    assert properties["thermal_conductivity"] == "50 W/m/K"
    assert properties["youngs_modulus"] == "200000 MPa"
    assert "thermal_expansion" in result.describe()


def test_thermal_expansion_needs_an_initial_temperature_and_a_coefficient(fc: Any) -> None:
    hot = lambda box: fc.temperature("ConstraintTemperature", [(box, ("Face2",))])  # noqa: E731
    result = _run(fc, _fixed(fc), hot)
    assert any("stress-free reference temperature" in error for error in result.errors)
    card = {k: v for k, v in STEEL.items() if k != "ThermalExpansionCoefficient"}
    result = _run(fc, _fixed(fc), *_heated(fc), card=card)
    assert any("has no ThermalExpansionCoefficient" in error for error in result.errors)


def test_freecad_1_x_initial_temperature_property_is_read(fc: Any) -> None:
    initial = fc.fem(
        "Fem::ConstraintInitialTemperature",
        "ConstraintInitialTemperature",
        References=[],
        initialTemperature=fc.Quantity(300.0, "K"),
    )
    hot = lambda box: fc.temperature("ConstraintTemperature", [(box, ("Face2",))])  # noqa: E731
    result = _run(fc, _fixed(fc), hot, initial)
    assert result.ok, result.errors
    assert result.model["couplings"]["expansion"]["reference_temperature"] == "300 K"
    assert result.model["physics"]["heat"]["initial"] == {"temperature": "300 K"}


def test_thermal_and_electric_constraints_couple_by_joule_heating(fc: Any) -> None:
    cooled = lambda box: fc.temperature("ConstraintTemperature", [(box, ("Face3",))], 293.15)  # noqa: E731
    result = _run(fc, *_terminals(fc), cooled, card=COPPER, CouplingStrategy="monolithic")
    assert result.ok, result.errors
    assert result.physics == ("heat", "electric")
    assert result.model["couplings"] == {
        "joule": {"type": "joule_heating", "physics": {"electric": "electric", "heat": "heat"}}
    }
    assert result.model["studies"]["main"]["coupling_strategy"] == "monolithic"
    properties = result.model["materials"]["MaterialSolid"]["properties"]
    assert set(properties) == {
        "thermal_conductivity",
        "density",
        "heat_capacity",
        "electrical_conductivity",
    }


def test_three_physics_take_both_couplings(fc: Any) -> None:
    result = _run(fc, _fixed(fc), *_heated(fc), *_terminals(fc), card=COPPER)
    assert result.ok, result.errors
    assert result.physics == ("heat", "solid", "electric")
    assert result.couplings == ("thermal_expansion", "joule_heating")
    assert set(result.model["couplings"]) == {"expansion", "joule"}


def test_coupling_none_solves_the_physics_apart(fc: Any) -> None:
    result = _run(fc, _fixed(fc), *_heated(fc), Coupling="none")
    assert result.ok, result.errors
    assert result.physics == ("heat", "solid")
    assert "couplings" not in result.model
    assert "coupling_strategy" not in result.model["studies"]["main"]
    assert (
        "thermal_expansion_coefficient"
        not in (result.model["materials"]["MaterialSolid"]["properties"])
    )


def test_physics_chosen_on_the_solver_leaves_the_other_constraints_out(fc: Any) -> None:
    result = _run(fc, _fixed(fc), *_heated(fc), Physics="heat")
    assert result.ok, result.errors
    assert result.physics == ("heat",)
    assert any(
        "ConstraintFixed is a solid constraint, but the solver's Physics is heat" in w
        for w in result.warnings
    )
    assert "ConstraintFixed" not in result.model["geometry"]["boundaries"]


def test_an_initial_temperature_without_heat_is_ignored(fc: Any) -> None:
    result = _run(fc, _fixed(fc), fc.initial(300.0))
    assert result.ok, result.errors
    assert any("needs heat transfer" in warning for warning in result.warnings)


@pytest.mark.parametrize(
    ("props", "message"),
    [
        ({"Physics": "magnetic"}, "Physics"),
        ({"Coupling": "always"}, "Coupling"),
        ({"CouplingStrategy": "staggered"}, "CouplingStrategy"),
    ],
)
def test_invalid_physics_and_coupling_choices_are_errors(
    fc: Any, props: dict[str, Any], message: str
) -> None:
    result = _run(fc, _fixed(fc), *_heated(fc), **props)
    assert any(message in error for error in result.errors)


def test_a_heat_only_analysis_is_unchanged(fc: Any) -> None:
    # Today's analyses (thermal constraints only) give the model they always gave.
    hot = lambda box: fc.temperature("ConstraintTemperature", [(box, ("Face1",))])  # noqa: E731
    result = _run(fc, hot, card=STEEL)
    assert result.physics == ("heat",)
    assert set(result.model) == {
        "schema_version",
        "name",
        "description",
        "geometry",
        "materials",
        "physics",
        "studies",
        "output",
    }
    assert result.model["materials"]["MaterialSolid"]["properties"] == {
        "thermal_conductivity": "50 W/m/K",
        "density": "7900 kg/m^3",
        "heat_capacity": "500 J/kg/K",
    }
