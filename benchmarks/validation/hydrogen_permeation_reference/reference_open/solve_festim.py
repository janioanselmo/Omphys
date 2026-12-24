"""Run FESTIM on the slab with one trap (ADR 0054) and write ``results_festim.json``.

FESTIM itself (Apache-2.0, https://github.com/festim-dev/FESTIM) computes these numbers, from
the parameters of the page "Effective diffusivity regime" of the FESTIM V&V book (R.
Delaporte-Mathurin, J. Santana, V. Kulagin, 2024, https://hdl.handle.net/1721.1/156690.3; case
Val-1da of TMAP7's V&V report). The page prints no numbers, only a figure, so its run is
repeated here; ``trap_coarse`` is its mesh and time step. ``free_*`` leaves the trap out;
``filled_*`` (not in the book) has few traps that release slowly, so that nearly all fill. In
the environment of ``environment-festim.yml`` (seconds)::

    python solve_festim.py
"""

from __future__ import annotations

import json
import math
from importlib import metadata
from pathlib import Path
from typing import Any

import festim as F  # noqa: N812  (the name FESTIM's documentation uses)
import numpy as np

HERE = Path(__file__).resolve().parent
AVOGADRO = 6.0221408e23  # 1/mol, the book's value
TUNGSTEN = 6.3382e28  # atoms/m^3
TEMPERATURE = 1000.0  # K
LENGTH = 1e-3  # m
TIMES = (10.0, 15.0, 20.0, 30.0, 40.0, 60.0, 100.0)  # s, where the flow is compared
MESHES = {"coarse": (99, 0.5), "middle": (198, 0.25), "fine": (396, 0.125)}  # cells, step (s)
SURFACE = math.sqrt(1e5) * 2.9e-5 * math.exp(-1 / (F.k_B * TEMPERATURE)) * 1.0525e5  # mol/m^3


TRAPS = {
    "trap": {"p_0": 1e13, "E_p": 1, "density": 1e-3 * TUNGSTEN},
    "filled": {"p_0": 1000.0, "E_p": 0, "density": 0.02 * AVOGADRO},
}
"""Release constant (1/s, eV) and density (1/m^3) of the trap; ``free`` has none."""


def solve(cells: int, step: float, *, trap: dict[str, float] | None) -> dict[str, Any]:
    """Return the downstream flow (mol/(m^2 s)) at ``TIMES``."""
    model = F.Simulation(log_level=40)
    model.mesh = F.MeshFromVertices(vertices=np.linspace(0, LENGTH, num=cells + 1))
    model.materials = F.Material(id=1, D_0=1.9e-7, E_D=0.2)
    model.T = F.Temperature(value=TEMPERATURE)
    model.boundary_conditions = [
        F.DirichletBC(surfaces=1, value=SURFACE * AVOGADRO, field=0),
        F.DirichletBC(surfaces=2, value=0, field=0),
    ]
    if trap is not None:
        model.traps = [
            F.Trap(
                k_0=1.58e7 / AVOGADRO,
                E_k=0.2,
                materials=model.materials[0],
                **trap,
            )
        ]
    model.settings = F.Settings(
        absolute_tolerance=1e10, relative_tolerance=1e-10, final_time=TIMES[-1]
    )
    model.dt = F.Stepsize(step)
    quantities = F.DerivedQuantities([F.HydrogenFlux(surface=2)])
    model.exports = [quantities]
    model.initialise()
    model.run()
    times = np.asarray(quantities.t)
    flow = np.abs(np.asarray(quantities.filter(surfaces=2).data)) / AVOGADRO
    found = {}
    for moment in TIMES:
        index = int(np.argmin(np.abs(times - moment)))
        if abs(times[index] - moment) > 1e-6 * step:
            raise RuntimeError(f"FESTIM has no step at {moment} s: {times[index]} s")
        found[f"{moment:g}"] = float(flow[index])
    return {"cells": cells, "step_s": step, "molar_flow": found}


def main() -> None:
    """Run every mesh, with each trap and without."""
    runs = {
        f"{kind}_{mesh}": solve(cells, step, trap=TRAPS.get(kind))
        for kind in ("trap", "free", "filled")
        for mesh, (cells, step) in MESHES.items()
    }
    stack = ("FESTIM", "fenics-dolfin", "numpy")
    versions = {}
    for name in stack:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
    data = {"code": "FESTIM", "versions": versions, "k_B_eV_per_K": F.k_B, "runs": runs}
    (HERE / "results_festim.json").write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
