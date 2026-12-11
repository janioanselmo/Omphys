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

Usage (any Python with PyYAML; the ``micro_*`` variants also need ``gmsh`` and ``pint``)::

    python build_models.py                 # every variant of stages 1 and 2a
    python build_models.py p1_h100 p2_h50  # some of them
    python build_models.py micro_L1 micro_far_L1
"""

from __future__ import annotations

import math
import re
import sys
from pathlib import Path

import yaml

CASE_DIR = Path(__file__).resolve().parent
TEMPLATES = {
    "pde": CASE_DIR / "model.template.yaml",
    "ht": CASE_DIR / "model_heat_transfer.template.yaml",
    "micro": CASE_DIR / "model_micro.template.yaml",
}
LOCAL = CASE_DIR / "parameters.local.yaml"

# name: (template, element degree of the temperature, mesh max_size, time step, SUPG
# factor of the heat_transfer advection, inlet condition). Stage 1 (pde) has no
# stabilisation and a Dirichlet inlet; stage 2a (ht) has SUPG, and either the
# Dirichlet inlet or Danckwerts's ("dw": the conductive inflow equals
# rho c_p u (T_inlet - T), the "Inflow" condition of the reference).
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


def build_micro(name: str, local: dict, runs: Path) -> str:
    """Write the mesh of micro variant ``name`` to ``runs/`` and return the model text."""
    from build_micro_mesh import CellGeometry, MeshLevel
    from build_micro_mesh import build as build_mesh

    level, box = MICRO_VARIANTS[name]
    lengths = micro_lengths(local, box)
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


def main(names: list[str]) -> None:
    """Write ``runs/<name>.yaml`` for each requested variant (stages 1 and 2a by default)."""
    local = load_local()
    runs = CASE_DIR / "runs"
    runs.mkdir(exist_ok=True)
    for name in names or list(VARIANTS):
        path = runs / f"{name}.yaml"
        if name in MICRO_VARIANTS:
            path.write_text(build_micro(name, local, runs), encoding="utf-8")
        elif name in VARIANTS:
            path.write_text(build(name, local), encoding="utf-8")
        else:
            known = ", ".join([*VARIANTS, *MICRO_VARIANTS])
            sys.exit(f"unknown variant {name!r}; variants: {known}")
        print(f"wrote {path.relative_to(CASE_DIR)}")


if __name__ == "__main__":
    main(sys.argv[1:])
