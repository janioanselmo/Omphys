"""How heat and species read the velocity of a flow, up to the solve order (ADR 0063)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from omphys.domain.expressions import Expression
from omphys.domain.model import SimulationModel
from omphys.domain.physics import (
    FieldRank,
    FieldVariable,
    components_read,
    vector_components,
)
from omphys.domain.shared import Identifier, InvariantViolationError
from omphys.domain.study import CouplingStrategy, TimeScheme
from omphys.infrastructure.fenicsx.backend import _in_solve_order
from omphys.infrastructure.fenicsx.components import velocity_read, with_components
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.interfaces.api import validate
from omphys_flow.domain import LAMINAR_FLOW

MODEL = """\
schema_version: 1
name: carried
geometry:
  space: {space}
  regions: [fluid]
  boundaries: [inlet, outlet, walls]
  source:
    primitive: rectangle
    size: [4 cm, 1 cm]
    sides: {{inlet: xmin, outlet: xmax, walls: [ymin, ymax]}}
materials:
  water:
    regions: fluid
    properties:
      density: 1000 kg/m^3
      dynamic_viscosity: {viscosity}
      thermal_conductivity: 0.6 W/(m*K)
      heat_capacity: 4180 J/(kg*K)
      diffusivity: 1e-9 m^2/s
physics:
  heat:
    type: heat_transfer
    initial: {{temperature: 300 K}}
    sources: [{{type: advection, {heat}}}]
    boundary_conditions: [{{type: temperature, boundaries: inlet, temperature: 300 K}}]
  species:
    type: species_transport
    initial: {{concentration: 0 mol/m^3}}
    sources: [{{type: advection, {species}}}]
    boundary_conditions: [{{type: outflow, boundaries: outlet}}]
  flow:
    type: laminar_flow
    initial: {{velocity: 0 m/s}}
    boundary_conditions:
      - {{type: outlet, boundaries: outlet}}
      - {{type: wall, boundaries: walls}}
studies:
  main: {{steps: [{step}]}}
"""
WHOLE = "velocity_x: {expression: velocity_x}, velocity_y: {expression: velocity_y}"
TRANSIENT = "{type: transient, span: {end: 2 s, step: 1 s}}"


def _validate(tmp_path: Path, **changes: str) -> Any:
    values = {
        "space": "2d",
        "viscosity": "1 mPa*s",
        "heat": WHOLE,
        "species": WHOLE,
        "step": "{type: stationary}",
        **changes,
    }
    path = tmp_path / "model.yaml"
    path.write_text(MODEL.format(**values), encoding="utf-8")
    return validate(path)


def _order(model: SimulationModel) -> list[list[tuple[str, ...]]]:
    [study] = model.studies
    [step] = study.steps
    return _in_solve_order(model, step, model.solve_plan(study, step))


def test_a_stationary_step_solves_the_flow_first_and_on_its_own(tmp_path: Path) -> None:
    report = _validate(tmp_path)
    assert report.ok, report.problems
    assert not report.warnings
    order = _order(report.model)
    assert order[0] == [("flow",)]
    assert sorted(order[1:]) == [[("heat",)], [("species",)]]
    needs = {str(n.field) for n in report.model.field_needs()}
    assert needs == {"velocity_x", "velocity_y"}
    assert report.model.solvers_of("velocity_x") == (Identifier("flow"),)
    assert report.model.solvers_of("velocity_z") == ()


VISCOSITY = "{table: {temperature: [280 K, 360 K], value: [1.4 mPa*s, 0.3 mPa*s]}}"
CONSTANT = "velocity_x: 1 mm/s"


MONOLITHIC = (
    "physics flow: heat reads pressure (source heat_source: power_density), in the same coupled "
    "group, and the monolithic strategy does not take that, because the equations may give that "
    "field up to a constant; use coupling_strategy: segregated (ADR 0018, ADR 0033)"
)


def _refused(report: Any, message: str) -> None:
    """Check the only problem: at the step, with its line."""
    [problem] = report.problems
    assert problem.message == f"study main, step 1: {message}"
    assert problem.location[:4] == ("studies", "main", "steps", 0)
    assert problem.line == len(MODEL.splitlines())  # where the steps are


SCHEMED = "{{type: transient, scheme: {}, span: {{end: 2 s, step: 1 s}}}}"


@pytest.mark.parametrize("scheme", ["backward_euler", "bdf2"])
@pytest.mark.parametrize("both_ways", [False, True])
def test_a_transient_step_solves_the_flow_with_its_readers(
    both_ways: bool, scheme: str, tmp_path: Path
) -> None:
    changes = {"viscosity": VISCOSITY} if both_ways else {}
    report = _validate(tmp_path, step=SCHEMED.format(scheme), **changes)
    assert report.ok, report.problems
    [groups] = _order(report.model)  # one march: the readers follow the flow at every instant
    first = ["flow", "heat"] if both_ways else ["flow"]
    assert sorted(groups[0]) == first
    assert sorted(label for group in groups for label in group) == ["flow", "heat", "species"]


def test_the_scheme_must_suit_every_physics_of_the_group(tmp_path: Path) -> None:
    """One order for all: none averages the pressure, and bdf2 is for the flow's group."""
    _refused(
        _validate(tmp_path, step=SCHEMED.format("crank_nicolson")),
        "physics flow: scheme crank_nicolson is not available for a physics with several fields, "
        "as it makes a field without a time derivative oscillate; choose backward_euler or bdf2 "
        "(ADR 0033)",
    )
    _refused(
        _validate(tmp_path, step=SCHEMED.format("bdf2"), species=CONSTANT),
        "scheme bdf2 is not available for physics species yet, only for a flow and the physics "
        "solved together with it (ADR 0033): choose backward_euler or crank_nicolson",
    )


DOSE = """\
state_variables:
  dose: {{physics: heat, unit: "1", initial: 0, KIND}}
"""


@pytest.mark.parametrize(
    ("scheme", "more", "kind", "message"),
    [
        ("backward_euler", "", 'rate: "1/1[s]"', None),
        ("backward_euler", "", 'rate: "(temperature/1[K] - 300)/1[s]", coupling: implicit', None),
        ("backward_euler", ", adaptive: {}", 'rate: "1/1[s]", coupling: implicit', None),
        ("backward_euler", "", 'rate: "norm(velocity)/1[m]", coupling: implicit', None),
        ("backward_euler", "", 'rate: "pressure/1[Pa*s]"', None),
        (
            "backward_euler",
            "",
            'rate: "pressure/1[Pa*s]", coupling: implicit',
            "physics heat: the state variable dose with coupling: implicit reads pressure, solved "
            "with it by flow, which is not available yet; write its rate without it, or use "
            "coupling: explicit (ADR 0033, ADR 0042)",
        ),
        (
            "backward_euler",
            "",
            'maximum: "temperature/1[K]"',
            "physics heat: state variables that keep a maximum (dose) are not available solved "
            "together with flow, a physics with several fields (velocity, pressure) yet; solve "
            "heat in another step (ADR 0033, ADR 0068)",
        ),
        (
            "bdf2",
            "",
            'rate: "1/1[s]"',
            "physics heat: state variables (dose) are not advanced by scheme bdf2 yet; choose "
            "backward_euler (ADR 0033, ADR 0042)",
        ),
        (
            "bdf2",
            "",
            'rate: "1/1[s]", coupling: implicit',
            "physics heat: state variables (dose) are not advanced by scheme bdf2 yet; choose "
            "backward_euler (ADR 0033, ADR 0042)",
        ),
        ("backward_euler", ", adaptive: {}", None, None),
        (
            "bdf2",
            ", adaptive: {}",
            None,
            "physics flow: adaptive steps with scheme bdf2 are not available in a group of "
            "physics solved together yet; use a fixed step, or scheme backward_euler (ADR 0033)",
        ),
    ],
)
def test_what_a_transient_group_does_not_advance(
    scheme: str, more: str, kind: str | None, message: str | None, tmp_path: Path
) -> None:
    text = MODEL + (DOSE.replace("KIND", kind) if kind else "")
    values = {"space": "2d", "viscosity": VISCOSITY, "heat": WHOLE, "species": WHOLE}
    path = tmp_path / "advanced.yaml"
    step = SCHEMED.format(scheme)[:-1] + more + "}"
    path.write_text(text.format(step=step, **values), encoding="utf-8")
    report = validate(path)
    if message is None:
        assert report.ok, report.problems
        return
    [problem] = report.problems
    assert problem.message == f"study main, step 1: {message}"
    assert problem.location[:4] == ("studies", "main", "steps", 0)
    if scheme == "bdf2":  # the rule the solver calls, on a model that is valid otherwise
        path.write_text(
            text.format(step=step.replace("bdf2", "backward_euler"), **values), encoding="utf-8"
        )
        model = validate(path).model
        assert model is not None
        given = replace(model.studies[0].steps[0], scheme=TimeScheme.BDF2)
        assert model.shared_step_refusals(given, ["flow", "heat"]) == (message,)


SITES = """{{type: immobile_exchange, capacity: 1 mol/m^3, release_constant: RELEASE,
      capture_constant: 1 m^3/(mol*s)}}"""


@pytest.mark.parametrize(
    ("scheme", "release", "message"),
    [
        ("backward_euler", "1 1/s", None),
        (
            "backward_euler",
            '{{expression: "pressure/1[Pa*s]"}}',
            "physics species: the state variable concentration_immobile with coupling: implicit "
            "reads pressure, solved with it by flow, which is not available yet; write its rate "
            "without it (ADR 0033, ADR 0042)",
        ),
        (
            "bdf2",
            "1 1/s",
            "physics species: state variables (concentration_immobile) are not advanced by scheme "
            "bdf2 yet; choose backward_euler (ADR 0033, ADR 0042)",
        ),
    ],
)
def test_the_sites_that_hold_a_carried_species(
    scheme: str, release: str, message: str | None, tmp_path: Path
) -> None:
    """The variable of ``immobile_exchange`` is always implicit: no advice to make it explicit."""
    carried = "sources: [{{type: advection, {species}}}"
    text = MODEL.replace(carried, f"{carried}, {SITES.replace('RELEASE', release)}")
    values = {"space": "2d", "viscosity": VISCOSITY, "heat": WHOLE, "species": WHOLE}
    path = tmp_path / "held.yaml"
    path.write_text(text.format(step=SCHEMED.format(scheme), **values), encoding="utf-8")
    report = validate(path)
    if message is None:
        assert report.ok, report.problems
    else:
        assert [p.message for p in report.problems] == [f"study main, step 1: {message}"]


def test_an_implicit_variable_of_a_physics_that_stores_nothing(tmp_path: Path) -> None:
    """It is iterated around the step, which a group with a flow does not take."""
    current = """\
  current:
    type: electric_currents
    boundary_conditions:
      - {{type: electric_potential, boundaries: inlet, electric_potential: 1 V}}
      - {{type: electric_potential, boundaries: outlet, electric_potential: 0 V}}
"""
    dose = DOSE.replace("KIND", 'rate: "electric_potential/1[V*s]", coupling: implicit')
    dose = dose.replace("physics: heat", "physics: current")
    text = MODEL.replace("  flow:\n", current + "  flow:\n") + dose
    table = "{{table: {{temperature: [280 K, 360 K], value: [1 S/m, 2 S/m]}}}}"
    text = text.replace(
        "      diffusivity", f"      electrical_conductivity: {table}\n      diffusivity"
    )
    text = text.replace(
        "sources: [{{type: advection, {heat}}}", "sources: [{{type: advection, {heat}}}, HEAT"
    )
    text = text.replace(
        "HEAT", '{{type: heat_source, power_density: {{expression: "1[W/m^3]*dose"}}}}'
    )
    values = {"space": "2d", "viscosity": VISCOSITY, "heat": WHOLE, "species": WHOLE}
    path = tmp_path / "current.yaml"
    path.write_text(text.format(step=TRANSIENT, **values), encoding="utf-8")
    assert [p.message for p in validate(path).problems] == [
        "study main, step 1: physics current: the state variable dose with coupling: implicit, on "
        "a physics without a time derivative, is not available solved together with flow, a "
        "physics with several fields (velocity, pressure) yet; use coupling: explicit (ADR 0033, "
        "ADR 0042)"
    ]


CONTACT = """\
schema_version: 1
name: contact
geometry:
  space: 2d
  regions: [fluid, slab]
  boundaries: [floor, top]
  interfaces: {wet: {between: [fluid, slab]}}
  source:
    shapes:
      duct: {primitive: rectangle, size: [4 cm, 1 cm]}
      plate: {primitive: rectangle, size: [4 cm, 1 cm], origin: [0 cm, 1 cm]}
    regions: {fluid: duct, slab: plate}
    boundaries: {floor: duct.ymin, top: plate.ymax}
materials:
  m:
    regions: [fluid, slab]
    properties:
      density: 1000 kg/m^3
      dynamic_viscosity: 1 mPa*s
      thermal_conductivity: 0.6 W/(m*K)
      heat_capacity: 4180 J/(kg*K)
      youngs_modulus: 1 GPa
      poissons_ratio: 0.3
physics:
  flow:
    type: laminar_flow
    regions: [fluid]
    initial: {velocity: 0 m/s}
    boundary_conditions: [{type: wall, boundaries: [wet, floor]}]
"""
JOINED = {
    "heat": """\
  heat:
    type: heat_transfer
    initial: {temperature: 300 K}
    sources: [{type: advection, regions: [fluid], velocity_x: {expression: velocity_x},
               velocity_y: 0 m/s}]
    boundary_conditions:
      - {type: thermal_contact, boundaries: wet, contact_resistance: 1e-4 m^2*K/W}
""",
    "solid": """\
  solid:
    type: solid_mechanics
    regions: [fluid]
    dynamics: dynamic
    boundary_conditions: [{type: fixed, boundaries: floor}]
""",
}


@pytest.mark.parametrize(
    ("reader", "scheme", "message"),
    [
        ("heat", "backward_euler", None),
        (
            "heat",
            "bdf2",
            "physics heat: scheme bdf2 is not available for a field with a condition that breaks "
            "it on an interface yet; choose backward_euler (ADR 0020, ADR 0033)",
        ),
        (
            "solid",
            "backward_euler",
            "physics solid: inertia (dynamics: dynamic) is not available solved together with "
            "flow, a physics with several fields (velocity, pressure) yet; use dynamics: "
            "quasi_static, or solve it in a later step (ADR 0028, ADR 0033)",
        ),
    ],
)
def test_a_reader_that_the_scheme_does_not_advance(
    reader: str, scheme: str, message: str | None, tmp_path: Path
) -> None:
    step = SCHEMED.format(scheme)
    path = tmp_path / "reader.yaml"
    model = CONTACT
    if reader == "solid":  # softer under pressure
        model = model.replace("1 GPa", '{expression: "1[GPa] - pressure"}')
    path.write_text(
        f"{model}{JOINED[reader]}studies:\n  main: {{steps: [{step}]}}\n", encoding="utf-8"
    )
    messages = [p.message for p in validate(path).problems]
    assert messages == ([] if message is None else [f"study main, step 1: {message}"])


def test_a_flow_that_reads_what_it_carries_is_a_coupled_group(tmp_path: Path) -> None:
    report = _validate(tmp_path, viscosity=VISCOSITY)
    assert report.ok, report.problems
    assert report.model is not None
    [[group, after]] = _order(report.model)
    assert sorted(group) == ["flow", "heat"]
    assert after == ("species",)  # solved once, with the converged flow


@pytest.mark.parametrize("solver", ["direct", "iterative", "fieldsplit"])
@pytest.mark.parametrize(
    "step", ["type: stationary", "type: transient, scheme: bdf2, span: {end: 2 s, step: 1 s}"]
)
def test_the_solvers_of_a_monolithic_group(step: str, solver: str, tmp_path: Path) -> None:
    text = f"{{{step}, coupling_strategy: monolithic, solver: {{linear_solver: {solver}}}}}"
    report = _validate(tmp_path, viscosity=VISCOSITY, step=text)
    if solver == "direct":
        assert report.ok, report.problems
        assert not report.warnings
        return
    [problem] = report.problems
    if solver == "iterative":  # the group is the flow and the heat; the species only reads it
        assert problem.message == APART.format("species")
        return
    assert problem.message == (
        f"study main, step 1: physics flow: linear_solver {solver} is not available for a "
        "physics with several fields yet (its matrix is indefinite); use direct or iterative, in "
        "a step of its own if other physics need another solver (ADR 0033)"
    )


APART = (
    "study main, step 1: physics flow: linear_solver iterative solves it on its own, or in one "
    "group with coupling_strategy: monolithic, and the same step solves {} apart, which it reads "
    "or is read by; use direct, or, if it reads none of them, give it a step of its own before "
    "theirs (ADR 0077, ADR 0080)"
)
ITERATIVE = "solver: {linear_solver: iterative}"


def test_an_iterative_group(tmp_path: Path) -> None:
    """One Newton's method for the flow and the heat; not the segregated loop (ADR 0080)."""
    step = f"{{type: stationary, physics: [flow, heat], coupling_strategy: %s, {ITERATIVE}}}"
    report = _validate(tmp_path, viscosity=VISCOSITY, step=step % "monolithic")
    assert report.ok, report.problems
    for given, takes in ((step % "monolithic", True), (step % "segregated", False)):
        direct = _validate(tmp_path, viscosity=VISCOSITY, step=given.replace(ITERATIVE, "")).model
        [asked] = direct.studies[0].steps
        assert direct.takes_iterative(direct.physics_setup("flow"), asked) is takes
        assert not direct.takes_iterative(direct.physics_setup("heat"), asked)
    [problem] = _validate(tmp_path, viscosity=VISCOSITY, step=step % "segregated").problems
    assert problem.message == APART.format("heat")


def test_an_iterative_flow_has_a_step_of_its_own(tmp_path: Path) -> None:
    """Also apart from what only reads it, whose matrix needs another solver (ADR 0077)."""
    solver = ITERATIVE
    [problem] = _validate(tmp_path, step=f"{{type: stationary, {solver}}}").problems
    assert problem.message == APART.format("heat, species")
    apart = (
        f"{{type: stationary, physics: [flow], {solver}}}, {{type: stationary, physics: [heat]}}"
    )
    report = _validate(tmp_path, step=apart)
    assert report.ok, report.problems


READING = (
    f'{WHOLE}}}, {{type: heat_source, power_density: {{expression: "1e-3[W/m^3]*pressure/1[Pa]"}}'
)


def test_a_monolithic_group_whose_pressure_is_read(tmp_path: Path) -> None:
    """The rule of the validation, which the solver calls too."""
    step = "{type: stationary, coupling_strategy: monolithic}"
    _refused(_validate(tmp_path, viscosity=VISCOSITY, heat=READING, step=step), MONOLITHIC)
    assert _validate(tmp_path, heat=READING, step=step).ok  # not a group: the flow comes first
    report = _validate(tmp_path, viscosity=VISCOSITY, heat=READING)
    assert report.ok, report.problems  # segregated
    model = report.model
    [step] = model.studies[0].steps
    groups = (("flow", "heat"),)
    refusal = model.coupled_fields_refusal
    assert refusal("flow", step, groups, CouplingStrategy.SEGREGATED) is None
    assert refusal("heat", step, groups, CouplingStrategy.MONOLITHIC) is None
    assert refusal("flow", step, groups, CouplingStrategy.MONOLITHIC) == MONOLITHIC
    alone = (("heat",), ("flow",))  # solved together, but one way
    assert refusal("flow", step, alone, CouplingStrategy.MONOLITHIC) is None


def test_a_flow_that_reads_a_field_of_another_mesh(tmp_path: Path) -> None:
    """One way only, but the backend solves it on the coupled path, in either kind of step."""
    changes = {"viscosity": VISCOSITY, "heat": CONSTANT, "species": CONSTANT}
    assert _validate(tmp_path, **changes).ok
    text = MODEL.replace("regions: [fluid]", "regions: [fluid, slab]")
    text = text.replace("regions: fluid", "regions: [fluid, slab]")
    text = text.replace("type: laminar_flow", "type: laminar_flow\n    regions: [fluid]")
    text = text.replace(
        """    primitive: rectangle
    size: [4 cm, 1 cm]
    sides: {{inlet: xmin, outlet: xmax, walls: [ymin, ymax]}}
""",
        """    shapes:
      duct: {{primitive: rectangle, size: [4 cm, 1 cm]}}
      plate: {{primitive: rectangle, size: [4 cm, 1 cm], origin: [0 cm, 1 cm]}}
    regions: {{fluid: duct, slab: plate}}
    boundaries: {{inlet: duct.xmin, outlet: duct.xmax, walls: [duct.ymin, plate.ymax]}}
""",
    )
    path = tmp_path / "parts.yaml"
    values = {"space": "2d", "step": "{type: stationary}", **changes}
    path.write_text(text.format(**values), encoding="utf-8")
    assert validate(path).ok
    values["step"] = TRANSIENT
    path.write_text(text.format(**values), encoding="utf-8")
    report = validate(path)
    assert report.ok, report.problems


@pytest.mark.parametrize(
    ("changes", "message", "location"),
    [
        (
            {"viscosity": '{expression: "1[Pa*s]*(1 + t/1[s])"}'},
            "dynamic_viscosity may read the coordinates and the fields of other physics, not t",
            ("materials", "water", "properties", "dynamic_viscosity"),
        ),
        (
            {"viscosity": '{expression: "1[Pa*s]*(1 + pressure/1[Pa])"}'},
            "dynamic_viscosity may read the coordinates and the fields of other physics, not "
            "pressure",
            ("materials", "water", "properties", "dynamic_viscosity"),
        ),
        (
            {"density": '{expression: "1000[kg/m^3]*(1 - (temperature/1[K] - 300)/3000)"}'},
            "needs it constant here, or varying only in space; give buoyancy as a body_force "
            "that reads the temperature (ADR 0033)",
            ("materials", "water", "properties", "density"),
        ),
        (
            {"force": '{expression: "1[N/m^3]*pressure/1[Pa]"}'},
            "source body_force: force_density_y may read the fields of other physics, not "
            "pressure",
            ("physics", "flow", "sources", 0, "force_density_y"),
        ),
    ],
)
def test_what_the_flow_may_not_read(
    changes: dict[str, str], message: str, location: tuple[Any, ...], tmp_path: Path
) -> None:
    """The model's rule, which the solver calls too, or a check of the core before it."""
    text = MODEL.replace("density: 1000 kg/m^3", "density: {density}").replace(
        "    initial: {{velocity: 0 m/s}}",
        "    initial: {{velocity: 0 m/s}}\n    sources: [{{type: body_force, "
        "force_density_y: {force}}}]",
    )
    values = {
        "space": "2d",
        "viscosity": "1 mPa*s",
        "density": "1000 kg/m^3",
        "force": '{expression: "1[N/m^3]*(temperature/1[K] - 300)"}',
        "heat": CONSTANT,
        "species": CONSTANT,
        "step": "{type: stationary}",
    }
    path = tmp_path / "reads.yaml"
    path.write_text(text.format(**values), encoding="utf-8")
    assert validate(path).ok
    path.write_text(text.format(**{**values, **changes}), encoding="utf-8")
    problems = {tuple(p.location): p.message for p in validate(path).problems}
    assert message in problems[location], problems


@pytest.mark.parametrize(
    "step",
    [
        "{type: stationary, physics: [flow]}, " + TRANSIENT[:-1] + ", physics: [heat, species]}",
        TRANSIENT[:-1] + ", physics: [flow]}, " + TRANSIENT[:-1] + ", physics: [heat, species]}",
    ],
    ids=["stationary_flow", "transient_flow"],
)
def test_a_later_step_reads_the_flow(step: str, tmp_path: Path) -> None:
    report = _validate(tmp_path, step=step)
    assert report.ok, report.problems


def test_a_transient_step_with_physics_that_do_not_read_each_other(tmp_path: Path) -> None:
    report = _validate(tmp_path, step=TRANSIENT, heat=CONSTANT, species=CONSTANT)
    assert report.ok, report.problems
    assert sorted(_order(report.model)) == [[("flow",)], [("heat",)], [("species",)]]


def _with_degrees(tmp_path: Path, degree: int, flow_degree: int, velocity: str = WHOLE) -> Any:
    text = MODEL
    for name, k in (("heat_transfer", degree), ("species_transport", degree)):
        text = text.replace(name, f"{name}\n    discretization: {{{{degree: {k}}}}}")
    text = text.replace(
        "laminar_flow", f"laminar_flow\n    discretization: {{{{degree: {flow_degree}}}}}"
    )
    path = tmp_path / "degrees.yaml"
    values = {"space": "2d", "viscosity": "1 mPa*s", "step": "{type: stationary}"}
    path.write_text(text.format(heat=velocity, species=velocity, **values), encoding="utf-8")
    return validate(path)


def test_too_high_a_degree_for_the_flow_is_warned_about(tmp_path: Path) -> None:
    report = _with_degrees(tmp_path, 2, 2)
    assert report.ok, report.problems
    heat, species = report.warnings
    assert heat.location == ("physics", "heat", "discretization", "degree")
    assert heat.message == (
        "physics heat: elements of degree 2 carried by a velocity of degree 2, whose "
        "divergence is zero only against degree 1: the energy balance closes only to the "
        "discretisation error; degree 1 here, or 3 for the velocity, makes it exact"
    )
    assert "physics species" in species.message
    assert "a uniform concentration is kept only to the discretisation error" in species.message
    assert species.line is not None


@pytest.mark.parametrize(
    ("degree", "flow_degree", "velocity"), [(1, 2, WHOLE), (2, 3, WHOLE), (2, 2, CONSTANT)]
)
def test_a_degree_that_keeps_both_has_no_warning(
    degree: int, flow_degree: int, velocity: str, tmp_path: Path
) -> None:
    report = _with_degrees(tmp_path, degree, flow_degree, velocity)
    assert report.ok, report.problems
    assert not report.warnings


def test_a_component_the_space_lacks_is_unknown(tmp_path: Path) -> None:
    wrong = "velocity_x: {expression: velocity_z}"
    report = _validate(tmp_path, heat=wrong)
    assert "unknown variable 'velocity_z'" in " ".join(map(str, report.problems))


@pytest.mark.parametrize("reader", ["heat", "species"])
def test_a_component_left_out_is_warned_about(reader: str, tmp_path: Path) -> None:
    report = _validate(tmp_path, **{reader: "velocity_x: {expression: velocity_x}"})
    assert report.ok, report.problems
    [warning] = report.warnings
    assert "velocity_y not given, taken as zero" in str(warning)
    given = "velocity_x: {expression: velocity_x}, velocity_y: 0 m/s"
    assert not _validate(tmp_path, **{reader: given}).warnings


@pytest.mark.parametrize(
    ("reader", "own"), [("heat", "temperature"), ("species", "concentration")]
)
def test_the_velocity_may_not_read_what_it_carries(reader: str, own: str, tmp_path: Path) -> None:
    unit = {"heat": "K", "species": "mol/m^3"}[reader]
    value = f'velocity_x: {{expression: "1[m/s]*{own}/1[{unit}]"}}'
    report = _validate(tmp_path, **{reader: value})
    assert f"may not depend on the {own} it carries" in " ".join(map(str, report.problems))


def test_components_of_vector_fields() -> None:
    velocity, pressure = LAMINAR_FLOW.variables
    assert velocity.divergence_free
    names = [str(c.name) for c in vector_components((velocity, pressure), ("r", "z"))]
    assert names == ["velocity_r", "velocity_z"]
    assert components_read({}, (velocity,)) is None
    with pytest.raises(InvariantViolationError, match="only a vector field"):
        FieldVariable(Identifier("s"), "m/s", divergence_free=True)
    assert FieldVariable(Identifier("s"), "m/s").rank is FieldRank.SCALAR


def test_a_field_called_like_a_component_keeps_its_name() -> None:
    class Vector:
        ufl_shape = (2,)

        def __getitem__(self, index: int) -> str:
            return f"component {index}"

    found = with_components({"velocity": Vector(), "velocity_y": "own"}, ("x", "y"))
    assert found["velocity_x"] == "component 0"
    assert found["velocity_y"] == "own"


def test_a_global_variable_called_like_a_component_keeps_its_name() -> None:
    """Whether or not the flow is solved yet."""
    fields = {"velocity_x": "component", "temperature": "field"}
    context: Any = SimpleNamespace(
        fields=fields, state_fields={}, global_fields={"velocity_x": "global"}, external={}
    )
    merged = FenicsxContext._merged(context, fields)
    assert merged == {"velocity_x": "global", "temperature": "field"}
    velocity = LAMINAR_FLOW.variables[0]
    setup: Any = SimpleNamespace(other_fields=(velocity,))
    values = {"x": Expression.parse("velocity_x"), "y": Expression.parse("velocity_y")}
    assert velocity_read(context, setup, values) is None
    context.global_fields = {}
    assert velocity_read(context, setup, values) == (velocity, ("x", "y"))
    context.fields = {"velocity_x": SimpleNamespace(function_space=None)}  # a field so called
    assert velocity_read(context, setup, values) is None


@pytest.mark.parametrize("coupling", ["explicit", "implicit"])
@pytest.mark.parametrize("together", [True, False])
def test_a_variable_reads_the_fields_of_its_own_regions(
    coupling: str, together: bool, tmp_path: Path
) -> None:
    """Its rate is evaluated on its carrier's mesh; the run stopped with a raw error before."""
    heat = JOINED["heat"].replace("type: thermal_contact", "type: heat_flux")
    heat = heat.replace("contact_resistance: 1e-4 m^2*K/W", "heat_flux: 1 W/m^2")
    heat = heat.replace("boundaries: wet", "boundaries: top")
    dose = f"""\
state_variables:
  dose: {{physics: heat, regions: [fluid], unit: "1", initial: 0, coupling: {coupling},
         rate: "norm(velocity)/1[m]"}}
"""
    span = "span: {end: 2 s, step: 1 s}"
    steps = f"{{type: transient, {span}}}"
    if not together:
        steps = ", ".join(
            f"{{type: transient, physics: [{label}], {span}}}" for label in ("flow", "heat")
        )
    path = tmp_path / "apart.yaml"
    path.write_text(
        CONTACT + heat + dose + f"studies: {{main: {{steps: [{steps}]}}}}\n", encoding="utf-8"
    )
    [problem] = validate(path).problems
    assert problem.message == (
        f"study main, step {1 if together else 2}: physics heat: state variable dose reads "
        "velocity, solved by physics flow on other regions, which is not available yet; solve "
        "both on the same regions, or give the variable to a physics on the regions of flow "
        "(ADR 0025, ADR 0042)"
    )
    assert problem.location == ("state_variables", "dose", "rate")


def test_an_iterative_group_with_a_field_that_jumps(tmp_path: Path) -> None:
    """Only physics with one scalar, continuous field join it (ADR 0080)."""
    path = tmp_path / "model.yaml"
    model = CONTACT.replace(
        "dynamic_viscosity: 1 mPa*s",
        'dynamic_viscosity: {expression: "1[mPa*s]*300[K]/temperature"}',
    )
    step = f"{{type: stationary, coupling_strategy: monolithic, {ITERATIVE}}}"
    path.write_text(
        f"{model}{JOINED['heat']}studies:\n  main: {{steps: [{step}]}}\n", encoding="utf-8"
    )
    message = (
        "study main, step 1: physics flow: linear_solver iterative takes only physics with one "
        "scalar, continuous field in its coupled group, not heat; use direct (ADR 0080)"
    )
    messages = [p.message for p in validate(path).problems]
    print(messages)
    assert message in messages
