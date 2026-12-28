"""Compare Omphys, NGSolve and mode matching on the iris across the width (ADR 0054).

Reads ``results_omphys.json``, ``results_ngsolve.json`` and ``results_modes.json`` and writes
``comparison_open.md`` next to this script. ``--from-runs`` first rebuilds
``results_omphys.json`` from the sweep folders of ``../results/`` (written by
``../run_variants.sh`` in the FEM environment); its value names the version of Omphys::

    uv run --only-group reference-ngsolve python \
        benchmarks/validation/waveguide_capacitive_iris_reference/reference_open/compare.py
"""

from __future__ import annotations

import argparse
import cmath
import json
import math
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_reference_tools as tools
from problem import CASES

HERE = Path(__file__).resolve().parent
OMPHYS = HERE / "results_omphys.json"
OUTPUT = HERE / "comparison_open.md"
OMPHYS_RUNS = {  # name -> size at the end of the wall and largest size, mm
    "near0.8": (0.8, 3.0),
    "near0.4": (0.4, 3.0),
    "near0.2": (0.2, 3.0),
    "near0.2_far1.5": (0.2, 1.5),
}
HALVED = ("near0.8", "near0.4", "near0.2")
FINEST = "near0.2_far1.5"
PARAMETERS = ("s11", "s21")
ORDERS = {"air": 4 / 3, "lossy": 4 * math.atan(3) / math.pi}
"""Order of S in the size of the cells at the edges, twice the exponent of the potential there.

The edge of the metal has 90 degrees of filling and 180 of air; its exponent v solves
``tan(v pi / 2)^2 = 1 + 2 eps``: 2/3 with air, and 0.80 with eps = 4 (the losses left out).
"""


def omphys_from_runs(version: str) -> dict[str, Any]:
    """Rebuild the Omphys summary from ``../results/``."""
    runs = {}
    for name, (near, far) in OMPHYS_RUNS.items():
        cases: dict[str, Any] = {}
        spilled, elapsed, cells = 0.0, 0.0, 0
        for case in CASES:
            points = {}
            for path in (HERE.parent / "results" / f"{case}_{name}").glob("*/manifest.json"):
                manifest = json.loads(path.read_text(encoding="utf-8"))
                found = {q["name"]: q["value"] for q in manifest["region_quantities"]}
                frequency = manifest["parameters"]["frequency"]["value"]  # Hz
                points[f"{frequency / 1e9:g}"] = {
                    f"s{ij}": [found[f"s_{ij}_real"], found[f"s_{ij}_imag"]] for ij in (11, 21)
                }
                spilled = max(spilled, found["port_1_other_modes"] + found["port_2_other_modes"])
                elapsed += manifest["elapsed_s"]
                cells = manifest["mesh"]["cells"]
            cases[case] = dict(sorted(points.items(), key=lambda item: float(item[0])))
        runs[name] = {
            "degree": 2,
            "near_mm": near,
            "far_mm": far,
            "elements": cells,
            "elapsed_s": round(elapsed, 1),
            "other_modes": spilled,
            "s": cases,
        }
    return {"code": "Omphys", "versions": {"omphys": version}, "runs": runs}


Band = dict[str, dict[str, complex]]  # frequency (GHz) -> parameter -> value


def band(run: dict[str, Any], case: str) -> Band:
    """Return the S-parameters of a run as complex numbers."""
    return {f: {p: complex(*s[p]) for p in PARAMETERS} for f, s in run["s"][case].items()}


def absorbed(point: dict[str, complex]) -> float:
    """Power that does not leave through the ports, over the incident one."""
    return 1 - sum(abs(s) ** 2 for s in point.values())


def flat(run: dict[str, Any]) -> dict[str, float]:
    """Return the compared quantities of one run by key: modulus, and phase in rad."""
    found = {}
    for case in CASES:
        for f, values in band(run, case).items():
            for p, s in values.items():
                found[f"{p}_modulus_{case}_{f}"] = abs(s)
                found[f"{p}_phase_{case}_{f}"] = cmath.phase(s)
    return found


def largest(a: Band, b: Band, p: str) -> float:
    """Largest ``|a - b|`` of one parameter over the frequencies."""
    return max(abs(a[f][p] - b[f][p]) for f in b)


def limits(coarse: Band, fine: Band, order: float) -> Band:
    """Limit of two meshes, the second with half the size, for an order of convergence."""
    return {
        f: {p: s + (s - coarse[f][p]) / (2**order - 1) for p, s in values.items()}
        for f, values in fine.items()
    }


def case_text(case: str, omphys: Any, ngsolve: Any, modes: Any) -> str:
    """Return the section of one case."""
    o = {name: band(run, case) for name, run in omphys["runs"].items()}
    n = {name: band(run, case) for name, run in ngsolve["runs"].items()}
    m = {name: band(run, case) for name, run in modes["runs"].items()}
    *_, second_n, best_n = n.values()
    *_, second_m, best_m = m.values()
    limit = limits(o[HALVED[-2]], o[HALVED[-1]], ORDERS[case])
    seen = [
        math.log2(
            abs(o[HALVED[1]][f][p] - o[HALVED[0]][f][p])
            / abs(o[HALVED[2]][f][p] - o[HALVED[1]][f][p])
        )
        for f in best_m
        for p in PARAMETERS
    ]
    errors = [
        [name, how, *(f"{largest(a, b, p):.1e}" for p in PARAMETERS)]
        for name, how, a, b in (
            (
                f"Omphys, {HALVED[-1]}",
                f"distance to the limit with near0.4, order {ORDERS[case]:.2f}",
                o[HALVED[-1]],
                limit,
            ),
            (f"Omphys, {HALVED[-1]}", f"distance to {FINEST}", o[HALVED[-1]], o[FINEST]),
            ("NGSolve, finest run", "distance to the run before", best_n, second_n),
            ("Mode matching", "distance to half the modes", best_m, second_m),
        )
    ]
    runs = [
        *((f"Omphys, {k}", v, str(omphys["runs"][k]["elements"])) for k, v in o.items()),
        ("Omphys, that limit", limit, ""),
        *((f"NGSolve, {k}", v, str(ngsolve["runs"][k]["elements"])) for k, v in n.items()),
        *((f"Modes, {modes['runs'][k]['modes']} orders in the slot", v, "") for k, v in m.items()),
    ]
    differences = [
        [
            name,
            cells,
            *(f"{largest(values, best_m, p):.1e}" for p in PARAMETERS),
            *(f"{largest(values, best_n, p):.1e}" for p in PARAMETERS),
        ]
        for name, values, cells in runs
    ]
    rows = []
    for f in best_m:
        for p in PARAMETERS:
            exact = best_m[f][p]
            row = [f, p.upper(), f"{abs(exact):.6f}"]
            row += [f"{abs(x[f][p]) - abs(exact):+.1e}" for x in (o[FINEST], limit, best_n)]
            row += [f"{math.degrees(cmath.phase(exact)):.4f}"]
            row += [
                f"{math.degrees(cmath.phase(x[f][p] / exact)):+.1e}"
                for x in (o[FINEST], limit, best_n)
            ]
            rows.append(row)
    three = ["Omphys finest", "Omphys limit", "NGSolve"]
    text = f"""## {case.capitalize()}: relative permittivity {CASES[case]:g} in the slot

Error of each one, estimated from itself alone:

{tools.table(["", "Estimate", "S11", "S21"], errors)}

Order seen in the three Omphys meshes with 3 mm elsewhere: {min(seen):.2f} to {max(seen):.2f}.

Differences:

{
        tools.table(
            ["Run", "Elements", "S11, modes", "S21, modes", "S11, NGSolve", "S21, NGSolve"],
            differences,
        )
    }

By frequency, mode matching and each one less it (modulus, phase in degrees):

{tools.table(["GHz", "", "modulus, modes", *three, "phase, modes", *three], rows)}
"""
    if CASES[case].imag:
        field = ngsolve["runs"][list(n)[-1]]["s"][case]
        losses = [
            [
                f,
                f"{absorbed(best_m[f]):.7f}",
                f"{absorbed(best_n[f]):.7f}",
                f"{field[f]['absorbed']:.7f}",
                f"{absorbed(o[FINEST][f]):.7f}",
                f"{absorbed(limit[f]):.7f}",
            ]
            for f in best_m
        ]
        header = ["GHz", "modes", "NGSolve", "NGSolve, from the field in the slot"]
        text += f"""
Power absorbed, over the incident one: from the S-parameters, and integrated from the field.

{tools.table([*header, "Omphys finest", "Omphys limit"], losses)}
"""
    return text


def comparison(omphys: dict[str, Any], ngsolve: dict[str, Any], modes: dict[str, Any]) -> str:
    """Return the Markdown comparison."""
    stack = ", ".join(f"{k} {v}" for k, v in ngsolve["versions"].items())
    spilled = max(run["other_modes"] for run in omphys["runs"].values())
    checks = [[name, f"{value:.1e}"] for name, value in modes["checks"].items()]
    sections = "\n".join(case_text(case, omphys, ngsolve, modes) for case in CASES)
    return f"""# Iris across the width: Omphys, NGSolve and mode matching (ADR 0054)

Written by `reference_open/compare.py` from `results_omphys.json`
({omphys["versions"]["omphys"]}), `results_ngsolve.json` ({stack}) and `results_modes.json`.
Every difference of S is the modulus of the complex difference, so it counts the phase too, and
the largest over the frequencies. Reference planes at the faces of the ports, time factor
exp(+j omega t). Power that the Omphys ports absorb in other modes: at most {spilled:.1e} of the
incident one.

{sections}
## Mode matching by itself

Errors that do not depend on the number of modes (`mode_matching.py`, `checks`):

{tools.table(["Check", "Error"], checks)}
"""


def main(argv: list[str] | None = None) -> None:
    """Write the comparison."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from-runs", metavar="VERSION", help="rebuild results_omphys.json")
    version = parser.parse_args(argv).from_runs
    if version:
        tools.write_json(OMPHYS, omphys_from_runs(version))
    results = (OMPHYS, HERE / "results_ngsolve.json", HERE / "results_modes.json")
    text = comparison(*(tools.read_json(path) for path in results))
    OUTPUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUTPUT}")


if __name__ == "__main__":
    main()
