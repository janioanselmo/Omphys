"""Run one case of the performance series with Omphys and write its record (ADR 0055).

Run under MPI by ``run_series.py``, for example::

    mpirun -n 2 python run_omphys.py heat-2d-p1-h0.05-direct --workdir work --record r.json

The record (JSON) has the wall time of each phase (``profiling.py``), the peak memory,
the mesh, the unknowns and the extreme values of the fields (to check that the plain
FEniCSx script solved the same problem).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent


def main(argv: list[str] | None = None) -> int:
    """Run the case; return 0 if the run succeeded."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("case", help="case key, e.g. heat-2d-p1-h0.05-direct")
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--record", help="JSON file of the record (default: stdout)")
    parser.add_argument("--log-view", help="write PETSc's -log_view to this file")
    args = parser.parse_args(argv)

    import petsc4py

    petsc4py.init([sys.argv[0], *(["-log_view", f":{args.log_view}"] if args.log_view else [])])
    sys.path.insert(0, str(HERE))
    from cases import Case, model_yaml
    from mpi4py import MPI
    from profiling import LIBRARY, OMPHYS, PhaseProfiler, write_record

    from omphys.interfaces import api

    case = Case.from_key(args.case)
    comm = MPI.COMM_WORLD
    folder = args.workdir / f"omphys-{case.key}-n{comm.size}"
    model = folder / "model.yaml"
    if comm.rank == 0:
        folder.mkdir(parents=True, exist_ok=True)
        model.write_text(model_yaml(case), encoding="utf-8")
    comm.barrier()

    profiler = PhaseProfiler()
    profiler.instrument(LIBRARY + OMPHYS)
    profiler.start()
    report = api.run(model, folder / "results")
    record = profiler.stop()
    record.update(_summary(report))
    record.update({"tool": "omphys", "case": case.key, **_case_columns(case)})
    write_record(record, args.record)
    return 0 if report.ok else 1


def _case_columns(case: Any) -> dict[str, Any]:
    return {
        "physics": case.physics,
        "dimension": case.dimension,
        "degree": case.degree,
        "size_m": case.size,
        "solver": case.solver,
    }


def _summary(report: Any) -> dict[str, Any]:
    """Mesh, unknowns and field extremes of the run, from its manifest."""
    if not report.ok:
        return {"ok": False, "problems": [str(p.message) for p in report.problems]}
    manifest = report.manifest
    engine = manifest.get("engine", {})
    last: dict[str, dict[str, Any]] = {}
    for field in manifest.get("fields", []):
        last[f"{field['physics']}.{field['name']}"] = field  # the last instant wins
    return {
        "ok": True,
        "cells": manifest["mesh"]["cells"],
        "vertices": manifest["mesh"]["vertices"],
        "dofs": engine.get("unknowns"),
        "time_steps": engine.get("time_steps", 0),
        "newton_iterations": engine.get("newton_iterations"),
        "dolfinx": engine.get("dolfinx"),
        "petsc": engine.get("petsc"),
        "omphys": manifest.get("omphys_version"),
        "fields": {name: [f["min"], f["max"]] for name, f in last.items()},
    }


if __name__ == "__main__":
    raise SystemExit(main())
