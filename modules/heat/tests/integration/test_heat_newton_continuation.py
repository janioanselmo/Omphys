"""Newton's method falls back to pseudo-transient continuation where it stagnates.

The reproducer: a 10 cm plate held at 300 K on one side and heated by
radiation from a 2000 K surrounding on the other, with a conductivity
tabulated from 1 W/(m K) at 300 K to 1000 W/(m K) at 1000 K (constant outside
the table), started from 10 K. There the conductivity is constant, so the
Jacobian misses its rise; Newton's method with the backtracking line search
stagnates (steps of 1e-4 of the Newton step) and fails, as it did before the
fallback. With the fallback it converges to the same discrete solution as
Newton's method from a good start, and that solution matches the 1D Kirchhoff
solution: phi(T_s) / L = sigma (T_amb^4 - T_s^4), phi(T) = integral of k from
300 K to T.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run
from omphys_heat.infrastructure.fenicsx.formulation import STEFAN_BOLTZMANN as SIGMA

pytestmark = pytest.mark.integration

LENGTH, T_COLD, T_AMB = 0.1, 300.0, 2000.0  # m, K, K
K_LOW, K_HIGH, T_HIGH = 1.0, 1000.0, 1000.0  # k(T_COLD), k(T_HIGH) in W/(m*K); K

PLATE = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [plate]
  boundaries: [cold, hot]
  source: {{primitive: rectangle, size: [10 cm, 10 cm], sides: {{cold: xmin, hot: xmax}}}}
mesh: {{max_size: 2 cm}}
materials:
  m:
    regions: plate
    properties:
      thermal_conductivity:
        table: {{temperature: [300 K, 1000 K], value: [1 W/(m*K), 1000 W/(m*K)]}}
      density: 1000 kg/m^3
      heat_capacity: 1000 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: cold, temperature: 300 K}}
      - {{type: radiation, boundaries: hot, emissivity: 1, ambient_temperature: 2000 K}}
    initial: {{temperature: {initial}}}
studies:
  main: {{steps: [{step}]}}
"""


def _kirchhoff_face() -> float:
    """Temperature of the radiating face where conduction equals the absorbed radiation."""
    slope = (K_HIGH - K_LOW) / (T_HIGH - T_COLD)

    def imbalance(t: float) -> float:
        d = t - T_COLD
        conducted = (K_LOW * d + 0.5 * slope * d * d) / LENGTH
        return conducted - SIGMA * (T_AMB**4 - t**4)

    low, high = T_COLD, T_HIGH
    for _ in range(200):
        middle = 0.5 * (low + high)
        low, high = (middle, high) if imbalance(middle) < 0 else (low, middle)
    return 0.5 * (low + high)


def _solve(
    write_model: Callable[[str, str], Path],
    out: Path,
    name: str,
    initial: str,
    step: str = "{type: stationary}",
) -> tuple[float, dict[str, Any]]:
    """Run the plate; return the highest temperature (K) and the engine manifest."""
    path = write_model(name, PLATE.format(name=name, initial=initial, step=step))
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    [field] = report.result.fields if report.result else []
    return field.maximum, dict(report.manifest["engine"])


def test_stationary_start_far_off_needs_and_passes_the_continuation(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    good, plain = _solve(write_model, shared_dir / "good", "good_start", "600 K")
    assert plain["newton_strategy"] == "line_search"
    assert "newton_continued" not in plain

    far, engine = _solve(write_model, shared_dir / "far", "far_start", "10 K")
    assert engine["newton_strategy"] == "line_search+pseudo_transient"
    assert engine["newton_continued"] == 1
    assert 1 <= engine["newton_pseudo_steps"] <= 100
    assert far == pytest.approx(good, rel=1e-9)  # the same discrete solution
    assert far == pytest.approx(_kirchhoff_face(), rel=2e-4)  # P1, 2 cm mesh: ~7e-5


EQUILIBRIUM = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [plate]
  boundaries: [cold, hot]
  source: {{primitive: rectangle, size: [10 cm, 10 cm], sides: {{cold: xmin, hot: xmax}}}}
mesh: {{max_size: 2 cm}}
materials:
  m:
    regions: plate
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 1000 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: cold, temperature: 300 K}}
      - {{type: radiation, boundaries: hot, emissivity: 1, ambient_temperature: 300 K}}
    initial: {{temperature: {initial}}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def test_stationary_absurd_start_is_not_taken_for_converged(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    # Wall and surroundings at 300 K: the solution is 300 K everywhere. From
    # 1e5 K the residual starts at ~1e11 W, and SNES's relative tolerance alone
    # (1e-8 of that) stopped at a field of up to ~717 K and called it converged.
    path = write_model("absurd_start", EQUILIBRIUM.format(name="absurd_start", initial="1e5 K"))
    report = run(path, shared_dir / "absurd")
    assert report.ok, [str(p) for p in report.problems]
    [field] = report.result.fields if report.result else []
    assert field.maximum == pytest.approx(T_COLD, rel=1e-9)
    assert field.minimum == pytest.approx(T_COLD, rel=1e-9)


def test_transient_step_from_far_off_uses_the_continuation_and_reaches_steady_state(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    steady, _ = _solve(write_model, shared_dir / "steady", "steady", "600 K")
    step = "{type: transient, span: {end: 1e7 s, step: 1e6 s}, scheme: crank_nicolson}"
    final, engine = _solve(write_model, shared_dir / "warm", "warm_up", "10 K", step)
    assert engine["newton_strategy"] == "line_search+pseudo_transient"
    assert engine["newton_continued"] >= 1
    assert final == pytest.approx(steady, rel=1e-9)


def test_adaptive_transient_from_far_off_shrinks_the_step_instead_of_continuing(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """ADR 0023, answer 3: in adaptive steps a failed Newton solve shrinks the step."""
    steady, _ = _solve(write_model, shared_dir / "asteady", "asteady", "600 K")
    step = (
        "{type: transient, span: {end: 1e7 s, step: 1e7 s}, scheme: backward_euler, "
        "adaptive: {tolerance: 1e-3, initial_step: 1e6 s}}"
    )
    final, engine = _solve(write_model, shared_dir / "awarm", "awarm", "10 K", step)
    assert engine["time_steps_failed"] >= 1  # the far-off first step does not converge
    assert engine.get("newton_continued", 0) == 0  # shrinking the step was enough
    assert final == pytest.approx(steady, rel=1e-6)
