"""Global variables and events (ADR 0043): an analytical sawtooth.

``a`` grows as ``t`` (``da/dt = 1``); the global ``G`` is reset to ``a`` every
0.3 s, read at a probe or as the maximum over a region, so ``a - G`` is a sawtooth
of period 0.3 s and ``q`` with ``dq/dt = G`` is ``sum of G times the time it
held``: ``q(1) = 0.3*0.3 + 0.6*0.3 + 0.9*0.1 = 0.36``. Steps of 0.25 s, so the
stepper must land on 0.3, 0.6 and 0.9 s; the output instants stay 0.25, 0.5,
0.75 and 1. The carrier reads ``G`` as its source and in its diffusion
(``-u'' = G``, so ``u(0.8) = 0.48 G`` when quasi-static). Carriers: a
quasi-static ``pde`` and a transient one (backward Euler and adaptive). Serial
and ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import zlib
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: saw
geometry:
  space: 1d
  regions: [left, right]
  boundaries: [start, end]
  source:
    primitive: interval
    layers: {{left: 0.5 m, right: 0.5 m}}
    sides: {{start: xmin, end: xmax}}
mesh: {{max_size: 0.1 m}}
materials: {{}}
physics:
  u:
    type: pde
    equation:
      form: coefficient
      field: u
      unit: "1"
      source_unit: 1/m^2
      coefficients:
        diffusion: {{expression: "1 + G - G"}}
        source: {{expression: "G*1[1/m^2]"}}{damping}
    boundary_conditions:
      - {{type: dirichlet, boundaries: start, u: 0}}
    {initial}
studies:
  main: {{steps: [{{type: transient, span: {{end: 1 s, step: 0.25 s}}{adaptive}}}]}}
probes:
  at: {{point: [0.8 m]}}
state_variables:
  a: {{physics: u, rate: "1[1/s]", initial: 0}}
  q: {{physics: u, rate: "G/1[s]", initial: 0}}
global_variables:
  G: {{unit: "1", initial: 0}}
events:
  reset:
    physics: u
    set: G
    value: "a"
    {where}
output:
  region_integrals:
    saw: {{expression: "a - G", operation: mean, physics: u, regions: right}}
"""

PROBE = "at: {start: 0.3 s, period: 0.3 s}\n    probe: at"
REGION = "at: {times: [0.3 s, 0.6 s, 0.9 s]}\n    region: right\n    aggregate: max"
QUASI_STATIC = {"damping": "", "initial": "", "adaptive": ""}
TRANSIENT = {"damping": "\n        damping: 1 s/m^2", "initial": "initial: {u: 0}", "adaptive": ""}
ADAPTIVE = {**TRANSIENT, "adaptive": ", adaptive: {tolerance: 1e-3}"}


@pytest.mark.parametrize(
    ("where", "carrier"),
    [(PROBE, QUASI_STATIC), (REGION, QUASI_STATIC), (PROBE, TRANSIENT), (REGION, ADAPTIVE)],
    ids=["probe-quasi-static", "region-quasi-static", "probe-transient", "region-adaptive"],
)
def test_a_sawtooth_reset_by_events(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    where: str,
    carrier: dict[str, str],
) -> None:
    from mpi4py import MPI

    text = MODEL.format(where=where, **carrier)
    name = f"saw_{zlib.crc32(text.encode()):08x}"  # the same on every process
    report = run(write_model(name, text), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    changes = report.result.info["events"]
    assert [round(c["time_s"], 12) for c in changes] == [0.3, 0.6, 0.9]
    assert [c["value"] for c in changes] == pytest.approx([0.3, 0.6, 0.9], rel=1e-12)
    assert {c["variable"] for c in changes} == {"G"}
    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        folder = shared_dir / name
        with (folder / "main_u_regions.csv").open(encoding="utf-8", newline="") as f:
            saw = {
                round(float(r["time [s]"]), 9): float(r["value"])
                for r in csv.DictReader(f)
                if r["quantity"] == "saw" and r["region"] == "right"
            }
        with (folder / "main_u_q_probes.csv").open(encoding="utf-8", newline="") as f:
            q = {round(float(r["time [s]"]), 9): float(r["q [1]"]) for r in csv.DictReader(f)}
        with (folder / "main_u_probes.csv").open(encoding="utf-8", newline="") as f:
            u = {
                round(float(r["time [s]"]), 9): float(r["u [1]"])
                for r in csv.DictReader(f)
                if r["probe"] == "at"
            }
        rows = (saw, q, u)
    saw, q, u = comm.bcast(rows, root=0)
    print(f"sawtooth: a - G {saw}, q {q}")
    assert sorted(saw) == [0.0, 0.25, 0.5, 0.75, 1.0]  # the output instants only
    expected = {0.0: 0.0, 0.25: 0.25, 0.5: 0.2, 0.75: 0.15, 1.0: 0.1}
    for t, value in expected.items():
        assert saw[t] == pytest.approx(value, abs=1e-12)
    assert q[1.0] == pytest.approx(0.36, abs=1e-12)
    assert q[0.5] == pytest.approx(0.3 * 0.2, abs=1e-12)
    if carrier is QUASI_STATIC:  # -u'' = G, u(0) = 0, u'(1) = 0: u(0.8) = 0.48 G, nodally exact
        for t, held in {0.25: 0.0, 0.5: 0.3, 0.75: 0.6, 1.0: 0.9}.items():
            assert u[t] == pytest.approx(0.48 * held, abs=1e-10)


def test_event_problems(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    text = MODEL.format(where="at: {start: 0.3 s, period: 0.3 s}\n    probe: nowhere",
                        **QUASI_STATIC)  # fmt: skip
    report = run(write_model("saw_bad", text.replace("set: G", "set: H")), shared_dir / "bad")
    problems = "\n".join(str(p) for p in report.problems)
    assert "H is not a global variable" in problems
    assert "nowhere is not a point probe" in problems
