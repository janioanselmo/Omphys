"""Compare Omphys with the exact and published answers and with NGSolve on solids (ADR 0054).

Reads ``results_ngsolve.json`` (``solve_ngsolve.py``) and ``results_omphys.json``, computes the
exact answers (``exact_solids.py``) and writes ``comparison_open.md`` next to this script.
``--from-runs`` first rebuilds ``results_omphys.json`` from the ``omphys run`` folders of
``../results/`` (written by ``../run_variants.sh`` in the FEM environment)::

    uv run --only-group reference-ngsolve python \
        benchmarks/validation/solid_open_reference/reference_open/compare.py [--from-runs]
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import exact_solids
import open_reference_tools as tools
import solids

HERE = Path(__file__).resolve().parent
NGSOLVE = HERE / "results_ngsolve.json"
OMPHYS = HERE / "results_omphys.json"
OUTPUT = HERE / "comparison_open.md"
# case -> title, yardstick: "exact", or NGSolve's finest run
TITLES = {
    "ring": ("Thin pipe pressed from outside, linear buckling", "NGSolve"),
    "ring_fluid": ("The same pipe, the pressure follows the wall", "NGSolve"),
    "shell_fluid": ("Short pipe, the pressure follows the wall (3D)", "NGSolve"),
    "beam": ("Narrow cantilever that buckles sideways (3D)", "NGSolve"),
    "plate": ("Plate with a hole, pressed: buckling and frequencies (3D)", "NGSolve"),
    "tube": ("Tube of incompressible rubber blown up", "exact"),
    "cylinder": ("Tube of a compressible soft material blown up", "exact"),
    "cook": ("Cook's membrane, compressible", "NGSolve"),
    "cook_rubber": ("Cook's membrane, nearly incompressible", "NGSolve"),
    "bar": ("Square bar stretched and twisted, compressible (3D)", "NGSolve"),
    "bar_rubber": ("Square bar stretched and twisted, nearly incompressible (3D)", "NGSolve"),
    "membrane": ("Tapered membrane, natural frequencies", "NGSolve"),
    "pulse": ("Thick cylinder struck by a pressure", "exact"),
    "knock": ("Tapered membrane struck at its end, with damping", "NGSolve"),
    "swing": ("Rubber beam that swings, compressible", "NGSolve"),
    "swing_rubber": ("Rubber beam that swings, nearly incompressible", "NGSolve"),
}
FORCES = {"tube": "top", "cylinder": "top", "bar": "turned", "bar_rubber": "turned"}
STRESSES = {"hoop": "hoop"} | {f"s{ij}": ij for ij in ("xx", "yy", "zz", "xy", "xz", "yz")}
RADIAL = ("tube", "cylinder", "pulse")


def from_run(folder: Path) -> dict[str, Any]:
    """Return every number of one ``omphys run`` that some case compares, by key."""
    manifest = tools.read_json(folder / "manifest.json")
    summary = tools.omphys_summary(folder)
    case = next(
        c for c in sorted(solids.MODELS, key=len, reverse=True) if folder.name[: len(c)] == c
    )
    study = summary["studies"].get("main", {})
    values: dict[str, float] = {}
    counts: dict[str, int] = {}
    for mode in manifest.get("modes", []):
        if mode["flag"] == "reversed":
            continue
        kind = (
            "factor" if "load_factor" in mode else ("loaded" if mode["step"] == 4 else "frequency")
        )
        counts[kind] = counts.get(kind, 0) + 1
        values[f"{kind}_{counts[kind]}"] = mode["load_factor" if kind == "factor" else "frequency"]
    motion = case in ("pulse", "knock", "swing", "swing_rubber")

    def put(key: str, samples: Any) -> None:
        if not isinstance(samples, dict):
            return
        if motion:
            values.update({f"{key}@{t}": v for t, v in samples.items() if float(t) > 0})
        else:
            values[key] = samples[max(samples, key=float)]

    names = {f"cauchy_stress_{theirs}": ours for ours, theirs in STRESSES.items()}
    for column, samples in study.get("probes", {}).items():
        quantity, _, point = column.partition(":")
        if quantity.startswith("displacement["):
            axis = int(quantity[-2])
            if case not in RADIAL:
                put(f"u{'xyz'[axis]}_{point}", samples)
            elif axis == 0:
                put(f"u_{point}", samples)
        elif quantity == "pressure":
            put(f"pressure_{point}", samples)
        elif quantity in names:
            put(f"{names[quantity]}_{point}", samples)
    if case in FORCES:
        put("force", study["boundary"][f"reaction_force_z:{FORCES[case]}"])
    if case.startswith("swing"):
        [entry] = manifest["engine"]["dynamics"]
        for energies in entry["energies"]:
            for kind in ("kinetic", "strain"):
                values[f"{kind}@{energies['time_s']:.6g}"] = energies[f"{kind}_J"]
    return {"elements": summary["cells"], "elapsed_s": summary["elapsed_s"], "values": values}


def omphys_from_runs() -> dict[str, Any]:
    """Rebuild the Omphys summary from ``../results/``, with the quantities compared only."""
    # Of a case that is not in ``../results/``, what was measured before stays.
    before = tools.read_json(OMPHYS) if OMPHYS.is_file() else {"runs": {}, "versions": {}}
    runs: dict[str, Any] = dict(before["runs"])
    wanted = {c: yardstick(c, tools.read_json(NGSOLVE)) for c in solids.VARIANTS}
    for case, names in solids.VARIANTS.items():
        for name in names:
            folder = HERE.parent / "results" / f"{case}_{name}"
            if (folder / "manifest.json").is_file():
                run = from_run(folder)
                run["values"] = {k: v for k, v in run["values"].items() if k in wanted[case]}
                runs.setdefault(case, {})[name] = run
    return {
        "code": "Omphys",
        "versions": {
            "omphys": "main of 2026-12-30, 2b2aca2b; ring_fluid and shell_fluid with ADR 0081 "
            "(dolfinx 0.11.0, WSL2)"
        },
        "runs": runs,
    }


def flat(run: dict[str, Any]) -> dict[str, float]:
    """Return the compared quantities of one run, by key."""
    return dict(run["values"])


def yardstick(case: str, ngsolve: dict[str, Any]) -> dict[str, float]:
    """Return the values a case is compared with: exact, or NGSolve's finest run."""
    if TITLES[case][1] == "exact":
        return exact_solids.CASES[case]()
    return flat(ngsolve["runs"][case][ngsolve["yardstick"][case]])


def group(key: str) -> str:
    """Return the name of the quantities that share one scale.

    A component of a displacement or of a stress may cross zero, so its differences are relative
    to the largest component of that point, over all the instants; an energy, to its largest.
    """
    key = key.partition("@")[0]
    return re.sub(r"^(u|s)[xyz]+_", r"\1_", key)


def scales(reference: dict[str, float]) -> dict[str, float]:
    """Return the size each quantity is measured against."""
    largest: dict[str, float] = {}
    for key, value in reference.items():
        largest[group(key)] = max(largest.get(group(key), 0.0), abs(value))
    return {key: largest[group(key)] for key in reference}


def differences(run: dict[str, float], reference: dict[str, float]) -> dict[str, float]:
    """Return ``(run - reference) / scale`` of the quantities both have."""
    size = scales(reference)
    return {k: (run[k] - reference[k]) / size[k] for k in reference if k in run}


KINDS = (
    ("factor", "Load factor"),
    ("frequency", "Frequency"),
    ("loaded", "Frequency under the load"),
    ("u", "Displacement"),
    ("s", "Stress components"),
    ("hoop", "Hoop stress"),
    ("pressure", "Pressure"),
    ("force", "Force"),
    ("strain", "Strain energy"),
    ("kinetic", "Kinetic energy"),
)


def kind(key: str) -> str:
    """Return the kind of a quantity, the first word of its group."""
    return re.split(r"[_@]", group(key))[0]


def largest(run: dict[str, float], reference: dict[str, float]) -> dict[str, float]:
    """Return the largest difference of each kind, with its sign."""
    found: dict[str, float] = {}
    for key, value in differences(run, reference).items():
        if abs(value) >= abs(found.get(kind(key), 0.0)):
            found[kind(key)] = value
    return found


def section(case: str, ngsolve: dict[str, Any], omphys: dict[str, Any]) -> str:
    """Return the tables of one case: the largest differences, then every one."""
    title, against = TITLES[case]
    reference = yardstick(case, ngsolve)
    theirs = ngsolve["runs"][case]
    last = ngsolve["yardstick"][case]
    runs = {f"NGSolve {n}": r for n, r in theirs.items() if against == "exact" or n != last}
    if case in ("ring", "ring_fluid", "shell_fluid", "beam", "membrane"):
        runs |= {"Published": {"values": exact_solids.CASES[case]()}}
    runs |= {f"Omphys {n}": r for n, r in omphys["runs"][case].items()}
    whole = {name: differences(flat(run), reference) for name, run in runs.items()}
    most = {name: largest(flat(run), reference) for name, run in runs.items()}

    def show(value: float | None) -> str:
        return "" if value is None else f"{value:+.1e}"

    parts = [f"## {title}", f"Yardstick: {against}{'' if against == 'exact' else ' ' + last}."]
    rows = [[text, *(show(m.get(k)) for m in most.values())] for k, text in KINDS]
    parts.append(tools.table(["Largest difference", *runs], [r for r in rows if any(r[1:])]))
    rows = [
        [f"`{key}`", f"{reference[key]:.8g}", *(show(w.get(key)) for w in whole.values())]
        for key in reference
    ]
    parts.append(tools.table(["Quantity (SI)", "Yardstick", *runs], rows))
    sizes = [[f"NGSolve {n}", str(r["elements"]), str(r["unknowns"])] for n, r in theirs.items()]
    sizes += [[f"Omphys {n}", str(r["elements"]), ""] for n, r in omphys["runs"][case].items()]
    parts.append(tools.table(["Run", "Elements", "Unknowns"], sizes))
    return "\n\n".join(parts)


def comparison(ngsolve: dict[str, Any], omphys: dict[str, Any]) -> str:
    """Return the Markdown comparison."""
    stack = ", ".join(f"{k} {v}" for k, v in ngsolve["versions"].items())
    text = f"""# Solids: exact answers, NGSolve and Omphys (open reference, ADR 0054)

Written by `reference_open/compare.py` from `exact_solids.py`, `results_ngsolve.json`
({stack})
and `results_omphys.json` ({omphys["versions"]["omphys"]}).
Every column after the yardstick is that run minus the yardstick, relative to it; components of a
displacement or of a stress, relative to the largest component at that point over the
instants, and energies to the largest. NGSolve runs: `p` order, `l` levels of refinement at the
corners, `h` cells in mm. Omphys runs: degree 2, `h` cells in mm; `dt`, `dt2`: a half and a
quarter of the time step on the same mesh.
"""
    chosen = [c for c in TITLES if c in ngsolve["runs"] and c in omphys["runs"]]
    return text + "\n" + "\n\n".join(section(c, ngsolve, omphys) for c in chosen) + "\n"


def main(argv: list[str] | None = None) -> None:
    """Write the comparison."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from-runs", action="store_true", help="rebuild results_omphys.json")
    if parser.parse_args(argv).from_runs:
        tools.write_json(OMPHYS, omphys_from_runs())
    text = comparison(tools.read_json(NGSOLVE), tools.read_json(OMPHYS))
    OUTPUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUTPUT}")


if __name__ == "__main__":
    main()
