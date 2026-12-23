"""Run FESTIM on the manufactured solution (ADR 0054) and write ``results_festim.json``.

FESTIM itself (Apache-2.0, https://github.com/festim-dev/FESTIM) computes these numbers, for
the problem of the page "Simple diffusion with varying temperature" of the FESTIM V&V book (R.
Delaporte-Mathurin, J. Santana, V. Kulagin, 2024, https://hdl.handle.net/1721.1/156690.3).
The page prints one number, the L2 error on 100 x 100 squares; it is copied into
``compare.py``, not computed here. In the environment of
``../../hydrogen_permeation_reference/reference_open/environment-festim.yml`` (seconds)::

    python solve_festim.py
"""

from __future__ import annotations

import json
import math
from importlib import metadata
from pathlib import Path

import fenics
import festim as F  # noqa: N812  (the name FESTIM's documentation uses)
import sympy as sp

HERE = Path(__file__).resolve().parent
CELLS = (25, 50, 100)
D_0, E_D = 2, 2  # m^2/s, eV


def solve(cells: int) -> dict[str, float]:
    """Return the L2 errors on ``cells`` x ``cells`` squares, each cut in two."""
    mesh = fenics.UnitSquareMesh(cells, cells)
    volumes = fenics.MeshFunction("size_t", mesh, 2, 1)
    surfaces = fenics.MeshFunction("size_t", mesh, 1, 0)
    fenics.CompiledSubDomain("on_boundary").mark(surfaces, 1)

    exact = 1 + 2 * F.x**2 + 3 * F.y**2
    temperature = 300 + F.x
    diffusivity = D_0 * sp.exp(-E_D / (F.k_B * temperature))
    source = -diffusivity * (4 * F.x * E_D / (F.k_B * temperature**2) + 10)

    model = F.Simulation(log_level=40)
    model.mesh = F.Mesh(mesh, volume_markers=volumes, surface_markers=surfaces)
    model.sources = [F.Source(source, volume=1, field="solute")]
    model.boundary_conditions = [F.DirichletBC(surfaces=[1], value=exact, field="solute")]
    model.materials = F.Material(id=1, D_0=D_0, E_D=E_D)
    model.T = F.Temperature(temperature)
    model.settings = F.Settings(
        absolute_tolerance=1e-10, relative_tolerance=1e-10, transient=False
    )
    model.initialise()
    model.run()

    computed = model.h_transport_problem.mobile.post_processing_solution
    expression = fenics.Expression(sp.printing.ccode(exact), degree=4)
    projected = fenics.project(expression, fenics.FunctionSpace(mesh, "CG", 1))
    x = fenics.SpatialCoordinate(mesh)
    difference = computed - (1 + 2 * x[0] ** 2 + 3 * x[1] ** 2)
    return {
        "error": math.sqrt(fenics.assemble(difference**2 * fenics.dx)),
        "error_book_measure": fenics.errornorm(computed, projected, "L2"),
    }


def main() -> None:
    """Run every mesh."""
    versions = {}
    for name in ("FESTIM", "fenics-dolfin", "numpy"):
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
    data = {
        "code": "FESTIM",
        "versions": versions,
        "k_B_eV_per_K": F.k_B,
        "runs": {f"n{cells}": solve(cells) for cells in CELLS},
    }
    (HERE / "results_festim.json").write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
