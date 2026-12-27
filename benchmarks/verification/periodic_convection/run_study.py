"""Rolls between a warm floor and a cold ceiling, with periodic sides: Nusselt numbers.

One pair of rolls (Rayleigh-Benard convection, Boussinesq, Prandtl number 0.71) in a cell as wide
as the critical wavelength, from a disturbed conduction to the steady state. See ``README.md``.

    python run_study.py [--cells 10 16] [--rayleigh 2500 5000 10000]
"""

from __future__ import annotations

import argparse
import math
import tempfile
import time
from pathlib import Path

from omphys.interfaces.api import run

PRANDTL, WAVENUMBER = 0.71, 3.117
WIDTH = 2 * math.pi / WAVENUMBER  # of the cell, over its height
CLEVER_BUSSE = {2500: 1.475, 5000: 2.116, 10000: 2.661, 30000: 3.662}

MODEL = f"""\
schema_version: 1
name: rolls
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [{WIDTH!r} m, 1 m]
    sides: {{left: xmin, right: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: SIZE m}}
constraints:
  cell: {{type: periodic, source: left, target: right, translation: [{WIDTH!r} m, 0 m]}}
materials:
  m:
    regions: fluid
    properties: {{density: 1 kg/m^3, dynamic_viscosity: {PRANDTL} Pa*s,
      thermal_conductivity: 1 W/(m*K), heat_capacity: 1 J/(kg*K)}}
physics:
  flow:
    type: laminar_flow
    discretization: {{degree: 3}}
    initial: {{velocity: 0 m/s}}
    sources:
      - {{type: body_force, force_density_y: {{expression: "LIFT[N/m^3/K]*temperature"}}}}
    boundary_conditions: [{{type: wall, boundaries: [bottom, top]}}]
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    initial:
      temperature:
        expression: "1[K]*(1 - y/1[m] + 0.3*sin(pi*y/1[m])*cos({WAVENUMBER}*x/1[m]))"
    sources:
      - type: advection
        velocity_x: {{expression: velocity_x}}
        velocity_y: {{expression: velocity_y}}
    boundary_conditions:
      - {{type: temperature, boundaries: bottom, temperature: 1 K}}
      - {{type: temperature, boundaries: top, temperature: 0 K}}
studies:
  main:
    steps:
      - type: transient
        scheme: backward_euler
        span: {{end: END s, step: STEP s}}
        coupling: {{acceleration: anderson, max_iterations: 60, tolerance: 1e-6}}
output: {{boundary_series: true}}
"""


def nusselt(rayleigh: float, cells: int, end: float, step: float) -> tuple[float, float, float]:
    """Return the Nusselt numbers of ceiling and floor, and the last change of the ceiling."""
    text = MODEL.replace("SIZE", repr(1 / cells)).replace("LIFT", repr(rayleigh * PRANDTL))
    text = text.replace("END", repr(end)).replace("STEP", repr(step))
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "model.yaml"
        path.write_text(text, encoding="utf-8")
        report = run(path, Path(folder) / "results")
        if not report.ok or report.result is None:
            raise SystemExit("; ".join(str(p) for p in report.problems))
        series = {
            h.boundary: h.values for h in report.result.boundary_series if h.name == "heat_flow"
        }
    top = [v / WIDTH for v in series["top"]]
    return top[-1], -series["bottom"][-1] / WIDTH, top[-1] - top[-2]


def main() -> None:
    """Print one row per Rayleigh number and mesh."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cells", type=int, nargs="+", default=[10, 16])
    parser.add_argument("--rayleigh", type=int, nargs="+", default=[2500, 5000, 10000])
    parser.add_argument("--end", type=float, default=1.5, help="s, in units of H^2 / alpha")
    parser.add_argument("--step", type=float, default=0.05)
    given = parser.parse_args()
    for rayleigh in given.rayleigh:
        for cells in given.cells:
            start = time.perf_counter()
            top, bottom, change = nusselt(rayleigh, cells, given.end, given.step)
            known = CLEVER_BUSSE.get(rayleigh, math.nan)
            print(
                f"Ra {rayleigh}, {cells} cells: Nu {top:.5f} (floor {bottom:.5f}, last change "
                f"{change:.1e}), published {known}, difference {100 * (top / known - 1):+.2f} %, "
                f"{time.perf_counter() - start:.0f} s",
                flush=True,
            )


if __name__ == "__main__":
    main()
