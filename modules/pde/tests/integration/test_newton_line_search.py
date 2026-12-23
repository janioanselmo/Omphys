"""``solver.line_search`` in whole models: full steps where backtracking gets stuck.

A uniform field with the source ``g(u) = u^3 - 3 u + 3`` and no flux: ``g(u) = 0``, whose
only real root is ``-2.10380340273554``. ``|g|`` has a local minimum, ``g(1) = 1``, where
Newton's method with backtracking stops from ``u = 1.02``. The run then either fails or is
rescued by the continuation, after many more iterations (``u' = g(u)`` runs away from the
root, so a rescue is a lucky jump). The full steps reach the root in a few iterations. The
failure itself is tested on the solver, in ``core/tests/integration/test_newton_solver.py``.

A run that fails also frees its PETSc objects by reference counting, at the same point on
every process: left to Python's cyclic collector, their collective destruction could hang
what the program does next (a sweep, a retry) under MPI.

One physics, a coupled group by both strategies, and a transient step (one step of 1e6 s,
so its solution is the root to about 1e-6) with a periodic condition. Serial and
``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

ROOT = -2.10380340273554

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [bar]
  boundaries: [start, end]
  source: {{primitive: interval, size: [1 m], sides: {{start: xmin, end: xmax}}}}
mesh: {{max_size: 0.25 m}}
materials: {{}}
{constraints}
physics:
  u:
    type: pde
    equation:
      form: coefficient
      field: u
      unit: "1"
      source_unit: 1/s
      coefficients:
        damping: 1
        diffusion: 100 m^2/s
        source: {{expression: "(u^3 - 3*u + 3 {coupled})/1[s]"}}
    initial: {{u: 1.02}}
{second}
studies:
  main:
    {strategy}
    steps: [{step}]
probes:
  at: {{point: [0.3 m]}}
output: {{formats: []}}
"""
SECOND = """\
  follower:
    type: pde
    equation:
      form: coefficient
      field: follower
      unit: "1"
      source_unit: 1/s
      coefficients:
        damping: 1
        diffusion: 1 m^2/s
        absorption: 1 1/s
        source: {expression: "u/1[s]"}
    initial: {follower: 1.05}
"""
PERIODIC = """\
constraints:
  ring: {type: periodic, source: [start], target: [end], translation: [1 m]}
"""
STATIONARY = "{{type: stationary, solver: {{{solver}}}}}"
ADAPTIVE = (
    "{{type: transient, span: {{end: 10 s, step: 5 s}}, scheme: backward_euler, "
    "adaptive: {{tolerance: 1e-3, min_step: 2 s}}, solver: {{{solver}}}}}"
)
ONE_LONG_STEP = (
    "{{type: transient, span: {{end: 1e6 s, step: 1e6 s}}, "
    "scheme: backward_euler, solver: {{{solver}}}}}"
)
CASES: dict[str, dict[str, str]] = {
    "single": {},
    "segregated": {"strategy": "coupling_strategy: segregated"},
    "monolithic": {"strategy": "coupling_strategy: monolithic"},
    "periodic": {"constraints": PERIODIC, "step": ONE_LONG_STEP},
}

FAILURES = {
    **CASES,
    "adaptive": {"step": ADAPTIVE},
    "adaptive_segregated": {"strategy": "coupling_strategy: segregated", "step": ADAPTIVE},
    "adaptive_monolithic": {"strategy": "coupling_strategy: monolithic", "step": ADAPTIVE},
}


def _run(
    write_model: Callable[[str, str], Path], folder: Path, case: str, solver: str, tag: str
) -> Any:
    given = FAILURES[case]
    coupled = "strategy" in given
    text = MODEL.format(
        name=f"{case}_{tag}",
        constraints=given.get("constraints", ""),
        coupled="+ 1e-3*(follower - u)" if coupled else "",
        second=SECOND if coupled else "",
        strategy=given.get("strategy", ""),
        step=given.get("step", STATIONARY).format(solver=solver),
    )
    return run(write_model(f"{case}_{tag}", text), folder / f"{case}_{tag}")


@pytest.mark.parametrize("case", CASES)
def test_backtracking_fails_or_needs_the_continuation(
    write_model: Callable[[str, str], Path], shared_dir: Path, case: str
) -> None:
    report = _run(write_model, shared_dir, case, "", "default")
    if report.ok:
        engine = report.manifest["engine"]
        assert engine["newton_strategy"] == "line_search+pseudo_transient"
        assert engine["newton_line_search"] == "backtracking"
        return
    text = " ".join(str(p) for p in report.problems)
    assert "did not converge" in text
    assert "solver.line_search: basic" in text


@pytest.mark.parametrize("case", CASES)
def test_full_steps_reach_the_root(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
    case: str,
) -> None:
    report = _run(write_model, shared_dir, case, "line_search: basic", "basic")
    assert report.ok, [str(p) for p in report.problems]
    row = probe_rows(shared_dir / f"{case}_basic")[-1]
    value = float(row[next(key for key in row if key.startswith("u ["))])
    engine = report.manifest["engine"]
    print(f"{case}: u {value:.12f}, {engine['newton_iterations']} iterations")
    assert value == pytest.approx(ROOT, abs=2e-6 if case == "periodic" else 1e-6)
    assert engine["newton_line_search"] == "basic"
    assert engine["newton_strategy"] == "line_search"  # no continuation


@pytest.mark.parametrize("case", FAILURES)
def test_a_failed_run_leaves_nothing_to_the_cyclic_collector(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    import gc
    import weakref

    from petsc4py import PETSc

    from omphys.infrastructure.fenicsx import nonlinear

    monkeypatch.setattr(nonlinear, "MAX_PSEUDO_STEPS", 2)
    gc.collect()
    collecting = gc.isenabled()
    gc.disable()
    try:
        report = _run(write_model, shared_dir, case, "max_iterations: 1", "failed")
        assert not report.ok
        assert "did not converge" in " ".join(str(p) for p in report.problems)
        alive = [
            (type(item).__name__, weakref.ref(item))
            for item in gc.get_objects()
            if isinstance(item, PETSc.Object) and item.handle
        ]
        gc.collect()
        left = [name for name, ref in alive if (item := ref()) is None or not item.handle]
    finally:
        if collecting:
            gc.enable()
    assert left == []


def test_the_default_is_backtracking(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """Near the root both converge; naming the default changes nothing."""
    text = MODEL.replace("u: 1.02", "u: -2.5")
    reports = []
    for tag, solver in (("omitted", ""), ("named", "line_search: backtracking")):
        model = text.format(name=f"near_{tag}", constraints="", coupled="", second="",
                            strategy="", step=STATIONARY.format(solver=solver))  # fmt: skip
        report = run(write_model(f"near_{tag}", model), shared_dir / tag)
        assert report.ok, [str(p) for p in report.problems]
        reports.append(report.manifest)
    first, second = (m["engine"] for m in reports)
    assert first["newton_line_search"] == second["newton_line_search"] == "backtracking"
    assert first["newton_iterations"] == second["newton_iterations"]
    assert reports[0]["fields"] == reports[1]["fields"]
