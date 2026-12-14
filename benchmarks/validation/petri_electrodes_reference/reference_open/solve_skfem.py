"""Solve the Petri dish case with scikit-fem, an independent open-source code (ADR 0054).

The problem of ``../model.template.yaml`` with the **fictitious** values of
``../parameters.example.yaml`` (the author's values are private and are not used here):
DC electric currents in the electrolyte and the two films only, the potential ``V_dc`` on
the film1 | electrode1 face and 0 on the film2 | electrode2 face (interior faces of the
whole mesh, boundaries of the conducting part); transient heat in every region, the Joule
heat sigma |grad V|^2 of the electrolyte and the films as the source, insulated outside,
backward Euler from ``T_initial`` to ``t_end`` with step ``dt``. Lagrange P2 for both
fields, as in the Omphys model.

Both codes read the same Gmsh meshes (``../make_mesh.py`` with the example parameters):
the comparison checks the formulation and the assembly, not the mesher. scikit-fem reads
the ``.msh`` file through meshio; the electric problem is solved on the sub-mesh of the
conducting regions and its Joule load is mapped to the heat unknowns by the coordinates of
the nodes.

Usage::

    uv run --group reference python \
        benchmarks/validation/petri_electrodes_reference/reference_open/solve_skfem.py \
        MESH.msh [MESH.msh ...]

writes ``results_skfem.json`` next to this script, one run per mesh (named after the file):
the Joule power by region, the potential at the three probes, and the temperature at the
three probes at every step.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import numpy as np
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import open_reference_tools as tools

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "results_skfem.json"
PARAMETERS = HERE.parent / "parameters.example.yaml"
MM = 1e-3
CONDUCTING = ("electrolyte", "film1", "film2")
REGIONS = ("electrolyte", "glass", "electrode1", "electrode2", "film1", "film2", "tape")
MATERIAL = {
    "electrolyte": "saline",
    "glass": "glass",
    "electrode1": "steel",
    "electrode2": "steel",
    "film1": "film",
    "film2": "film",
    "tape": "tape",
}


def parameters() -> dict[str, float]:
    """Return the example parameters in SI units (plain numbers)."""
    import pint

    units = pint.UnitRegistry()
    raw = yaml.safe_load(PARAMETERS.read_text(encoding="utf-8"))["parameters"]
    values: dict[str, float] = {}
    for name, text in raw.items():
        quantity = units.Quantity(str(text))
        values[name] = float(quantity.to_base_units().magnitude)
    return values


def interface_vertices(m: Any, first: str, second: str) -> np.ndarray:
    """Vertices of the facets shared by elements of regions ``first`` and ``second``."""
    region = np.full(m.nelements, -1)
    region[m.subdomains[first]] = 0
    region[m.subdomains[second]] = 1
    f2t = m.f2t
    inner = f2t[1] >= 0
    pair = np.sort(np.vstack([region[f2t[0, inner]], region[f2t[1, inner]]]), axis=0)
    facets = np.nonzero(inner)[0][(pair[0] == 0) & (pair[1] == 1)]
    if facets.size == 0:
        raise RuntimeError(f"no facet between {first} and {second}")
    return np.unique(m.facets[:, facets])


def solve(path: Path) -> dict[str, Any]:
    """One mesh: the electric problem, then the transient heat problem."""
    from skfem import Basis, BilinearForm, ElementTetP2, LinearForm, MeshTet
    from skfem.helpers import dot, grad

    timer = tools.Timer()
    p = parameters()
    m = MeshTet.load(str(path)).scaled(MM)
    element = ElementTetP2()

    @BilinearForm
    def laplace(u, v, w):  # type: ignore[no-untyped-def]
        return w.c * dot(grad(u), grad(v))

    @BilinearForm
    def mass(u, v, w):  # type: ignore[no-untyped-def]
        return w.c * u * v

    @LinearForm
    def joule(v, w):  # type: ignore[no-untyped-def]
        return w.c * dot(grad(w.V), grad(w.V)) * v

    def per_region(values: dict[str, float], mesh: Any, regions: tuple[str, ...]) -> np.ndarray:
        """Piecewise-constant coefficient (one value per element)."""
        c = np.zeros(mesh.nelements)
        for name in regions:
            c[mesh.subdomains[name]] = values[name]
        return c

    # Electric currents on the conducting sub-mesh.
    sigma = {
        "electrolyte": p["sigma_saline"],
        "film1": p["sigma_film"],
        "film2": p["sigma_film"],
    }
    elements = np.concatenate([m.subdomains[name] for name in CONDUCTING])
    sub, vertex_map = m.restrict(elements, return_mapping=True)
    to_sub = {int(old): new for new, old in enumerate(vertex_map)}
    e_basis = Basis(sub, element)
    c_sigma = per_region(sigma, sub, CONDUCTING)
    c_sigma_field = np.repeat(c_sigma[:, None], e_basis.X.shape[-1], axis=1)
    a_e = laplace.assemble(e_basis, c=c_sigma_field)

    def face_dofs(first: str, second: str) -> np.ndarray:
        vertices = {to_sub[int(v)] for v in interface_vertices(m, first, second)}
        facets = np.nonzero(np.all(np.isin(sub.facets, list(vertices)), axis=0))[0]
        facets = facets[sub.f2t[1, facets] < 0]  # boundary facets of the sub-mesh only
        return np.asarray(e_basis.get_dofs(facets).all())

    hv, ground = face_dofs("film1", "electrode1"), face_dofs("film2", "electrode2")
    fixed = np.concatenate([hv, ground])
    values = np.concatenate([np.full(hv.size, p["V_dc"]), np.zeros(ground.size)])
    free = np.setdiff1d(np.arange(e_basis.N), fixed)
    potential = tools.Constrained(a_e, free, fixed).solver()(np.zeros(e_basis.N), values)

    joule_power = {}
    for name in CONDUCTING:
        b = e_basis.with_elements(sub.subdomains[name])
        density = sigma[name] * dot(grad(b.interpolate(potential)), grad(b.interpolate(potential)))
        joule_power[name] = float((density * b.dx).sum())
    joule_power["total"] = sum(joule_power.values())

    probes = {
        "gap": (0.0, 0.0, p["z_gap_probe"]),
        "above_gap": (0.0, 0.0, p["z_above_probe"]),
        "far": (p["x_far_probe"], 0.0, p["z_far_probe"]),
    }
    xyz = np.array(list(probes.values()), dtype=float).T
    potential_at = dict(zip(probes, map(float, e_basis.probes(xyz) @ potential), strict=True))

    # Joule load on the sub-mesh's heat unknowns, mapped to the whole mesh's.
    h_basis = Basis(m, element)
    sub_heat = Basis(sub, element)
    load_sub = joule.assemble(sub_heat, c=c_sigma_field, V=e_basis.interpolate(potential))
    key = lambda xyz_: tuple(np.round(xyz_ / 1e-7).astype(np.int64))  # noqa: E731
    where = {key(h_basis.doflocs[:, j]): j for j in range(h_basis.N)}
    rows = np.array([where[key(sub_heat.doflocs[:, i])] for i in range(sub_heat.N)])
    load = np.zeros(h_basis.N)
    np.add.at(load, rows, load_sub)

    # Transient heat, every region, backward Euler.
    k = {r: p[f"k_{MATERIAL[r]}"] for r in REGIONS}
    rho_cp = {r: p[f"rho_{MATERIAL[r]}"] * p[f"cp_{MATERIAL[r]}"] for r in REGIONS}
    nq = h_basis.X.shape[-1]  # quadrature points per element
    c_k = np.repeat(per_region(k, m, REGIONS)[:, None], nq, axis=1)
    c_c = np.repeat(per_region(rho_cp, m, REGIONS)[:, None], nq, axis=1)
    stiffness = laplace.assemble(h_basis, c=c_k).tocsr()
    capacity = mass.assemble(h_basis, c=c_c).tocsr()
    dt, steps = p["dt"], round(p["t_end"] / p["dt"])
    system = tools.Constrained(capacity / dt + stiffness, np.arange(h_basis.N), np.array([], int))
    advance = system.solver()
    temperature = np.full(h_basis.N, p["T_initial"])
    probe_t = h_basis.probes(xyz)
    history: dict[str, dict[str, float]] = {}
    for number in range(1, steps + 1):
        temperature = advance(capacity @ temperature / dt + load, np.array([]), temperature)
        history[f"{number * dt:.6g}"] = dict(
            zip(probes, map(float, probe_t @ temperature), strict=True)
        )
    stored = float(np.ones(h_basis.N) @ (capacity @ (temperature - p["T_initial"])))
    return {
        "mesh": path.name,
        "tetrahedra": int(m.nelements),
        "unknowns_electric": int(e_basis.N),
        "unknowns_heat": int(h_basis.N),
        "joule_power_W": joule_power,
        "potential_V": potential_at,
        "temperature_K": history,
        "energy_balance": {
            "stored_J": stored,
            "joule_J": joule_power["total"] * p["t_end"],
        },
        "elapsed_s": timer.elapsed(),
    }


def main(argv: list[str] | None = None) -> None:
    """Solve on every mesh given and write the JSON file."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("meshes", nargs="+", type=Path)
    args = parser.parse_args(argv)
    data = tools.read_json(OUTPUT) if OUTPUT.exists() else {"runs": {}}
    data["code"] = "scikit-fem"
    data["versions"] = tools.versions()
    data["parameters"] = "parameters.example.yaml (fictitious values)"
    for path in args.meshes:
        print(f"{path.name} ...", flush=True)
        run = solve(path)
        data["runs"][path.stem] = run
        print(f"  {run['tetrahedra']} tets, {run['elapsed_s']} s, P = {run['joule_power_W']}")
        tools.write_json(OUTPUT, data)


if __name__ == "__main__":
    main()
