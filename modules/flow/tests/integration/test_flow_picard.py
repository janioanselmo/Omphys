"""Picard iterations before Newton's method in a stationary flow (ADR 0033).

They change how the solution is reached: it is compared with that of the run without them. The
model is ``examples/flow/lid_driven_cavity``; holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.infrastructure.fenicsx import fields
from omphys.interfaces.api import RunReport

pytestmark = pytest.mark.integration

Solve = Callable[[str, str], tuple[RunReport, dict[str, Any]]]

POINTS = [(x, y) for x in (1.3, 3.7, 5.2, 8.9) for y in (0.9, 3.1, 6.4, 9.3)]  # mm

EXAMPLE = Path(__file__).parents[4] / "examples" / "flow" / "lid_driven_cavity" / "model.yaml"


def _cavity(reynolds: float, cells: int, picard: int = 0, more: str = "") -> str:
    text = EXAMPLE.read_text(encoding="utf-8").split("probes:")[0]
    for old, new in (
        ("viscosity: 1 mPa*s", f"viscosity: {0.1 / reynolds!r} Pa*s"),
        ("max_size: 0.25 mm", f"max_size: {10 / cells!r} mm"),
        (
            "{type: stationary}",
            f"{{type: stationary, solver: {{picard_iterations: {picard}{more}}}}}",
        ),
    ):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    points = (f"  p{i}: {{point: [{x} mm, {y} mm]}}\n" for i, (x, y) in enumerate(POINTS))
    return text + "probes:\n" + "".join(points)


def _info(report: RunReport) -> dict[str, Any]:
    assert report.result is not None
    return dict(report.result.info)


def _values(report: RunReport) -> dict[str, list[float]]:
    """Components of the velocity and the pressure at the points, over the largest of each."""
    assert report.result is not None
    found: dict[str, list[float]] = {"velocity": [], "pressure": []}
    for probe in report.result.probes:
        if probe.field == "velocity":
            found["velocity"] += [low for _, low, _ in probe.components]
        elif probe.field == "pressure":
            found["pressure"].append(probe.minimum)
    assert len(found["velocity"]) == 2 * len(found["pressure"]) == 2 * len(POINTS)
    return found


def _differ(a: RunReport, b: RunReport) -> float:
    """Largest difference at the points, relative to the largest value of each field."""
    one, other = _values(a), _values(b)
    return max(
        max(abs(x - y) for x, y in zip(one[name], other[name], strict=True))
        / max(abs(x) for x in one[name])
        for name in one
    )


def test_they_take_the_place_of_the_continuation(solve: Solve) -> None:
    """At Re 2000 Newton's method fails from the Stokes flow, and not from their result."""
    report, _ = solve("default", _cavity(2000, 20))
    before, usual = report, _info(report)
    report, _ = solve("picard", _cavity(2000, 20, 30))
    info = _info(report)
    print({k: (usual.get(k), info.get(k)) for k in info if k.startswith(("newton", "picard"))})
    assert usual["newton_continued"] == 1
    assert "picard_iterations" not in usual
    assert "newton_continued" not in info
    assert 1 < info["picard_iterations"] <= 30
    assert info["newton_iterations"] < usual["newton_iterations"] / 5
    assert _differ(before, report) < 1e-7


def test_on_their_own_they_reach_the_same_flow(
    solve: Solve, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Taken to the end, at Re 100: Newton's method moves the velocity by round-off only."""
    import numpy as np
    from mpi4py import MPI

    monkeypatch.setattr(fields, "PICARD_CHANGE", 1e-11)
    monkeypatch.setattr(fields, "PICARD_NEAR", 0.0)
    kept, take = [], fields.take_picard

    def keeping(context: Any, forms: Any, u: list[Any], *rest: Any) -> tuple[int, bool]:
        taken, _ = take(context, forms, u, *rest)
        kept.extend([u[0], u[0].x.array.copy()])
        return taken, True

    monkeypatch.setattr(fields, "take_picard", keeping)
    report, _ = solve("picard", _cavity(100, 12, 60))
    assert _info(report)["picard_iterations"] < 60
    velocity, result = kept
    moved = float(np.abs(velocity.x.array - result).max(initial=0.0))
    assert MPI.COMM_WORLD.allreduce(moved, op=MPI.MAX) < 1e-9 * 0.01  # m/s, of the lid


def test_a_bad_result_of_theirs_loses_nothing(
    solve: Solve, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Newton's method fails from it, and the run goes on as without them; a note says so."""

    def spoiled(context: Any, forms: Any, u: list[Any], *_: Any) -> tuple[int, bool]:
        u[0].x.array[:] *= -1e4
        return 7, True

    before, _ = solve("default", _cavity(400, 12))
    monkeypatch.setattr(fields, "take_picard", spoiled)
    report, _ = solve("picard", _cavity(400, 12, 30, ", max_iterations: 8"))
    info = _info(report)
    assert info["picard_iterations"] == 7
    assert any(
        "the 7 Picard iterations did not settle, or Newton's method" in note
        for note in info["notes"]
    )
    assert _differ(before, report) < 1e-7


def test_few_iterations_that_do_not_settle_are_left(solve: Solve) -> None:
    """At Re 2000 the velocity still changes by 40 % in the second one."""
    report, _ = solve("picard", _cavity(2000, 20, 2))
    info = _info(report)
    assert info["picard_iterations"] == 2
    assert info["newton_continued"] == 1
    assert any("the 2 Picard iterations did not settle" in note for note in info["notes"])


STEP = """\
schema_version: 1
name: step
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [inlet, outlet, walls]
  source:
    primitive: rectangle
    size: [12 m, 2 m]
    sides: {inlet: xmin, outlet: xmax, walls: [ymin, ymax]}
mesh: {max_size: 0.25 m}
materials:
  m: {regions: fluid, properties: {density: 1 kg/m^3, dynamic_viscosity: 5 mPa*s}}
physics:
  flow:
    type: laminar_flow
    boundary_conditions:
      - {type: wall, boundaries: walls}
      - {type: outlet, boundaries: outlet}
      - type: inlet_velocity
        boundaries: inlet
        velocity_x: {expression: "if(y > 1[m], 6*(y/1[m] - 1)*(2 - y/1[m]), 0)*1[m/s]"}
studies: {main: {steps: [{type: stationary, solver: {picard_iterations: PICARD}}]}}
probes:
"""


def test_behind_a_step_they_are_taken_until_they_settle(solve: Solve) -> None:
    """The change stops falling for a while, near 9 %, and falls again."""
    points = (f"  p{i}: {{point: [{x} m, {y / 5} m]}}\n" for i, (x, y) in enumerate(POINTS))
    text = STEP + "".join(points)
    before, _ = solve("default", text.replace("PICARD", "0"))
    report, _ = solve("picard", text.replace("PICARD", "100"))
    info = _info(report)
    print(info["picard_iterations"], info["newton_iterations"])
    assert info["newton_iterations"] <= 5
    assert info["picard_iterations"] > 10
    assert _differ(before, report) < 1e-7


def test_a_flow_without_inertia_has_none(solve: Solve) -> None:
    text = _cavity(100, 8, 5).replace("type: laminar_flow", "type: laminar_flow\n    " + STOKES)
    report, _ = solve("stokes", text)
    info = _info(report)
    assert "picard_iterations" not in info
    assert any("solver.picard_iterations was not used" in note for note in info["notes"])


STOKES = 'options: {inertia: "false"}'


def test_with_the_iterative_solver(solve: Solve) -> None:
    """The preconditioner follows the velocity that the iterations hold."""
    before, _ = solve("direct", _cavity(200, 20))
    report, _ = solve("picard", _cavity(200, 20, 30, ", linear_solver: iterative"))
    info = _info(report)
    print({k: v for k, v in info.items() if k.startswith(("newton", "picard"))})
    assert info["picard_iterations"] > 1
    assert info["newton_iterations"] <= 4
    assert _differ(before, report) < 1e-5
