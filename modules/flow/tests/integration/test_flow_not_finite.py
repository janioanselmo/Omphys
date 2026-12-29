"""A flow and the heat it carries whose equations meet a NaN or an infinite value.

The run ends in an error that names the equation and says what to look for, not in PETSc's own
words (reason -4, or a raw error 76), and not with the advice for a solve that was only hard.

- A square root of the temperature at 0 K: it is finite there and its derivative is not. In the
  body force and in the viscosity, stationary and transient.
- PETSc's error 76, that of a failure in MUMPS or LAPACK, raised in the place of a reason: a solve
  that did not converge. No model that does it on every machine was found, so the error is raised
  by hand, inside PETSc's calls.
- A root of a negative number, and a viscosity that divides by zero, in the Stokes flow that
  Newton's method starts from.
- An exponential that Newton's method makes infinite on its way, from a start that is finite.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: not_finite
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [left, right, ends]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {left: xmin, right: xmax, ends: [ymin, ymax]}
mesh: {max_size: 0.25 m}
materials:
  m:
    regions: fluid
    properties:
      density: 1 kg/m^3
      dynamic_viscosity: {expression: "VISCOSITY"}
      thermal_conductivity: 1 W/(m*K)
      heat_capacity: 1 J/(kg*K)
physics:
  flow:
    type: laminar_flow
    initial: {velocity: 0 m/s}
    sources: [{type: body_force, regions: fluid, force_density_y: {expression: "FORCE"}}]
    boundary_conditions: [{type: wall, boundaries: [left, right, ends]}]
  heat:
    type: heat_transfer
    initial: {temperature: 0 K}
    sources:
      - {type: advection, regions: fluid, velocity_x: {expression: velocity_x},
         velocity_y: {expression: velocity_y}}
    boundary_conditions:
      - {type: temperature, boundaries: left, temperature: HOT}
      - {type: temperature, boundaries: right, temperature: 0 K}
studies: {main: {steps: [{STEP, coupling_strategy: monolithic}]}}
"""
STATIONARY = "type: stationary"
TRANSIENT = "type: transient, span: {end: 1 s, step: 0.5 s}"
ROOT = "sqrt(temperature/1[K])"
CONSTANT = "1[Pa*s] + 0[Pa*s/K]*temperature"
BUOYANCY = "1[N/m^3/K]*temperature"
CHECK = "a square root or logarithm at or below zero"


@pytest.fixture
def failure(write_model: Callable[[str, str], Path], shared_dir: Path) -> Callable[..., str]:
    """Run the model and return the one problem it ends in."""

    def failed(
        viscosity: str = CONSTANT,
        force: str = BUOYANCY,
        step: str = STATIONARY,
        hot: str = "1 K",
    ) -> str:
        text = MODEL.replace("VISCOSITY", viscosity).replace("FORCE", force)
        path = write_model("model", text.replace("STEP", step).replace("HOT", hot))
        report = run(path, shared_dir / "results")
        assert not report.ok
        [problem] = report.problems
        assert "memory" not in problem.message  # MUMPS may say so of a NaN
        assert problem.message.count(CHECK) == 1
        return problem.message

    return failed


@pytest.mark.parametrize("step", [STATIONARY, TRANSIENT], ids=["stationary", "transient"])
@pytest.mark.parametrize(
    "where",
    [{"force": f"1[N/m^3]*{ROOT}"}, {"viscosity": f"1[Pa*s]*(1 + {ROOT})"}],
    ids=["force", "viscosity"],
)
def test_a_derivative_that_is_infinite(
    where: dict[str, str], step: str, failure: Callable[..., str]
) -> None:
    message = failure(**where, step=step)
    assert "Newton's method cannot start" in message
    assert "in the equation of velocity, at the fields it starts from" in message
    assert ("at t = 0.5 s" in message) is (step == TRANSIENT)
    assert "continuation" not in message  # it would get nowhere from there


@pytest.fixture
def raising(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the group's linear solver raise error 76 in the middle of PETSc's own calls."""
    from petsc4py import PETSc

    from omphys.infrastructure.fenicsx import direct

    prepare = direct._Retry.__call__

    def failing(self: Any, solver: Any, b: Any, x: Any) -> None:
        if "monolithic" in solver.getOptionsPrefix():
            raise PETSc.Error(76)
        prepare(self, solver, b, x)

    monkeypatch.setattr(direct._Retry, "__call__", failing)


def test_an_error_that_petsc_raises(
    raising: None, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = MODEL.replace("VISCOSITY", CONSTANT).replace("FORCE", BUOYANCY)
    path = write_model("sound", text.replace("STEP", STATIONARY).replace("HOT", "1 K"))
    [problem] = run(path, shared_dir / "sound").problems
    assert "Newton's method did not converge (PETSc error 76)" in problem.message
    assert "NaN" not in problem.message
    assert "try a finer mesh" in problem.message


@pytest.mark.parametrize("cells", [2, 12])
def test_a_jacobian_alone_that_is_infinite(cells: int) -> None:
    """``sqrt(u) = 1`` from ``u = 0``: the residual there is finite, its derivative is not."""
    import ufl
    from dolfinx import fem, mesh
    from mpi4py import MPI

    from omphys.application.ports.simulation import SimulationError
    from omphys.domain.study import SolverSettings
    from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver, newton_options

    space = fem.functionspace(mesh.create_unit_square(MPI.COMM_WORLD, cells, cells), ("P", 1))
    u, v = fem.Function(space), ufl.TestFunction(space)
    residual = ((ufl.sqrt(u) - 1) * v + ufl.inner(ufl.grad(u), ufl.grad(v))) * ufl.dx
    direct = {"ksp_type": "preonly", "pc_type": "lu", "pc_factor_mat_solver_type": "mumps"}
    options = newton_options(SolverSettings(), direct)
    solver = NewtonSolver(residual, u, [], options, f"omphys_test_not_finite_{cells}_")
    with pytest.raises(SimulationError, match=r"cannot start: .* in the equation, at the fields"):
        solver.solve()


@pytest.mark.parametrize(
    "where",
    [
        {"force": "1[N/m^3]*sqrt(temperature/1[K] - 0.5)"},
        {"viscosity": "1[Pa*s*K]/temperature"},
    ],
    ids=["force", "viscosity"],
)
def test_the_stokes_flow_it_starts_from(
    where: dict[str, str], failure: Callable[..., str]
) -> None:
    message = failure(**where)
    assert "Newton" not in message
    assert "(NaN) or is infinite in the equation of velocity" in message


def test_a_value_met_on_the_way(failure: Callable[..., str]) -> None:
    """The full step to 600 K, from 0 K."""
    message = failure(
        viscosity="1[Pa*s]*exp(temperature/1[K])",
        hot="600 K",
        step=f"{STATIONARY}, solver: {{line_search: basic}}",
    )
    assert "Newton's method did not converge" in message
    assert "on the way, though not at its start" in message
