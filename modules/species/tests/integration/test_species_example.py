"""The examples in ``examples/species`` against their closed forms (README)."""

from __future__ import annotations

import math
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EXAMPLE = Path(__file__).parents[4] / "examples" / "species" / "reactive_channel" / "model.yaml"


def test_reactive_channel_matches_the_plug_flow_solution(
    shared_dir: Path, probe_rows: Callable[[Path], list[dict[str, str]]]
) -> None:
    from mpi4py import MPI

    u, d, k, length, height = 1e-3, 1e-6, 1e-3, 1.0, 0.1
    root = math.sqrt(u * u + 4 * k * d)
    l1, l2 = (u + root) / (2 * d), (u - root) / (2 * d)
    c_end = math.exp(l2 * length) * (1 - l2 / l1)
    path = shared_dir / "model.yaml"
    if MPI.COMM_WORLD.rank == 0:
        shutil.copy(EXAMPLE, path)
    MPI.COMM_WORLD.barrier()
    out = shared_dir / "out"
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    flows = {q.boundary: q.value for q in report.result.boundary_quantities}
    rows = probe_rows(out / "steady_species_probes.csv")
    outlet = float(rows[-1]["concentration [mol/m**3]"])
    print(f"reactive channel: c(L) {outlet!r} exact {c_end!r}; flows {flows}")
    assert outlet == pytest.approx(c_end, rel=2e-3)
    assert flows["outlet"] == pytest.approx(u * c_end * height, rel=2e-3)
    assert flows["inlet"] == pytest.approx(-(u - d * l2) * height, rel=2e-3)


TWO_SPECIES = EXAMPLE.parents[1] / "consecutive_reactions" / "model.yaml"


def test_consecutive_reactions_match_the_slab_solution(
    shared_dir: Path, probe_rows: Callable[[Path], list[dict[str, str]]]
) -> None:
    from mpi4py import MPI

    c0, length, d_a, d_b, k1, k2 = 2.0, 1e-3, 1e-9, 5e-10, 4e-3, 1e-3
    m1, m2 = math.sqrt(k1 / d_a), math.sqrt(k2 / d_b)
    alpha = k1 * c0 / (math.cosh(m1 * length) * (k2 - d_b * m1**2))

    def exact(x: float) -> tuple[float, float]:
        a = c0 * math.cosh(m1 * (length - x)) / math.cosh(m1 * length)
        b = alpha * (
            math.cosh(m1 * (length - x))
            - math.cosh(m1 * length) * math.cosh(m2 * (length - x)) / math.cosh(m2 * length)
        )
        return a, b

    path = shared_dir / "model.yaml"
    if MPI.COMM_WORLD.rank == 0:
        shutil.copy(TWO_SPECIES, path)
    MPI.COMM_WORLD.barrier()
    out = shared_dir / "out"
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    flows = {(q.physics, q.boundary): q.value for q in report.result.boundary_quantities}
    xs = [0.25 * length * n for n in range(5)]
    a = [float(r["c_a [mol/m**3]"]) for r in probe_rows(out / "steady_a_probes.csv")]
    b = [float(r["c_b [mol/m**3]"]) for r in probe_rows(out / "steady_b_probes.csv")]
    inflow_a = d_a * c0 * m1 * math.tanh(m1 * length)
    slope_b = -m1 * math.sinh(m1 * length) + m2 * math.cosh(m1 * length) * math.tanh(m2 * length)
    outflow_b = d_b * alpha * slope_b
    print(f"consecutive reactions: c_a {a} c_b {b}; flows {flows}")
    assert a == pytest.approx([exact(x)[0] for x in xs], rel=1e-6)
    assert b == pytest.approx([exact(x)[1] for x in xs], rel=1e-5, abs=1e-9)
    assert flows[("a", "surface")] == pytest.approx(-inflow_a, rel=1e-6)
    assert flows[("b", "surface")] == pytest.approx(outflow_b, rel=1e-5)
