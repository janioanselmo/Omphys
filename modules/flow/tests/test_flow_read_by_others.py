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


def test_a_transient_step_keeps_them_together(tmp_path: Path) -> None:
    report = _validate(tmp_path, step=TRANSIENT)
    assert report.ok, report.problems
    [cluster] = _order(report.model)
    assert sorted(cluster) == [("flow",), ("heat",), ("species",)]


def test_a_two_way_coupling_stays_one_group(tmp_path: Path) -> None:
    table = "{table: {temperature: [280 K, 360 K], value: [1.4 mPa*s, 0.3 mPa*s]}}"
    report = _validate(tmp_path, viscosity=table)
    assert report.ok, report.problems
    groups = [group for cluster in _order(report.model) for group in cluster]
    assert ("flow", "heat") in [tuple(sorted(group)) for group in groups]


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
