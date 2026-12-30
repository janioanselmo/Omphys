"""Buckling, large strains and motion against exact answers and NGSolve (ADR 0054).

Coarse runs of ``benchmarks/validation/solid_open_reference``. The tolerances are about twice the
differences measured on 2026-12-30 (README of the case), which fall as the mesh and the time
step are refined. The 3D bars and the finer runs are made by hand.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

OPEN = Path(__file__).parents[4] / "benchmarks/validation/solid_open_reference/reference_open"
# case, variant -> the largest difference allowed by kind of quantity (``compare.py``)
CASES: dict[tuple[str, str], dict[str, float]] = {
    ("ring", "h4"): {"factor": 2e-3},
    ("ring_fluid", "h4"): {"factor": 2e-3},
    ("shell_fluid", "h20"): {"factor": 6e-2},
    ("beam", "h8"): {"factor": 6e-2},
    ("plate", "h8"): {"factor": 0.2, "frequency": 6e-2, "loaded": 7e-2},
    ("tube", "h2"): {"u": 3e-5, "hoop": 6e-3, "pressure": 1.2e-2, "force": 7e-5},
    ("cylinder", "h2"): {"u": 3e-5, "hoop": 2e-3, "force": 1.3e-4},
    ("cook", "h4"): {"u": 3e-3, "s": 2e-2},
    ("cook_rubber", "h4"): {"u": 6e-3, "s": 1.1e-2},
    ("membrane", "h1000"): {"frequency": 7e-3},
    ("pulse", "h2"): {"u": 3.2e-2},
    ("knock", "h500_dt"): {"u": 3e-2},
    ("swing", "h2.5"): {"u": 9e-2, "kinetic": 3e-2, "strain": 5e-2},
}


@pytest.mark.parametrize(("case", "variant"), CASES, ids=["_".join(c) for c in CASES])
def test_solid(
    case: str,
    variant: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "path", list(sys.path))  # compare.py adds its folders
    spec = importlib.util.spec_from_file_location("solid_open_compare", OPEN / "compare.py")
    assert spec is not None and spec.loader is not None
    compare = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(compare)
    from mpi4py import MPI

    name = f"{case}_{variant}"
    report = run(write_model(name, compare.solids.variant(case, variant)), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    world = MPI.COMM_WORLD  # rank 0 writes the files
    values = world.bcast(
        compare.from_run(shared_dir / name)["values"] if world.rank == 0 else None, root=0
    )
    reference = compare.yardstick(case, compare.tools.read_json(compare.NGSOLVE))
    if case == "ring":  # a linear buckling step has no pressure that follows the wall
        del reference["factor_following"]
    assert set(reference) <= set(values)
    found = compare.largest(values, reference)
    print(name, {kind: f"{gap:+.1e}" for kind, gap in found.items()}, flush=True)
    assert set(found) == set(CASES[case, variant])
    for kind, gap in found.items():
        assert abs(gap) < CASES[case, variant][kind], kind
