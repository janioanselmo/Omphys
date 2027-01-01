"""Closed flows, whose pressure is known up to a constant: a regular matrix, a checked solve.

MUMPS may miss the null pivot of the singular system, and then, on some machines and meshes, it
returned a wrong field without an error. These tests do not depend on that chance:

- the matrix of every solve path is regular: a constant pressure is not a null vector of it, by
  a number of the size of the Schur complement of the pressure;
- a wrong field from the linear solver is refused, in a stationary and in a transient step;
- Stokes flow in a box with a cylinder balances its forces, and Newton's method, which has its
  own test of the residual, gives the same flow.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.infrastructure.fenicsx import fields, fields_block, fields_transient, regular
from omphys.interfaces.api import RunReport, run

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]

MODEL = """\
schema_version: 1
name: closed
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [left, right, bottom, top, post]
  source:
    shapes:
      cell: {primitive: rectangle, size: [1 m, 1 m]}
      hole: {primitive: disk, radius: 0.2 m, center: [0.5 m, 0.5 m]}
    regions: {fluid: {difference: [cell, hole]}}
    boundaries: {left: cell.xmin, right: cell.xmax, bottom: cell.ymin, top: cell.ymax,
      post: hole.outer}
mesh: {max_size: 0.15 m}
materials:
  m:
    regions: fluid
    properties: {density: RHO kg/m^3, dynamic_viscosity: 0.5 Pa*s,
      thermal_conductivity: 1 W/(m*K), heat_capacity: 1 J/(kg*K)}
physics:
  flow:
    type: laminar_flow
    options: {inertia: "INERTIA"}
    initial: {velocity: 0 m/s}
    sources: [SOURCE]
    boundary_conditions:
      - {type: wall, boundaries: [left, right, bottom, post]}
      - {type: wall, boundaries: top, wall_velocity_x: 1 m/s}
HEAT
studies:
  main: {steps: [{STEP}]}
"""
HEAT = """\
  heat:
    type: heat_transfer
    initial: {temperature: 1 K}
    sources:
      - {type: advection, velocity_x: {expression: velocity_x}, \
velocity_y: {expression: velocity_y}}
    boundary_conditions:
      - {type: temperature, boundaries: left, temperature: 2 K}
      - {type: temperature, boundaries: right, temperature: 1 K}
"""
LIFT = '{type: body_force, force_density_y: {expression: "5[N/m^3]*(temperature/1[K] - 1)"}}'
MARCH = "type: transient, scheme: backward_euler, span: {end: 0.2 s, step: 0.1 s}"


def _model(step: str = "type: stationary", inertia: str = "false", heat: bool = False) -> str:
    return (
        MODEL.replace("STEP", step)
        .replace("INERTIA", inertia)
        .replace("RHO", "1")
        .replace("SOURCE", LIFT if heat else "")
        .replace("HEAT\n", HEAT if heat else "")
    )


def _forces(report: RunReport) -> dict[tuple[str, str], float]:
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    quantities = report.result.boundary_quantities
    return {(q.name, q.boundary): q.value for q in quantities if q.name.startswith("force")}


@pytest.mark.parametrize(
    ("step", "inertia", "heat"),
    [
        ("type: stationary", "false", False),
        ("type: stationary", "true", False),
        (MARCH, "false", False),
        (MARCH, "true", False),
        ("type: stationary", "true", True),
        ("type: stationary, coupling_strategy: monolithic", "true", True),
    ],
    ids=["linear", "newton", "steps", "newton_steps", "segregated", "monolithic"],
)
def test_the_matrix_of_every_path_is_regular(
    step: str, inertia: str, heat: bool, write_model: Write, monkeypatch: pytest.MonkeyPatch
) -> None:
    singular: dict[int, Any] = {}  # the null vector, by matrix
    left: dict[int, list[float]] = {}  # the size of its image in each matrix solved with
    attach, add = fields.attach_constant, regular.Pins.add

    def attached(matrix: Any, *args: Any, **kwargs: Any) -> Any:
        kernel = attach(matrix, *args, **kwargs)
        [vector] = kernel[1]
        singular[matrix.handle] = vector.copy()  # the solver destroys its own
        left[matrix.handle] = []
        return kernel

    def added(self: Any) -> None:
        add(self)
        constant = singular[self.matrix.handle]
        image = self.matrix.createVecLeft()
        self.matrix.mult(constant, image)
        [size] = self.sizes
        [row] = self.rows
        others = regular.pin_sizes(self.matrix, [row + k for k in (1, 2, 3)])
        assert all(0.01 < size / other < 100 for other in others)
        left[self.matrix.handle].append(image.norm() / constant.max()[1] / size)

    for module in (fields, fields_block, fields_transient):
        monkeypatch.setattr(module, "attach_constant", attached)
    monkeypatch.setattr(regular.Pins, "add", added)
    _forces(run(write_model("regular", _model(step, inertia, heat))))
    solved = [images for images in left.values() if images]
    # a member of a monolithic group has a solver of its own, which the group does not use
    assert len(left) - len(solved) == (1 if "monolithic" in step else 0)
    for images in solved:  # one row is left, with that number on the diagonal
        assert images == pytest.approx([1.0] * len(images), rel=1e-6)


@pytest.mark.parametrize("step", ["type: stationary", MARCH], ids=["stationary", "transient"])
@pytest.mark.parametrize("block", [0, 1], ids=["velocity", "pressure"])
def test_a_wrong_field_is_refused(
    step: str, block: int, write_model: Write, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The solver is made to return a field that is a little wrong, and says that all is well."""
    start = fields_transient._LinearSteps.__init__

    def wrong(self: Any, context: Any, forms: Any, *args: Any) -> None:
        start(self, context, forms, *args)
        sizes = [V.dofmap.index_map.size_local * V.dofmap.index_map_bs for V in forms.spaces]
        rows = slice(sum(sizes[:block]), sum(sizes[: block + 1]))

        def spoil(_: Any, __: Any, x: Any) -> None:
            x.getArray()[rows] *= 1.001

        self.problem.solver.setPostSolve(spoil)

    monkeypatch.setattr(fields_transient._LinearSteps, "__init__", wrong)
    report = run(write_model("wrong", _model(step)))
    assert not report.ok
    [problem] = report.problems
    assert "physics flow: the linear solver returned a field that does not satisfy" in str(problem)


def test_the_forces_of_a_closed_flow_balance(write_model: Write) -> None:
    found = {}
    for inertia, name in (("false", "stokes"), ("true", "newton")):
        text = _model(inertia=inertia)
        if name == "newton":  # so light that its inertia is nothing
            text = text.replace("density: 1 kg", "density: 1e-9 kg")
        found[name] = _forces(run(write_model(name, text)))
    largest = max(map(abs, found["stokes"].values()))
    for axis in "xy":
        total = sum(v for (name, _), v in found["stokes"].items() if name == f"force_{axis}")
        assert abs(total) < 1e-10 * largest
    for key, value in found["stokes"].items():
        assert found["newton"][key] == pytest.approx(value, abs=1e-7 * largest)


def test_a_fluid_at_rest_passes_the_check(write_model: Write) -> None:
    """Its velocity is round-off, and so is every term of the mass balance."""
    text = _model().replace("wall_velocity_x: 1 m/s", "wall_velocity_x: 0 m/s")
    text = text.replace("sources: []", "sources: [{type: body_force, force_density_y: -8 N/m^3}]")
    forces = _forces(run(write_model("rest", text)))
    assert abs(sum(v for (name, _), v in forces.items() if name == "force_x")) < 1e-9
