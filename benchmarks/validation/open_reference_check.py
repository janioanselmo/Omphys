"""Weekly check of the open-reference comparisons (ADR 0054); needs only the ``reference`` group.

For each case whose mesh scikit-fem builds itself (``heat_plate_reference``,
``heat_contact_reference``), solve the coarse P2 configuration again and check it

1. against the committed ``results_skfem.json`` (relative 1e-7): a new release of
   scikit-fem, NumPy, SciPy or pyamg that changes its numbers shows up here;
2. against the committed ``results_omphys.json``, Omphys's P2 run on its 4 mm mesh
   (relative ``OMPHYS_TOLERANCE``): the two codes still agree to the level measured in
   ``comparison_open.md``.

Usage (from the repository root)::

    uv run --group reference python benchmarks/validation/open_reference_check.py

Exits with status 1 on any failure and prints one line per checked quantity.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

HERE = Path(__file__).resolve().parent
SELF_TOLERANCE = 1e-7
# Relative. Measured 2026-12-13 between scikit-fem P2 on its 5 mm grid and Omphys P2 on its
# 4 mm Gmsh mesh: below 2e-5, except near the steel's re-entrant edge of the contact case
# (1.8e-4 at `steel_corner`) and the jump between two points 1 mm apart (2.9e-4).
OMPHYS_TOLERANCE = 5e-4
CASES = {
    "heat_plate_reference": ("p2_h5", "heat_plate_reference"),
    "heat_contact_reference": ("p2_h5", "heat_contact_reference"),
}


def load(path: Path, name: str) -> ModuleType:
    """Import a script by path under a unique module name."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses look their module up while it loads
    spec.loader.exec_module(module)
    return module


def check(name: str, ours: dict[str, float], theirs: dict[str, float], tol: float) -> bool:
    """Print and return whether every quantity agrees to the relative tolerance."""
    good = True
    for key, value in ours.items():
        if key not in theirs:
            continue
        rel = abs(value - theirs[key]) / max(abs(theirs[key]), 1e-30)
        ok = rel <= tol
        good &= ok
        print(f"  {'ok  ' if ok else 'FAIL'} {name:<28} {key:<26} rel {rel:.1e} (tol {tol:g})")
    return good


def main() -> int:
    """Run the checks; return the exit status."""
    tools = load(HERE / "open_reference_tools.py", "open_reference_tools")
    good = True
    for case, (skfem_run, omphys_run) in CASES.items():
        folder = HERE / case / "reference_open"
        solver = load(folder / "solve_skfem.py", f"{case}_solve")
        compare = load(folder / "compare.py", f"{case}_compare")
        degree, h = int(skfem_run[1]), float(skfem_run.split("_h")[1])
        print(f"{case}: scikit-fem P{degree}, grid {h:g} mm", flush=True)
        fresh: dict[str, Any] = solver.solve(degree, h, True)
        committed = tools.read_json(folder / "results_skfem.json")["runs"][skfem_run]
        omphys = tools.read_json(folder / "results_omphys.json")["runs"][omphys_run]
        for run in (fresh, committed):  # results written before the key was renamed
            if "diagonal" in run["steady"]:
                run["steady"]["line"] = run["steady"].pop("diagonal")
        flat = compare.flat
        good &= check("vs committed scikit-fem", flat(fresh), flat(committed), SELF_TOLERANCE)
        good &= check("vs Omphys P2 4 mm", flat(fresh), flat(omphys), OMPHYS_TOLERANCE)
    print("all checks passed" if good else "some checks FAILED")
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
