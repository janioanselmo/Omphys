"""A solve that Newton's step ended too early says so, and one that made no step fails (ADR 0029).

A slab held at 300 and 320 K whose sink switches at 310 K, within a width given in kelvin. Below
1e-8 of the field, one step of Newton's method crosses the switch and is already "small", while
1 % of the residual is left. That a residual at round-off is not told of, however little it fell,
is checked in ``test_heat_state_stops_newton.py``.

Each check holds under ``mpirun -n 2``, where only the first process warns.
"""

from __future__ import annotations

import warnings
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.domain.study.adaptive import StepController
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
mesh: {{max_size: 1 mm}}
materials:
  plastic:
    regions: slab
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 1000 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 1}}
    sources:
      - type: heat_source
        regions: slab
        power_density:
          expression: "-1e6[W/m^3]*tanh((temperature - 310[K])/{width}[K])"
    boundary_conditions:
      - {{type: temperature, boundaries: cool, temperature: 300 K}}
      - {{type: temperature, boundaries: hot, temperature: 320 K}}
    initial: {{temperature: 300 K}}
studies:
  main:
    steps:
      - {step}
"""
MEAN = """\
output:
  region_integrals:
    mean_temperature: {expression: temperature, operation: mean}
"""
STATIONARY = "{type: stationary}"
STEADY = "{type: transient, span: {end: 20000 s, step: 1000 s}}"
FIXED = "{type: transient, span: {end: 1000 s, step: 200 s}}"
ADAPTIVE = "{type: transient, span: {end: 1000 s, step: 500 s}, adaptive: {tolerance: 0.1}}"

Said = Callable[[str, str, str], list[str]]


@pytest.fixture
def said(write_model: Callable[[str, str], Path], shared_dir: Path) -> Said:
    """Run a slab, and return what it warned of Newton's method: all, and the notes."""

    def slab(name: str, width: str, step: str) -> list[str]:
        from mpi4py import MPI

        path = write_model(name, MODEL.format(name=name, width=width, step=step))
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            report = run(path, shared_dir / name)
        assert report.ok, report.problems
        texts = [str(w.message) for w in caught if "stopped too soon" in str(w.message)]
        texts = MPI.COMM_WORLD.bcast(texts, root=0)
        if MPI.COMM_WORLD.rank == 0:
            notes = report.manifest["engine"].get("notes", [])
            assert [n for n in notes if "stopped too soon" in n] == texts
        return texts

    return slab


@pytest.mark.parametrize("width", ["1e-6", "1e-8"])
def test_a_switch_narrower_than_the_step_test_is_told(width: str, said: Said) -> None:
    [text] = said(f"narrow_{width[-1]}", width, STATIONARY)
    assert text.startswith("study main, step 1: Newton's method stopped too soon: ")


@pytest.mark.parametrize("width", ["1", "1e-2", "1e-4"])
def test_a_switch_that_is_solved_is_not_told(width: str, said: Said) -> None:
    assert said(f"wide_{width[-1]}", width, STATIONARY) == []


@pytest.mark.parametrize("step", [FIXED, ADAPTIVE], ids=["fixed", "adaptive"])
def test_a_transient_step_is_told_once(
    step: str, said: Said, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every solve is taken as ended too early here, whatever is left of its residual."""
    ended = []

    def early(start: float, final: float, round_off: float) -> bool:
        ended.append(final)
        return True

    monkeypatch.setattr(nonlinear, "early_step_stop", early)
    monkeypatch.setattr(nonlinear, "POOR_DECREASE", 0.0)
    monkeypatch.setattr(nonlinear, "ROUND_OFF", 0.0)
    texts = said("steps_" + ("adaptive" if "adaptive" in step else "fixed"), "1", step)
    if ended:
        [text] = texts
        assert "stopped too soon at t = " in text
    else:
        pytest.fail("no solve was ended by its step")


def test_a_refused_time_step_is_not_told(said: Said, monkeypatch: pytest.MonkeyPatch) -> None:
    """The warning of an attempt waits until the step is accepted."""
    judge = StepController.judge
    told: list[bool] = []

    def refuse(self: StepController, taken: float, error: float, order: int) -> bool:
        told.append(len(told) < 2)
        return judge(self, taken, 1e3 if told[-1] else error, order)

    def early(start: float, final: float, round_off: float) -> bool:
        return len(told) < 2

    monkeypatch.setattr(StepController, "judge", refuse)
    monkeypatch.setattr(nonlinear, "early_step_stop", early)
    monkeypatch.setattr(nonlinear, "POOR_DECREASE", 0.0)
    monkeypatch.setattr(nonlinear, "ROUND_OFF", 0.0)
    assert said("refused", "1", ADAPTIVE) == []
    assert len(told) > 2


@pytest.mark.parametrize("width", ["1", "1e-2"])
def test_a_steady_state_goes_on(width: str, said: Said, monkeypatch: pytest.MonkeyPatch) -> None:
    """Solves that start on the solution: none fails, wherever its residual is."""
    ended = []
    look = nonlinear.NewtonSolver.made_no_step

    def watched(self: nonlinear.NewtonSolver, done: nonlinear.NewtonStatistics) -> bool:
        ended.append(self.problem.solver.getConvergedReason())
        return look(self, done)

    monkeypatch.setattr(nonlinear.NewtonSolver, "made_no_step", watched)
    said(f"steady_{width[-1]}", width, STEADY)
    assert ended.count(4) > 5  # by the step


def unsolved(monkeypatch: pytest.MonkeyPatch, times: int) -> list[bool]:
    """Take the next ``times`` solves that Newton's step ends as ones that made no step."""
    taken: list[bool] = []

    def refused(iterations: int, step: float, size: float) -> bool:
        taken.append(len(taken) < times)
        return taken[-1]

    monkeypatch.setattr(nonlinear, "not_solved", refused)
    monkeypatch.setattr(nonlinear, "ROUND_OFF", 0.0)
    monkeypatch.setattr(nonlinear, "JITTER", 0.0)
    return taken


def test_an_adaptive_step_that_is_not_solved_is_retried(
    write_model: Callable[[str, str], Path], shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mpi4py import MPI

    def finished(name: str) -> tuple[int, float]:
        text = MODEL.format(name=name, width="1", step=ADAPTIVE) + MEAN
        path = write_model(name, text)
        report = run(path, shared_dir / name)
        assert report.ok, report.problems
        if MPI.COMM_WORLD.rank:
            return 0, 0.0
        mean = [
            q["value"]
            for q in report.manifest["region_quantities"]
            if q["name"] == "mean_temperature"
        ][-1]
        return report.manifest["engine"]["time_steps_failed"], mean

    plain, mean = finished("retried_plain")
    taken = unsolved(monkeypatch, 1)
    retried, same = finished("retried")
    assert any(taken)
    if MPI.COMM_WORLD.rank == 0:
        assert retried == plain + 1
        assert same == pytest.approx(mean, rel=1e-3)
