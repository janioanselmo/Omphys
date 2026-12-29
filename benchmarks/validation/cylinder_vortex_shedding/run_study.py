"""Mesh and time step study of the cylinder in a channel, DFG cases 2D-1 and 2D-2 (README.md).

    python run_study.py steady                          # Re 20, on a sequence of meshes
    python run_study.py shedding --march 0.01:9         # Re 100, from rest
    python run_study.py shedding --march 0.01:5 0.005:9 # goes on from there, with other steps
    python run_study.py shedding --march 0.01:9 --near 3 --degree 3
    python run_study.py check                           # a run in two pieces against a whole one

``--near`` is the cell size at the cylinder in mm; those of the wake (3 times) and of the rest
(6.7 times) follow it. Every result is a line of ``results/steady.csv`` or
``results/shedding.csv``, written as soon as it is there. The oscillation settles slowly: a run
to 7 s still has a mean largest lift 0.003 too low (the column ``last growth of the lift``).

A run of the case 2D-2 goes on for as long as ``--minutes`` allows and keeps the last two instants
of the fields, so the same command run again goes on where it was. Omphys has no such restart:
:func:`kept` puts the fields back into the solver, which then takes the steps of a run that was
never stopped (``check`` compares the two).
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import numpy as np
from compare import (
    INTERVAL,
    REFERENCE,
    STEADY_INTERVAL,
    STEADY_REFERENCE,
    coefficients,
    extremes,
    measure,
)

HERE = Path(__file__).parent
STUDY = """\
studies:
  shedding:
    steps:
      - {{type: transient, scheme: {scheme}, span: {{start: {start!r} s, end: {end!r} s,
         step: {step!r} s}}, output_every: 1}}
output: {{formats: [], boundary_series: true}}
"""


def model_text(name: str, near: float, degree: int) -> tuple[str, dict[str, str]]:
    """Return a model with elements of that degree, and the cell sizes for ``near`` (mm)."""
    text = (HERE / name).read_text(encoding="utf-8")
    kind = "    type: laminar_flow\n"
    assert text.count(kind) == 1
    text = text.replace(kind, f"{kind}    discretization: {{degree: {degree}}}\n")
    return text, {k: f"{near * f!r} mm" for k, f in (("near", 1), ("wake", 3), ("far", 20 / 3))}


def write_row(file: Path, row: dict[str, Any]) -> None:
    """Add a line to a table, and print it."""
    new = not file.exists()
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("a", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, list(row))
        if new:
            writer.writeheader()
        writer.writerow(row)
    print(json.dumps(row), flush=True)


def rows_of(file: Path) -> list[dict[str, str]]:
    """Read a CSV file."""
    with file.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def size_of(manifest: dict[str, Any]) -> dict[str, int]:
    """Cells of the mesh and unknowns of the last step."""
    return {"cells": manifest["mesh"]["cells"], "unknowns": manifest["engine"]["unknowns"]}


def against(found: dict[str, float], reference: dict[str, float], interval: Any) -> None:
    """Print each quantity with its difference from the reference and its published interval."""
    for name, value in found.items():
        line = f"  {name:20s} {value:9.5f}"
        if name in reference:
            line += f"  reference {reference[name]:9.5f} ({value / reference[name] - 1:+.3%})"
        if name in interval:
            low, high = interval[name]
            line += f"  interval {low} to {high}: {'in' if low <= value <= high else 'OUT'}"
        print(line, flush=True)


# ------------------------------------------------------------------------------- case 2D-1


def steady(near: float, degree: int, results: Path) -> None:
    """Solve the case 2D-1 on one mesh."""
    from omphys.interfaces.api import run

    text, sizes = model_text("steady.yaml", near, degree)
    folder = results / f"steady_near{near:g}_P{degree}"
    folder.mkdir(parents=True, exist_ok=True)
    model = folder / "model.yaml"
    model.write_text(text, encoding="utf-8")
    start = time.perf_counter()
    report = run(model, folder, parameters=sizes)
    if not report.ok or report.result is None:
        raise SystemExit("; ".join(str(p) for p in report.problems))
    forces = {
        q.name: q.value
        for q in report.result.boundary_quantities
        if q.boundary == "cylinder" and q.name.startswith("force")
    }
    pressure = {r["probe"]: r for r in rows_of(folder / "steady_flow_pressure_probes.csv")}
    axis = [
        (float(r["x [m]"]), float(r["velocity[0] [m/s]"]))
        for r in rows_of(folder / "steady_flow_probes.csv")
        if r["probe"].startswith("bubble")
    ]
    x, u = np.array(sorted(axis)).T
    turn = int(np.flatnonzero((u[:-1] < 0) & (u[1:] >= 0))[0])
    end = x[turn] - u[turn] * (x[turn + 1] - x[turn]) / (u[turn + 1] - u[turn])
    drag, lift = coefficients(np.array([forces["force_x"], forces["force_y"]]), speed=0.2)
    difference = [float(pressure[p]["pressure [Pa]"]) for p in ("front", "back")]
    found = {
        "drag": float(drag),
        "lift": float(lift),
        "recirculation length": float(end - 0.25),
        "pressure difference": difference[0] - difference[1],
    }
    info = size_of(report.manifest)
    row = {"near [mm]": near, "degree": degree, "cells": info["cells"]}
    row |= {"unknowns": info["unknowns"], "seconds": round(time.perf_counter() - start)}
    write_row(results / "steady.csv", row | found)
    against(found, STEADY_REFERENCE, STEADY_INTERVAL)


# ------------------------------------------------------------------------------- case 2D-2


@contextmanager
def kept(file: Path, given: Path | None) -> Iterator[None]:
    """Start the flow from the fields in ``given`` and leave the last two instants in ``file``."""
    from omphys.infrastructure.fenicsx.fields_transient import FieldStepper

    start, made = FieldStepper.start, []

    def starting(self: Any, at: float, first: float) -> None:
        made.append(self)
        if given is None:
            start(self, at, first)
            return
        with np.load(given) as data:
            times = data["times"]
            levels = [[data[f"{i}_{j}"] for j in range(len(self.u))] for i in range(len(times))]
        if [len(a) for a in levels[-1]] != [len(f.x.array) for f in self.u]:
            raise SystemExit(f"{given} is of another mesh")
        assert abs(times[-1] - at) < 1e-9
        self.levels = list(zip(times.tolist(), levels, strict=True))
        self._set_time(at)
        self.restore(levels[-1])

    FieldStepper.start = starting
    try:
        yield
        [stepper] = made
        levels = stepper.levels[-2:]
        arrays = {f"{i}_{j}": a for i, (_, v) in enumerate(levels) for j, a in enumerate(v)}
        part = file.with_suffix(".part.npz")
        np.savez(part, times=[t for t, _ in levels], **arrays)
        part.replace(file)
    finally:
        FieldStepper.start = start


def piece(
    near: float, degree: int, scheme: str, folder: Path, span: tuple[float, float, float]
) -> dict[str, Any]:
    """March over a ``span`` (start, end, step; s) and add its instants to the series."""
    from omphys.interfaces.api import run

    start, end, step = span
    text, sizes = model_text("model.yaml", near, degree)
    text = text[: text.index("studies:")] + STUDY.format(
        scheme=scheme, start=start, end=end, step=step
    )
    out = folder / "piece"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    model = out / "model.yaml"
    model.write_text(text, encoding="utf-8")
    fields = folder / "fields.npz"
    with kept(fields, fields if start > 0 else None):
        report = run(model, out, parameters=sizes)
        if not report.ok or report.result is None:
            raise SystemExit("; ".join(str(p) for p in report.problems))
    table: dict[float, dict[str, float]] = {}
    for r in rows_of(out / "shedding_flow_boundaries.csv"):
        if r["boundary"] == "cylinder" and r["quantity"].startswith("force"):
            table.setdefault(float(r["time [s]"]), {})[r["quantity"]] = float(r["value"])
    for r in rows_of(out / "shedding_flow_pressure_probes.csv"):
        if (at := float(r["time [s]"])) in table:
            table[at][r["probe"]] = float(r["pressure [Pa]"])
    names = ("force_x", "force_y", "front", "back")
    series = folder / "series.csv"
    if start == 0:
        series.write_text(f"time,{','.join(names)}\n", encoding="utf-8")
    with series.open("a", encoding="utf-8") as stream:
        for at, values in sorted(table.items()):
            stream.write(",".join([repr(at), *(repr(values[n]) for n in names)]) + "\n")
    return size_of(report.manifest)


def shedding(
    near: float,
    degree: int,
    scheme: str,
    marches: list[str],
    results: Path,
    minutes: float,
    size: int,
) -> None:
    """March the case 2D-2 through ``STEP:END`` (s), each from where the one before it ends."""
    began = time.perf_counter()
    name, before = f"shedding_near{near:g}_P{degree}_{scheme}", None
    for march in marches:
        step, end = map(float, march.split(":"))
        name += f"_{step:g}to{end:g}"
        folder = results / name
        if before is not None and not (folder / "fields.npz").exists():
            folder.mkdir(parents=True, exist_ok=True)
            for kind in ("series.csv", "fields.npz"):
                shutil.copy(before / kind, folder / kind)
        left = minutes - (time.perf_counter() - began) / 60
        info = advance(near, degree, scheme, folder, step, end, left, size)
        if info is None:
            return
        before = folder
    report(folder, near, degree, scheme, step, info, results)


def advance(
    near: float,
    degree: int,
    scheme: str,
    folder: Path,
    step: float,
    end: float,
    minutes: float,
    size: int,
) -> dict[str, Any] | None:
    """March in pieces of ``size`` steps; None if the time is over before the ``end``."""
    began = time.perf_counter()
    longest = 0.0
    while True:
        now = 0.0
        if (folder / "fields.npz").exists():
            with np.load(folder / "fields.npz") as data:
                now = float(data["times"][-1])
        left = round((end - now) / step)
        if left <= 0:
            break
        if (time.perf_counter() - began + longest) / 60 > minutes:
            print(f"stopped at t = {now:g} s; run it again to go on")
            return None
        steps = min(size, left)
        before = time.perf_counter()
        upto = end if steps == left else round(now + steps * step, 9)
        info = piece(near, degree, scheme, folder, (now, upto, step))
        longest = max(longest, time.perf_counter() - before)
        print(f"t = {upto:g} s, {longest / steps:.2f} s a step", flush=True)
        (folder / "info.json").write_text(json.dumps(info), encoding="utf-8")
    return dict(json.loads((folder / "info.json").read_text(encoding="utf-8")))


def report(
    folder: Path,
    near: float,
    degree: int,
    scheme: str,
    step: float,
    info: dict[str, Any],
    results: Path,
) -> None:
    """Measure the last periods of a series and add them to the table."""
    times, fx, fy, front, back = np.loadtxt(folder / "series.csv", delimiter=",", skiprows=1).T
    drag, lift = coefficients(np.array([fx, fy]))
    kept = times >= times[-1] - 1.1  # three whole periods
    found = measure(times[kept], drag[kept], lift[kept], (front - back)[kept])
    row = {"near [mm]": near, "degree": degree, "scheme": scheme, "step [s]": step}
    row |= {"end [s]": times[-1], "cells": info["cells"], "unknowns": info["unknowns"]}
    tops = [value for _, value in extremes(times, lift, 1)]
    row["last growth of the lift"] = tops[-1] - tops[-2]  # small once the flow is periodic
    write_row(results / "shedding.csv", row | found)
    against(found, REFERENCE, INTERVAL)


def check(results: Path) -> None:
    """Compare a run in two pieces with one of the same steps that was not stopped."""
    folder = results / "check"
    piece(24, 2, "bdf2", folder / "whole", (0.0, 0.1, 0.01))
    piece(24, 2, "bdf2", folder / "pieces", (0.0, 0.05, 0.01))
    piece(24, 2, "bdf2", folder / "pieces", (0.05, 0.1, 0.01))
    whole, pieces = (
        np.loadtxt(folder / name / "series.csv", delimiter=",", skiprows=1)
        for name in ("whole", "pieces")
    )
    print("largest difference:", np.abs(whole - pieces).max(axis=0), "of", np.abs(whole[-1]))


def main() -> None:
    """Run what is asked for."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", maxsplit=1)[0])
    parser.add_argument("case", choices=["steady", "shedding", "check"])
    parser.add_argument("--near", type=float, nargs="+", help="mm; default 12 6 3, or 6")
    parser.add_argument("--degree", type=int, nargs="+", default=[2], choices=[2, 3])
    parser.add_argument("--march", nargs="+", default=["0.01:9"], metavar="STEP:END", help="s")
    parser.add_argument("--scheme", default="bdf2", choices=["bdf2", "backward_euler"])
    parser.add_argument("--minutes", type=float, default=15, help="begin no piece after them")
    parser.add_argument("--piece", type=int, default=50, help="steps between two savings")
    parser.add_argument("--results", type=Path, default=Path("results"))
    asked = parser.parse_args()
    if asked.case == "check":
        check(asked.results)
        return
    for near in asked.near or ([12.0, 6.0, 3.0] if asked.case == "steady" else [6.0]):
        for degree in asked.degree:
            if asked.case == "steady":
                steady(near, degree, asked.results)
            else:
                shedding(
                    near,
                    degree,
                    asked.scheme,
                    asked.march,
                    asked.results,
                    asked.minutes,
                    asked.piece,
                )


if __name__ == "__main__":
    sys.exit(main())
