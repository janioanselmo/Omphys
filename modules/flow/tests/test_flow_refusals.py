"""What a flow does not do yet is refused by the validation, in the words of the run (ADR 0033).

None of these tests needs the solver package.
"""

from __future__ import annotations

from collections.abc import Callable
from copy import copy
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.domain.study import (
    SEVERAL_FIELDS_SCHEMES,
    LinearSolver,
    SolverSettings,
    Stationary,
)
from omphys.infrastructure.fenicsx.fields import check_fields, refuse_several_fields
from omphys.infrastructure.fenicsx.fields_transient import SCHEMES
from omphys.interfaces.api import validate
from omphys_flow.domain.laminar_flow import pressure_point_refusal

MODEL = """\
schema_version: 1
name: refused
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [inlet, outlet, walls]
  source:
    primitive: rectangle
    size: [4 cm, 1 cm]
    sides: {inlet: xmin, outlet: xmax, walls: [ymin, ymax]}
materials:
  water:
    regions: fluid
    properties:
      density: 1000 kg/m^3
      dynamic_viscosity: 1 mPa*s
      thermal_conductivity: 0.6 W/(m*K)
      heat_capacity: 4180 J/(kg*K)
physics:
  flow:
    type: laminar_flow
    initial: {velocity: 0 m/s}
    boundary_conditions:
      - {type: inlet_velocity, boundaries: inlet, normal_velocity: 1 mm/s}
      - {type: outlet, boundaries: outlet}
      - {type: wall, boundaries: walls}
  heat:
    type: heat_transfer
    initial: {temperature: 300 K}
    boundary_conditions: [{type: temperature, boundaries: inlet, temperature: 300 K}]
probes:
  centre: {point: [2 cm, 5 mm]}
"""
POINT = "      - {type: pressure_point, boundaries: walls, point_x: 1 cm, point_y: 5 mm}\n"
SPAN = "span: {end: 2 s, step: 1 s}"
TRANSIENT = f"{{type: transient, {SPAN}}}"
FIELDS = "physics flow: a physics with several fields (velocity, pressure) is not solved"
ALONE = (
    "solve it on its own, in a stationary or transient step (ADR 0033): a later step may "
    "read its fields (ADR 0063)"
)
EVENT = """\
global_variables:
  peak: {unit: K, initial: 0 K}
events:
  sample: {physics: PHYSICS, at: {times: [1 s]}, set: peak, value: "1[K]", probe: centre}
"""
STATE = """\
state_variables:
  dose: {physics: PHYSICS, unit: s, initial: 0 s, rate: "1"}
"""
PERIODIC = """\
constraints:
  sides:
    type: periodic
    source: inlet
    target: outlet
    translation: [4 cm, 0 cm]
    physics: [flow]
"""
SHARED = """\
co_simulation:
  type: precice
  study: main
  participant: Channel
  configuration: precice-config.xml
  interfaces:
    skin:
      physics: PHYSICS
      boundaries: [walls]
      mesh: Channel-Mesh
      read: {Outside: {name: T_out, unit: K}}
"""


def _validate(folder: Path, *steps: str, extra: str = "", physics: str = "flow") -> Any:
    path = folder / "model.yaml"
    studies = "studies:\n  main:\n    steps:\n" + "".join(f"      - {s}\n" for s in steps)
    path.write_text(MODEL + extra.replace("PHYSICS", physics) + studies, encoding="utf-8")
    return validate(path)


def _changed(folder: Path, **attributes: Any) -> SimulationModel:
    """Return a valid model with parts that its constructor would refuse."""
    model = copy(_validate(folder, TRANSIENT).model)
    for name, value in attributes.items():
        object.__setattr__(model, name, value)
    return model


def _refused_by_the_run(model: SimulationModel, step: Any) -> str:
    with pytest.raises(SimulationError) as error:
        check_fields(model, model.physics_setup("flow"), step)
    return str(error.value)


def _step(folder: Path, text: str) -> Any:
    """Return a step, from a model where only the temperature is solved in it."""
    report = _validate(folder, text[:-1] + ", physics: [heat]}")
    assert report.ok, report.problems
    return report.model.studies[0].steps[0]


STEPS = [
    ("{type: eigenvalue, modes: 1}", f"{FIELDS} in an eigenvalue step yet; {ALONE}", ()),
    (
        f"{{type: transient, scheme: crank_nicolson, {SPAN}}}",
        "physics flow: scheme crank_nicolson is not available for a physics with several "
        "fields, as it makes a field without a time derivative oscillate; choose "
        "backward_euler or bdf2 (ADR 0033)",
        ("scheme",),
    ),
]


@pytest.mark.parametrize(("step", "message", "where"), STEPS, ids=["eigenvalue", "crank_nicolson"])
def test_a_step_a_flow_does_not_take(
    step: str, message: str, where: tuple[str, ...], tmp_path: Path
) -> None:
    [problem] = _validate(tmp_path, TRANSIENT, step).problems
    assert problem.message == f"study main, step 2: {message}"
    assert problem.location == ("studies", "main", "steps", 1, *where)
    assert problem.line == len(MODEL.splitlines()) + 5  # the second step
    model = _validate(tmp_path, TRANSIENT).model
    assert _refused_by_the_run(model, _step(tmp_path, step)) == message


@pytest.mark.parametrize(
    ("step", "message"),
    [
        ("{type: eigenfrequency, modes: 1}", f"{FIELDS} in an eigenvalue step yet; {ALONE}"),
        (
            f"{{type: transient, scheme: generalized_alpha, {SPAN}}}",
            "physics flow: scheme generalized_alpha is not available for a physics with several "
            "fields; choose backward_euler or bdf2 (ADR 0033)",
        ),
    ],
    ids=["eigenfrequency", "generalized_alpha"],
)
def test_a_step_no_first_order_physics_takes(step: str, message: str, tmp_path: Path) -> None:
    """The advice is the flow's, not that of a physics with one field."""
    [problem] = _validate(tmp_path, step[:-1] + ", physics: [flow]}").problems
    assert problem.message == f"study main, step 1: {message}"


@pytest.mark.parametrize(
    ("extra", "attribute", "where", "what", "key"),
    [
        (EVENT, "events", "with events (sample)", "event", ("events", "sample")),
        (
            STATE,
            "state_variables",
            "with state variables (dose)",
            "state variable",
            ("state_variables", "dose"),
        ),
    ],
    ids=["events", "state_variables"],
)
def test_what_a_flow_does_not_carry(
    extra: str, attribute: str, where: str, what: str, key: tuple[str, ...], tmp_path: Path
) -> None:
    message = (
        f"{FIELDS} {where} yet; remove the {what}, or give it a physics with one field (ADR 0033)"
    )
    [problem] = _validate(tmp_path, TRANSIENT, TRANSIENT, extra=extra).problems  # said once
    assert problem.message == message
    assert problem.location == (*key, "physics")
    other = _validate(tmp_path, TRANSIENT, extra=extra, physics="heat")
    assert other.ok, other.problems
    flow = other.model.physics_setup("flow").label
    items = [copy(item) for item in getattr(other.model, attribute)]
    for item in items:
        object.__setattr__(item, "physics", flow)
    model = _changed(tmp_path, **{attribute: tuple(items)})
    assert _refused_by_the_run(model, model.studies[0].steps[0]) == message


def _periodic(folder: Path, conditions: str, change: str = "", *steps: str) -> Any:
    """Validate the channel with periodic ends (``change`` replaces what the constraint says)."""
    model = MODEL.replace(
        """\
      - {type: inlet_velocity, boundaries: inlet, normal_velocity: 1 mm/s}
      - {type: outlet, boundaries: outlet}
      - {type: wall, boundaries: walls}
""",
        conditions,
    )
    assert model != MODEL
    head, tail = model.split("  heat:\n    type")
    old, _, new = change.partition(" -> ")
    text = PERIODIC.replace(old, new) if change else PERIODIC
    steps = steps or ("{type: stationary, physics: [flow]}",)
    path = folder / "periodic.yaml"
    path.write_text(
        f"{head}  heat:\n    type{tail}{text}studies: {{main: {{steps: [{', '.join(steps)}]}}}}\n",
        encoding="utf-8",
    )
    return validate(path)


WALL = "      - {type: wall, boundaries: walls}\n"


def test_a_periodic_flow(tmp_path: Path) -> None:
    """A periodic side has a condition: a ``pressure_point`` is taken next to it (ADR 0052)."""
    for conditions in (WALL, WALL + POINT):
        report = _periodic(tmp_path, conditions)
        assert report.ok, report.problems
        assert check_fields(
            report.model, report.model.physics_setup("flow"), report.model.studies[0].steps[0]
        )
    messages = [p.message for p in _validate(tmp_path, TRANSIENT, extra=PERIODIC).problems]
    assert any("boundary inlet is periodic in constraint sides" in m for m in messages)


def test_an_antiperiodic_flow(tmp_path: Path) -> None:
    message = (
        f"{FIELDS} with an antiperiodic constraint (sides) yet; every field and term would have "
        "to change sign with it (ADR 0052)"
    )
    reversing = "type: periodic -> type: periodic\n    antiperiodic: true"
    [problem] = _periodic(tmp_path, WALL, reversing).problems
    assert problem.message == message
    assert problem.location == ("constraints", "sides", "antiperiodic")
    model = _periodic(tmp_path, WALL).model
    [constraint] = map(copy, model.constraints)
    object.__setattr__(constraint, "antiperiodic", True)
    changed = _changed(tmp_path, constraints=(constraint,))
    assert _refused_by_the_run(changed, changed.studies[0].steps[0]) == message


def test_a_periodic_flow_in_a_group(tmp_path: Path) -> None:
    """A segregated group takes it; a monolithic one, and one that nothing holds, do not."""
    both = "    sources: [{type: body_force, regions: fluid, force_density_x: "
    both += '{expression: "1[N/m^3/K]*temperature"}}]\n'
    path = tmp_path / "group.yaml"
    model = MODEL.replace(
        "    type: heat_transfer\n",
        "    type: heat_transfer\n    sources:\n      - {type: advection, regions: fluid, "
        "velocity_x: {expression: velocity_x}, velocity_y: {expression: velocity_y}}\n",
    )
    a, b = model.index("      - {type: inlet_velocity"), model.index("  heat:\n")
    model = model[:a] + WALL + both + model[b:]
    for strategy in ("segregated", "monolithic"):
        steps = f"[{{type: stationary, coupling_strategy: {strategy}}}]"
        path.write_text(
            f"{model}{PERIODIC}studies: {{main: {{steps: {steps}}}}}\n", encoding="utf-8"
        )
        messages = [p.message for p in validate(path).problems]
        if strategy == "segregated":
            assert not messages
            continue
        assert any("which does not take constraints yet (ADR 0052)" in m for m in messages)
        assert all("use coupling_strategy: segregated" in m for m in messages)
    head, tail = model.split("  heat:\n")
    insulated = f"{head}  heat:\n{tail[: tail.index('    boundary_conditions:')]}"
    insulated += "    boundary_conditions: []\n"
    both_tied = PERIODIC.replace("    physics: [flow]\n", "")
    for step, expected in (("{type: stationary}", 1), (TRANSIENT, 0)):
        path.write_text(
            f"{insulated}{both_tied}studies: {{main: {{steps: [{step}]}}}}\n", encoding="utf-8"
        )
        problems = validate(path).problems
        assert len(problems) == expected, problems
        for problem in problems:
            assert "physics heat" in problem.message
            assert "fixes the field only up to a constant" in problem.message


def test_a_periodic_flow_that_nothing_holds(tmp_path: Path) -> None:
    """Without a condition on the velocity, or, with a rotation, only without friction."""
    [problem] = _periodic(tmp_path, POINT).problems
    assert "fixes the field only up to a constant" in problem.message
    turning = "translation: [4 cm, 0 cm] -> rotation: {angle: 60 deg, center: [0 m, 0 m]}"
    slip = WALL.replace("wall,", "slip,")
    assert _periodic(tmp_path, WALL, turning).ok
    [problem] = _periodic(tmp_path, slip, turning).problems
    assert "it may turn about the centre as a whole" in problem.message
    assert problem.location == ("physics", "flow", "boundary_conditions")
    step = TRANSIENT[:-1] + ", physics: [flow]}"
    assert _periodic(tmp_path, slip, turning, step).ok


def test_a_flow_in_a_co_simulation(tmp_path: Path) -> None:
    message = f"{FIELDS} in a co-simulation yet; {ALONE}"
    [problem] = _validate(tmp_path, TRANSIENT, extra=SHARED).problems
    assert problem.message == f"co-simulation interface skin: {message}"
    assert problem.location == ("co_simulation", "interfaces", "skin", "physics")
    heat = _validate(tmp_path, TRANSIENT, extra=SHARED, physics="heat")
    assert heat.ok, heat.problems
    with pytest.raises(SimulationError) as error:  # as the backend refuses it
        refuse_several_fields(heat.model.physics_setup("flow"), "in a co-simulation")
    assert str(error.value) == message


@pytest.mark.parametrize("extra", [EVENT, STATE], ids=["events", "state_variables"])
def test_a_flow_that_no_step_solves_is_not_refused(extra: str, tmp_path: Path) -> None:
    report = _validate(tmp_path, TRANSIENT[:-1] + ", physics: [heat]}", extra=extra)
    assert report.ok, report.problems


@pytest.mark.parametrize(
    "steps",
    [
        ("{type: stationary}",),
        ("{type: stationary, solver: {linear_solver: direct}}",),
        ("{type: stationary, solver: {linear_solver: iterative}}",),
        (f"{{type: transient, {SPAN}, physics: [flow], solver: {{linear_solver: iterative}}}}",),
        (f"{{type: transient, {SPAN}, physics: [flow]}}",),
        (f"{{type: transient, scheme: bdf2, {SPAN}, physics: [flow]}}",),
        (
            "{type: stationary, physics: [flow]}",
            "{type: stationary, physics: [heat], solver: {linear_solver: iterative}}",
            f"{{type: transient, scheme: crank_nicolson, {SPAN}, physics: [heat]}}",
            "{type: eigenvalue, modes: 1, physics: [heat]}",
        ),
    ],
    ids=[
        "stationary",
        "direct",
        "iterative",
        "iterative_transient",
        "backward_euler",
        "bdf2",
        "the_other_physics",
    ],
)
def test_what_a_flow_takes_is_not_refused(steps: tuple[str, ...], tmp_path: Path) -> None:
    report = _validate(tmp_path, *steps)
    assert report.ok, report.problems
    flow = report.model.physics_setup("flow")
    assert check_fields(report.model, flow, report.model.studies[0].steps[0])


def test_a_fieldsplit_flow_is_told_one_thing(tmp_path: Path) -> None:
    """What the flow takes; not that nothing is coupled for the split."""
    step = "{type: stationary, solver: {linear_solver: fieldsplit}}"
    [problem] = _validate(tmp_path, step).problems
    message = (
        "physics flow: linear_solver fieldsplit is not available for a physics with several "
        "fields yet (its matrix is indefinite); use direct or iterative, in a step of its own if "
        "other physics need another solver (ADR 0033)"
    )
    assert problem.message == f"study main, step 1: {message}"
    assert problem.location == ("studies", "main", "steps", 0, "solver", "linear_solver")
    model = _validate(tmp_path, TRANSIENT).model
    settings = SolverSettings(linear_solver=LinearSolver.FIELDSPLIT)
    assert _refused_by_the_run(model, Stationary(solver=settings)) == message


def test_an_iterative_flow_with_periodic_sides(tmp_path: Path) -> None:
    """The rule of the validation, which the run calls too (ADR 0077)."""
    head, tail = MODEL.split("      - {type: inlet_velocity", 1)
    tail = tail.split("walls}\n", 1)[1]
    walls = "      - {type: wall, boundaries: walls}\n"
    force = "    sources: [{type: body_force, force_density_x: 1 N/m^3}]\n"
    step = "{type: stationary, physics: [flow], solver: {linear_solver: iterative}}"
    heat = tail.replace("    boundary_conditions: [{type: temperature, boundaries: inlet, ", "", 1)
    heat = heat.replace("temperature: 300 K}]\n", "", 1)
    path = tmp_path / "model.yaml"
    studies = f"studies: {{main: {{steps: [{step}]}}}}\n"
    path.write_text(head + walls + force + heat + PERIODIC + studies, encoding="utf-8")
    [problem] = validate(path).problems
    assert problem.message == (
        "study main, step 1: physics flow: linear_solver iterative is not available with "
        "periodic sides (sides) yet; use direct (ADR 0077)"
    )
    assert problem.location == ("studies", "main", "steps", 0, "solver", "linear_solver")


def test_a_pressure_point_next_to_an_outlet(tmp_path: Path) -> None:
    path = tmp_path / "model.yaml"
    head, tail = MODEL.split("  heat:\n    type")
    steps = f"studies: {{main: {{steps: [{TRANSIENT}]}}}}\n"
    outlet = "{type: outlet, boundaries: outlet}"
    stresses = (
        (outlet, "outlet on outlet"),
        ("{type: pressure, boundaries: outlet, pressure: 1 Pa}", "pressure on outlet"),
    )
    for condition, where in stresses:
        text = head.replace(outlet, condition) + POINT + "  heat:\n    type" + tail + steps
        path.write_text(text, encoding="utf-8")
        [problem] = validate(path).problems
        assert problem.message == f"physics flow: {pressure_point_refusal(where)}"
        assert problem.location == ("physics", "flow", "boundary_conditions", 3)
    closed = head.replace(outlet, "{type: wall, boundaries: outlet}")
    path.write_text(closed + POINT + "  heat:\n    type" + tail + steps, encoding="utf-8")
    report = validate(path)
    assert report.ok, report.problems


@pytest.mark.parametrize("space", ["2d", "2d_axisymmetric"])
def test_a_pressure_point_next_to_a_boundary_without_a_condition(
    space: str, tmp_path: Path
) -> None:
    """In an axisymmetric model the boundary may be the axis: only the run knows."""
    path = tmp_path / "model.yaml"
    head, tail = MODEL.split("  heat:\n    type")
    head = head.replace("      - {type: outlet, boundaries: outlet}\n", "")
    text = head + POINT + "  heat:\n    type" + tail + "studies: {main: {steps: [%s, %s]}}\n"
    text = text % ("{type: stationary}", "{type: stationary}")
    if space != "2d":
        for old, new in (
            ("space: 2d", f"space: {space}"),
            ("point_x", "point_r"),
            ("point_y", "point_z"),
            ("inlet: xmin, outlet: xmax", "inlet: xmax, outlet: xmin"),
        ):
            text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")
    report = validate(path)
    if space != "2d":
        assert report.ok, report.problems
        return
    [problem] = report.problems  # once for the two steps
    free = "outlet, without a condition and so free of stress,"
    refusal = pressure_point_refusal(free)
    assert problem.message == f"physics flow: study main, step 1: {refusal}"
    assert problem.location == ("physics", "flow", "boundary_conditions", 2)


BED = """\
schema_version: 1
name: bed
geometry:
  space: 2d
  regions: [fluid, slab]
  boundaries: [sides, top, bottom]
  interfaces: {bed: {between: [fluid, slab]}}
  source:
    shapes:
      channel: {primitive: rectangle, size: [4 cm, 1 cm], origin: [0 cm, 1 cm]}
      plate: {primitive: rectangle, size: [4 cm, 1 cm]}
    regions: {fluid: channel, slab: plate}
    boundaries: {sides: [channel.xmin, channel.xmax], top: channel.ymax, bottom: plate.ymin}
materials:
  water: {regions: [fluid, slab], properties: {density: 1000 kg/m^3, dynamic_viscosity: 1 Pa*s}}
physics:
  flow:
    type: laminar_flow
    regions: [fluid]
    boundary_conditions:
      - {type: pressure_point, boundaries: top, point_x: 1 cm, point_y: 15 mm}
      - {type: wall, boundaries: [GIVEN]}
studies: {main: {steps: [{type: stationary}]}}
"""


def test_a_pressure_point_of_a_flow_on_part_of_the_regions(tmp_path: Path) -> None:
    """An outer boundary may not touch the fluid (``bottom``); the interface does."""
    path = tmp_path / "bed.yaml"
    path.write_text(BED.replace("GIVEN", "sides, top, bed"), encoding="utf-8")
    report = validate(path)
    assert report.ok, report.problems
    path.write_text(BED.replace("GIVEN", "sides, top"), encoding="utf-8")
    [problem] = validate(path).problems
    assert "here bed, without a condition and so free of stress, already" in problem.message
    assert problem.location == ("physics", "flow", "boundary_conditions", 0)


def test_the_solver_has_the_schemes_the_validation_accepts() -> None:
    assert tuple(SCHEMES) == SEVERAL_FIELDS_SCHEMES


TWO_PARTS: Callable[[str], str] = lambda heat: (  # noqa: E731
    MODEL.replace("regions: [fluid]", "regions: [fluid, slab, tank]")
    .replace("regions: fluid", "regions: [fluid, slab, tank]")
    .replace("type: laminar_flow", "type: laminar_flow\n    regions: [fluid]")
    .replace(
        "type: heat_transfer",
        f"type: heat_transfer\n    regions: {heat}\n    sources:\n"
        "      - {type: advection, regions: [fluid], velocity_x: {expression: velocity_x}, "
        "velocity_y: 0 m/s}",
    )
    + "studies: {main: {steps: [{type: stationary}]}}\n"
)


def test_heat_on_other_regions_than_the_flow(tmp_path: Path) -> None:
    """The heat of the fluid and the slab, not of the tank, with the flow in the fluid."""
    path = tmp_path / "parts.yaml"
    path.write_text(TWO_PARTS("[fluid, slab]"), encoding="utf-8")
    [problem] = [p for p in validate(path).problems if "geometry" not in p.location]
    assert problem.message == (
        "physics heat (on fluid, slab) reads velocity_x of physics flow (on fluid) through "
        "source advection: velocity_x: physics on two different parts of the regions cannot "
        "read each other's fields yet; put one of them on every region (ADR 0025)"
    )
    assert problem.location == ("physics", "heat", "sources", 0, "velocity_x")
    path.write_text(TWO_PARTS("[fluid, slab, tank]"), encoding="utf-8")
    assert not [p for p in validate(path).problems if "geometry" not in p.location]


@pytest.mark.parametrize(
    ("step", "extra", "message"),
    [
        (f"{{type: transient, {SPAN}, SOLVER}}", "", "starts the solve of a stationary step"),
        ("{type: eigenvalue, modes: 1, physics: [heat], SOLVER}", "", "starts the solve of a"),
        (
            "{type: stationary, physics: [heat], SOLVER}",
            "",
            "is for a flow, and the step solves heat",
        ),
        (
            "{type: stationary, SOLVER}",
            "buoyant",
            "is for a flow solved on its own, and flow is in a coupled group",
        ),
    ],
    ids=["transient", "eigenvalue", "no flow", "coupled"],
)
def test_picard_iterations_that_nothing_would_take(
    step: str, extra: str, message: str, tmp_path: Path
) -> None:
    text = MODEL
    if extra:
        text = text.replace(
            "    boundary_conditions: [{type: temperature",
            "    sources: [{type: advection, velocity_x: {expression: velocity_x}, "
            "velocity_y: {expression: velocity_y}}]\n"
            "    boundary_conditions: [{type: temperature",
        ).replace(
            "    type: laminar_flow\n",
            "    type: laminar_flow\n    sources: [{type: body_force, force_density_y: "
            '{expression: "1[N/m^3]*temperature/1[K]"}}]\n',
        )
    path = tmp_path / "model.yaml"
    step = step.replace("SOLVER", "solver: {picard_iterations: 20}")
    path.write_text(f"{text}studies: {{main: {{steps: [{step}]}}}}\n", encoding="utf-8")
    [problem] = validate(path).problems
    assert f"study main, step 1: solver.picard_iterations {message}" in problem.message
    assert problem.location == ("studies", "main", "steps", 0, "solver", "picard_iterations")


def test_picard_iterations_of_a_flow_on_its_own(tmp_path: Path) -> None:
    """Also beside a physics that it does not touch."""
    step = "{type: stationary, solver: {picard_iterations: 20}}"
    report = _validate(tmp_path, step)
    assert report.ok, report.problems
    [step] = report.model.studies[0].steps
    assert step.solver.picard_iterations == 20
