"""The example ``examples/species/reactive_channel`` against its closed form (README)."""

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
