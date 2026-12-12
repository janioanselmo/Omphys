"""Write the runnable models of the flow-chamber benchmark to ``runs/``.

The committed templates refer to every value as a parameter:
``model.template.yaml`` (stage 1, the generic ``pde``) and
``model_heat_transfer.template.yaml`` (stage 2a, ``heat_transfer`` with advection
and ``joule_heating`` with a duty factor; variants ``ht_*``). This script adds
the ``parameters`` block (the private values of ``parameters.local.yaml``, a few
formulas and the numerical settings of each variant) and a ``sweep`` block over
the cases (``combine: zip``), and writes one model per numerical variant to
``runs/<variant>.yaml``. Both ``runs/`` and the local file are git-ignored.

Stage 2b (``model_micro.template.yaml``, variants ``micro_*``) is the cell-scale
electric model without pores: this script also writes its Gmsh mesh
(``build_micro_mesh.py``, next to the model in ``runs/``) and one point probe per
angle on the mid-lines and the faces of the membrane and of the wall. Its values are
the ``micro`` block of ``parameters.local.yaml``; ``micro_far_*`` puts the same cell
in a box ``FAR_BOX`` times its radius (a uniform field far away), for the comparison
with the closed-form solution.

Stage 3 (``model_micro_ep.template.yaml``, variants ``ep_*``) is the same cell under
the pulse train, electroquasistatic, with the pore density as a state variable of the
membrane, the membrane conductivity as an expression and the memory ``N_eq`` reset by
a periodic event. This script expands the template's placeholders (the pulse gate of
stage 0, the reduced voltage, the smoothed steps), writes the mesh and the transient
steps (:func:`ep_schedule`: fine steps inside each pulse window, coarse ones between,
every step boundary on an event instant), and sweeps the cases ``MICRO_CASES``.

Usage (any Python with PyYAML; the ``micro_*`` variants also need ``gmsh`` and ``pint``)::

    python build_models.py                 # every variant of stages 1 and 2a
    python build_models.py p1_h100 p2_h50  # some of them
    python build_models.py micro_L1 micro_far_L1
    python build_models.py ep_L1_e1 ep_L2_e1
"""

from __future__ import annotations

import math
import re
import sys
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

import yaml

CASE_DIR = Path(__file__).resolve().parent
TEMPLATES = {
    "pde": CASE_DIR / "model.template.yaml",
    "ht": CASE_DIR / "model_heat_transfer.template.yaml",
    "micro": CASE_DIR / "model_micro.template.yaml",
    "ep": CASE_DIR / "model_micro_ep.template.yaml",
}
LOCAL = CASE_DIR / "parameters.local.yaml"

# name: (template, element degree of the temperature, mesh max_size, time step, SUPG
# factor of the heat_transfer advection, inlet condition). Stage 1 (pde) has no
# stabilisation and a Dirichlet inlet; stage 2a (ht) has SUPG, and either the
# Dirichlet inlet or Danckwerts's ("dw": the conductive inflow equals
# rho c_p u (T_inlet - T), the inlet condition of the reference).
VARIANTS: dict[str, tuple[str, int, str, str, float, str]] = {
    "p1_h100": ("pde", 1, "0.1 mm", "0.01 s", 0.0, "dirichlet"),
    "p1_h50": ("pde", 1, "0.05 mm", "0.01 s", 0.0, "dirichlet"),
    "p2_h100": ("pde", 2, "0.1 mm", "0.01 s", 0.0, "dirichlet"),
    "p2_h50": ("pde", 2, "0.05 mm", "0.01 s", 0.0, "dirichlet"),
    "p2_h50_dt005": ("pde", 2, "0.05 mm", "0.005 s", 0.0, "dirichlet"),
    "ht_p1_h100": ("ht", 1, "0.1 mm", "0.01 s", 1.0, "dirichlet"),
    # SUPG off: the same discrete problem as p2_h50 (equivalence of the formulations).
    "ht_p2_h50_nosupg": ("ht", 2, "0.05 mm", "0.01 s", 0.0, "dirichlet"),
    "ht_p1_h100_dw": ("ht", 1, "0.1 mm", "0.01 s", 1.0, "danckwerts"),
    "ht_p1_h50_dw": ("ht", 1, "0.05 mm", "0.01 s", 1.0, "danckwerts"),
    "ht_p2_h50_dw": ("ht", 2, "0.05 mm", "0.01 s", 1.0, "danckwerts"),
}
DIRICHLET_INLET = "      - {type: temperature, boundaries: inlet, temperature: $T_inlet}\n"
DANCKWERTS_INLET = (
    "      - type: convection\n"
    "        boundaries: inlet\n"
    '        heat_transfer_coefficient: {expression: "rho*c_p*6*u_mean*y*(H_channel - y)'
    '/H_channel^2"}\n'
    "        external_temperature: $T_inlet\n"
)

# Formulas of the model (no data): mean velocity, residence time, outlet position.
DERIVED = {
    "u_mean": "$(Q/(W_channel*H_channel))",
    "t_res": "$(L_channel*W_channel*H_channel/Q)",
    "x_outlet": "$(x_inlet + L_channel)",
}
SWEPT = ("V_applied", "f_rep", "Q")

# Stage 2b: name -> (mesh level of build_micro_mesh.py, box: "real" or "far"). Level L
# has 5 * 2**L elements across each shell and 60 * 2**L along the half circle.
MICRO_VARIANTS: dict[str, tuple[int, str]] = {
    **{f"micro_L{level}": (level, "real") for level in (1, 2, 3)},
    **{f"micro_far_L{level}": (level, "far") for level in (1, 2, 3)},
}
MICRO_CASES = ("case01", "case03")  # two voltages, the same flow and repetition rate
FAR_BOX = 40.0  # r_micro = FAR_BOX R_cell, micro_distance = 2 FAR_BOX R_cell
PROBE_STEP_DEG = 3  # angles k * 3 degrees are mesh nodes on every level
# Probe names per angle: (prefix, radius as a function of R, R1 = R - d_w, R2 = R1 - d_m).
MICRO_PROBES = {
    "membrane_mid": lambda r0, r1, r2: (r1 + r2) / 2,
    "membrane_out": lambda r0, r1, r2: r1,
    "membrane_in": lambda r0, r1, r2: r2,
    "wall_mid": lambda r0, r1, r2: (r0 + r1) / 2,
    "wall_out": lambda r0, r1, r2: r0,
}

# Stage 3: name -> (mesh level, time step inside the pulse windows, time step between,
# time step on the rising edges or None). Inside a window the scheme is Crank-Nicolson,
# outputs every EP_OUTPUT (EP_EDGE_OUTPUT on the edges); between windows backward Euler
# (L-stable: the membrane discharges much faster than the coarse step). The pores open
# within a few ns of the rising edge and the conductivity reads the pore density through
# an explicit predictor (ADR 0042): a 10 ns step overshoots there (a spurious ring of
# pores near the pole at 300 V, ten times the pores at 500 V), so the "_e" variants take
# a finer step on the edges (EP_EDGE). At 500 V, 1 ns and 0.5 ns agree to 1e-4 in Vm and
# log10 Nt at the pole after the first edge.
EP_VARIANTS: dict[str, tuple[int, str, str, str | None]] = {
    "ep_L1": (1, "10 ns", "10 us", None),
    "ep_L2": (2, "10 ns", "10 us", None),
    "ep_L1_dt5": (1, "5 ns", "5 us", None),
    "ep_L1_e1": (1, "10 ns", "10 us", "1 ns"),
    "ep_L1_e05": (1, "10 ns", "10 us", "0.5 ns"),
    "ep_L2_e1": (2, "10 ns", "10 us", "1 ns"),
}
EP_WINDOW = (0.3e-6, 1.0e-6)  # s: a window runs from t_k - 0.3 us to t_k + w_pulse + 1 us
EP_OUTPUT = 10e-9  # s: output interval inside the windows
EP_EDGE = (0.1e-6, 0.4e-6)  # s: rising edge from t_k - 0.1 us to t_k + 0.4 us (pores open)
EP_EDGE_OUTPUT = 1e-9  # s: output interval on the rising edges
EP_OUTPUT_COARSE = 0.5e-3  # s: between windows (the last step of every stretch is written too)
EP_PERMITTIVITIES = ("eps_medium", "eps_wall", "eps_membrane", "eps_cytoplasm")
# Formulas of the pore conductance (no data): the effective pore conductivity and the
# pore's cross-section; and the reduced transmembrane voltage vm of the template.
EP_DERIVED = {
    "Sigma_p": "$((sigma_wall - sigma_cytoplasm)/log(sigma_wall/sigma_cytoplasm))",
    "A_pore": "$(pi*r_pore^2)",
}
VM_REDUCED = "(q_elementary*norm(grad(electric_potential))*d_membrane/(k_boltzmann*T_cell))"


def load_local() -> dict:
    """Return the contents of ``parameters.local.yaml``; stop with a hint if missing."""
    if not LOCAL.exists():
        sys.exit(f"{LOCAL.name} not found: copy parameters.template.yaml and fill it in")
    return yaml.safe_load(LOCAL.read_text(encoding="utf-8"))


def build(name: str, local: dict) -> str:
    """Return the text of variant ``name``: the template with parameters and sweep."""
    template, degree, mesh_size, dt, supg, inlet = VARIANTS[name]
    cases = local["cases"]
    first = next(iter(cases.values()))
    parameters = dict(local["parameters"])
    parameters.update({key: first[key] for key in SWEPT})
    parameters.update(DERIVED)
    parameters.update({"mesh_size": mesh_size, "degree": degree, "dt": dt})
    if template == "ht":
        parameters["supg"] = supg
    sweep = {
        "parameters": {key: [case[key] for case in cases.values()] for key in SWEPT},
        "combine": "zip",
    }
    text = TEMPLATES[template].read_text(encoding="utf-8")
    text = re.sub(r"^name: \S+$", f"name: {name}", text, count=1, flags=re.MULTILINE)
    if inlet == "danckwerts":
        assert DIRICHLET_INLET in text, "the template's inlet condition changed"
        text = text.replace(DIRICHLET_INLET, DANCKWERTS_INLET, 1)
    block = yaml.safe_dump({"parameters": parameters}, sort_keys=False, allow_unicode=True)
    text = text.replace("\ngeometry:\n", f"\n{block}\ngeometry:\n", 1)
    text += "\n" + yaml.safe_dump({"sweep": sweep}, sort_keys=False, allow_unicode=True)
    return text


def micro_lengths(local: dict, box: str) -> dict[str, float]:
    """Lengths of the cell and of its box in micrometres (``box``: "real" or "far")."""
    import pint

    ureg = pint.UnitRegistry()
    micro, parameters = local["micro"], local["parameters"]

    def um(text: str) -> float:
        return float(ureg.Quantity(text).to("um").magnitude)

    lengths = {key: um(micro[key]) for key in ("R_cell", "d_wall", "d_membrane", "r_micro")}
    lengths["micro_distance"] = um(parameters["micro_distance"])
    if box == "far":
        lengths["r_micro"] = FAR_BOX * lengths["R_cell"]
        lengths["micro_distance"] = 2 * FAR_BOX * lengths["R_cell"]
    return lengths


def micro_probes(lengths: dict[str, float]) -> dict[str, dict[str, list[str]]]:
    """Point probes every PROBE_STEP_DEG degrees, from the top pole, on each MICRO_PROBES line."""
    r0 = lengths["R_cell"]
    r1 = r0 - lengths["d_wall"]
    r2 = r1 - lengths["d_membrane"]
    probes = {}
    for prefix, radius in MICRO_PROBES.items():
        rho = radius(r0, r1, r2)
        for angle in range(0, 181, PROBE_STEP_DEG):
            theta = math.radians(angle)
            r = 0.0 if angle in (0, 180) else rho * math.sin(theta)
            probes[f"{prefix}_{angle:03d}"] = {
                "point": [f"{r!r} um", f"{rho * math.cos(theta)!r} um"]
            }
    return probes


def write_micro_mesh(name: str, level: int, lengths: dict[str, float], runs: Path) -> Path:
    """Write the Gmsh mesh of level ``level`` for ``lengths`` (um) to ``runs/<name>.msh``."""
    from build_micro_mesh import CellGeometry, MeshLevel
    from build_micro_mesh import build as build_mesh

    geometry = CellGeometry(
        lengths["R_cell"],
        lengths["d_wall"],
        lengths["d_membrane"],
        lengths["r_micro"],
        lengths["micro_distance"],
    )
    h_far = lengths["micro_distance"] / 15
    mesh = runs / f"{name}.msh"
    counts = build_mesh(mesh, geometry, MeshLevel.of(level, h_far))
    print(f"wrote {mesh.relative_to(CASE_DIR)}: {sum(counts.values())} triangles")
    return mesh


def build_micro(name: str, local: dict, runs: Path) -> str:
    """Write the mesh of micro variant ``name`` to ``runs/`` and return the model text."""
    level, box = MICRO_VARIANTS[name]
    lengths = micro_lengths(local, box)
    mesh = write_micro_mesh(name, level, lengths, runs)
    micro = local["micro"]
    parameters = {
        "H_channel": local["parameters"]["H_channel"],
        "micro_distance": f"{lengths['micro_distance']!r} um",
        "V_applied": local["cases"][MICRO_CASES[0]]["V_applied"],
        "R_cell": micro["R_cell"],
        "d_wall": micro["d_wall"],
        "d_membrane": micro["d_membrane"],
        "sigma_medium": local["parameters"]["sigma"],
        **{key: micro[key] for key in ("sigma_wall", "sigma_membrane", "sigma_cytoplasm")},
    }
    text = TEMPLATES["micro"].read_text(encoding="utf-8")
    text = re.sub(r"^name: \S+$", f"name: {name}", text, count=1, flags=re.MULTILINE)
    text = text.replace("mesh: MESH_FILE", f"mesh: {mesh.name}", 1)
    block = yaml.safe_dump({"parameters": parameters}, sort_keys=False, allow_unicode=True)
    text = text.replace("\ngeometry:\n", f"\n{block}\ngeometry:\n", 1)
    probes = yaml.safe_dump(micro_probes(lengths), sort_keys=False, default_flow_style=None)
    text += "".join(f"  {line}\n" for line in probes.splitlines())
    if box == "real":
        cases = [local["cases"][case]["V_applied"] for case in MICRO_CASES]
        sweep = {"parameters": {"V_applied": cases}}
        text += "\n" + yaml.safe_dump({"sweep": sweep}, sort_keys=False, allow_unicode=True)
    return text


@dataclass(frozen=True)
class Segment:
    """One transient step of the stage 3 schedule (times in s)."""

    start: float
    end: float
    step: float
    fine: bool
    edge: bool = False


def ep_schedule(
    pulse_starts: list[float],
    width: float,
    end: float,
    events: list[float],
    dt_fine: float,
    dt_coarse: float,
    window: tuple[float, float] = EP_WINDOW,
    dt_edge: float | None = None,
    edge: tuple[float, float] = EP_EDGE,
) -> list[Segment]:
    """Split [0, end] into transient steps: fine inside each pulse window, coarse between.

    A pulse starting at ``t_k`` (width ``width``) has the window
    ``[t_k - window[0], t_k + width + window[1]]`` (overlapping windows merge). The
    steps end on every window edge and on every event instant, so the stepper lands
    on them; each step is divided into equal time steps no longer than its ``dt``
    (rounded up by 1e-12 relative, so the last step is not a sliver). With
    ``dt_edge``, the stretch ``[t_k - edge[0], t_k + edge[1]]`` of every rising edge
    (inside its window) is a step of its own with that time step.
    """
    windows: list[list[float]] = []
    for t0 in sorted(pulse_starts):
        a, b = max(0.0, t0 - window[0]), min(end, t0 + width + window[1])
        if windows and a <= windows[-1][1]:
            windows[-1][1] = max(windows[-1][1], b)
        else:
            windows.append([a, b])
    tolerance = 1e-9 * dt_fine
    edges = [] if dt_edge is None else [(t0 - edge[0], t0 + edge[1]) for t0 in pulse_starts]
    breaks = sorted(
        {0.0, end, *(x for w in windows for x in w), *events, *(x for e in edges for x in e)}
    )
    breaks = [x for x in breaks if -tolerance <= x <= end + tolerance]
    merged: list[float] = []
    for x in breaks:
        if not merged or x - merged[-1] > tolerance:
            merged.append(x)
    merged[-1] = end
    segments = []
    for a, b in pairwise(merged):
        fine = any(w[0] - tolerance <= a and b <= w[1] + tolerance for w in windows)
        on_edge = any(e[0] - tolerance <= a and b <= e[1] + tolerance for e in edges)
        dt = dt_edge if on_edge and dt_edge else dt_fine if fine else dt_coarse
        count = max(1, math.ceil((b - a) / dt - 1e-9))
        segments.append(Segment(a, b, (b - a) / count * (1 + 1e-12), fine, on_edge))
    return segments


def smooth_step(argument: str) -> str:
    """Return the C2 smoothed step of ``argument`` (already scaled) in the expression language.

    1/2 + 15/16 y - 5/8 y^3 + 3/16 y^5, y = ``argument`` clamped to [-1, 1]: 0 below
    -1, 1 above 1, continuous second derivative (the reference model's smoothed
    step with the argument divided by the half-width).
    """
    y = f"min(1, max(-1, {argument}))"
    return f"(0.5 + {y}*(15/16 - {y}^2*(5/8 - 3/16*{y}^2)))"


def gate_expressions(n_pulses: int) -> list[str]:
    """Return the pulse gate in the Omphys expression language, one expression per pulse.

    Each edge is a :func:`smooth_step` over ``[-edge_smoothing, edge_smoothing]``
    around the instant. The gate is the sum of the returned expressions (stage 0
    evaluates them one by one; stage 3 writes the sum, ADR 0041 allows long
    expressions).
    """
    pulses = []
    for k in range(n_pulses):
        start = f"t_start + {k}/f_rep"
        rise = smooth_step(f"(t - ({start}))/edge_smoothing")
        fall = smooth_step(f"(t - ({start} + w_pulse))/edge_smoothing")
        pulses.append(f"{rise} - {fall}")
    return pulses


def expand_heaviside(text: str) -> str:
    """Replace every ``HEAVISIDE(x, s)`` by the :func:`smooth_step` of ``(x)/(s)``."""
    key = "HEAVISIDE("
    while (at := text.find(key)) >= 0:
        depth, comma, i = 1, -1, at + len(key)
        while depth:
            if i == len(text):
                msg = f"unbalanced parentheses after {text[at : at + 40]!r}"
                raise ValueError(msg)
            char = text[i]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            elif char == "," and depth == 1:
                comma = i
            i += 1
        if comma < 0:
            msg = f"HEAVISIDE needs two arguments: {text[at:i]}"
            raise ValueError(msg)
        x, s = text[at + len(key) : comma].strip(), text[comma + 1 : i - 1].strip()
        text = text[:at] + smooth_step(f"({x})/({s})") + text[i:]
    return text


def _seconds(text: str) -> float:
    import pint

    return float(pint.UnitRegistry().Quantity(str(text)).to("s").magnitude)


def ep_pulse_times(local: dict) -> tuple[list[float], float, float, list[float]]:
    """Pulse starts, width, end of the run and event instants of stage 3 (s)."""
    params, electroporation = local["parameters"], local["electroporation"]
    rates = {_seconds(f"1 / ({local['cases'][c]['f_rep']})") for c in MICRO_CASES}
    if len(rates) != 1:
        sys.exit(f"stage 3 needs one repetition rate for the cases {MICRO_CASES}")
    (period,) = rates
    start, n_pulses = _seconds(params["t_start"]), int(params["n_pulses"])
    starts = [start + k * period for k in range(n_pulses)]
    end = start + n_pulses * period
    lead = _seconds(electroporation["memory_lead"])
    events = [k * period - lead for k in range(1, n_pulses + 2) if 0 < k * period - lead < end]
    return starts, _seconds(params["w_pulse"]), end, events


def ep_steps(local: dict, dt_fine: str, dt_coarse: str, dt_edge: str | None = None) -> list[dict]:
    """Return the transient steps of stage 3, as model-file entries.

    With ``dt_edge``, the rising edges (``EP_EDGE``) take that time step.
    """
    starts, width, end, events = ep_pulse_times(local)
    fine, coarse = _seconds(dt_fine), _seconds(dt_coarse)
    on_edge = None if dt_edge is None else _seconds(dt_edge)
    every = {
        "fine": max(1, round(EP_OUTPUT / fine)),
        "coarse": max(1, round(EP_OUTPUT_COARSE / coarse)),
        "edge": 1 if on_edge is None else max(1, round(EP_EDGE_OUTPUT / on_edge)),
    }
    steps = []
    for segment in ep_schedule(starts, width, end, events, fine, coarse, dt_edge=on_edge):
        span = {
            "start": f"{segment.start!r} s",
            "end": f"{segment.end!r} s",
            "step": f"{segment.step!r} s",
        }
        entry: dict = {
            "type": "transient",
            "scheme": "crank_nicolson" if segment.fine else "backward_euler",
            "span": span,
        }
        kind = "edge" if segment.edge else "fine" if segment.fine else "coarse"
        if every[kind] > 1:
            entry["output_every"] = every[kind]
        steps.append(entry)
    return steps


def build_ep(name: str, local: dict, runs: Path) -> str:
    """Write the mesh of stage 3 variant ``name`` to ``runs/`` and return the model text."""
    lengths = micro_lengths(local, "real")
    mesh = write_micro_mesh(name, EP_VARIANTS[name][0], lengths, runs)
    return ep_model_text(name, local, lengths, mesh.name)


def ep_model_text(name: str, local: dict, lengths: dict[str, float], mesh: str) -> str:
    """Return the model of stage 3 variant ``name``, reading the mesh file ``mesh``.

    ``lengths`` are those of :func:`micro_lengths` (um), for the probes.
    """
    _, dt_fine, dt_coarse, dt_edge = EP_VARIANTS[name]
    params, micro, cases = local["parameters"], local["micro"], local["cases"]
    first = cases[MICRO_CASES[0]]
    parameters = {
        "H_channel": params["H_channel"],
        "micro_distance": f"{lengths['micro_distance']!r} um",
        "V_applied": first["V_applied"],
        "T_cell": first["T_cell"],
        "f_rep": first["f_rep"],
        **{key: params[key] for key in ("t_start", "w_pulse", "edge_smoothing")},
        "R_cell": micro["R_cell"],
        "d_wall": micro["d_wall"],
        "d_membrane": micro["d_membrane"],
        "sigma_medium": params["sigma"],
        **{key: micro[key] for key in ("sigma_wall", "sigma_membrane", "sigma_cytoplasm")},
        **{key: micro[key] for key in EP_PERMITTIVITIES},
        **local["electroporation"],
        **EP_DERIVED,
    }
    gate = " + ".join(gate_expressions(int(params["n_pulses"])))
    text = TEMPLATES["ep"].read_text(encoding="utf-8")
    # The header explains the placeholders: drop it before expanding them.
    body = [line for line in text.splitlines() if not line.startswith("#")]
    text = f"# Written by build_models.py from {TEMPLATES['ep'].name}.\n" + "\n".join(body) + "\n"
    text = re.sub(r"^name: \S+$", f"name: {name}", text, count=1, flags=re.MULTILINE)
    text = text.replace("mesh: MESH_FILE", f"mesh: {mesh}", 1)
    text = text.replace("PULSE_GATE", gate).replace("VM_REDUCED", VM_REDUCED)
    text = expand_heaviside(text)
    schedule = ep_steps(local, dt_fine, dt_coarse, dt_edge)
    steps = yaml.safe_dump(schedule, sort_keys=False, width=200)
    steps = "".join(f"      {line}\n" for line in steps.splitlines())
    assert "    steps: TIME_SCHEDULE\n" in text, "the template's study changed"
    text = text.replace("    steps: TIME_SCHEDULE\n", f"    steps:\n{steps}", 1)
    block = yaml.safe_dump({"parameters": parameters}, sort_keys=False, allow_unicode=True)
    text = text.replace("\ngeometry:\n", f"\n{block}\ngeometry:\n", 1)
    probes = yaml.safe_dump(micro_probes(lengths), sort_keys=False, default_flow_style=None)
    text += "".join(f"  {line}\n" for line in probes.splitlines())
    sweep = {
        "parameters": {
            "V_applied": [cases[case]["V_applied"] for case in MICRO_CASES],
            "T_cell": [cases[case]["T_cell"] for case in MICRO_CASES],
        },
        "combine": "zip",
    }
    text += "\n" + yaml.safe_dump({"sweep": sweep}, sort_keys=False, allow_unicode=True)
    return text


def main(names: list[str]) -> None:
    """Write ``runs/<name>.yaml`` for each requested variant (stages 1 and 2a by default)."""
    local = load_local()
    runs = CASE_DIR / "runs"
    runs.mkdir(exist_ok=True)
    for name in names or list(VARIANTS):
        path = runs / f"{name}.yaml"
        if name in MICRO_VARIANTS:
            path.write_text(build_micro(name, local, runs), encoding="utf-8")
        elif name in EP_VARIANTS:
            path.write_text(build_ep(name, local, runs), encoding="utf-8")
        elif name in VARIANTS:
            path.write_text(build(name, local), encoding="utf-8")
        else:
            known = ", ".join([*VARIANTS, *MICRO_VARIANTS, *EP_VARIANTS])
            sys.exit(f"unknown variant {name!r}; variants: {known}")
        print(f"wrote {path.relative_to(CASE_DIR)}")


if __name__ == "__main__":
    main(sys.argv[1:])
