"""Write the runnable models of the flow-chamber benchmark to ``runs/``.

The committed templates refer to every value as a parameter:
``model.template.yaml`` (stage 1, the generic ``pde``) and
``model_heat_transfer.template.yaml`` (stage 2a, ``heat_transfer`` with advection
and ``joule_heating`` with a duty factor; variants ``ht_*``). This script adds
the ``parameters`` block (the private values of ``parameters.local.yaml``, a few
formulas and the numerical settings of each variant) and a ``sweep`` block over
the cases (``combine: zip``), and writes one model per numerical variant to
``runs/<variant>.yaml``. Both ``runs/`` and the local file are git-ignored.

Usage (any Python with PyYAML)::

    python build_models.py                 # every variant
    python build_models.py p1_h100 p2_h50  # some of them
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

CASE_DIR = Path(__file__).resolve().parent
TEMPLATES = {
    "pde": CASE_DIR / "model.template.yaml",
    "ht": CASE_DIR / "model_heat_transfer.template.yaml",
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


def main(names: list[str]) -> None:
    """Write ``runs/<name>.yaml`` for each requested variant (all by default)."""
    local = load_local()
    runs = CASE_DIR / "runs"
    runs.mkdir(exist_ok=True)
    for name in names or list(VARIANTS):
        if name not in VARIANTS:
            sys.exit(f"unknown variant {name!r}; variants: {', '.join(VARIANTS)}")
        path = runs / f"{name}.yaml"
        path.write_text(build(name, local), encoding="utf-8")
        print(f"wrote {path.relative_to(CASE_DIR)}")


if __name__ == "__main__":
    main(sys.argv[1:])
