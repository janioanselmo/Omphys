"""Weekly check of the open-reference comparisons (ADR 0054); needs no FEM stack.

One tool per call, each with its own dependency group. For each case whose mesh the tool
builds itself, solve one quick configuration again and check it

1. against the committed ``results_<tool>.json``: a new release of the tool or of its
   numeric stack that changes its numbers shows up here;
2. against the committed ``results_omphys.json``: the two codes still agree to the level
   measured in ``comparison_open.md``.

- ``--tool skfem`` (default): ``heat_plate_reference`` and ``heat_contact_reference``,
  scikit-fem's coarse P2 grid (relative 1e-7) and Omphys's P2 run on its 4 mm mesh.
- ``--tool petri``: ``petri_electrodes_reference`` (3D, scikit-fem P2) on its three Gmsh meshes,
  built again with the ``gmsh`` package and the example parameters. Gmsh 4.15.2 on Linux makes
  the committed meshes again, where the codes agree to ``PETRI_TOLERANCE``. Another version or
  system may change a few tetrahedra: the output says so, and ``PETRI_OTHER_MESH_TOLERANCE``
  applies.
- ``--tool ngsolve``: ``capacitor_fringing_reference`` and ``plate_hole_reference`` (plane
  stress and plane strain), an order 8 run of NGSolve, ``rf_ablation_reference``, an order 4 run
  of 30 time steps, and ``waveguide_iris_reference`` and
  ``waveguide_capacitive_iris_reference``, an order 3 run (relative 1e-7); and Omphys's
  finest mesh, with one tolerance per kind of quantity (``NGSOLVE_CASES``). Also the three plane
  cases of ``thermal_stress_reference``, at order 8 (not its 3D case), and the coarse run of twelve
  cases of ``solid_open_reference`` (``SOLID_CASES``: not its 3D bars nor one of the slow motions)
  and of the four 3D flows of ``flow_3d_open_reference`` (``FLOW_CASES``).

Usage (from the repository root)::

    uv run --group reference python benchmarks/validation/open_reference_check.py
    uv run --group reference python \
        benchmarks/validation/open_reference_check.py --tool petri
    uv run --only-group reference-ngsolve python \
        benchmarks/validation/open_reference_check.py --tool ngsolve

Exits with status 1 on any failure and prints one line per checked quantity.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
import tempfile
from collections.abc import Mapping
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
# The Petri dish: the name of the committed runs -> the size of the mesh at the films (mm).
PETRI_MESHES = {"petri_near0.8": 0.8, "petri_near0.4": 0.4, "petri_near0.25": 0.25}
PETRI_FAR = 6.0
# Relative, on the same mesh. Largest measured between the codes: 5e-8, in the temperature rise
# (the tolerance of the iterative solvers); the rest agrees to 1e-9.
PETRI_TOLERANCE = 2e-7
# Relative, on a mesh with a few tetrahedra more or less (Gmsh on Windows, 2026-12-28): the
# largest was 4.5e-5.
PETRI_OTHER_MESH_TOLERANCE = 2e-4
# NGSolve: the run solved again of each case and mode, the Omphys run it is checked against,
# and the relative tolerances by the start of the quantity's key:
# about three times the largest difference measured on 2026-12-23, which is Omphys's own
# mesh error. The von Mises stress on the hole is left out: the hole of the Omphys mesh is a
# polygon, whose corners are singular.
NGSOLVE_CASES: dict[str, tuple[str, str, dict[str, float]]] = {
    "capacitor_fringing_reference": (
        "p8_l6_h2",
        "near0.0025",
        {"C_": 5e-5, "charge_": 5e-5, "energy_": 3e-4, "V_": 5e-5, "E_": 7e-3},
    ),
    "plate_hole_reference": (
        "p8_h2.5",
        "h0.25",
        {
            "reaction_": 5e-5,
            "u_": 3e-4,
            **{f"vm_{p}": 5e-4 for p in ("ligament", "near_hole", "middle", "free_corner")},
        },
    ),
    # Measured on 2026-12-30: the time steps of 4 s, in the first instants, are the larger error.
    "rf_ablation_reference": (
        "p4_l4_h2_n30",
        "fine_cn1",
        {
            "current@": 8e-4,
            "impedance@": 8e-4,
            "power@": 3e-4,
            "T_": 4e-4,
            "D_": 7e-2,
            "lesion_volume@120": 1e-3,
            "lesion_widest@120": 1e-3,
        },
    ),
    # Measured on 2026-12-28; NGSolve's own error, 1.1e-4 in S, is small beside them.
    "waveguide_iris_reference": (
        "p3_l2_h8",
        "near0.2_far3",
        {"s11_modulus": 6e-3, "s11_phase": 5e-3, "s21_modulus": 7e-3, "s21_phase": 2e-2},
    ),
    "waveguide_capacitive_iris_reference": (
        "p3_l2_h8",
        "near0.2_far1.5",
        {
            "s11_modulus_air": 7e-3,
            "s11_phase_air": 9e-3,
            "s21_modulus_air": 5e-3,
            "s21_phase_air": 5e-3,
            **{f"s{ij}_{what}_lossy": 2e-4 for ij in (11, 21) for what in ("modulus", "phase")},
        },
    ),
    # Measured on 2026-12-30: 2.5e-7, 4.0e-7 and 1.0e-3 (a point 5 mm from the joint).
    "thermal_stress_reference": ("p8_l6_h2.5", "h0.5", {"T_": 1e-6, "u": 1.5e-6, "vm_": 3e-3}),
}
# ``solid_open_reference``: the Omphys run each case is checked against and the largest difference
# allowed, about three times that measured on 2026-12-30, relative to the scales of its
# ``compare.py`` (a component of a displacement may cross zero).
SOLID_CASES: dict[str, tuple[str, float]] = {
    "ring": ("h1", 6e-06),
    "ring_fluid": ("h1", 6e-06),
    "shell_fluid": ("h7", 8e-3),
    "plate": ("h2", 0.02),
    "tube": ("h0.5", 0.003),
    "cylinder": ("h0.5", 0.0003),
    "cook": ("h1", 0.002),
    "cook_rubber": ("h1", 0.003),
    "membrane": ("h250", 6e-05),
    "pulse": ("h1_dt", 0.004),
    "knock": ("h500_dt2", 0.012),
    "swing": ("h2.5_dt2", 0.02),
}
# ``flow_3d_open_reference``, in the same way, by kind of quantity: measured on 2026-12-30 with the
# coarse run of NGSolve, whose own error is the larger one in the duct.
FLOW_CASES: dict[str, tuple[str, dict[str, float]]] = {
    "duct": ("h7", {"drag": 7e-3, "lift": 0.3, "pressure_drop": 0.1, "u": 0.02}),
    "cube_1e3": ("n10", {"nusselt": 3e-4, "largest_ux": 2e-3, "largest_uz": 6e-3, "T": 5e-4}),
    "cube_1e4": ("n10", {"nusselt": 2e-3, "largest_ux": 5e-3, "largest_uz": 3e-3, "T": 2e-3}),
    "cube_1e5": ("n10", {"nusselt": 1e-2, "largest_ux": 5e-3, "largest_uz": 5e-3, "T": 7e-3}),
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


def check_skfem(tools: ModuleType) -> bool:
    """Rerun scikit-fem's coarse configurations; return whether every check passed."""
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
    return good


def check_petri(tools: ModuleType) -> bool:
    """Mesh and solve the Petri dish again; return whether every check passed."""
    case = HERE / "petri_electrodes_reference"
    mesher = load(case / "make_mesh.py", "petri_make_mesh")
    solver = load(case / "reference_open/solve_skfem.py", "petri_solve")
    compare = load(case / "reference_open/compare.py", "petri_compare")
    committed = tools.read_json(case / "reference_open/results_skfem.json")["runs"]
    omphys = tools.read_json(case / "reference_open/results_omphys.json")["runs"]
    dimensions = mesher.read_dimensions(case / "parameters.example.yaml")
    good = True
    with tempfile.TemporaryDirectory() as folder:
        for name, near in PETRI_MESHES.items():
            mesh = Path(folder) / f"{name}.msh"
            mesher.build(mesh, dimensions, near, PETRI_FAR, open_edges=False)
            fresh = solver.solve(mesh)
            cells, expected = fresh["tetrahedra"], committed[name]["tetrahedra"]
            same = cells == expected
            tolerance = PETRI_TOLERANCE if same else PETRI_OTHER_MESH_TOLERANCE
            note = "the committed mesh" if same else f"another mesh than the {expected} committed"
            print(f"{name}: {cells} tetrahedra ({note}), {fresh['elapsed_s']} s", flush=True)
            ours = compare.flat_skfem(fresh)
            good &= check(
                "vs committed scikit-fem", ours, compare.flat_skfem(committed[name]), tolerance
            )
            good &= check(
                "vs Omphys, same settings", ours, compare.flat_omphys(omphys[name]), tolerance
            )
    return good


def check_ngsolve(tools: ModuleType) -> bool:
    """Rerun one NGSolve configuration per case and mode; return whether every check passed."""
    good = True
    for case, (run, omphys_run, tolerances) in NGSOLVE_CASES.items():
        folder = HERE / case / "reference_open"
        solver = load(folder / "solve_ngsolve.py", f"{case}_solve")
        flat = load(folder / "compare.py", f"{case}_compare").flat
        committed = tools.read_json(folder / "results_ngsolve.json")["runs"]
        omphys = tools.read_json(folder / "results_omphys.json")["runs"]
        for mode in getattr(solver, "MODES", (None,)):
            theirs, ours = (committed, omphys) if mode is None else (committed[mode], omphys[mode])
            configuration = solver.RUNS[run] if mode is None else (*solver.RUNS[run], mode)
            print(f"{case}: NGSolve {run}{'' if mode is None else ', ' + mode}", flush=True)
            fresh = flat(solver.solve(*configuration))
            good &= check("vs committed NGSolve", fresh, flat(theirs[run]), SELF_TOLERANCE)
            for start, tolerance in tolerances.items():
                chosen = {key: value for key, value in fresh.items() if key.startswith(start)}
                if not chosen:
                    raise KeyError(f"{case}: no quantity starts with {start!r}")
                good &= check("vs Omphys, finest mesh", chosen, flat(ours[omphys_run]), tolerance)
    return good


def check_first_runs(
    tools: ModuleType,
    name: str,
    cases: Mapping[str, tuple[str, float | dict[str, float]]],
) -> bool:
    """Rerun the first NGSolve run of the cases of a folder; return whether every check passed."""
    folder = HERE / name / "reference_open"
    solver = load(folder / "solve_ngsolve.py", f"{name}_solve")
    compare = load(folder / "compare.py", f"{name}_compare")
    committed = tools.read_json(folder / "results_ngsolve.json")["runs"]
    omphys = tools.read_json(folder / "results_omphys.json")["runs"]
    good = True
    for case, (omphys_run, tolerance) in cases.items():
        first, configuration = next(iter(solver.CASES[case].items()))
        fresh = compare.flat(solver.solve(*configuration, case))
        print(f"{name}: NGSolve {first}, {case}", flush=True)
        for against, run, limit in (
            ("vs committed NGSolve", committed[case][first], SELF_TOLERANCE),
            ("vs Omphys, finest", omphys[case][omphys_run], tolerance),
        ):
            for kind, gap in compare.largest(fresh, compare.flat(run)).items():
                most = limit[kind] if isinstance(limit, dict) else limit
                ok = abs(gap) <= most
                good &= ok
                print(
                    f"  {'ok  ' if ok else 'FAIL'} {against:<22} {kind:<13} {gap:+.1e} ({most:g})"
                )
    return good


def main(argv: list[str] | None = None) -> int:
    """Run the checks of one tool; return the exit status."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tool", choices=("skfem", "petri", "ngsolve"), default="skfem")
    args = parser.parse_args(argv)
    tools = load(HERE / "open_reference_tools.py", "open_reference_tools")
    checks = {"skfem": check_skfem, "petri": check_petri, "ngsolve": check_ngsolve}
    good = checks[args.tool](tools)
    if args.tool == "ngsolve":
        good &= check_first_runs(tools, "solid_open_reference", SOLID_CASES)
        good &= check_first_runs(tools, "flow_3d_open_reference", FLOW_CASES)
    print("all checks passed" if good else "some checks FAILED")
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
