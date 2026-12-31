"""Two 3D flows against NGSolve and published values (ADR 0054).

Coarse runs of ``benchmarks/validation/flow_3d_open_reference``: a cylinder across a square duct
(DFG 3D-1Z) and air in a cube heated on one side. The tolerances are about twice the differences
measured on 2026-12-30 (README of the case), which fall as the mesh is refined; the
finer runs are made by hand.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

OPEN = Path(__file__).parents[4] / "benchmarks/validation/flow_3d_open_reference/reference_open"
# case, run -> the largest difference allowed by kind of quantity (``compare.py``)
CASES: dict[tuple[str, str], dict[str, float]] = {
    ("duct", "h20"): {"drag": 1.5e-3, "pressure_drop": 0.14, "u": 8e-2},
    ("cube_1e4", "n4"): {"nusselt": 6e-2, "largest_ux": 3e-2, "largest_uz": 7e-2, "T": 8e-2},
}


@pytest.mark.parametrize(("case", "name"), CASES, ids=["_".join(c) for c in CASES])
def test_flow_3d(
    case: str,
    name: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "path", list(sys.path))  # compare.py adds its folders
    spec = importlib.util.spec_from_file_location("flow_3d_compare", OPEN / "compare.py")
    assert spec is not None and spec.loader is not None
    compare = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(compare)
    from mpi4py import MPI

    out = shared_dir / "out"
    report = run(write_model(name, compare.flows.variant(case, name)), out)
    assert report.ok, [str(p) for p in report.problems]
    world = MPI.COMM_WORLD  # rank 0 writes the files
    summary = world.bcast(compare.tools.omphys_summary(out) if world.rank == 0 else None, root=0)
    values = compare.flat(compare.from_summary(case, summary))
    reference = compare.yardstick(case, compare.tools.read_json(compare.NGSOLVE))
    found = compare.largest(values, reference)
    found.pop("lift", None)  # 1/650 of the drag: it needs the finer meshes
    print(case, name, {kind: f"{gap:+.1e}" for kind, gap in found.items()}, flush=True)
    assert set(found) == set(CASES[case, name])
    for kind, gap in found.items():
        assert abs(gap) < CASES[case, name][kind], kind
