"""How heat and species read the velocity of a flow, up to the solve order (ADR 0063)."""

from __future__ import annotations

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
from omphys.domain.study import CouplingStrategy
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


REFUSED = (
    "physics flow: a physics with several fields (velocity, pressure) is not solved coupled "
    "to other physics in a transient step yet; solve it on its own, in a stationary or "
    "transient step (ADR 0033): a later step may read its fields (ADR 0063)"
)
VISCOSITY = "{table: {temperature: [280 K, 360 K], value: [1.4 mPa*s, 0.3 mPa*s]}}"
CONSTANT = "velocity_x: 1 mm/s"


MONOLITHIC = (
    "physics flow: a physics with several fields (velocity, pressure) is not solved in a "
    "monolithic group yet; use coupling_strategy: segregated (ADR 0018, ADR 0033)"
)


def _refused(report: Any, message: str = REFUSED) -> None:
    """Check the only problem: at the step, with its line."""
    [problem] = report.problems
    assert problem.message == f"study main, step 1: {message}"
    assert problem.location[:4] == ("studies", "main", "steps", 0)
    assert problem.line == len(MODEL.splitlines())  # where the steps are


def test_a_transient_step_with_its_readers_is_refused(tmp_path: Path) -> None:
    _refused(_validate(tmp_path, step=TRANSIENT))


def test_a_flow_that_reads_what_it_carries_is_a_coupled_group(tmp_path: Path) -> None:
    report = _validate(tmp_path, viscosity=VISCOSITY)
    assert report.ok, report.problems
    assert report.model is not None
    [[group, after]] = _order(report.model)
    assert sorted(group) == ["flow", "heat"]
    assert after == ("species",)  # solved once, with the converged flow


@pytest.mark.parametrize("solver", ["", ", solver: {linear_solver: fieldsplit}"])
def test_a_monolithic_group_is_refused(solver: str, tmp_path: Path) -> None:
    step = f"{{type: stationary, coupling_strategy: monolithic{solver}}}"
    report = _validate(tmp_path, viscosity=VISCOSITY, step=step)
    assert f"study main, step 1: {MONOLITHIC}" in [p.message for p in report.problems]
    assert not [p for p in report.problems if "linear_solver: iterative" in p.message]
    assert _validate(tmp_path, step=step.replace(solver, "") if solver else step).ok


def test_the_solver_refuses_with_the_same_words(tmp_path: Path) -> None:
    model = _validate(tmp_path, viscosity=VISCOSITY).model
    [step] = model.studies[0].steps
    groups = (("flow", "heat"),)
    refusal = model.coupled_fields_refusal
    assert refusal("flow", step, groups, CouplingStrategy.SEGREGATED) is None
    assert refusal("heat", step, groups, CouplingStrategy.MONOLITHIC) is None
    assert refusal("flow", step, groups, CouplingStrategy.MONOLITHIC) == MONOLITHIC
    alone = (("heat",), ("flow",))  # solved together, but one way
    assert refusal("flow", step, alone, CouplingStrategy.MONOLITHIC) is None
    [later] = (
        _validate(tmp_path, step=TRANSIENT, heat=CONSTANT, species=CONSTANT).model.studies[0].steps
    )
    assert refusal("flow", later, groups, CouplingStrategy.SEGREGATED) == REFUSED


def test_a_flow_that_reads_a_field_of_another_mesh(tmp_path: Path) -> None:
    """One way only, but the backend solves it on the coupled path: not in a transient step."""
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
    messages = [p.message for p in validate(path).problems]
    assert f"study main, step 1: {REFUSED}" in messages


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
