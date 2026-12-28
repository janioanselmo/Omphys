"""Compare Omphys, NGSolve and mode matching on the iris in a WR-90 guide (ADR 0054).

Reads ``results_omphys.json``, ``results_ngsolve.json`` and ``results_modes.json`` and writes
``comparison_open.md`` next to this script. ``--from-runs`` first rebuilds
``results_omphys.json`` from the sweep folders of ``../results/`` (written by
``../run_variants.sh`` in the FEM environment); its value names the version of Omphys::

    uv run --only-group reference-ngsolve python \
        benchmarks/validation/waveguide_iris_reference/reference_open/compare.py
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
import open_reference_tools as tools

HERE = Path(__file__).resolve().parent
OMPHYS = HERE / "results_omphys.json"
OUTPUT = HERE / "comparison_open.md"
OMPHYS_RUNS = {  # name -> size at the sides of the slot and largest size, mm
    "near1.6": (1.6, 6.0),
    "near0.8": (0.8, 3.0),
    "near0.4": (0.4, 1.5),
    "near0.4_far3": (0.4, 3.0),
    "near0.2_far3": (0.2, 3.0),
}
SINGLE = {"near0.2_far1.5_12GHz": (0.2, 1.5), "near0.1_far3_12GHz": (0.1, 3.0)}
"""Runs at 12 GHz alone."""
HALVED = ("near1.6", "near0.8", "near0.4")
"""Runs with both sizes halved."""
FINEST = "near0.2_far3"
ORDER = 4 / 3
"""Order of S in the size of the cells at the edges of the slot, from theory.

The field grows as r^(-1/3) at a metal edge of 90 degrees (270 of air), so its energy in the
cells there, and with it the error of S, falls as h^(2 * 2/3).
"""
PARAMETERS = ("s11", "s21")
Band = dict[str, dict[str, complex]]  # frequency (GHz) -> parameter -> value


def omphys_from_runs(version: str) -> dict[str, Any]:
    """Rebuild the Omphys summary from ``../results/``."""
    runs = {}
    for name, (near, far) in (OMPHYS_RUNS | SINGLE).items():
        points: dict[str, Any] = {}
        spilled, elapsed, cells = 0.0, 0.0, 0
        folder = HERE.parent / "results" / name
        for path in sorted(folder.glob("manifest.json" if name in SINGLE else "*/manifest.json")):
            manifest = json.loads(path.read_text(encoding="utf-8"))
            found = {q["name"]: q["value"] for q in manifest["region_quantities"]}
            frequency = manifest["parameters"]["frequency"]["value"]  # Hz
            points[f"{frequency / 1e9:g}"] = {
                "s11": [found["s_11_real"], found["s_11_imag"]],
                "s21": [found["s_21_real"], found["s_21_imag"]],
            }
            spilled = max(spilled, found["port_1_other_modes"] + found["port_2_other_modes"])
            elapsed += manifest["elapsed_s"]
            cells = manifest["mesh"]["cells"]
        runs[name] = {
            "degree": 2,
            "near_mm": near,
            "far_mm": far,
            "elements": cells,
            "elapsed_s": round(elapsed, 1),
            "other_modes": spilled,
            "s": dict(sorted(points.items(), key=lambda item: float(item[0]))),
        }
    return {"code": "Omphys", "versions": {"omphys": version}, "runs": runs}


def band(run: dict[str, Any]) -> Band:
    """Return the S-parameters of a run as complex numbers."""
    return {f: {p: complex(*s[p]) for p in PARAMETERS} for f, s in run["s"].items()}


def flat(run: dict[str, Any]) -> dict[str, float]:
    """Return the compared quantities of one run by key: modulus, and phase in rad."""
    found = {}
    for f, values in band(run).items():
        for p, s in values.items():
            found[f"{p}_modulus_{f}"] = abs(s)
            found[f"{p}_phase_{f}"] = cmath.phase(s)
    return found


def observed(coarse: complex, middle: complex, fine: complex) -> float:
    """Order of convergence seen in three meshes, each with half the size of the one before."""
    return math.log2(abs(middle - coarse) / abs(fine - middle))


def limit(coarse: complex, fine: complex, order: float) -> complex:
    """Limit of two meshes, the second with half the size, for an order of convergence."""
    return fine + (fine - coarse) / (2**order - 1)


def largest(a: Band, b: Band, p: str) -> float:
    """Largest ``|a - b|`` of one parameter over the band."""
    return max(abs(a[f][p] - b[f][p]) for f in b)


def degrees(a: complex, b: complex) -> float:
    """Phase of ``a`` less that of ``b``, in degrees."""
    return math.degrees(cmath.phase(a / b))


def comparison(omphys: dict[str, Any], ngsolve: dict[str, Any], modes: dict[str, Any]) -> str:
    """Return the Markdown comparison."""
    o = {name: band(run) for name, run in omphys["runs"].items()}
    n = {name: band(run) for name, run in ngsolve["runs"].items()}
    m = {name: band(run) for name, run in modes["runs"].items()}
    *_, second_n, best_n = n.values()
    *_, second_m, best_m = m.values()
    best_o = o[FINEST]
    frequencies = tuple(best_o)
    orders = {
        p: [observed(*(o[name][f][p] for name in HALVED)) for f in frequencies] for p in PARAMETERS
    }

    def limits(coarse: str, fine: str, seen: bool = False) -> Band:
        a, b = o[coarse], o[fine]
        return {
            f: {p: limit(a[f][p], b[f][p], orders[p][k] if seen else ORDER) for p in PARAMETERS}
            for k, f in enumerate(frequencies)
        }

    by_seen = limits("near0.8", "near0.4", seen=True)
    by_theory = limits("near0.8", "near0.4")
    local = limits("near0.4_far3", FINEST)

    runs = [
        *((f"Omphys, {k}", o[k], str(omphys["runs"][k]["elements"])) for k in OMPHYS_RUNS),
        ("Omphys, limit of near0.8 and near0.4, observed order", by_seen, ""),
        ("Omphys, limit of near0.8 and near0.4, order 4/3", by_theory, ""),
        ("Omphys, limit of the two with far3, order 4/3", local, ""),
        *((f"NGSolve, {k}", n[k], str(r["elements"])) for k, r in ngsolve["runs"].items()),
        *((f"Modes, {r['modes']} in the slot", m[k], "") for k, r in modes["runs"].items()),
    ]
    convergence = [
        [
            name,
            cells,
            *(f"{largest(values, best_n, p):.1e}" for p in PARAMETERS),
            *(f"{largest(values, best_m, p):.1e}" for p in PARAMETERS),
        ]
        for name, values, cells in runs
    ]
    errors = [
        [
            name,
            how,
            *(f"{largest(a, b, p):.1e}" for p in PARAMETERS),
        ]
        for name, how, a, b in (
            ("Omphys, near0.4", "distance to its limit, observed order", o["near0.4"], by_seen),
            ("Omphys, near0.4", "distance to its limit, order 4/3", o["near0.4"], by_theory),
            (f"Omphys, {FINEST}", "distance to its limit, order 4/3", best_o, local),
            ("NGSolve, finest run", "distance to the run before", best_n, second_n),
            ("Mode matching", "distance to half the modes", best_m, second_m),
        )
    ]
    mixed = [
        [
            f"{run['near_mm']:g}",
            f"{run['far_mm']:g}",
            str(run["elements"]),
            *(f"{abs(o[name]['12'][p] - best_m['12'][p]):.2e}" for p in PARAMETERS),
        ]
        for name, run in omphys["runs"].items()
    ]
    tables = []
    for p in PARAMETERS:
        rows = []
        for f in frequencies:
            a, b, c, d = (x[f][p] for x in (best_o, local, best_n, best_m))
            rows.append(
                [
                    f,
                    f"{abs(d):.6f}",
                    *(f"{abs(x) - abs(d):+.1e}" for x in (a, b, c)),
                    f"{math.degrees(cmath.phase(d)):.4f}",
                    *(f"{degrees(x, d):+.1e}" for x in (a, b, c)),
                ]
            )
        header = [
            "GHz",
            f"{p.upper()} modulus, modes",
            "Omphys finest",
            "Omphys limit",
            "NGSolve",
            "phase, modes (deg)",
            "Omphys finest",
            "Omphys limit",
            "NGSolve",
        ]
        tables.append(tools.table(header, rows))
    seen_orders = "; ".join(
        f"{p.upper()} {min(orders[p]):.2f} to {max(orders[p]):.2f}" for p in PARAMETERS
    )
    spilled = max(run["other_modes"] for run in omphys["runs"].values())
    stack = ", ".join(f"{k} {v}" for k, v in ngsolve["versions"].items())
    pair = "S11 | S21"
    return f"""# Iris in a WR-90 guide: Omphys, NGSolve and mode matching (ADR 0054)

Written by `reference_open/compare.py` from `results_omphys.json`
({omphys["versions"]["omphys"]}), `results_ngsolve.json` ({stack}) and `results_modes.json`.
Every difference of S is the modulus of the complex difference, so it counts the phase too.
Reference planes at the faces of the ports, time factor exp(+j omega t).

## Error of each one, estimated from itself alone

Largest over the band.

{tools.table(["", "Estimate", *pair.split(" | ")], errors)}

Order of convergence of the Omphys runs with both sizes halved, over the band: {
        seen_orders
    }. Power that the Omphys ports
absorb in other modes: at most {spilled:.1e} of the incident one.

## Differences, largest over the band

{
        tools.table(
            [
                "Run",
                "Elements",
                "S11 from NGSolve",
                "S21 from NGSolve",
                "S11 from modes",
                "S21 from modes",
            ],
            convergence,
        )
    }

## Which cells set the error of Omphys, at 12 GHz

Distance to mode matching, by the size of the cells at the two sides of the slot (`near`) and the
largest size (`far`), in mm.

{tools.table(["near", "far", "Elements", "S11", "S21"], mixed)}

## By frequency

Values of mode matching, and each code less them (modulus, and phase in degrees).

{(chr(10) * 2).join(tables)}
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
