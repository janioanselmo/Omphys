"""What only the run refused of modes, mixed solids and co-simulation, now by the validation.

Each rule is said once, by the model, and asked by the solver too. None of these tests needs
the solver package.
"""

from __future__ import annotations

from copy import copy
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.domain.study import CouplingStrategy
from omphys.infrastructure.fenicsx.backend import _refuse_mixed
from omphys.interfaces.api import validate

MODEL = """\
schema_version: 1
name: refused
geometry:
  space: 2d
  regions: [body, frame]
  boundaries: [left, right]
materials:
  m:
    regions: [body, frame]
    properties:
      density: 1000 kg/m^3
      thermal_conductivity: 1 W/(m*K)
      heat_capacity: 1000 J/(kg*K)
      electrical_conductivity: 1 S/m
      diffusivity: 1e-9 m^2/s
      youngs_modulus: 1 MPa
      poissons_ratio: 0.3
      thermal_expansion_coefficient: 1e-5 1/K
physics:
"""
HEAT = """\
  heat:
    type: heat_transfer
    initial: {temperature: 300 K}
    boundary_conditions: [{type: temperature, boundaries: left, temperature: 300 K}]
"""
ELECTRIC = """\
  electric:
    type: electric_currents
    boundary_conditions: [{type: ground, boundaries: left}]
"""
SPECIES = """\
  salt:
    type: species_transport
    initial: {concentration: 0 mol/m^3}
    boundary_conditions: [{type: concentration, boundaries: left, concentration: 1 mol/m^3}]
"""
SOLID = """\
  solid:
    type: solid_mechanics
    options: {OPTIONS}
    discretization: {degree: 2}
    boundary_conditions: [{type: fixed, boundaries: left}]
"""
MIXED = "formulation: mixed"
RUBBER = "material_model: incompressible_neo_hookean, formulation: mixed"
EXPANSION = """\
couplings:
  expansion:
    type: thermal_expansion
    physics: {heat: heat, solid: solid}
    reference_temperature: 300 K
"""
PERIODIC = """\
constraints:
  sides: {type: periodic, source: left, target: right, translation: [1 m, 0 m], physics: [solid]}
"""
SPAN = "{type: transient, span: {end: 2 s, step: 1 s}}"
BUCKLING = ("{type: stationary}", "{type: buckling}")


def _shared(**sides: str) -> str:
    """Return a co-simulation with an interface on a boundary for each physics."""
    interfaces = "".join(
        f"    skin_{label}:\n      physics: {label}\n      boundaries: [{boundary}]\n"
        f"      mesh: Mesh-{label}\n      read: {{Outside: {{name: q_{label}, unit: Pa}}}}\n"
        for label, boundary in sides.items()
    )
    return (
        "co_simulation:\n  type: precice\n  study: main\n  participant: Body\n"
        f"  configuration: precice-config.xml\n  interfaces:\n{interfaces}"
    )


def _validate(folder: Path, physics: str, *steps: str, extra: str = "", model: str = MODEL) -> Any:
    path = folder / "model.yaml"
    studies = "studies:\n  main:\n    steps:\n" + "".join(f"      - {s}\n" for s in steps)
    path.write_text(model + physics + extra + studies, encoding="utf-8")
    return validate(path)


def _solid(options: str) -> str:
    return SOLID.replace("OPTIONS", options)


# ------------------------------------------------------------------------------ buckling


@pytest.mark.parametrize(
    ("physics", "label", "kind"),
    [
        (HEAT, "heat", "heat_transfer"),
        (SPECIES, "salt", "species_transport"),
        (ELECTRIC, "electric", "electric_currents"),
    ],
)
def test_only_a_physics_with_a_geometric_stiffness_buckles(
    physics: str, label: str, kind: str, tmp_path: Path
) -> None:
    [problem] = _validate(tmp_path, physics, *BUCKLING).problems
    message = (
        f"physics {label}: a buckling step needs a geometric stiffness, which {kind} does not "
        "offer (ADR 0051); list in the step's physics only those that offer one"
    )
    assert problem.message == f"study main, step 2: {message}"
    assert problem.location == ("studies", "main", "steps", 1)
    model = _validate(tmp_path, physics, "{type: stationary}").model
    assert model.physics_setup(label).buckling_refusal() == message


@pytest.mark.parametrize("options", ["", "material_model: neo_hookean", MIXED, RUBBER])
def test_a_solid_buckles_next_to_another_physics(options: str, tmp_path: Path) -> None:
    steps = ("{type: stationary}", "{type: buckling, physics: [solid]}")
    report = _validate(tmp_path, HEAT + _solid(options), *steps)
    assert report.ok, report.problems


def test_buckling_of_the_mixed_neo_hookean(tmp_path: Path) -> None:
    """Its stiffness does not scale the modes; couplings and constraints stay refused."""
    scaled = "{type: buckling, normalization: stiffness}"
    [problem] = _validate(tmp_path, _solid(RUBBER), BUCKLING[0], scaled).problems
    assert "does not take normalization: stiffness" in problem.message
    assert problem.location == ("physics", "solid", "options", "material_model")
    assert _validate(tmp_path, _solid(MIXED), BUCKLING[0], scaled).ok

    steps = ("{type: stationary, physics: [solid]}", "{type: buckling, physics: [solid]}")
    heated = "{type: stationary, physics: [heat]}"
    report = _validate(tmp_path, HEAT + _solid(RUBBER), heated, *steps, extra=EXPANSION)
    assert any("solves each physics on its own" in p.message for p in report.problems), (
        report.problems
    )
    solid = _solid(RUBBER).replace("boundaries: left", "boundaries: top")
    report = _validate(tmp_path, solid, *BUCKLING, extra=PERIODIC)
    assert any("mixed formulation" in p.message for p in report.problems), report.problems


@pytest.mark.parametrize(
    ("diffusion", "refused"),
    [("1 W/(m*K)", True), ('{expression: "1[W/(m*K)]*(1 + u/1[K])"}', False)],
    ids=["linear", "nonlinear"],
)
def test_an_equation_buckles_only_if_it_reads_its_field(
    diffusion: str, refused: bool, tmp_path: Path
) -> None:
    pytest.importorskip("omphys_pde")
    physics = f"""\
  own:
    type: pde
    equation:
      form: coefficient
      field: u
      unit: K
      source_unit: W/m^3
      coefficients: {{diffusion: {diffusion}}}
    boundary_conditions: [{{type: dirichlet, boundaries: left, u: 0 K}}]
"""
    problems = _validate(tmp_path, physics, *BUCKLING).problems
    assert [("no coefficient or condition reads u" in p.message) for p in problems] == (
        [True] if refused else []
    )


# ---------------------------------------------------------------- the mixed form of a solid


def _refused_by_the_run(folder: Path, where: str) -> str:
    model = _validate(folder, HEAT + _solid(MIXED), "{type: stationary}").model
    with pytest.raises(SimulationError) as error:
        _refuse_mixed(model, ["heat", "solid"], where)
    return str(error.value)


@pytest.mark.parametrize(
    "steps",
    [
        ("{type: stationary}",),
        ("{type: stationary, physics: [heat]}", "{type: stationary, physics: [solid]}"),
    ],
    ids=["together", "one_after_the_other"],
)
def test_a_mixed_solid_coupled_to_heat(steps: tuple[str, ...], tmp_path: Path) -> None:
    for options in (MIXED, RUBBER):
        report = _validate(tmp_path, HEAT + _solid(options), *steps, extra=EXPANSION)
        assert report.ok, report.problems


@pytest.mark.parametrize("extra", [EXPANSION, ""], ids=["coupled", "alone"])
def test_the_first_pressures_of_a_heated_mixed_solid_are_warned_of(
    extra: str, tmp_path: Path
) -> None:
    solid = _solid(MIXED).rstrip("\n") + "\n    dynamics: dynamic\n"
    step = "{type: transient, span: {end: 1 s, step: 0.1 s}}"
    report = _validate(tmp_path, HEAT + solid, step, extra=extra)
    assert report.ok, report.problems
    found = [w.message for w in report.warnings if "pressure of the first steps" in w.message]
    assert len(found) == bool(extra), found
    assert all("inertia and the coupling " in text for text in found)


def test_a_mixed_solid_in_a_monolithic_group(tmp_path: Path) -> None:
    """Taken with heat; each case still refused has its message and its segregated solve."""
    read = 'power_density: {expression: "'
    source = f"\n    sources: [{{type: heat_source, regions: body, {read}displacement_x*1[W/m^4]"
    heat = HEAT.rstrip("\n") + source + '"}}]\n'
    flow = (
        "  flow:\n    type: laminar_flow\n    regions: [body]\n"
        "    boundary_conditions: [{type: wall, boundaries: left}]\n"
        "    sources: [{type: body_force, regions: body, force_density_x: "
        '{expression: "1[N/(m^3*K)]*(temperature - 300[K])"}}]\n'
    )
    stirred = heat.replace(read, read + "1[J/m^4]*velocity_x + ") + flow
    moving = _solid(MIXED).rstrip("\n") + "\n    dynamics: dynamic\n"
    viscous = MODEL.replace("properties:\n", "properties:\n      dynamic_viscosity: 1 Pa*s\n")
    span = "transient, span: {end: 1 s, step: 0.1 s}"

    def report(text: str, kind: str, strategy: str = "monolithic") -> Any:
        step = f"{{type: {kind}, coupling_strategy: {strategy}}}"
        return _validate(tmp_path, text, step, extra=EXPANSION, model=viscous)

    for text, kind in ((heat + _solid(MIXED), "stationary"), (heat + _solid(RUBBER), span)):
        assert report(text, kind).ok, report(text, kind).problems

    segregated = "use coupling_strategy: segregated (ADR 0018)"
    solver = "stationary, solver: {{linear_solver: {}}}"
    refused = [
        (heat + _solid(MIXED), solver.format(name), f" with linear_solver: {name}", "")
        for name in ("iterative", "fieldsplit")
    ]
    fields = " with a physics of several fields (flow)"
    refused += [
        (heat + moving, span, " with inertia", segregated),
        (stirred + _solid(MIXED), "stationary", fields, segregated),
    ]
    for text, kind, where, advice in refused:
        [problem] = report(text, kind).problems
        message = (
            "physics solid: a mixed formulation (formulation: mixed) is not solved in a "
            f"monolithic group{where} yet (ADR 0037); {advice or 'use linear_solver: direct'}"
        )
        assert problem.message == f"study main, step 1: {message}"
        if advice:  # what is advised is taken, and the solver asks the same rule
            other = report(text, kind, "segregated")
            assert other.ok, other.problems
            [step] = other.model.studies[0].steps
            groups = [tuple(str(p.label) for p in other.model.physics)]
            rule = other.model.mixed_group_refusal
            assert rule("solid", step, groups, CouplingStrategy.MONOLITHIC) == message
            assert rule("solid", step, groups, CouplingStrategy.SEGREGATED) is None


def test_a_mixed_solid_with_a_periodic_constraint(tmp_path: Path) -> None:
    solid = _solid(MIXED).replace("boundaries: left", "boundaries: top")
    geometry = MODEL.replace("[left, right]", "[left, right, top]")
    path = tmp_path / "model.yaml"
    tail = PERIODIC + "studies: {main: {steps: [{type: stationary}]}}\n"
    path.write_text(geometry + solid + tail, encoding="utf-8")
    [problem] = validate(path).problems
    assert problem.message.startswith(
        "constraint sides: physics solid is solved with a mixed formulation, which a periodic "
        "constraint does not support yet"
    )
    path.write_text(geometry + solid.replace(MIXED, "") + tail, encoding="utf-8")
    report = validate(path)
    assert report.ok, report.problems


def test_a_mixed_solid_with_a_stiffness_proportional_damping(tmp_path: Path) -> None:
    step = "eigenfrequency, modes: 2, damped: true"
    both, mass = (
        _solid(MIXED).rstrip("\n") + f"\n    damping: {{rayleigh: {{mass: 1 1/s{more}}}}}\n"
        for more in (", stiffness: 1e-5 s", "")
    )
    [problem] = _validate(tmp_path, both, f"{{type: {step}}}").problems
    assert problem.message == (
        "study main, step 1: physics solid: damped: true does not take a stiffness-proportional "
        "damping in formulation mixed, as transient steps do not; give the mass-proportional "
        "one only (ADR 0051)"
    )
    report = _validate(tmp_path, mass, f"{{type: {step}}}")
    assert report.ok, report.problems


def test_a_periodic_solid_damped_about_a_prestress(tmp_path: Path) -> None:
    geometry = MODEL.replace("[left, right]", "[left, right, top]")
    solid = _solid("").replace("boundaries: left", "boundaries: top").rstrip("\n")
    damping = "\n    damping: {rayleigh: {mass: 1 1/s, stiffness: 1e-5 s}}\n"
    about = "{type: eigenfrequency, modes: 2, prestress: previous, damped: true}"

    def report(damping: str, step: str = about, tie: str = PERIODIC) -> Any:
        steps = ("{type: stationary}", step)
        return _validate(tmp_path, solid + damping, *steps, extra=tie, model=geometry)

    found = report(damping)
    [problem] = found.problems
    message = (
        "physics solid: damped: true with prestress: previous does not take a "
        "stiffness-proportional damping with the periodic constraint sides yet; give the "
        "mass-proportional one only, or leave out the prestress or the constraint (ADR 0051)"
    )
    assert problem.message == f"study main, step 2: {message}"
    assert problem.location == ("studies", "main", "steps", 1)
    for taken in (
        report(damping.replace("1e-5 s", "0 s")),
        report(damping, about.replace(", prestress: previous", "")),
        report(damping, about.replace(", damped: true", "")),
        report(damping, tie=""),
    ):
        assert taken.ok, taken.problems


def test_a_mixed_solid_in_a_co_simulation(tmp_path: Path) -> None:
    [problem] = _validate(tmp_path, _solid(MIXED), SPAN, extra=_shared(solid="right")).problems
    refusal = _refused_by_the_run(tmp_path, "in a co-simulation")
    assert problem.message == f"co-simulation interface skin_solid: {refusal}"
    assert problem.location == ("co_simulation", "interfaces", "skin_solid", "physics")
    plain = _validate(tmp_path, _solid(""), SPAN, extra=_shared(solid="right"))
    assert plain.ok, plain.problems


# --------------------------------------------------------------------------- co-simulation


def test_a_co_simulation_of_a_coupled_group(tmp_path: Path) -> None:
    physics = HEAT + _solid("")
    report = _validate(tmp_path, physics, SPAN, extra=EXPANSION + _shared(heat="right"))
    [problem] = report.problems
    assert problem.message == (
        "coupled physics heat, solid: co-simulation of a coupled group is not available yet "
        "(ADR 0053); the physics that exchanges data must be alone: no coupling into it, and "
        "no field read from or by another physics of the step"
    )
    assert problem.location == ("co_simulation", "interfaces", "skin_heat", "physics")
    apart = _validate(
        tmp_path,
        physics,
        SPAN[:-1] + ", physics: [heat]}",
        "{type: stationary, physics: [solid]}",
        extra=EXPANSION + _shared(heat="right"),
    )
    assert apart.ok, apart.problems


def test_a_co_simulation_of_several_physics(tmp_path: Path) -> None:
    physics = HEAT + _solid("")
    [problem] = _validate(
        tmp_path, physics, SPAN, extra=_shared(heat="right", solid="left")
    ).problems
    assert problem.message == (
        "co-simulation through interfaces of several physics (heat, solid) is not available yet "
        "(ADR 0053); keep the interfaces of one physics"
    )
    assert problem.location == ("co_simulation", "interfaces", "skin_solid", "physics")


# ----------------------------------------------------------- modes that read another mesh


def _reader(regions: str) -> str:
    return HEAT.replace("heat_transfer", f"heat_transfer\n    regions: {regions}") + (
        "    sources: [{type: heat_source, regions: [body], power_density: "
        '{expression: "1[W/(m^3*V)]*electric_potential"}}]\n'
    )


def test_modes_that_read_a_field_of_other_regions(tmp_path: Path) -> None:
    steps = ("{type: stationary, physics: [electric]}", "{type: eigenvalue, physics: [heat]}")
    [problem] = _validate(tmp_path, ELECTRIC + _reader("[body]"), *steps).problems
    message = (
        "physics heat: an eigenvalue step cannot read electric_potential of physics electric, "
        "solved on other regions, yet (through source heat_source: power_density); solve both "
        "on the same regions (ADR 0028, ADR 0025)"
    )
    assert problem.message == f"study main, step 2: {message}"
    assert problem.location == ("studies", "main", "steps", 1)
    [problem] = _validate(tmp_path, ELECTRIC + _reader("[body, frame]"), *steps).problems
    assert "it has nonlinear terms (heat_source that depends on a field)" in problem.message
    table = "{table: {electric_potential: [0 V, 1 V], value: [1 W/(m*K), 2 W/(m*K)]}}"
    linear = MODEL.replace("thermal_conductivity: 1 W/(m*K)", f"thermal_conductivity: {table}")
    everywhere = _validate(tmp_path, ELECTRIC + HEAT, *steps, model=linear)
    assert everywhere.ok, everywhere.problems
    solved = _validate(tmp_path, ELECTRIC + _reader("[body]"), steps[0])
    assert solved.ok, solved.problems  # the read is refused to modes only
    model = copy(solved.model)
    assert model.eigen_read_refusals("heat") == (message,)
    assert model.eigen_read_refusals("electric") == ()


# ------------------------------------------------------------- false load factors


@pytest.mark.parametrize(
    ("ratio", "options", "warned"),
    [
        ("0.3", "material_model: neo_hookean", False),
        ("0.33", "material_model: neo_hookean", True),
        ("0.49", "material_model: neo_hookean", True),
        ("0.39", "material_model: saint_venant_kirchhoff", False),
        ("0.40", "material_model: saint_venant_kirchhoff", True),
        ("0.49", "material_model: linear_elastic", False),
        ("0.49", RUBBER, False),
    ],
)
def test_a_warning_where_a_hyperelastic_model_gives_false_load_factors(
    ratio: str, options: str, warned: bool, tmp_path: Path
) -> None:
    model = MODEL.replace("poissons_ratio: 0.3", f"poissons_ratio: {ratio}")
    report = _validate(tmp_path, _solid(options), *BUCKLING, model=model)
    assert report.ok, report.problems
    found = [w for w in report.warnings if "false negative load factors" in w.message]
    assert len(found) == int(warned)
    if warned:
        assert "incompressible_neo_hookean" in found[0].message
        assert ("another material" in found[0].message) == ("saint" in options)
        assert found[0].location == ("materials", "m", "properties", "poissons_ratio")
    report = _validate(tmp_path, _solid(options), BUCKLING[0], model=model)
    assert not any("load factors" in w.message for w in report.warnings)


# ------------------------------------------------------------- convection of a pde in modes

CARRIED = """\
  own:
    type: pde
    equation:
      form: coefficient
      field: u
      unit: K
      source_unit: W/m^3
      coefficients:
        mass: 1 W*s^2/(m^3*K)
        diffusion: 1 W/(m*K)
        COEFFICIENTS
    boundary_conditions: [{type: dirichlet, boundaries: left, u: 0 K}]
"""
BETA = "convection: [1 W/(m^2*K), 0 W/(m^2*K)]"
SPEED = '{expression: "1[W/(m^3*K)]*x"}'
FREQUENCY = "{type: eigenfrequency, modes: 2}"


@pytest.mark.parametrize(
    ("coefficients", "key"),
    [
        (BETA, "convection"),
        ("conservative_" + BETA, "conservative_convection"),
        (f"convection: [{SPEED}, 0 W/(m^2*K)]", "convection"),
        (f"{BETA}\n        conservative_{BETA.replace('[1', '[2')}", "convection"),
        (f"{BETA}\n        conservative_{BETA}", None),  # they cancel
        ("convection: [0 W/(m^2*K), 0 W/(m^2*K)]", None),
        (f"convection: [{SPEED}, 0 W/(m^2*K)]\n        conservative_{BETA}", None),  # the run
    ],
)
def test_convection_in_an_eigenfrequency_step(
    coefficients: str, key: str | None, tmp_path: Path
) -> None:
    pytest.importorskip("omphys_pde")
    physics = CARRIED.replace("COEFFICIENTS", coefficients)
    report = _validate(tmp_path, physics, FREQUENCY)
    if key is None:
        assert report.ok, report.problems
        return
    [problem] = report.problems
    assert "needs a symmetric operator" in problem.message
    assert problem.location == ("physics", "own", "equation", "coefficients", key)
    report = _validate(tmp_path, physics, "{type: stationary}")
    assert report.ok, report.problems


def test_convection_given_by_region_in_an_eigenfrequency_step(tmp_path: Path) -> None:
    pytest.importorskip("omphys_pde")
    entry = f"[{{regions: [frame], coefficients: {{{BETA}}}}}]"
    physics = CARRIED.replace("        COEFFICIENTS\n", f"      by_region: {entry}\n")
    [problem] = _validate(tmp_path, physics, FREQUENCY).problems
    where = ("physics", "own", "equation", "by_region", 0, "coefficients", "convection")
    assert problem.location == where


# ------------------------------------------------- an immobile concentration read by others

HELD = """\
  salt:
    type: species_transport
    initial: {concentration: 0 mol/m^3}
    boundary_conditions: [{type: concentration, boundaries: left, concentration: 1 mol/m^3}]
    sources:
      - type: immobile_exchange
        capacity: 1 mol/m^3
        capture_constant: 1 m^3/(mol*s)
        release_constant: 1 1/s
"""
WARMED = """\
  heat:
    type: heat_transfer
    regions: [body]
    initial: {temperature: 300 K}
    boundary_conditions: [{type: temperature, boundaries: left, temperature: 300 K}]
    sources:
      - {type: heat_source, power_density: {expression: "1[W/mol]*concentration_immobile"}}
"""
READER = """\
  own:
    type: pde
    regions: [body]
    equation:
      form: coefficient
      field: u
      unit: K
      source_unit: W/m^3
      coefficients:
        damping: 1 J/(m^3*K)
        diffusion: 1 W/(m*K)
        source: {expression: "1[W/mol]*concentration_immobile"}
    initial: {u: 0 K}
    boundary_conditions: [{type: dirichlet, boundaries: left, u: 0 K}]
"""
MARCH = "{type: transient, span: {end: 1 s, step: 1 s}PHYSICS}"
SOURCE = {
    "heat": ("physics", "heat", "sources", 0, "power_density"),
    "own": ("physics", "own", "equation", "coefficients", "source"),
}


@pytest.mark.parametrize(("physics", "label"), [(WARMED, "heat"), (READER, "own")])
def test_an_immobile_concentration_read_on_other_regions(
    physics: str, label: str, tmp_path: Path
) -> None:
    pytest.importorskip("omphys_pde")
    together = MARCH.replace("PHYSICS", "")
    [problem] = _validate(tmp_path, HELD + physics, together).problems
    assert "concentration_immobile, a state variable of physics salt" in problem.message
    assert problem.location == SOURCE[label]
    apart = [MARCH.replace("PHYSICS", f", physics: [{p}]") for p in ("salt", label)]
    report = _validate(tmp_path, HELD + physics, *apart)
    assert report.ok, report.problems
    whole = physics.replace("    regions: [body]\n", "")
    report = _validate(tmp_path, HELD + whole, together)
    assert report.ok, report.problems
    part = HELD.replace("    initial", "    regions: [body]\n    initial")
    [outside] = _validate(tmp_path, part + whole, together).problems  # said once
    assert "in frame, but concentration_immobile is solved by" in outside.message
    model = _validate(tmp_path, HELD + physics, *apart).model  # what the solver asks
    [(message, where)] = model.state_reads_across_meshes(
        model.studies[0].steps[0], ["salt", label]
    )
    assert problem.message == f"study main, step 1: {message}"
    assert where == problem.location


def test_a_stationary_equation_that_reads_an_immobile_concentration(tmp_path: Path) -> None:
    pytest.importorskip("omphys_pde")
    whole = READER.replace("    regions: [body]\n", "")
    [problem] = _validate(tmp_path, HELD + whole, "{type: stationary}").problems
    assert "only after the solve" in problem.message
    assert problem.location == SOURCE["own"]
    apart = ("{type: stationary, physics: [salt]}", "{type: stationary, physics: [own]}")
    report = _validate(tmp_path, HELD + whole, *apart)
    assert report.ok, report.problems
