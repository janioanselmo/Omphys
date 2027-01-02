"""What a step needs of the materials and settings, which only the run said (ADR 0045, RNF-11).

Each refusal is next to its nearest neighbour, which the run solves and which stays valid.
None of these tests needs the solver package.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from omphys.interfaces.api import validate_text

Block = dict[str, Any]

GEOMETRY: Block = {
    "space": "2d",
    "regions": ["lower", "upper"],
    "boundaries": ["low", "high", "left", "right"],
    "interfaces": {"joint": {"between": ["lower", "upper"]}},
    "source": {
        "shapes": {
            "a": {"primitive": "rectangle", "size": ["1 m", "1 m"]},
            "b": {"primitive": "rectangle", "size": ["1 m", "1 m"], "origin": ["0 m", "1 m"]},
        },
        "regions": {"lower": "a", "upper": "b"},
        "boundaries": {
            "low": "a.ymin",
            "high": "b.ymax",
            "left": ["a.xmin", "b.xmin"],
            "right": ["a.xmax", "b.xmax"],
        },
    },
}
PROPERTIES: Block = {
    "density": "1000 kg/m^3",
    "thermal_conductivity": "1 W/(m*K)",
    "heat_capacity": "1000 J/(kg*K)",
    "diffusivity": "1 m^2/s",
    "electrical_conductivity": "1 S/m",
    "youngs_modulus": "1 MPa",
    "poissons_ratio": "0.3",
    "thermal_expansion_coefficient": "1e-5 1/K",
    "blood_perfusion_rate": "0.001 1/s",
    "damage_frequency_factor": "1e40 1/s",
    "damage_activation_energy": "2.5e5 J/mol",
    "dynamic_viscosity": "1 Pa*s",
}
STATIONARY: Block = {"type": "stationary"}
TRANSIENT: Block = {"type": "transient", "span": {"end": "2 s", "step": "1 s"}}
MODES: Block = {"type": "eigenvalue", "modes": 2}
ERROR = {"extrapolation": "error"}
HELD: Block = {"type": "temperature", "boundaries": "low", "temperature": "300 K"}
VELOCITY = {"type": "advection", "velocity_y": "1e-3 m/s"}
TIMED = {"type": "advection", "velocity_y": {"expression": "1e-3[m/s]*(1 + t/1[s])"}}
GRAVITY = {"type": "gravity", "acceleration_y": "-9.8 m/s^2"}
SAR = {"type": "specific_absorption_rate", "specific_absorption_rate": "1 W/kg"}
FACING = {
    "type": "surface_to_surface",
    "boundaries": "high",
    "emissivity": 0.5,
    "ambient_temperature": "300 K",
}
EXPANSION = {
    "couplings": {
        "stress": {
            "type": "thermal_expansion",
            "physics": {"heat": "heat", "solid": "solid"},
            "reference_temperature": "293 K",
        }
    }
}
DOSE = {
    "state_variables": {
        "dose": {"physics": "solid", "unit": "1", "rate": "1[1/s]", "initial": 0},
    }
}


def table(low: str, high: str, variable: str = "temperature", **more: str) -> Block:
    """Return a value tabulated in a field."""
    ends = {"temperature": ["200 K", "400 K"], "x": ["0 m", "1 m"], "time": ["0 s", "9 s"]}
    ends["electric_potential"] = ["0 V", "1 V"]
    return {"table": {variable: ends[variable], "value": [low, high]}, **more}


def of(text: str) -> Block:
    """Return an expression."""
    return {"expression": text}


def physics(kind: str, *more: Block, sources: tuple[Block, ...] = (), **keys: Any) -> Block:
    """Return a physics held at the lower side, with more conditions."""
    first = {
        "heat_transfer": HELD,
        "bioheat": HELD,
        "species_transport": {
            "type": "concentration",
            "boundaries": "low",
            "concentration": "1 mol/m^3",
        },
        "electric_currents": {"type": "ground", "boundaries": "low"},
        "laminar_flow": {"type": "wall", "boundaries": "low"},
    }.get(kind, {"type": "fixed", "boundaries": "low"})
    start = {
        "heat_transfer": {"temperature": "300 K"},
        "bioheat": {"temperature": "300 K"},
        "species_transport": {"concentration": "1 mol/m^3"},
    }.get(kind)
    block: Block = {"type": kind, "boundary_conditions": [first, *more], **keys}
    if kind == "bioheat":
        block["parameters"] = {
            "blood_density": "1000 kg/m^3",
            "blood_heat_capacity": "4000 J/(kg*K)",
            "arterial_temperature": "310 K",
        }
    if kind == "laminar_flow":
        block["boundary_conditions"].append({"type": "outlet", "boundaries": "high"})
        block["discretization"] = {"degree": 2}
    if start and "initial" not in block:
        block["initial"] = start
    if sources:
        block["sources"] = list(sources)
    return block


HEAT = physics("heat_transfer")
SOLID = physics("solid_mechanics")
BIO = physics("bioheat")


def problems(
    solved: Block,
    *steps: Block,
    material: Block | None = None,
    upper: Block | None = None,
    **more: Any,
) -> dict[str, str]:
    """Validate a model and return its problems, by field; ``None`` drops a property."""
    lower = {k: v for k, v in {**PROPERTIES, **(material or {})}.items() if v is not None}
    other = {k: v for k, v in {**lower, **(upper or {})}.items() if v is not None}
    names = {str(k): v for k, v in solved.items()}
    model = {
        "schema_version": 1,
        "name": "needs",
        "geometry": GEOMETRY,
        "mesh": {"max_size": "0.5 m"},
        "materials": {
            "m": {"regions": ["lower"], "properties": lower},
            "n": {"regions": ["upper"], "properties": other},
        },
        "physics": names,
        "studies": {"main": {"steps": list(steps or (STATIONARY,))}},
        **more,
    }
    report = validate_text(json.dumps(model))
    return {problem.field: problem.message for problem in report.problems}


def refused(found: dict[str, str], field: str, message: str) -> None:
    """Check that a field is refused with a message, in whatever material it is given."""
    assert field in found, found
    assert message in found[field]


# ------------------------------------------------------------------------------- solid

SPACE_ONLY = "needs it constant here, or varying only in space"
YOUNG = "materials.m.properties.youngs_modulus"
DENSITY = "materials.m.properties.density"


@pytest.mark.parametrize(
    "value",
    [table("1 MPa", "2 MPa"), of("1[MPa]*temperature/300[K]"), of("1[MPa]*(1 + x/1[m])")],
)
def test_a_stiffness_that_follows_a_field(value: Block) -> None:
    both = {"heat": HEAT, "solid": SOLID}
    softens = {"youngs_modulus": value}
    apart = ({**STATIONARY, "physics": "heat"}, {**STATIONARY, "physics": "solid"})
    assert not problems(both, material=softens)
    assert not problems(both, *apart, material=softens)
    assert not problems(both, TRANSIENT, material=softens)
    assert not problems(both, material=softens, **EXPANSION)


SOFTENS = of("1[MPa]*temperature/300[K]")


def test_a_stiffness_of_the_time() -> None:
    found = problems(
        {"solid": SOLID}, TRANSIENT, material={"youngs_modulus": of("1[MPa]*(1 + t/1[s])")}
    )
    refused(found, YOUNG, "youngs_modulus reads the time; the stiffness may vary in space")


def test_a_stiffness_of_the_displacement() -> None:
    found = problems(
        {"solid": SOLID}, material={"youngs_modulus": of("1[MPa]*(1 + displacement_x/1[m])")}
    )
    assert YOUNG in found


def test_a_stiffness_of_a_state_variable() -> None:
    found = problems(
        {"solid": SOLID}, TRANSIENT, material={"youngs_modulus": of("1[MPa]*(2 - dose)")}, **DOSE
    )
    refused(found, YOUNG, "youngs_modulus reads dose; the stiffness may vary in space")


def test_a_stiffness_that_follows_a_field_with_inertia() -> None:
    both = {"heat": HEAT, "solid": {**SOLID, "dynamics": "dynamic"}}
    found = problems(both, TRANSIENT, material={"youngs_modulus": SOFTENS})
    refused(found, YOUNG, "is not solved with inertia yet; use dynamics: quasi_static")
    assert not problems(both, TRANSIENT, material={"youngs_modulus": of("1[MPa]*(1 + x/1[m])")})


def test_a_tabulated_poissons_ratio_that_reaches_one_half() -> None:
    both = {"heat": HEAT, "solid": SOLID}
    found = problems(both, material={"poissons_ratio": table("0.3", "0.5")})
    assert "materials.m.properties.poissons_ratio" in found
    assert not problems(both, material={"poissons_ratio": table("0.3", "0.49")})


@pytest.mark.parametrize("kind", ["solid_mechanics", "laminar_flow"])
def test_gravity_needs_a_density_everywhere_in_a_stationary_step(kind: str) -> None:
    keys = {"options": {"inertia": "false"}} if kind == "laminar_flow" else {}
    heavy = {"p": physics(kind, sources=({**GRAVITY, "regions": ["lower"]},), **keys)}
    found = problems(heavy, upper={"density": None})
    refused(found, "materials.n.properties.density", "lacks density (needed by gravity)")
    assert not problems(heavy)
    assert not problems({"p": physics(kind, **keys)}, upper={"density": None})


def test_a_density_that_follows_the_temperature() -> None:
    varying = {"density": table("1000 kg/m^3", "900 kg/m^3")}
    heavy = {"heat": HEAT, "solid": physics("solid_mechanics", sources=(GRAVITY,))}
    refused(problems(heavy, material=varying), DENSITY, SPACE_ONLY)
    both = {"heat": HEAT, "solid": SOLID}
    assert not problems(both, material=varying)  # nothing reads it there
    first = {**STATIONARY, "physics": ["heat"]}
    modes = {"type": "eigenfrequency", "modes": 2, "physics": ["solid"]}
    refused(problems(both, first, modes, material=varying), DENSITY, SPACE_ONLY)
    moving = {"heat": HEAT, "solid": {**SOLID, "dynamics": "dynamic"}}
    refused(problems(moving, TRANSIENT, material=varying), DENSITY, SPACE_ONLY)


def test_an_incompressible_solid_needs_the_mixed_formulation() -> None:
    field = "materials.n.properties.poissons_ratio"
    half = {"poissons_ratio": "0.5"}
    refused(problems({"solid": SOLID}, upper=half), field, "options: {formulation: mixed}")
    mixed = {"options": {"formulation": "mixed"}, "discretization": {"degree": 2}}
    assert not problems({"solid": {**SOLID, **mixed}}, upper=half)
    plate = physics("solid_mechanics_plane_stress")
    refused(problems({"solid": plate}, upper=half), field, "is not solved in plane stress yet")


def test_adaptive_mesh_with_a_nearly_incompressible_solid() -> None:
    mesh = {"max_size": "0.5 m", "adaptive": {"target_energy_error": 0.1}}
    nearly = {"poissons_ratio": "0.48"}
    found = problems({"solid": SOLID}, upper=nearly, mesh=mesh)
    refused(found, "materials.n.properties.poissons_ratio", "at most 0.45")
    assert not problems({"solid": SOLID}, mesh=mesh)
    assert not problems(
        {"solid": physics("solid_mechanics_plane_stress")}, upper=nearly, mesh=mesh
    )


def test_adaptive_mesh_with_several_physics() -> None:
    mesh = {"max_size": "0.5 m", "adaptive": {"target_energy_error": 0.1}}
    chain = {"electric": physics("electric_currents"), "heat": HEAT, "solid": SOLID}
    bound = {"electric": "electric", "heat": "heat"}
    joule = {"joule": {"type": "joule_heating", "physics": bound}}
    couplings = {"couplings": {**joule, **EXPANSION["couplings"]}}
    assert not problems(chain, mesh=mesh, **couplings)
    flow = {**chain, "flow": physics("laminar_flow")}
    found = problems(flow, mesh=mesh, **couplings)
    refused(found, "mesh.adaptive", "does not support the physics type laminar_flow")

    field = "materials.m.properties.poissons_ratio"
    softer = {"poissons_ratio": table("0.3", "0.4")}
    assert not problems(chain, mesh=mesh, material=softer, **couplings)
    near = {"poissons_ratio": table("0.3", "0.48")}
    refused(problems(chain, mesh=mesh, material=near, **couplings), field, "at most 0.45")
    follows = {"poissons_ratio": of("0.3*temperature/300[K]")}
    found = problems(chain, mesh=mesh, material=follows, **couplings)
    refused(found, field, "cannot be checked of an expression of temperature")
    assert not problems(chain, material=follows, **couplings)


def test_inertia_with_states_events_and_hyperelasticity_in_a_group() -> None:
    step = "studies.main.steps[0].physics"
    moving = {**SOLID, "dynamics": "dynamic"}
    found = problems({"solid": moving}, TRANSIENT, **DOSE)
    refused(found, step, "state variables (dose) are not available with inertia yet")
    assert not problems({"solid": SOLID}, TRANSIENT, **DOSE)
    rubber = {"options": {"material_model": "neo_hookean"}}
    group = {"heat": HEAT, "solid": {**moving, **rubber}}
    assert not problems(group, TRANSIENT, **EXPANSION)
    assert not problems({"solid": {**moving, **rubber}}, TRANSIENT)
    assert not problems({"heat": HEAT, "solid": moving}, TRANSIENT, **EXPANSION)
    assert not problems({"heat": HEAT, "solid": {**SOLID, **rubber}}, TRANSIENT, **EXPANSION)


def test_events_with_inertia_or_in_a_group() -> None:
    def sampled(label: str, value: str, unit: str) -> Block:
        event = {
            "physics": label,
            "at": {"times": ["1 s"]},
            "set": "peak",
            "value": value,
            "region": "lower",
            "aggregate": "max",
        }
        variable = {"unit": unit, "initial": f"0 {unit}"}
        return {"global_variables": {"peak": variable}, "events": {"sample": event}}

    step = "studies.main.steps[0].physics"
    moved = sampled("solid", "norm(displacement)", "m")
    moving = {**SOLID, "dynamics": "dynamic"}
    refused(problems({"solid": moving}, TRANSIENT, **moved), step, "with inertia yet")
    assert not problems({"solid": SOLID}, TRANSIENT, **moved)
    warm = sampled("heat", "temperature", "K")
    both = {"heat": HEAT, "solid": SOLID}
    found = problems(both, TRANSIENT, **warm, **EXPANSION)
    refused(found, step, "in a group of physics solved together yet")
    assert not problems(both, STATIONARY, **warm, **EXPANSION)  # no event happens there
    assert not problems(both, TRANSIENT, **warm)


def test_modes_about_a_stress_that_an_antiperiodic_constraint_reverses() -> None:
    def tied(**keys: Any) -> Block:
        sides = {"source": ["left"], "target": ["right"], "translation": ["1 m", "0 m"]}
        return {"constraints": {"cell": {"type": "periodic", **sides, **keys}}}

    pressed = physics(
        "solid_mechanics", {"type": "traction", "boundaries": "high", "traction_y": "-1 kPa"}
    )
    field = "studies.main.steps[1]"
    buckling = {"type": "buckling", "modes": 1}
    prestressed = {"type": "eigenfrequency", "modes": 1, "prestress": "previous"}
    for step in (buckling, prestressed):
        found = problems({"solid": pressed}, STATIONARY, step, **tied(antiperiodic=True))
        refused(found, field, "is not possible with the antiperiodic constraint cell")
        assert not problems({"solid": pressed}, STATIONARY, step, **tied())
    free = {"type": "eigenfrequency", "modes": 1}
    assert not problems({"solid": pressed}, free, **tied(antiperiodic=True))


# -------------------------------------------------------------------------------- flow


def test_a_flow_needs_its_density_in_space_only() -> None:
    both = {"heat": HEAT, "flow": physics("laminar_flow")}
    viscosity = "materials.m.properties.dynamic_viscosity"
    varying = {"dynamic_viscosity": table("1 Pa*s", "2 Pa*s")}
    assert not problems(both, material=varying)
    timed = {"dynamic_viscosity": of("1[Pa*s]*(1 + t/1[s])")}
    refused(problems(both, material=timed), viscosity, "may read the coordinates and the fields")
    assert not problems(both, material={"dynamic_viscosity": of("1[Pa*s]*(1 + x/1[m])")})
    lighter = {"density": table("1000 kg/m^3", "900 kg/m^3")}
    refused(problems(both, material=lighter), DENSITY, SPACE_ONLY)
    slow = {"heat": HEAT, "flow": physics("laminar_flow", options={"inertia": "false"})}
    assert not problems(slow, material=lighter)
    fluid = {"flow": both["flow"]}
    refused(problems(fluid, material={"density": None}), DENSITY, "needed by inertia: true")


# -------------------------------------------------------------------------------- heat


def test_advection_needs_a_heat_capacity_that_does_not_follow_the_solution() -> None:
    carried = {"heat": physics("heat_transfer", sources=(VELOCITY,))}
    refused(problems(carried, material={"density": None}), DENSITY, "needed by advection")
    follows = {"density": table("1000 kg/m^3", "900 kg/m^3")}
    refused(problems(carried, material=follows), DENSITY, "advection needs density that does not")
    conductivity = {"thermal_conductivity": of("1[W/(m*K)]*temperature/300[K]")}
    field = "materials.m.properties.thermal_conductivity"
    refused(problems(carried, material=conductivity), field, "use a table")
    for velocity, step, taken in (
        ({**VELOCITY, "streamline_stabilization": 0}, STATIONARY, True),
        ({**VELOCITY, "streamline_stabilization": 0}, TRANSIENT, True),
        (TIMED, TRANSIENT, True),  # off by default
        (TIMED, STATIONARY, False),
        ({**VELOCITY, "streamline_stabilization": 0.5}, STATIONARY, False),
    ):
        given = {"heat": physics("heat_transfer", sources=(velocity,))}
        assert (not problems(given, step, material=conductivity)) is taken
    tabulated = {"thermal_conductivity": table("1 W/(m*K)", "2 W/(m*K)")}
    assert not problems(carried, material=tabulated)
    assert not problems({"heat": HEAT}, material=conductivity)
    assert not problems({"heat": HEAT}, material={"density": None})
    electric = {"electric": physics("electric_currents"), **carried}
    other = {"density": table("1000 kg/m^3", "900 kg/m^3", "electric_potential")}
    assert not problems(electric, material=other)


@pytest.mark.parametrize("kind", ["heat_transfer", "species_transport"])
def test_stabilisation_asked_for_with_a_velocity_that_depends_on_time(kind: str) -> None:
    asked = {**TIMED, "streamline_stabilization": 1}
    found = problems({"p": physics(kind, sources=(asked,))}, TRANSIENT)
    field = "physics.p.sources[0].streamline_stabilization"
    refused(found, field, "needs a velocity that does not depend on time")
    for source in (TIMED, {**asked, "streamline_stabilization": 0}):
        assert not problems({"p": physics(kind, sources=(source,))}, TRANSIENT)


def test_the_advection_of_a_species_is_one_and_in_the_space() -> None:
    double = {"s": physics("species_transport", sources=(VELOCITY, VELOCITY))}
    refused(problems(double), "physics.s.sources", "at most one advection source, got 2")
    across = {"s": physics("species_transport", sources=({**VELOCITY, "velocity_z": "1 m/s"},))}
    refused(problems(across), "physics.s.sources[0].velocity_z", "not a coordinate of the 2d")
    assert not problems({"s": physics("species_transport", sources=(VELOCITY,))})


def test_the_stored_heat_of_a_transient_step() -> None:
    heat = {"heat": HEAT}
    follows = {"density": of("1000[kg/m^3]*temperature/300[K]")}
    refused(problems(heat, TRANSIENT, material=follows), DENSITY, SPACE_ONLY)
    assert not problems(heat, STATIONARY, material=follows)
    varies = {"density": of("1000[kg/m^3]*(1 + x/1[m])")}
    assert not problems(heat, TRANSIENT, material=varies)
    warm = {"heat_capacity": table("1000 J/(kg*K)", "2000 J/(kg*K)")}
    assert not problems(heat, TRANSIENT, material=warm)
    found = problems(heat, TRANSIENT, material={**varies, **warm})
    refused(found, DENSITY, "the antiderivative of density, heat_capacity needs constants")
    both = {"electric": physics("electric_currents"), **heat}
    other = {"density": table("1000 kg/m^3", "900 kg/m^3", "electric_potential")}
    assert not problems(both, TRANSIENT, material=other)
    capacity = "materials.m.properties.heat_capacity"
    found = problems(both, TRANSIENT, material={**other, **warm})
    refused(found, capacity, "tabulated in different variables")


def test_what_surface_to_surface_radiation_does_not_take() -> None:
    lagged = {"discretization": {"surface_to_surface": {"irradiation": "lagged"}}}
    facing = {"heat": physics("heat_transfer", FACING)}
    late = {"heat": physics("heat_transfer", FACING, **lagged)}
    field = "physics.heat.discretization.surface_to_surface.irradiation"
    refused(problems(late, TRANSIENT), field, "not available in transient steps")
    assert not problems(late, STATIONARY)
    assert not problems(facing, TRANSIENT)
    curved = {"max_size": "0.5 m", "geometric_order": 2}
    assert not problems(facing, mesh=curved)
    adaptive = {"max_size": "0.5 m", "adaptive": {"target_energy_error": 0.1}}
    refused(problems(facing, mesh=adaptive), "mesh.adaptive", "does not support")
    assert not problems({"heat": HEAT}, mesh=adaptive)
    sides = {"source": ["left"], "target": ["right"], "translation": ["1 m", "0 m"]}
    tied = {"cell": {"type": "periodic", **sides}}
    found = problems(facing, constraints=tied)
    refused(found, "physics.heat.boundary_conditions[1].type", "periodic constraint cell")
    assert not problems({"heat": HEAT}, constraints=tied)


def modes_of(kind: str, *conditions: Block, sources: tuple[Block, ...] = ()) -> Block:
    """Return a physics for an eigenvalue step."""
    return {"p": physics(kind, *conditions, sources=sources)}


@pytest.mark.parametrize(
    ("solved", "material", "field"),
    [
        (modes_of("heat_transfer", {**FACING, "type": "radiation"}), {}, "boundary_conditions[1]"),
        (modes_of("heat_transfer", FACING), {}, "boundary_conditions[1]"),
        (
            modes_of(
                "heat_transfer",
                {
                    "type": "heat_flux",
                    "boundaries": "high",
                    "heat_flux": of("1[W/(m^2*K)]*(300[K] - temperature)"),
                },
            ),
            {},
            "boundary_conditions[1]",
        ),
        (
            modes_of("heat_transfer"),
            {"thermal_conductivity": table("1 W/(m*K)", "2 W/(m*K)")},
            "thermal_conductivity",
        ),
        (
            modes_of("heat_transfer"),
            {"heat_capacity": table("1000 J/(kg*K)", "2000 J/(kg*K)")},
            "heat_capacity",
        ),
        (
            modes_of("bioheat"),
            {"blood_perfusion_rate": table("0.001 1/s", "0.002 1/s")},
            "blood_perfusion_rate",
        ),
        (
            modes_of(
                "species_transport",
                sources=({"type": "power_law_reaction", "rate_constant": "1 1/s", "order": 2},),
            ),
            {},
            "sources[0]",
        ),
        (
            modes_of(
                "species_transport",
                sources=(
                    {"type": "species_source", "production_rate": of("1[1/s]*concentration")},
                ),
            ),
            {},
            "sources[0]",
        ),
    ],
)
def test_an_eigenvalue_step_needs_a_linear_problem(
    solved: Block, material: Block, field: str
) -> None:
    where = f"materials.m.properties.{field}" if material else f"physics.p.{field}"
    refused(problems(solved, MODES, material=material), where, "nonlinear")
    assert not problems(solved, TRANSIENT, material=material)
    assert not problems(modes_of(solved["p"]["type"]), MODES)


# ---------------------------------------------------------------------------- bioheat


def test_the_perfusion_and_the_metabolic_heat() -> None:
    perfusion = "materials.m.properties.blood_perfusion_rate"
    follows = {"blood_perfusion_rate": of("0.001[1/s]*temperature/300[K]")}
    refused(problems({"bio": BIO}, material=follows), perfusion, SPACE_ONLY)
    for value in (of("0.001[1/s]*(1 + x/1[m])"), table("0.001 1/s", "0.002 1/s")):
        assert not problems({"bio": BIO}, material={"blood_perfusion_rate": value})
    metabolic = "materials.m.properties.metabolic_heat"
    varies = {"metabolic_heat": of("1[W/m^3]*(1 + x/1[m])")}
    refused(problems({"bio": BIO}, material=varies), metabolic, "needs it constant")
    assert not problems({"bio": BIO}, material={"metabolic_heat": "1 W/m^3"})


def test_the_parameters_of_the_thermal_damage() -> None:
    hurt = {"bio": {**BIO, "options": {"thermal_damage": "arrhenius"}}}
    factor, energy = "damage_frequency_factor", "damage_activation_energy"
    field = f"materials.m.properties.{factor}"
    refused(problems(hurt, material={energy: None}), field, f"needs both {factor} and {energy}")
    varies = {factor: of("1e40[1/s]*(1 + x/1[m])")}
    refused(problems(hurt, material=varies), field, "thermal_damage needs it constant")
    none = {factor: None, energy: None}
    found = problems(hurt, material=none)
    refused(found, "physics.bio.options.thermal_damage", "no material of the physics gives")
    assert not problems(hurt, TRANSIENT, upper=none)  # no damage in one of the regions
    assert not problems({"bio": BIO}, material=none)


def test_a_perfusion_that_stops_needs_the_damage() -> None:
    stops = {"perfusion_damage": "stasis"}
    found = problems({"bio": {**BIO, "options": stops}})
    refused(found, "physics.bio.options.perfusion_damage", "needs the option thermal_damage")
    both = {**stops, "thermal_damage": "arrhenius"}
    assert not problems({"bio": {**BIO, "options": both}}, TRANSIENT)


def test_an_absorbed_power_needs_a_constant_density_where_it_applies() -> None:
    heated = {"bio": physics("bioheat", sources=(SAR,))}
    there = {"bio": physics("bioheat", sources=({**SAR, "regions": ["lower"]},))}
    field = "materials.n.properties.density"
    refused(problems(heated, upper={"density": None}), field, "needs the density")
    assert not problems(there, upper={"density": None})
    varies = {"density": of("1000[kg/m^3]*(1 + x/1[m])")}
    refused(problems(heated, upper=varies), field, "needs a constant density")
    assert not problems(there, upper=varies)


# ----------------------------------------------------------------- tables without ends


def test_a_property_table_that_refuses_extrapolation() -> None:
    message = "refuses extrapolation"
    conductivity = {"thermal_conductivity": table("1 W/(m*K)", "2 W/(m*K)", **ERROR)}
    field = "materials.m.properties.thermal_conductivity"
    refused(problems({"heat": HEAT}, material=conductivity), field, message)
    assert not problems(
        {"solid": SOLID, "heat": HEAT}, {**STATIONARY, "physics": ["solid"]}, material=conductivity
    )
    dense = {"density": table("1000 kg/m^3", "900 kg/m^3", **ERROR)}
    refused(problems({"heat": HEAT}, TRANSIENT, material=dense), DENSITY, message)
    assert not problems({"heat": HEAT}, STATIONARY, material=dense)  # no step reads it


def test_a_table_of_a_condition_that_refuses_extrapolation() -> None:
    def heated(variable: str, **more: str) -> Block:
        power = table("1 W/m^3", "2 W/m^3", variable, **more)
        source = {"type": "heat_source", "power_density": power}
        return {"heat": physics("heat_transfer", sources=(source,))}

    field = "physics.heat.sources[0].power_density"
    for variable in ("temperature", "x"):
        found = problems(heated(variable, **ERROR), TRANSIENT)
        refused(found, field, "cannot be checked before solving")
        assert not problems(heated(variable), TRANSIENT)
    assert not problems(heated("time", **ERROR), TRANSIENT)
    start = {"temperature": table("300 K", "310 K", "x", **ERROR)}
    found = problems({"heat": physics("heat_transfer", initial=start)}, TRANSIENT)
    refused(found, "physics.heat.initial.temperature", "cannot be checked before solving")


# --------------------------------------------------------------------------- couplings


ALPHA = "materials.n.properties.thermal_expansion_coefficient"


def expansion(value: Block, *steps: Block, **more: Any) -> dict[str, str]:
    """Problems of a heated solid whose upper region has a coefficient of expansion."""
    solved = {"heat": HEAT, "solid": SOLID, **more.pop("solved", {})}
    upper = {"thermal_expansion_coefficient": value}
    return problems(solved, *steps, upper=upper, **{**EXPANSION, **more})


@pytest.mark.parametrize(
    "value",
    [
        table("1e-5 1/K", "2e-5 1/K"),
        of("1e-5[1/K]*(1 + 1e-3[1/K]*(temperature - 293[K]))"),
        of("1e-5[1/K]*(1 + x/1[m])"),
        of("1e-5[1/K]*(1 + concentration/1[mol/m^3])"),
        of("1e-5[1/K]*(1 + norm(grad(temperature))/1[K/m])"),
    ],
    ids=["table", "temperature", "position", "other_physics", "gradient"],
)
def test_what_the_expansion_coefficient_may_read(value: Block) -> None:
    other = {"solved": {"moisture": physics("species_transport")}}
    assert not expansion(value, **other)
    assert not expansion(value, TRANSIENT, **other)


@pytest.mark.parametrize(
    ("factor", "said"),
    [
        ("t/1[s]", "reads the time; it may read the temperature, the coordinates and the"),
        ("norm(displacement)/1[m]", "reads displacement; it may read"),
        ("temperature/300[K] + dose", "reads dose; it may read"),
        ("velocity/1[m/s]", "is a vector, a number is needed"),
        ("concentration", "concentration"),  # nothing solves it
        ("temperature", "has the dimension of"),
    ],
)
def test_what_the_expansion_coefficient_may_not_read(factor: str, said: str) -> None:
    start = {"velocity_x": "0 m/s", "velocity_y": "0 m/s"}
    flow = {"solved": {"flow": physics("laminar_flow", initial=start)}}
    refused(expansion(of(f"1e-5[1/K]*({factor})"), TRANSIENT, **DOSE, **flow), ALPHA, said)


def test_the_expansion_coefficient_is_a_table_in_the_temperature_only() -> None:
    electric = {"solved": {"el": physics("electric_currents")}}
    volts = table("1e-5 1/K", "2e-5 1/K", "electric_potential")
    refused(expansion(volts, **electric), ALPHA, "is tabulated in electric_potential; the coup")


def test_the_expansion_coefficient_reads_no_component_of_the_displacement() -> None:
    found = expansion(of("1e-5[1/K]*displacement_x/1[m]"))
    refused(found, "couplings.stress", "reads displacement_x, which no other physics")


def test_an_expansion_coefficient_that_no_solve_reads() -> None:
    timed = of("1e-5[1/K]*(1 + t/1[s])")
    assert expansion(timed)
    assert not expansion(timed, couplings={})
    stress = {**EXPANSION["couplings"]["stress"], "regions": ["lower"]}
    assert not expansion(timed, couplings={"stress": stress})
    assert not expansion(timed, {**STATIONARY, "physics": ["heat"]})


@pytest.mark.parametrize("kind", ["electrical_contact", "thin_resistive_layer"])
def test_the_heat_of_a_contact_needs_the_temperature_on_both_sides(kind: str) -> None:
    contact: Block = {"type": kind, "boundaries": "joint", "contact_resistance": "1 ohm*m^2"}
    if kind == "thin_resistive_layer":
        del contact["contact_resistance"]
        contact |= {"thickness": "1 mm", "electrical_conductivity": "1 S/m"}
    joule = {"j": {"type": "joule_heating", "physics": {"electric": "el", "heat": "heat"}}}
    solved = {"el": physics("electric_currents", contact), "heat": HEAT}
    assert not problems(solved, couplings=joule)
    half = {**solved, "heat": {**HEAT, "regions": ["lower"]}}
    found = problems(half, couplings=joule)
    refused(found, "physics.el.boundary_conditions[1].boundaries", "does not apply in upper")
    assert not problems({**half, "el": physics("electric_currents")}, couplings=joule)


# ------------------------------------------------------------------------ vector fields


@pytest.mark.parametrize("operation", ["integral", "max"])
@pytest.mark.parametrize(
    ("value", "runs"),
    [
        ("displacement", False),
        ("2*displacement", False),
        ("max(displacement, 1[m])", False),
        ("if(displacement > 1[m], 1, 2)", False),
        ("norm(displacement)", True),
        ("displacement^2", True),
        ("inner(displacement, displacement)", True),
    ],
)
def test_a_region_integral_is_of_a_number(value: str, runs: bool, operation: str) -> None:
    output = {"region_integrals": {"q": {"expression": value, "operation": operation}}}
    found = problems({"solid": SOLID}, output=output)
    if runs:
        assert not found
    else:
        field = "output.region_integrals.q.expression"
        refused(found, field, "read a component (displacement_x, displacement_y) or")
    assert not problems({"solid": SOLID}, {"type": "eigenfrequency", "modes": 1}, output=output)


def test_a_vector_in_a_source_a_property_a_rate_and_an_event() -> None:
    def heated(text: str) -> Block:
        source = {"type": "heat_source", "power_density": of(text)}
        return {"solid": SOLID, "heat": physics("heat_transfer", sources=(source,))}

    field = "physics.heat.sources[0].power_density"
    found = problems(heated("1[W/m^4]*displacement"))
    refused(found, field, "read a component (displacement_x, displacement_y)")
    assert not problems(heated("1[W/m^4]*displacement_x"))
    assert not problems(heated("1[W/m^4]*norm(displacement)"))

    both = {"solid": SOLID, "heat": HEAT}
    softer = {"thermal_conductivity": of("1[W/(m^2*K)]*displacement")}
    refused(
        problems(both, material=softer), "materials.m.properties.thermal_conductivity", "a vector"
    )
    fine = {"thermal_conductivity": of("1[W/(m^2*K)]*(1[m] + norm(displacement))")}
    assert not problems(both, material=fine)

    def dose(rate: str) -> Block:
        return {"state_variables": {"dose": {**DOSE["state_variables"]["dose"], "rate": rate}}}

    slid = dose("1[1/(m*s)]*displacement")
    refused(problems({"solid": SOLID}, TRANSIENT, **slid), "state_variables.dose.rate", "vector")
    assert not problems({"solid": SOLID}, STATIONARY, **slid)  # a rate is of a transient step
    assert not problems({"solid": SOLID}, TRANSIENT, **dose("1[1/(m*s)]*norm(displacement)"))


def test_components_of_the_own_field_where_a_value_is_evaluated_with_the_solution() -> None:
    """An event, a rate and a region integral take them; a coordinate must be of the model."""

    def found(value: str) -> dict[str, str]:
        event = {"physics": "solid", "at": {"times": ["1 s"]}, "set": "peak", "value": value}
        event |= {"region": "lower", "aggregate": "max"}
        dose = {**DOSE["state_variables"]["dose"], "rate": f"({value})/1[m*s]"}
        return problems(
            {"solid": SOLID},
            TRANSIENT,
            global_variables={"peak": {"unit": "m", "initial": "0 m"}},
            events={"sample": event},
            state_variables={"dose": dose},
            output={"region_integrals": {"moved": {"expression": value}}},
        )

    fields = ("events.sample.value", "state_variables.dose.rate")
    fields += ("output.region_integrals.moved.expression",)
    for value in ("displacement_x", "1[m]*diff(displacement_y, x)", "norm(displacement)"):
        assert not found(value)
    for value in ("displacement_z", "displacement_r"):
        for field in fields:
            refused(found(value), field, "displacement_x, displacement_y")
    for field in fields:
        refused(found("displacement"), field, "read a component (displacement_x, displacement_y)")


@pytest.mark.parametrize("name", ["displacement_y", "displacement_r"])
def test_a_property_reads_the_components_of_other_physics_only(name: str) -> None:
    both = {"solid": SOLID, "heat": HEAT}
    slope = f"diff({name}, x)" if name == "displacement_y" else f"{name}/1[m]"
    follows = [of(f"1[W/(m*K)]*(1 + {name}/1[m])"), of(f"1[W/(m*K)]*(1 + norm({slope}))")]
    field = "materials.m.properties.thermal_conductivity"
    for value in follows:
        found = problems(both, material={"thermal_conductivity": value})
        if name == "displacement_y":
            assert not found
        else:
            refused(found, field, "unknown variable 'displacement_r'")

    field = "materials.m.properties.youngs_modulus"
    stated = "youngs_modulus reads displacement_y, a component of displacement, which the physics"
    points = {"table": {"displacement_y": ["0 m", "1 m"], "value": ["1 GPa", "2 GPa"]}}
    if name == "displacement_y":
        for given in (of("1[GPa]*(1 + displacement_y/1[m])"), points):
            found = problems(both, material={"youngs_modulus": given})
            refused(found, field, stated)
            refused(found, field, "may read the coordinates and the fields of other physics")


# ------------------------------------------------------------------------- eigenvalues


def advected(kind: str, velocity: Any, *more: Block) -> Block:
    """Return a homogeneous problem with a velocity along y."""
    carried = physics(kind, sources=({"type": "advection", "velocity_y": velocity}, *more))
    del carried["initial"]
    held = carried["boundary_conditions"][0]
    if kind == "species_transport":
        held["concentration"] = "0 mol/m^3"
    return {"p": carried}


@pytest.mark.parametrize("kind", ["heat_transfer", "bioheat", "species_transport"])
def test_the_modes_of_a_field_carried_by_a_flow(kind: str) -> None:
    """Any velocity constant in time is solved; one that depends on time has no modes."""
    for velocity in ("0 m/s", "1e-3 m/s", of("1e-3[m/s]*x/1[m]")):
        assert not problems(advected(kind, velocity), MODES)
    timed = {"p": physics(kind, sources=(TIMED,))}
    assert not problems(timed, TRANSIENT)
    where = "physics.p.sources[0].velocity_y"
    refused(problems(timed, TRANSIENT, MODES), where, "velocity constant in time")
    assert not problems(advected(kind, "1e-3 m/s"), STATIONARY)


def test_a_stationary_step_does_not_read_a_value_it_gives_after_the_solve() -> None:
    held = {
        "type": "immobile_exchange",
        "capacity": "1 mol/m^3",
        "capture_constant": "1 m^3/(mol*s)",
        "release_constant": "1 1/s",
    }

    def gives(text: str) -> Block:
        source = {"type": "species_source", "production_rate": of(text)}
        return {"s": physics("species_transport", sources=(held, source))}

    reads = gives("1[1/s]*concentration_immobile")
    refused(problems(reads), "physics.s.sources[1].production_rate", "only after the solve")
    assert not problems(reads, TRANSIENT)
    assert not problems(gives("0[1/s]*concentration_immobile"))
    assert not problems(gives("1e-3[1/s]*concentration"))

    source = {"type": "heat_source", "power_density": of("1[W/mol]*concentration_immobile")}
    warm = physics("heat_transfer", sources=(source,))
    both = {"s": physics("species_transport", sources=(held,)), "heat": warm}
    refused(problems(both), "physics.heat.sources[0].power_density", "only after the solve")
    one, other = ({**STATIONARY, "physics": [label]} for label in ("s", "heat"))
    assert not problems(both, one, other)


# ----------------------------------------------------------------------- electrostatics

PERMITTIVITY = "materials.m.properties.relative_permittivity"


def charged(*more: Block, **keys: Any) -> Block:
    """Return the field between two electrodes."""
    first = {"type": "electric_potential", "boundaries": "low", "electric_potential": "1 V"}
    last = {"type": "ground", "boundaries": "high"}
    return {"type": "electrostatics", "boundary_conditions": [first, last, *more], **keys}


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (of("1 + electric_potential/1[V]"), "responds nonlinearly to the field"),
        (table("1", "2", "electric_potential"), "responds nonlinearly to the field"),
        (of("if(x < 0.5[m], 1, 2)"), "may jump inside a region"),
        (of("1 + x/1[m]"), None),
        (of("if(t < 1[s], 1, 2)"), None),
    ],
)
def test_the_permittivity_of_a_force(value: Block, message: str | None) -> None:
    material = {"relative_permittivity": value}
    asked: list[Block] = [{"options": {"maxwell_force": "conductors"}}]
    asked.append({"bodies": {"b": ["lower"]}})
    for keys in asked:
        found = problems({"es": charged(**keys)}, material=material)
        if message is None:
            assert not found
        else:
            refused(found, PERMITTIVITY, message)
    assert not problems({"es": charged()}, material=material)


def test_a_terminal_goes_on_the_surface_of_a_conductor() -> None:
    inner = {
        "type": "electric_potential",
        "boundaries": "joint",
        "electric_potential": "0 V",
        "terminal": "a",
    }
    dielectric = {"relative_permittivity": "2"}
    found = problems({"es": charged(inner)}, material=dielectric)
    field = "physics.es.boundary_conditions[2].boundaries"
    refused(found, field, "terminal a on joint: it goes on outer boundaries")
    held = charged()["boundary_conditions"][0]
    left_out = {
        "type": "electrostatics",
        "regions": ["lower"],
        "boundary_conditions": [held, inner],
    }
    assert not problems({"es": left_out}, material=dielectric)
    plain = {k: v for k, v in inner.items() if k != "terminal"}
    assert not problems({"es": charged(plain)}, material=dielectric)
