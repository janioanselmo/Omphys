"""Solve the contact resistance case with scikit-fem, an independent open-source code (ADR 0054).

The problem of ``../model.yaml`` (README of the case): the heat plate of
``heat_plate_reference`` with a thermal contact resistance R_c = 2e-4 m^2 K/W on the two
faces x = 20 mm and y = 20 mm of the copper block (``joint``):
``-k grad T . n = (T_copper - T_steel) / R_c`` on both sides; stationary, then 300 s from
20 degC with Crank-Nicolson (dt = 1 s, the first two steps as two backward Euler
half-steps each, as in Omphys).

Two scikit-fem meshes with their own unknowns, one per metal, on the same structured grid
of size ``h`` (so the faces of ``joint`` match): the copper block, and the plate with the
block's elements removed. The contact couples them through the interface mass matrix,
``(1/R_c) int (T_cu - T_st)(v_cu - v_st) dS``, the copper's facet mass mapped to the
steel's unknowns by the coordinates of the shared nodes. Lagrange P1 or P2.

Usage::

    uv run --group reference python \
        benchmarks/validation/heat_contact_reference/reference_open/solve_skfem.py

writes ``results_skfem.json`` next to this script: per run, the contact flow from copper
into steel and the mean jump, the flows through ``cold`` and ``top``, the largest
temperature, the six points, the diagonal (stationary) and the points every 30 s and the
flows over the last step (transient).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import numpy as np
from scipy import sparse

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import open_reference_tools as tools

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "results_skfem.json"

MM = 1e-3
LENGTH, WIDTH, HEIGHT, BLOCK = 100 * MM, 50 * MM, 10 * MM, 20 * MM
K_STEEL, RHO_STEEL, CP_STEEL = 44.5, 7850.0, 475.0
K_COPPER, RHO_COPPER, CP_COPPER = 400.0, 8960.0, 385.0
SOURCE = 5e6  # W/m^3
H_TOP, T_AMBIENT, T_COLD = 25.0, 293.15, 293.15
R_CONTACT = 2e-4  # m^2 K/W
JOINT_AREA = 2 * BLOCK * HEIGHT  # m^2
END, STEP, OUTPUT_EVERY, STARTUP = 300.0, 1.0, 30, 2

COPPER_POINTS = {
    "copper_centre": (10, 10, 5),
    "copper_corner": (19, 19, 5),
    "copper_face": (19.5, 10, 5),
}
STEEL_POINTS = {
    "steel_corner": (21, 21, 5),
    "plate_middle": (60, 25, 5),
    "steel_face": (20.5, 10, 5),
}
DIAGONAL = np.linspace(0.0, 40.0, 81)  # (s, s, 5) mm; s = 20 mm (the contact edge) is skipped

RUNS = [
    (1, 2.5, True),
    (1, 1.25, True),
    (1, 0.625, False),
    (2, 5.0, True),
    (2, 2.5, True),
    (2, 1.25, True),
]


def meshes(h: float) -> tuple[Any, Any]:
    """Copper and steel meshes on the same structured grid of size ``h`` (mm), with tags."""
    from skfem import MeshTet

    def axis(length: float) -> np.ndarray:
        return np.linspace(0.0, length, round(length / (h * MM)) + 1)

    tol = 1e-9
    plate = MeshTet.init_tensor(axis(LENGTH), axis(WIDTH), axis(HEIGHT))
    mid = plate.p[:, plate.t].mean(axis=1)
    in_block = (mid[0] < BLOCK) & (mid[1] < BLOCK)
    steel = plate.remove_elements(np.nonzero(in_block)[0])
    copper = MeshTet.init_tensor(axis(BLOCK), axis(BLOCK), axis(HEIGHT))

    def on_joint(x: np.ndarray) -> np.ndarray:
        face_x = (np.abs(x[0] - BLOCK) < tol) & (x[1] < BLOCK + tol)
        face_y = (np.abs(x[1] - BLOCK) < tol) & (x[0] < BLOCK + tol)
        return face_x | face_y

    copper = copper.with_boundaries(
        {"joint": on_joint, "top": lambda x: np.abs(x[2] - HEIGHT) < tol}
    )
    steel = steel.with_boundaries(
        {
            "joint": on_joint,
            "top": lambda x: np.abs(x[2] - HEIGHT) < tol,
            "cold": lambda x: np.abs(x[0] - LENGTH) < tol,
        }
    )
    return copper, steel


def solve(degree: int, h: float, transient: bool) -> dict[str, Any]:
    """One run: stationary and, if asked, transient."""
    from skfem import Basis, BilinearForm, ElementTetP1, ElementTetP2, FacetBasis, LinearForm
    from skfem.helpers import dot, grad

    timer = tools.Timer()
    m_cu, m_st = meshes(h)
    element = ElementTetP2() if degree == 2 else ElementTetP1()
    b_cu, b_st = Basis(m_cu, element), Basis(m_st, element)
    top_cu = FacetBasis(m_cu, element, facets=m_cu.boundaries["top"])
    top_st = FacetBasis(m_st, element, facets=m_st.boundaries["top"])
    joint_cu = FacetBasis(m_cu, element, facets=m_cu.boundaries["joint"])

    @BilinearForm
    def laplace(u, v, w):  # type: ignore[no-untyped-def]
        return dot(grad(u), grad(v))

    @BilinearForm
    def mass(u, v, w):  # type: ignore[no-untyped-def]
        return u * v

    @LinearForm
    def unit(v, w):  # type: ignore[no-untyped-def]
        return v

    n_cu, n_st = b_cu.N, b_st.N
    # Map the copper's joint unknowns to the steel's, by the coordinates of their nodes.
    joint_dofs_cu = b_cu.get_dofs("joint").all()
    joint_dofs_st = b_st.get_dofs("joint").all()
    key = lambda xyz: tuple(np.round(xyz / (h * MM / 4)).astype(int))  # noqa: E731
    where_st = {key(b_st.doflocs[:, j]): j for j in joint_dofs_st}
    pairs = np.array([where_st[key(b_cu.doflocs[:, i])] for i in joint_dofs_cu])
    if len(set(pairs.tolist())) != joint_dofs_st.size:
        raise RuntimeError("joint nodes of the two meshes do not match")
    to_steel = sparse.csr_matrix(
        (np.ones(joint_dofs_cu.size), (joint_dofs_cu, pairs)), shape=(n_cu, n_st)
    )
    m_joint = mass.assemble(joint_cu).tocsr()  # copper numbering
    m_cs = m_joint @ to_steel
    m_ss = to_steel.T @ m_cs

    k_cu = K_COPPER * laplace.assemble(b_cu) + H_TOP * mass.assemble(top_cu)
    k_st = K_STEEL * laplace.assemble(b_st) + H_TOP * mass.assemble(top_st)
    stiffness = sparse.bmat(
        [
            [k_cu + m_joint / R_CONTACT, -m_cs / R_CONTACT],
            [-m_cs.T / R_CONTACT, k_st + m_ss / R_CONTACT],
        ]
    ).tocsr()
    capacity = sparse.block_diag(
        [RHO_COPPER * CP_COPPER * mass.assemble(b_cu), RHO_STEEL * CP_STEEL * mass.assemble(b_st)]
    ).tocsr()
    top_cu_vec, top_st_vec = unit.assemble(top_cu), unit.assemble(top_st)
    top_vector = np.concatenate([top_cu_vec, top_st_vec])
    load = (
        SOURCE * np.concatenate([unit.assemble(b_cu), np.zeros(n_st)])
        + H_TOP * T_AMBIENT * top_vector
    )
    joint_vector = np.asarray(m_joint.sum(axis=1)).ravel()  # int of each copper test function

    cold = n_cu + b_st.get_dofs("cold").all()
    free = np.setdiff1d(np.arange(n_cu + n_st), cold)
    fixed_values = np.full(cold.size, T_COLD)

    def probes(points: dict[str, tuple[float, float, float]], basis: Any) -> Any:
        return basis.probes(np.array(list(points.values()), dtype=float).T * MM)

    p_cu, p_st = probes(COPPER_POINTS, b_cu), probes(STEEL_POINTS, b_st)
    keep = np.abs(DIAGONAL - 20.0) > 1e-9
    diag = np.vstack([DIAGONAL, DIAGONAL, np.full_like(DIAGONAL, 5.0)]) * MM
    inside = DIAGONAL < 20.0
    d_cu = b_cu.probes(diag[:, inside & keep])
    d_st = b_st.probes(diag[:, ~inside & keep])

    def split(u: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        return u[:n_cu], u[n_cu:]

    def points(u: np.ndarray) -> dict[str, float]:
        u_cu, u_st = split(u)
        values = dict(zip(COPPER_POINTS, map(float, p_cu @ u_cu), strict=True))
        values.update(zip(STEEL_POINTS, map(float, p_st @ u_st), strict=True))
        return values

    def quantities(residual: np.ndarray, mean: np.ndarray) -> dict[str, float]:
        u_cu, u_st = split(mean)
        jump_integral = float(joint_vector @ u_cu - (m_cs @ u_st).sum())  # int (T_cu - T_st) dS
        return {
            "joint": jump_integral / R_CONTACT,
            "jump_mean": jump_integral / JOINT_AREA,
            "cold": -float(residual[cold].sum()),
            "top": float(H_TOP * (top_vector @ (mean - T_AMBIENT))),
        }

    steady = tools.Constrained(stiffness, free, cold).solver()(load, fixed_values)
    s_cu, s_st = split(steady)
    result: dict[str, Any] = {
        "degree": degree,
        "h_mm": h,
        "elements": int(m_cu.nelements + m_st.nelements),
        "unknowns": int(n_cu + n_st),
        "steady": {
            "points": points(steady),
            "line": [float(v) for v in np.concatenate([d_cu @ s_cu, d_st @ s_st])],
            "T_max": float(steady.max()),
            "heat_flow": quantities(stiffness @ steady - load, steady),
        },
    }

    if transient:
        solvers: dict[tuple[float, float], Any] = {}

        def advance(old: np.ndarray, dt: float, theta: float) -> np.ndarray:
            if (dt, theta) not in solvers:
                system = tools.Constrained(capacity / dt + theta * stiffness, free, cold)
                solvers[dt, theta] = system.solver()
            rhs = capacity @ old / dt - (1 - theta) * (stiffness @ old - load) + theta * load
            return np.asarray(solvers[dt, theta](rhs, fixed_values, old))

        temperature = np.full(n_cu + n_st, T_AMBIENT)
        history: dict[str, dict[str, float]] = {}
        steps = round(END / STEP)
        last: dict[str, float] = {}
        for number in range(1, steps + 1):
            old = temperature
            if number <= STARTUP:
                temperature = advance(advance(old, STEP / 2, 1.0), STEP / 2, 1.0)
            else:
                temperature = advance(old, STEP, 0.5)
            if number == steps:
                mean = 0.5 * (old + temperature)
                residual = capacity @ (temperature - old) / STEP + stiffness @ mean - load
                last = quantities(residual, mean)
            if number % OUTPUT_EVERY == 0:
                history[f"{number * STEP:.6g}"] = points(temperature)
        result["transient"] = {
            "points": history,
            "heat_flow_last_step": last,
            "time_of_flow_s": END - STEP / 2,
        }
    result["elapsed_s"] = timer.elapsed()
    return result


def main(argv: list[str] | None = None) -> None:
    """Run every configuration (or the ones asked) and write the JSON file."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", nargs="*", help="runs to do, e.g. p2_h2.5 (default: all)")
    args = parser.parse_args(argv)
    data = tools.read_json(OUTPUT) if OUTPUT.exists() and args.only else {"runs": {}}
    data["code"] = "scikit-fem"
    data["versions"] = tools.versions()
    for degree, h, transient in RUNS:
        name = f"p{degree}_h{h:g}"
        if args.only and name not in args.only:
            continue
        print(f"{name} ...", flush=True)
        data["runs"][name] = solve(degree, h, transient)
        run = data["runs"][name]
        print(
            f"  {run['unknowns']} unknowns, {run['elapsed_s']} s, {run['steady']['heat_flow']}",
            flush=True,
        )
        tools.write_json(OUTPUT, data)


if __name__ == "__main__":
    main()
