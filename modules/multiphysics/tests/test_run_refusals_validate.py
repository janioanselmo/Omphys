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
    """Taken when linear; the rubber is refused wherever a coupling writes into it."""
    report = _validate(tmp_path, HEAT + _solid(MIXED), *steps, extra=EXPANSION)
    assert report.ok, report.problems
    [problem] = _validate(tmp_path, HEAT + _solid(RUBBER), *steps, extra=EXPANSION).problems
    assert "with a mixed formulation is not solved coupled to other physics yet" in problem.message
    assert problem.location == ("physics", "solid", "options", "material_model")


def test_a_mixed_solid_in_a_monolithic_group(tmp_path: Path) -> None:
    heat = HEAT.rstrip("\n") + (
        "\n    sources: [{type: heat_source, regions: body, power_density: "
        '{expression: "displacement_x*1[W/m^4]"}}]\n'
    )
    step = "{{type: stationary, coupling_strategy: {}}}"
    text = heat + _solid(MIXED)
    report = _validate(tmp_path, text, step.format("segregated"), extra=EXPANSION)
    assert report.ok, report.problems
    [problem] = _validate(tmp_path, text, step.format("monolithic"), extra=EXPANSION).problems
    message = (
        "physics solid: a mixed formulation (formulation: mixed) is not solved in a monolithic "
        "group yet (ADR 0037); use coupling_strategy: segregated (ADR 0018)"
    )
    assert problem.message == f"study main, step 1: {message}"
    groups = [("heat", "solid")]
    assert (
        report.model.mixed_group_refusal("solid", groups, CouplingStrategy.MONOLITHIC) == message
    )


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
