"""Write the runnable models of the flow-chamber benchmark to ``runs/``.

The committed ``model.template.yaml`` refers to every value as a parameter. This
script adds the ``parameters`` block (the private values of
``parameters.local.yaml``, a few formulas and the numerical settings of each
variant) and a ``sweep`` block over the cases (``combine: zip``), and writes one
model per numerical variant to ``runs/<variant>.yaml``. Both ``runs/`` and the
local file are git-ignored.

Usage (any Python with PyYAML)::

    python build_models.py                 # every variant
    python build_models.py p1_h100 p2_h50  # some of them
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

CASE_DIR = Path(__file__).resolve().parent
TEMPLATE = CASE_DIR / "model.template.yaml"
LOCAL = CASE_DIR / "parameters.local.yaml"

# name: (element degree of the temperature, mesh max_size, time step)
VARIANTS: dict[str, tuple[int, str, str]] = {
    "p1_h100": (1, "0.1 mm", "0.01 s"),
    "p1_h50": (1, "0.05 mm", "0.01 s"),
    "p2_h100": (2, "0.1 mm", "0.01 s"),
    "p2_h50": (2, "0.05 mm", "0.01 s"),
    "p2_h50_dt005": (2, "0.05 mm", "0.005 s"),
}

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
    degree, mesh_size, dt = VARIANTS[name]
    cases = local["cases"]
    first = next(iter(cases.values()))
    parameters = dict(local["parameters"])
    parameters.update({key: first[key] for key in SWEPT})
    parameters.update(DERIVED)
    parameters.update({"mesh_size": mesh_size, "degree": degree, "dt": dt})
    sweep = {
        "parameters": {key: [case[key] for case in cases.values()] for key in SWEPT},
        "combine": "zip",
    }
    text = TEMPLATE.read_text(encoding="utf-8")
    text = text.replace("name: pef_flow_chamber\n", f"name: {name}\n", 1)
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
