r"""The error of Newton's method names the state variable that explains it (ADR 0042).

A slab held at 37 and 90 degC, cooled in proportion to :math:`e^{-\Omega}` of an Arrhenius dose
:math:`\Omega`. On four cells the dose, positive at its nodes, is negative between them, and
Newton's method fails. A failure for another reason names no variable.

Each check holds under ``mpirun -n 2``, with the same message.
"""

from __future__ import annotations

import warnings
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.infrastructure.fenicsx import nonlinear
from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [slab]
  boundaries: [cool, hot]
  source: {{primitive: interval, size: [10 mm], sides: {{cool: xmin, hot: xmax}}}}
mesh: {{max_size: {size} mm}}
parameters:
  body: 310.15 K
  slope: 5300 K/m
  perfusion: 58730 W/(m^3*K)
materials:
  tissue:
    regions: slab
    properties:
      thermal_conductivity: 0.469 W/(m*K)
      density: 1079 kg/m^3
      heat_capacity: 3540 J/(kg*K)
state_variables:
  dose:
    physics: heat
    initial: 0
    rate: "{rate}"
{more}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    sources:
      - type: heat_source
        regions: slab
        power_density: {{expression: "-perfusion*{read}*(temperature - body)"}}
    boundary_conditions:
      - {{type: temperature, boundaries: cool, temperature: 310.15 K}}
      - {{type: temperature, boundaries: hot, temperature: 363.15 K}}
    initial: {{temperature: {{expression: "body + slope*x"}}}}
studies:
  main:
    steps:
      - type: transient
        span: {{end: 60 s, step: 5 s}}
        scheme: crank_nicolson
        solver: {{{solver}}}
        {step}
output:
  region_integrals:
    mean_dose: {{expression: dose, operation: mean, physics: heat}}
"""
ARRHENIUS = "7.39e39[1/s]*exp(-30995[K]/temperature)"

STEEP = "exp((temperature - body)/1[K])"
"""What one iteration of Newton's method does not solve."""

Fail = Callable[..., str]


@pytest.fixture
def fail(write_model: Callable[[str, str], Path], shared_dir: Path) -> Fail:
    """Run a slab that stops, and return why."""

    def slab(name: str, **given: object) -> str:
        values: dict[str, object] = {
            "size": 2.5,
            "rate": ARRHENIUS,
            "more": "",
            "read": "exp(-dose)",
            "solver": "",
            "step": "",
        }
        path = write_model(name, MODEL.format(name=name, **{**values, **given}))
        report = run(path, shared_dir / name)
        assert not report.ok
        said = " ".join(str(p) for p in report.problems)
        from mpi4py import MPI

        assert MPI.COMM_WORLD.bcast(said, root=0) == said
        print(said)
        assert "Newton's method" in said
        return said

    return slab


@pytest.mark.parametrize(
    "step", ["", "adaptive: {tolerance: 0.1, min_step: 2 s}"], ids=["fixed", "adaptive"]
)
def test_a_steep_dose_is_named(step: str, fail: Fail) -> None:
    said = fail("steep", step=step)
    assert said.count("State variable dose (physics heat)") == 1
    assert "negative between them, down to -" in said
    assert "degree: 1 or degree: 0, or refine the mesh" in said


def test_a_run_that_drags_is_told_before_it_stops(fail: Fail) -> None:
    """Half the steps fail, and those that pass get smaller; without ``min_step`` it goes on."""
    from mpi4py import MPI

    if MPI.COMM_WORLD.size > 1:
        pytest.skip("which solves fail depends on the round-off, and so on the partition")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        said = fail("drags", step="adaptive: {tolerance: 0.1, min_step: 3e-5 s}")
    assert "fell below min_step" in said
    told = [str(w.message) for w in caught if "hardly moves" in str(w.message)]
    [text] = told
    assert "study main, step 1: " in text and " 0 were rejected" in text


def test_a_residual_at_round_off_is_not_told(fail: Fail, monkeypatch: pytest.MonkeyPatch) -> None:
    """Newton's step ends solves whose residual fell only to half, far below its round-off."""
    fell: list[float] = []
    look = nonlinear.NewtonSolver._look_at_stop

    def watched(self: nonlinear.NewtonSolver, done: nonlinear.NewtonStatistics) -> None:
        snes = self.problem.solver
        if snes.getConvergedReason() == 4:  # by the step
            fell.append(snes.getFunctionNorm() / done.start)
        look(self, done)

    monkeypatch.setattr(nonlinear.NewtonSolver, "_look_at_stop", watched)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        fail("round_off", step="adaptive: {tolerance: 0.1, min_step: 3e-5 s}")
    assert max(fell) > 1e-3
    assert not [w for w in caught if "stopped too soon" in str(w.message)]


def test_a_time_step_that_was_not_solved_is_told(fail: Fail) -> None:
    """The line search fails on a step of 1e100 times the field, and PETSc calls it small."""
    from mpi4py import MPI

    if MPI.COMM_WORLD.size > 1:
        pytest.skip("what the failed line search gives depends on the round-off")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        fail("unsolved")
    [text] = [str(w.message) for w in caught if "Newton's method" in str(w.message)]
    assert "did not solve the equations at t = 55 s: " in text


def test_a_dose_that_is_not_finite_is_named(fail: Fail) -> None:
    said = fail("infinite", rate="1[1/s]*exp(temperature/0.1[K])", read="exp(dose)")
    assert "State variable dose (physics heat)" in said
    assert "infinite at t = " in said and "at x = " in said


@pytest.mark.parametrize(
    "given",
    [
        {"size": 0.3125, "more": "    degree: 1", "read": f"exp(-dose)*{STEEP}"},
        {"read": STEEP},
    ],
    ids=["resolved", "not_read"],
)
def test_another_failure_names_no_variable(given: dict[str, object], fail: Fail) -> None:
    """One iteration is not enough, whatever the dose is; an output may still read it."""
    assert "State variable" not in fail("other", solver="max_iterations: 1", **given)
