"""An adaptive step whose matrix is singular is tried again, smaller, and the run goes on.

``u' = u`` with backward Euler has the matrix ``(1/dt - 1) M``, zero for the first step of 1 s and
sound for any other. PETSc kept the factor that failed, and the next solve broke off the run with
an error about its own state (ADR 0029).

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: singular_step
geometry:
  space: 1d
  regions: [line]
  boundaries: [left, right]
  source: {primitive: interval, size: [1 m], sides: {left: xmin, right: xmax}}
mesh: {max_size: 0.1 m}
physics:
PHYSICS
studies:
  main:
    steps:
      - type: transient
        span: {end: 2 s, step: 2 s}
        scheme: backward_euler
        adaptive: {tolerance: 1e-3, initial_step: 1 s}
STRATEGY
output:
  region_integrals:
    mean: {expression: u, operation: mean}
"""
FIELD = """\
  NAME:
    type: pde
    equation:
      form: coefficient
      field: NAME
      unit: 1
      source_unit: 1/s
      coefficients:
        damping: 1
        diffusion: {expression: "0[m^2/s]*NAME"}
        absorption: {expression: "-1[1/s]*(1 + 1e-30*OTHER)"}
    initial: {NAME: 1}
"""


@pytest.mark.parametrize("strategy", ["", "segregated", "monolithic"], ids=["one", "seg", "mono"])
def test_a_singular_step_is_retried(
    strategy: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    from mpi4py import MPI

    fields = [("u", "v"), ("v", "u")] if strategy else [("u", "u")]
    text = MODEL.replace(
        "PHYSICS\n", "".join(FIELD.replace("NAME", a).replace("OTHER", b) for a, b in fields)
    ).replace("STRATEGY", f"        coupling_strategy: {strategy}" if strategy else "")
    report = run(write_model("singular", text), shared_dir / "singular")
    assert report.ok, report.problems
    if MPI.COMM_WORLD.rank == 0:
        assert report.manifest["engine"]["time_steps_failed"] >= 1
        [found] = [q["value"] for q in report.manifest["region_quantities"]][-1:]
        assert found == pytest.approx(math.exp(2), rel=0.05)
