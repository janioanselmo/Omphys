"""Compare the flow-chamber runs with the reference (COMSOL) tables, stages 0 and 1.

The reference tables are private (unpublished): they are read from the folder in
the environment variable ``OMPHYS_THESIS_DATA``, with the relative paths and the
case values of ``parameters.local.yaml``. Without either, the script says so and
exits with status 0. Nothing it computes is written to a tracked file: the report
goes to the terminal and to ``results/comparison.md`` (git-ignored).

Stage 0 (no physics):
    * the macro scalars of the reference (field, Joule source, field above a
      threshold, mean velocity) against V/H, sigma (V/H)^2 w f and Q/(W H), and
      against the field of the Omphys electric solution (I / (sigma L));
    * the cell-scale pulse train V(t) and its gate, written in the Omphys
      expression language (smoothed steps of continuous second derivative) and
      evaluated by Omphys's own expression checker, against the reference table.

Stage 1 (macro thermal, ``omphys sweep`` of each numerical variant):
    * flow-weighted outlet temperature (integral of u T over the outlet line
      probe, divided by that of u), its rise above the inlet temperature, the
      mean outlet temperature and the largest temperature, at every output
      time, against the reference columns, as a fraction of the reference rise;
    * the energy balance of the last time step (consistent with the
      Crank-Nicolson scheme: boundary flows are at the half step);
    * ratios between cases.

Run it in the FEM environment (it needs PyVista to read the VTK output)::

    OMPHYS_THESIS_DATA=/path/to/reference python compare.py [--no-stage0] [variant ...]

E3 (optional, the folder in the environment variable ``OMPHYS_COMSOL_E3``): the
reference re-solved with a fully developed inlet, on its mesh and on a mesh twice
as fine with a tight tolerance; each variant is then also compared with it,
within the reference's own spread (at least 0.02 K), at every output time.
"""

from __future__ import annotations

import csv
import json
import math
import os
import sys
import time
from pathlib import Path

import numpy as np
import yaml
from build_models import VARIANTS

CASE_DIR = Path(__file__).resolve().parent
LOCAL = CASE_DIR / "parameters.local.yaml"
RESULTS = CASE_DIR / "results"
E3_ROOT = "OMPHYS_COMSOL_E3"  # folder of the reference re-solved by E3 (see the README)
E3_FINE = "dev_m2_r6"  # developed inlet, mesh 2x finer, relative tolerance 1e-6
E3_BASE = "dev_m1_r2"  # developed inlet, the reference's mesh and tolerance
E3_FLOOR = 0.02  # K: the smallest tolerance against E3, whatever the reference's spread

# Reference column names (macro time series).
COL_TIME = "Time (s)"
COL_V = "V macro max (V)"
COL_F = "Frequency Pulse (Hz)"
COL_U = "Fluid velocity (m/s)"
COL_EAVG = "E_avg_macro (V/m)"
COL_EMAX = "E_max_macro (V/m)"
COL_EXC = "E_above_Ec_avg (V/m)"
COL_QJ = "Qj_avg_domain (W/m^3)"
COL_TIN = "Average Inlet Temperature (K)"
COL_TOUT = "Average Outlet Temperature (K)"
COL_TFLUX = "Flow-weighted Temperature (K)"
COL_DTFLUX = "Variation Flow (K)"
COL_TMAX = "Maximum Temperature (K)"
# Cell-scale pulse table.
COL_MASK = "Inside-pulse_mask"
COL_VMICRO = "V_micro (V)"


def si(text: str) -> float:
    """SI magnitude of a quantity written ``"<number> <unit>"`` (Omphys's units)."""
    from omphys.domain.shared import Quantity

    return Quantity.parse(str(text)).si_value


def read_table(path: Path) -> dict[str, np.ndarray]:
    """Read a COMSOL table export: ``%`` comment lines, the last one the header."""
    header: list[str] = []
    rows: list[list[float]] = []
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if line.startswith("%"):
                header = next(csv.reader([line[1:].strip()]))
            elif line.strip():
                rows.append([float(v) for v in line.split(",")])
    data = np.array(rows)
    return {name.strip(): data[:, i] for i, name in enumerate(header)}


def rel(a: float, b: float) -> float:
    """Relative difference of ``a`` from ``b``."""
    return abs(a - b) / abs(b) if b else abs(a - b)


# --------------------------------------------------------------------------- stage 0


def gate_expressions(n_pulses: int) -> list[str]:
    """Return the pulse gate in the Omphys expression language, one expression per pulse.

    Each edge is a smoothed step with continuous second derivative over
    ``[-s, s]``: 1/2 + 15/16 x - 5/8 x^3 + 3/16 x^5, x = (t - t_k)/s clamped to
    [-1, 1]. The gate is the sum of the returned expressions: the whole train in
    one expression exceeds the 2000 characters the language allows once the
    parameters are substituted (a built-in smoothed step would shorten it).
    """

    def step(shift: str) -> str:
        x = f"min(1, max(-1, (t - ({shift}))/edge_smoothing))"
        return f"(0.5 + {x}*(15/16 - {x}^2*(5/8 - 3/16*{x}^2)))"

    pulses = []
    for k in range(n_pulses):
        start = f"t_start + {k}/f_rep"
        pulses.append(f"{step(start)} - {step(start + ' + w_pulse')}")
    return pulses


def numpy_gate(times: np.ndarray, starts: list[float], width: float, s: float) -> np.ndarray:
    """Return the gate of :func:`gate_expressions` in NumPy (every instant, fast)."""

    def step(x: np.ndarray) -> np.ndarray:
        x = np.clip(x / s, -1.0, 1.0)
        return 0.5 + x * (15 / 16 - x**2 * (5 / 8 - 3 / 16 * x**2))

    return sum(step(times - t0) - step(times - t0 - width) for t0 in starts)


def evaluate_in_time(texts: list[str], values: dict, times: np.ndarray) -> np.ndarray:
    """Sum of Omphys expressions of ``t`` and parameters, evaluated by Omphys's checker."""
    from omphys.domain.expressions import Expression, constant_value
    from omphys.domain.shared import Quantity
    from omphys.domain.sweep.parameters import substitute

    out = np.zeros_like(times)
    for text in texts:
        folded = substitute(text, values)  # parameters only; t stays a name
        for i, t in enumerate(times):
            value = constant_value(
                Expression.parse(substitute(folded, {"t": Quantity.of(float(t), "s")}))
            )
            out[i] += value
    return out


def stage0(params: dict, cases: dict, data_root: Path, lines: list[str]) -> None:
    """Macro scalars and the pulse train against the reference."""
    from omphys.domain.shared import Quantity

    lines.append("## Stage 0: scalars and pulse shape\n")
    lines.append(
        "| case | E ref / (V/H) - 1 | E Omphys / (V/H) - 1 | Qj | E above threshold "
        "| u_mean | V_micro max rel. | gate max abs. | instants (Omphys) "
        "| V_micro max rel., NumPy (instants) | Omphys - NumPy gate |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
    height = si(params["H_channel"])
    length = si(params["L_channel"])
    width = si(params["W_channel"])
    sigma = si(params["sigma"])
    w = si(params["w_pulse"])
    ec = si(params["E_threshold"])
    gate = gate_expressions(int(params["n_pulses"]))
    names = ("t_start", "edge_smoothing", "w_pulse")
    for i, (name, case) in enumerate(cases.items()):
        volt = si(case["V_applied"])
        f = si(case["f_rep"])
        flow = si(case["Q"])
        field = volt / height
        ref = read_table(data_root / case["macro_csv"])
        e_ref = max(abs(ref[COL_EAVG] / field - 1).max(), abs(ref[COL_EMAX] / field - 1).max())
        qj = abs(ref[COL_QJ] / (sigma * field**2 * w * f) - 1).max()
        exc = (
            abs(ref[COL_EXC] / max(field - ec, 0.0) - 1).max()
            if ec < field
            else abs(ref[COL_EXC]).max()
        )
        u = abs(ref[COL_U] / (flow / (width * height)) - 1).max()
        e_omphys = float("nan")
        manifest = RESULTS / "p1_h100" / f"point_{i:03d}" / "manifest.json"
        if manifest.exists():
            m = json.loads(manifest.read_text())
            current = next(
                b["value"]
                for b in m["boundary_quantities"]
                if b["physics"] == "electric" and b["boundary"] == "electrode_ground"
            )
            e_omphys = abs(current) / (sigma * length) / field - 1
        micro = read_table(data_root / case["micro_csv"])
        values = {n: Quantity.parse(str(params[n])) for n in names}
        values["f_rep"] = Quantity.parse(str(case["f_rep"]))
        times = micro[COL_TIME]
        # Omphys's checker takes ~0.1 s per instant: evaluate it near every pulse
        # (where the gate is not 0) and on every 1000th instant elsewhere; the
        # same polynomial in NumPy covers every instant.
        starts = [si(params["t_start"]) + k / f for k in range(int(params["n_pulses"]))]
        near = np.zeros(len(times), dtype=bool)
        for t0 in starts:
            near |= (times > t0 - 2 * si(params["edge_smoothing"])) & (
                times < t0 + w + 2 * si(params["edge_smoothing"])
            )
        near[::1000] = True
        g = evaluate_in_time(gate, values, times[near])
        g_all = numpy_gate(times, starts, w, si(params["edge_smoothing"]))
        v_on = field * si(params["micro_distance"])
        v_err = abs(g * v_on - micro[COL_VMICRO][near]).max() / v_on
        g_err = abs(g - micro[COL_MASK][near]).max()
        v_err_all = abs(g_all * v_on - micro[COL_VMICRO]).max() / v_on
        g_omphys_numpy = abs(g - g_all[near]).max()
        lines.append(
            f"| {name} | {e_ref:.1e} | {e_omphys:.1e} | {qj:.1e} | {exc:.1e} | {u:.1e} "
            f"| {v_err:.1e} | {g_err:.1e} | {near.sum()} | {v_err_all:.1e} ({len(times)}) "
            f"| {g_omphys_numpy:.1e} |"
        )
    lines.append("")


# --------------------------------------------------------------------------- stage 1


def line_series(point: Path, params: dict, probe: str) -> dict[float, tuple[float, float]]:
    """Flow-weighted and mean temperature on a line probe across the gap, at each output time.

    The temperature column is ``T [K]`` (``pde``) or ``temperature [K]``
    (``heat_transfer``).
    """
    height = si(params["H_channel"])
    by_time: dict[float, list[tuple[float, float]]] = {}
    with (point / "macro_step2_heat_probes.csv").open() as handle:
        reader = csv.DictReader(handle)
        column = next(c for c in reader.fieldnames or () if c in ("T [K]", "temperature [K]"))
        for row in reader:
            if row["probe"] == probe:
                by_time.setdefault(float(row["time [s]"]), []).append(
                    (float(row["y [m]"]), float(row[column]))
                )
    out = {}
    for t, pairs in by_time.items():
        y, temp = np.array(sorted(pairs)).T
        u = y * (height - y)  # the Poiseuille shape; the scale cancels
        out[t] = (simpson(u * temp, y) / simpson(u, y), simpson(temp, y) / height)
    return out


def outlet_series(point: Path, params: dict, flow: float) -> dict[float, tuple[float, float]]:
    """Flow-weighted and mean outlet temperature at each output time, from the probe CSV."""
    del flow  # the velocity profile's scale cancels
    return line_series(point, params, "outlet")


def simpson(f: np.ndarray, x: np.ndarray) -> float:
    """Composite Simpson rule on an odd number of equally spaced points."""
    h = (x[-1] - x[0]) / (len(x) - 1)
    return float(h / 3 * (f[0] + f[-1] + 4 * f[1:-1:2].sum() + 2 * f[2:-1:2].sum()))


def field_integrals(vtu: Path) -> tuple[float, float]:
    """Largest nodal value and exact integral of T over the mesh (P1 or P2 triangles)."""
    import pyvista as pv

    mesh = pv.read(vtu)
    temp = np.asarray(mesh.point_data["T" if "T" in mesh.point_data else "temperature"])
    pts = np.asarray(mesh.points)[:, :2]
    cells = np.asarray(mesh.cells).reshape(mesh.n_cells, -1)
    n = cells[0, 0]
    conn = cells[:, 1:]
    a, b, c = (pts[conn[:, k]] for k in range(3))
    area = 0.5 * abs(
        (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])
    )
    if n == 3:  # linear: mean of the vertices
        integral = float((area * temp[conn].sum(axis=1) / 3).sum())
    else:  # quadratic (6 nodes, vertices then edges): mean of the edge midpoints
        integral = float((area * temp[conn[:, 3:6]].sum(axis=1) / 3).sum())
    return float(temp.max()), integral


def energy_balance(point: Path, params: dict, case: dict) -> dict[str, float]:
    """Energy balance of the last time step, in W per metre of depth.

    Weak form with the test function 1 (Crank-Nicolson): rho c_p dE/dt + advected
    outflow - advected inflow + boundary flows (n + 1/2) = Joule power. The
    advection integral of the non-conservative term equals the boundary
    integral of rho c_p u T because the prescribed velocity is divergence-free.
    The inflow is the flow-weighted temperature of the inlet probe (``T_inlet``
    with a Dirichlet inlet, a little above it with Danckwerts's). The boundary
    flows are ``flow`` (``pde``) or the conductive ``heat_flow``
    (``heat_transfer``).
    """
    manifest = json.loads((point / "manifest.json").read_text())
    flows = {
        b["boundary"]: b["value"]
        for b in manifest["boundary_quantities"]
        if b["physics"] == "heat" and b["name"] in ("flow", "heat_flow")
    }
    t_half = next(b["time"] for b in manifest["boundary_quantities"] if b["physics"] == "heat")
    vtus = sorted(point.glob("macro_step2_heat_p0_*.vtu"))
    pvd = (point / "macro_step2_heat.pvd").read_text()
    times = [float(s.split('"')[0]) for s in pvd.split('timestep="')[1:]]
    _, e1 = field_integrals(vtus[-1])
    _, e0 = field_integrals(vtus[-2])
    dt = times[-1] - times[-2]
    rho_cp = si(params["rho"]) * si(params["c_p"])
    height = si(params["H_channel"])
    length = si(params["L_channel"])
    width = si(params["W_channel"])
    flow = si(case["Q"])
    field = si(case["V_applied"]) / height
    power = (
        si(params["sigma"])
        * field**2
        * si(params["w_pulse"])
        * si(case["f_rep"])
        * length
        * height
    )
    series = outlet_series(point, params, flow)
    t_out = sorted(series)
    flux_half = 0.5 * (series[t_out[-1]][0] + series[t_out[-2]][0])
    inflow = line_series(point, params, "inlet")
    t_in = 0.5 * (inflow[t_out[-1]][0] + inflow[t_out[-2]][0])
    flow_rate_2d = flow / width  # m^2/s per metre of depth
    advected = rho_cp * flow_rate_2d * (flux_half - t_in)
    storage = rho_cp * (e1 - e0) / dt
    electrodes = flows["electrode_ground"] + flows["electrode_hv"]
    inlet = flows["inlet"] + flows["outlet"]
    residual = power - storage - advected - electrodes - inlet
    return {
        "time": t_half,
        "power": power,
        "storage": storage,
        "advected": advected,
        "electrodes": electrodes,
        "inlet": inlet,
        "residual": residual / power,
    }


def omphys_series(point: Path, params: dict) -> tuple[np.ndarray, ...]:
    """Return times, flow-weighted and mean outlet, mean inlet and largest temperature."""
    out = line_series(point, params, "outlet")
    inl = line_series(point, params, "inlet")
    times = np.array(sorted(out))
    flux = np.array([out[t][0] for t in times])
    mean = np.array([out[t][1] for t in times])
    inlet = np.array([inl[t][1] for t in times])
    tmax = np.array(
        [field_integrals(v)[0] for v in sorted(point.glob("macro_step2_heat_p0_*.vtu"))]
    )
    return times, flux, mean, inlet, tmax


def read_e3(path: Path) -> dict[str, np.ndarray]:
    """Read one E3 table (``t (s)``, ``T_in_avg (K)``, ... written by the E3 script)."""
    with path.open(encoding="utf-8") as handle:
        reader = csv.reader(handle)
        header = next(reader)
        data = np.array([[float(v) for v in row] for row in reader])
    return {name: data[:, i] for i, name in enumerate(header)}


def stage_e3(variant: str, params: dict, cases: dict, e3_root: Path, lines: list[str]) -> None:
    """Compare one variant with the reference re-solved with a fully developed inlet (E3).

    The reference's own spread at each output time is the difference between
    its E3 solution on its original mesh and tolerance (``E3_BASE``) and on a
    mesh twice as fine with a relative tolerance of 1e-6 (``E3_FINE``). Omphys
    passes when, at every output time, it is within max(spread, ``E3_FLOOR``)
    of ``E3_FINE`` in the flow-weighted outlet temperature, its rise above the
    mean inlet temperature and the largest temperature.
    """
    folder = RESULTS / variant
    if not (folder / "sweep.json").exists():
        return
    lines.append(f"## E3 (fully developed inlet), {variant}\n")
    lines.append(
        f"Largest |Omphys - reference {E3_FINE}| over the output times, in K, and the "
        f"reference's largest spread |{E3_BASE} - {E3_FINE}|; pass = within "
        f"max(spread(t), {E3_FLOOR} K) at every time.\n"
    )
    lines.append(
        "| case | T_flux err | T_flux spread | dT_flux err | dT_flux spread "
        "| T_max err | T_max spread | T_in ref - T_in Omphys @t_res | pass |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for i, name in enumerate(cases):
        fine_path = e3_root / f"{E3_FINE}_{name}.csv"
        base_path = e3_root / f"{E3_BASE}_{name}.csv"
        if not (fine_path.exists() and base_path.exists()):
            lines.append(f"| {name} | E3 table missing | | | | | | | |")
            continue
        fine, base = read_e3(fine_path), read_e3(base_path)
        times, flux, _, inlet, tmax = omphys_series(folder / f"point_{i:03d}", params)
        ref_t = fine["t (s)"]
        idx = [int(np.argmin(abs(times - t))) for t in ref_t]
        assert max(abs(times[idx] - ref_t)) < 1e-9, "output times differ from E3"
        ours = {
            "T_out_flux (K)": flux[idx],
            "DeltaT_flux (K)": flux[idx] - inlet[idx],
            "T_max_active (K)": tmax[idx],
        }
        cells = []
        passed = True
        for key, value in ours.items():
            err = abs(value - fine[key])
            spread = abs(base[key] - fine[key])
            passed &= bool((err <= np.maximum(spread, E3_FLOOR)).all())
            cells += [f"{err.max():.4f}", f"{spread.max():.4f}"]
        t_in_gap = fine["T_in_avg (K)"][-1] - inlet[idx][-1]
        lines.append(
            f"| {name} | {' | '.join(cells)} | {t_in_gap:+.4f} | {'yes' if passed else 'NO'} |"
        )
    lines.append("")


def stage1(variant: str, params: dict, cases: dict, data_root: Path, lines: list[str]) -> dict:
    """Compare one numerical variant with the reference; return the rises at t_res."""
    folder = RESULTS / variant
    if not (folder / "sweep.json").exists():
        lines.append(f"## Stage 1, {variant}: not run\n")
        return {}
    sweep = json.loads((folder / "sweep.json").read_text())
    lines.append(f"## Stage 1, {variant}\n")
    lines.append(
        "Errors as % of the reference rise dT_flux(t_res). The rise is above the mean "
        "inlet temperature (T_inlet with a Dirichlet inlet; the reference's Danckwerts "
        "inlet sits a little above it).\n"
    )
    lines.append(
        "| case | dT ref (K) | dT Omphys (K) | T_flux @t_res | dT_flux @t_res | T_out_avg "
        "| T_max | RMS T_flux(t) | max T_flux(t) | T_in ref - T_in Omphys (K) | balance | wall s |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
    rises = {}
    balances = []
    for i, (name, case) in enumerate(cases.items()):
        point = folder / f"point_{i:03d}"
        ref = read_table(data_root / case["macro_csv"])
        times, flux, mean, inlet, tmax = omphys_series(point, params)
        t_in = inlet[-1]
        ref_t = ref[COL_TIME]
        idx = [int(np.argmin(abs(times - t))) for t in ref_t]
        assert max(abs(times[idx] - ref_t)) < 1e-9, "output times differ from the reference"
        scale = ref[COL_DTFLUX][-1]
        e_flux = (flux[idx] - ref[COL_TFLUX]) / scale
        d_om = flux[-1] - t_in
        d_ref = ref[COL_DTFLUX][-1]
        e_dflux = (d_om - d_ref) / scale
        e_mean = (mean[-1] - ref[COL_TOUT][-1]) / scale
        e_max = (tmax[-1] - ref[COL_TMAX][-1]) / scale
        bal = energy_balance(point, params, case)
        balances.append((name, bal))
        wall = (
            sweep["points"][i].get("elapsed_s", float("nan"))
            if "points" in sweep
            else float("nan")
        )
        manifest = json.loads((point / "manifest.json").read_text())
        wall = manifest.get("elapsed_s", wall)
        rises[name] = (d_om, d_ref)
        rms = 100 * math.sqrt((e_flux**2).mean())
        lines.append(
            f"| {name} | {d_ref:.4f} | {d_om:.4f} | {100 * e_flux[-1]:+.3f} % "
            f"| {100 * e_dflux:+.3f} % | {100 * e_mean:+.3f} % | {100 * e_max:+.3f} % "
            f"| {rms:.3f} % "
            f"| {100 * abs(e_flux).max():.3f} % | {ref[COL_TIN][-1] - t_in:+.4f} "
            f"| {bal['residual']:.1e} | {wall:.1f} |"
        )
    lines.append("")
    lines.append(
        "Energy balance of the last step (W per metre of depth; fractions of the Joule power):\n"
    )
    lines.append(
        "| case | Joule | storage | advected out | electrodes | inlet conduction | residual |"
    )
    lines.append("|---|---|---|---|---|---|---|")
    for name, b in balances:
        p = b["power"]
        lines.append(
            f"| {name} | {p:.2f} | {b['storage'] / p:.4f} | {b['advected'] / p:.4f} "
            f"| {b['electrodes'] / p:.4f} | {b['inlet'] / p:.5f} | {b['residual']:.1e} |"
        )
    lines.append("")
    base = next(iter(rises))
    lines.append(f"Ratios of the rise dT_flux(t_res) to {base}'s:\n")
    lines.append("| case | Omphys | reference | difference |")
    lines.append("|---|---|---|---|")
    for name, (d_om, d_ref) in rises.items():
        r_om = d_om / rises[base][0]
        r_ref = d_ref / rises[base][1]
        lines.append(f"| {name} | {r_om:.5f} | {r_ref:.5f} | {100 * (r_om / r_ref - 1):+.3f} % |")
    lines.append("")
    return rises


def main(variants: list[str]) -> None:
    """Run stage 0 and stage 1; print the report and write results/comparison.md."""
    root = os.environ.get("OMPHYS_THESIS_DATA")
    if not root or not Path(root).is_dir() or not LOCAL.exists():
        print(
            "reference data not available (OMPHYS_THESIS_DATA or parameters.local.yaml): skipped"
        )
        return
    local = yaml.safe_load(LOCAL.read_text(encoding="utf-8"))
    params, cases = local["parameters"], local["cases"]
    data_root = Path(root)
    lines = ["# Flow chamber: comparison with the reference (PRIVATE, not for the repository)\n"]
    start = time.perf_counter()
    if "--no-stage0" in variants:
        variants = [v for v in variants if v != "--no-stage0"]
    else:
        stage0(params, cases, data_root, lines)
    e3 = os.environ.get(E3_ROOT)
    for variant in variants or VARIANTS:
        stage1(variant, params, cases, data_root, lines)
        if e3 and Path(e3).is_dir():
            stage_e3(variant, params, cases, Path(e3), lines)
    lines.append(f"Comparison computed in {time.perf_counter() - start:.0f} s.")
    report = "\n".join(lines) + "\n"
    print(report)
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "comparison.md").write_text(report, encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1:])
