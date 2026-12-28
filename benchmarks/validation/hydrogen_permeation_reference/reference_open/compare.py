"""Compare Omphys, FESTIM and the series on the permeation slab (ADR 0054); plain Python.

Reads ``results_festim.json`` (``solve_festim.py``) and ``results_omphys.json`` and writes
``comparison_open.md`` next to this script. ``--from-runs`` first rebuilds
``results_omphys.json`` from the ``omphys run`` folders of ``../results/`` (written by
``../run_variants.sh`` in the FEM environment)::

    uv run python \
        benchmarks/validation/hydrogen_permeation_reference/reference_open/compare.py [--from-runs]
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import open_reference_tools as tools

HERE = Path(__file__).resolve().parent
FESTIM = HERE / "results_festim.json"
OMPHYS = HERE / "results_omphys.json"
OUTPUT = HERE / "comparison_open.md"
MESHES = ("coarse", "middle", "fine")
EXCHANGE = ("exchange", "filled")
EXTRA = ("short_steps", "full_rate", "state_variable", "state_full_rate")
DIFFUSIVITY, SURFACE = 1.865510154659476e-08, 8.807247169203865e-3  # m^2/s, mol/m^3 (model.yaml)
TRAPS, TRAPPING, DETRAPPING = 105.24828645653717, 1551318.9707168275, 91247312.54240178
LENGTH = 1e-3  # m
STEADY = DIFFUSIVITY * SURFACE / LENGTH  # mol/(m^2 s)
EFFECTIVE = DIFFUSIVITY / (1 + TRAPPING * TRAPS / DETRAPPING)  # m^2/s
TIMES = (10.0, 15.0, 20.0, 30.0, 40.0, 60.0, 100.0)  # s, those of solve_festim.py


def downstream_flow(folder: Path) -> list[tuple[float, float]]:
    """Return the curve (s, mol/(m^2 s)) of the mobile species from the boundary series."""
    with (folder / "main_m_boundaries.csv").open(encoding="utf-8", newline="") as handle:
        return [
            (float(row["output [s]"]), float(row["value"]))
            for row in csv.DictReader(handle)
            if (row["quantity"], row["boundary"]) == ("molar_flow", "downstream")
        ]


def at(curve: list[tuple[float, float]], time: float) -> float:
    """Return the flow at an output instant of the curve."""
    moment, value = min(curve, key=lambda point: abs(point[0] - time))
    if abs(moment - time) > 1e-6:
        raise RuntimeError(f"no output at {time:g} s: the nearest is {moment:g} s")
    return value


def omphys_from_runs() -> dict[str, Any]:
    """Rebuild the Omphys summary from ``../results/``: the mobile species' downstream flow."""
    data: dict[str, Any] = {"code": "Omphys", "runs": {}}
    names = [f"{kind}_{mesh}" for kind in ("trap", "free") for mesh in MESHES]
    names += [f"{kind}_{mesh}" for kind in EXCHANGE for mesh in MESHES]
    for name in (*names, *EXTRA):
        folder = HERE.parent / "results" / name
        curve = downstream_flow(folder)
        run = data["runs"][name] = {
            "cells": tools.read_json(folder / "manifest.json")["mesh"]["cells"],
            "molar_flow": {f"{t:g}": at(curve, t) for t in TIMES if t <= curve[-1][0]},
        }
        if name.startswith(("free_", "trap_")):
            diffusivity = DIFFUSIVITY if name.startswith("free_") else EFFECTIVE
            away = [(value - series(t, diffusivity), t) for t, value in curve]
            difference, moment = max(away, key=lambda item: abs(item[0]))
            run["curve"] = {"instants": len(curve), "largest_minus_series": difference}
            run["curve"]["largest_at_s"] = moment
    data["versions"] = {"omphys": "main of 2026-12-28 (dolfinx 0.11.0, WSL2)"}
    return data


def series(time: float, diffusivity: float) -> float:
    """Downstream flow of the slab at ``time`` for a (effective) diffusivity, mol/(m^2 s)."""
    decay = math.pi**2 * diffusivity * time / LENGTH**2
    terms = (2 * (-1) ** m * math.exp(-(m**2) * decay) for m in range(1, 200))
    return STEADY * (1 + math.fsum(terms))


def farthest(omphys: dict[str, Any], kind: str) -> str:
    """Return the table of the largest difference from the series over each curve."""
    rows = []
    for mesh in MESHES:
        curve = omphys["runs"][f"{kind}_{mesh}"]["curve"]
        difference = f"{curve['largest_minus_series'] / STEADY:+.1e}"
        rows.append([mesh, str(curve["instants"]), difference, f"{curve['largest_at_s']:g} s"])
    header = ["Mesh", "Instants", "Run minus series, over the steady flow", "At"]
    return tools.table(header, rows)


def comparison(festim: dict[str, Any], omphys: dict[str, Any]) -> str:
    """Return the Markdown comparison."""
    sections = []
    for kind, title, value in (
        ("free", "Without the trap: the series is exact", DIFFUSIVITY),
        (
            "trap",
            "With the trap: the series is the effective-diffusivity approximation",
            EFFECTIVE,
        ),
    ):
        times = list(omphys["runs"][f"{kind}_coarse"]["molar_flow"])
        exact = {t: series(float(t), value) for t in times}
        rows, codes = [], []
        for name, data in (("Omphys", omphys), ("FESTIM", festim)):
            for mesh in MESHES:
                flow = data["runs"][f"{kind}_{mesh}"]["molar_flow"]
                errors = (f"{(flow[t] - exact[t]) / STEADY:+.1e}" for t in times)
                rows.append([f"{name}, {mesh}", *errors])
        for mesh in MESHES:
            ours = omphys["runs"][f"{kind}_{mesh}"]["molar_flow"]
            theirs = festim["runs"][f"{kind}_{mesh}"]["molar_flow"]
            codes.append(
                [mesh, *(f"{(ours[t] - theirs[t]) / STEADY:+.1e}" for t in times)],
            )
        header = [f"{t} s" for t in times]
        values = ["**Series** (mol/(m² s))", *(f"{exact[t]:.6e}" for t in times)]
        sections.append(
            f"## {title}\n\nRun minus series, over the steady flow:\n\n"
            f"{tools.table(['Run', *header], [values, *rows])}\n\n"
            f"Omphys minus FESTIM on the same mesh and step, over the steady flow:\n\n"
            f"{tools.table(['Mesh', *header], codes)}\n\n"
            f"Omphys over the whole curve, where it is farthest from the series:\n\n"
            f"{farthest(omphys, kind)}"
        )
    short, full, state, state_full = (omphys["runs"][name]["molar_flow"] for name in EXTRA)
    saturation = tools.table(
        ["Rate", *(f"{t} s" for t in short)],
        [
            ["k c_m n (mol/(m² s))", *(f"{v:.6e}" for v in short.values())],
            ["k c_m (n - c_t) (mol/(m² s))", *(f"{full[t]:.6e}" for t in short)],
            [
                "Difference over the steady flow",
                *(f"{(short[t] - full[t]) / STEADY:+.1e}" for t in short),
            ],
        ],
    )
    two, theirs = (d["runs"]["trap_coarse"]["molar_flow"] for d in (omphys, festim))
    variable = tools.table(
        ["Trapped hydrogen", *(f"{t} s" for t in two)],
        [
            ["Second species (mol/(m² s))", *(f"{v:.6e}" for v in two.values())],
            ["State variable (mol/(m² s))", *(f"{state[t]:.6e}" for t in two)],
            [
                "Difference over the steady flow",
                *(f"{(state[t] - two[t]) / STEADY:+.1e}" for t in two),
            ],
            ["State variable, full rate (mol/(m² s))", *(f"{state_full[t]:.6e}" for t in two)],
            [
                "Full rate minus FESTIM (coarse) over the steady flow",
                *(f"{(state_full[t] - theirs[t]) / STEADY:+.1e}" for t in two),
            ],
        ],
    )
    against = []
    for kind, reference in (("exchange", "trap"), ("filled", "filled")):
        rows = []
        for mesh in MESHES:
            ours = omphys["runs"][f"{kind}_{mesh}"]["molar_flow"]
            code = festim["runs"][f"{reference}_{mesh}"]["molar_flow"]
            rows.append([f"FESTIM, {mesh} (mol/(m² s))", *(f"{code[t]:.6e}" for t in two)])
            difference = (f"{(ours[t] - code[t]) / STEADY:+.1e}" for t in two)
            rows.append([f"Omphys minus FESTIM, {mesh}, over the steady flow", *difference])
        against.append(tools.table(["Run", *(f"{t} s" for t in two)], rows))
    book, filled = against
    stack = ", ".join(f"{k} {v}" for k, v in festim["versions"].items())
    body = "\n\n".join(sections)
    return f"""# Permeation through a slab: Omphys, FESTIM and the series (ADR 0054)

Written by `reference_open/compare.py` from `results_festim.json` (computed by {stack}) and
`results_omphys.json` ({omphys["versions"]["omphys"]}). Downstream flow of mobile hydrogen;
steady value D c0 / L = {STEADY:.6e} mol/(m² s). Meshes: coarse 99 cells and 0.5 s (those of
the FESTIM V&V book), middle 198 and 0.25 s, fine 396 and 0.125 s; P1, backward Euler.
The effective diffusivity is D / (1 + k n / p) = {EFFECTIVE:.6e} m²/s.
Each Omphys run gives the whole curve (`output.boundary_series`), every 0.5 s.

{body}

## Trapping rate, with and without saturation

Omphys, 99 cells, steps of 0.02 s (`short_steps` and `full_rate`):

{saturation}

## Trapped hydrogen as a state variable

`state_variable`, 99 cells, steps of 0.5 s, against the two-species model on the same mesh and
step (`trap_coarse`), and `state_full_rate` with the rate FESTIM uses, k c_m (n - c_t) - p c_t.
See the README, "What this case found".

{variable}

## The source `immobile_exchange`, full rate

One species with the source `immobile_exchange` (ADR 0061), k c_m (n - c_t) - p c_t, the rate
FESTIM solves. The case of the book (`exchange_*`), where at most 1.5e-4 of the traps fill:

{book}

Few traps that release slowly (`filled_*`; n = 0.02 mol/m³, p = 1000 1/s, not in the book): 93 %
of them fill at the upstream face, and the flow comes through only once they have.

{filled}
"""


def main(argv: list[str] | None = None) -> None:
    """Write the comparison."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from-runs", action="store_true", help="rebuild results_omphys.json")
    if parser.parse_args(argv).from_runs:
        tools.write_json(OMPHYS, omphys_from_runs())
    text = comparison(tools.read_json(FESTIM), tools.read_json(OMPHYS))
    OUTPUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUTPUT}")


if __name__ == "__main__":
    main()
