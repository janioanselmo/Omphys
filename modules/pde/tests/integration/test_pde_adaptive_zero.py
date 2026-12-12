"""Adaptive steps on a field that starts at zero and crosses it: absolute tolerance (ADR 0023).

Manufactured solution ``u = sin(pi x) g(t)``, ``g = 4 t^2 (0.5 - t)``, of
``u_t - u_xx = f`` on (0, 1) m with ``u = 0`` at both ends and at ``t = 0``:
the field starts from zero (as a voltage at the onset of a pulse) and crosses
it at ``t = 0.5 s``. From ``u = 0`` the step-doubling estimate of backward
Euler and the size of the field are both ``~h^2``, so their ratio stays near
1/3 however small the step: relative to the field alone no step passes and the
controller falls to ``min_step`` at ``t = 0`` (the PEF benchmark fell to 7 ps
this way). With ``absolute_tolerance`` a step passes when its error is at most
``atol + rtol max|u|``, and the run ends close to the exact solution at the
probe. With ``output.formats: []`` the run writes no field file, only the
probe and region CSV files and the manifest. Serial and ``mpirun -n 2``.

Measured (serial, rtol 1e-4): relative only, "fell below min_step (1e-07 s) at
t = 0 s: the error estimate 0.333"; ``absolute_tolerance`` 1e-6 / 1e-5 / 1e-4:
448 / 285 / 129 steps, the smallest 5.7e-4 / 1.2e-3 / 2.5e-3 s, the probe
within 2.0e-3 / 2.0e-3 / 2.7e-3 of g(t) at the output instants (the rtol part
dominates at t = 1 s, where |g| = 2).
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: touch_zero
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {{primitive: interval, size: [1 m], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: 0.05 m}}
materials: {{}}
physics:
  u:
    type: pde
    discretization: {{degree: 2}}
    equation:
      form: coefficient
      field: u
      unit: "1"
      source_unit: 1/m^2
      coefficients:
        damping: 1 s/m^2
        diffusion: 1
        source:
          expression: >-
            sin(pi*x/1[m])*(4*t/1[s] - 12*(t/1[s])^2
            + 4*pi^2*(t/1[s])^2*(0.5 - t/1[s]))*1[1/m^2]
    boundary_conditions:
      - {{type: dirichlet, boundaries: [left, right], u: 0}}
    initial: {{u: 0}}
studies:
  main:
    steps:
      - type: transient
        span: {{end: 1 s, step: 0.25 s}}
        scheme: backward_euler
        adaptive: {{tolerance: 1e-4, min_step: 1e-7 s{absolute}}}
probes:
  centre: {{point: [0.5 m]}}
output:
  formats: []
  region_aggregates: [u]
  region_integrals:
    mean_u: {{expression: "u", operation: mean, physics: u}}
"""


def _exact(t: float) -> float:
    return 4 * t**2 * (0.5 - t)


def test_absolute_tolerance_keeps_the_step_from_and_across_zero(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    from mpi4py import MPI

    report = run(
        write_model("touch_zero_atol", MODEL.format(absolute=", absolute_tolerance: 1e-5")),
        shared_dir / "atol",
    )
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    info = report.result.info
    print(
        f"touch zero, atol: {info['time_steps']} steps, smallest {info['time_step_min_s']:.3g} s"
    )
    assert info["time_step_min_s"] > 1e-4  # no collapse at t = 0 nor near t = 0.5 s
    assert info["time_steps"] < 400
    rows = probe_rows(shared_dir / "atol")
    values = {round(float(r["time [s]"]), 9): float(r["u [1]"]) for r in rows}
    assert sorted(values) == [0.0, 0.25, 0.5, 0.75, 1.0]
    for t, value in values.items():
        assert value == pytest.approx(_exact(t), abs=4e-3), t
    written = [*report.result.files, *(shared_dir / "atol").iterdir()]
    fields = [f.name for f in written if f.suffix in {".xdmf", ".h5", ".bp", ".pvd", ".vtu"}]
    assert fields == []  # output.formats: [] writes no field file
    means = None
    if MPI.COMM_WORLD.rank == 0:  # the region series are still written (ADR 0041)
        with (shared_dir / "atol" / "main_u_regions.csv").open(encoding="utf-8") as stream:
            means = {
                round(float(r["time [s]"]), 9): float(r["value"])
                for r in csv.DictReader(stream)
                if r["quantity"] == "mean_u"
            }
    means = MPI.COMM_WORLD.bcast(means, root=0)
    assert sorted(means) == [0.0, 0.25, 0.5, 0.75, 1.0]
    for t, value in means.items():  # the mean of sin(pi x) over (0, 1) is 2/pi
        assert value == pytest.approx(2 / math.pi * _exact(t), abs=4e-3), t


def test_relative_tolerance_alone_collapses_on_a_field_starting_at_zero(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    report = run(write_model("touch_zero_rtol", MODEL.format(absolute="")), shared_dir / "rtol")
    assert not report.ok
    problems = "\n".join(str(p) for p in report.problems)
    print(f"touch zero, rtol only: {problems}")
    assert "fell below min_step" in problems
    assert "at t = 0 s" in problems
