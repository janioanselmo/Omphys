"""Write the model variants of the permeation comparison to ``runs/`` (plain Python, PyYAML).

``trap_*`` are ``model.yaml`` on finer meshes and shorter steps; ``free_*`` is the same slab
without the trap, whose downstream flow has an exact series. ``full_rate`` and ``short_steps``
differ only in the trapping rate, k c_m (n - c_t) or k c_m n: they measure what the
simplification of ``model.yaml`` costs, up to 30 s, at a step short enough for the full rate to
converge. ``state_variable`` holds the trapped hydrogen in a state variable (ADR 0042) with
``coupling: implicit``, solved inside the species' equation; ``state_full_rate`` is the same
with the full rate, which the two-species model does not solve at this step. ``exchange_*`` give
the species the source ``immobile_exchange`` (ADR 0061), the full rate written once, on the three
meshes; ``filled_*`` are the same with few sites that release slowly, so that nearly all of them
fill and the flow waits for it.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
LENGTH_MM = 1.0
OUTPUT_S = 0.5
"""Interval between the instants of the flow, the same in every variant."""
MESHES = {"coarse": (99, 0.5), "middle": (198, 0.25), "fine": (396, 0.125)}
"""name -> (cells, time step in s); ``coarse`` is the mesh and step of the FESTIM V&V book."""
FILLED = {"n": "0.02 mol/m^3", "p": "1000 1/s"}
"""Sites that nearly all fill: k c0 / p = 13.7 instead of 1.5e-4."""


def variant(base: dict[str, Any], name: str, cells: int, step: float) -> dict[str, Any]:
    """Return ``base`` renamed, on ``cells`` cells, with time steps of ``step`` seconds."""
    model = copy.deepcopy(base)
    model["name"] = name
    model["mesh"]["max_size"] = f"{LENGTH_MM / cells * (1 + 1e-9):.12g} mm"
    (entry,) = model["studies"]["main"]["steps"]
    entry["span"]["step"] = f"{step} s"
    entry["output_every"] = round(OUTPUT_S / step)
    return model


def with_exchange(
    base: dict[str, Any], name: str, cells: int, step: float, sites: dict[str, str]
) -> dict[str, Any]:
    """Return the case with one species and ``immobile_exchange``, some parameters changed."""
    model = variant(base, name, cells, step)
    del model["physics"]["tr"], model["studies"]["main"]["coupling_strategy"]
    model["parameters"].update(sites)
    model["physics"]["m"]["sources"] = [
        {
            "type": "immobile_exchange",
            "field": "c_t",
            "capacity": "$n",
            "capture_constant": "$k",
            "release_constant": "$p",
        }
    ]
    return model


def with_state_variable(base: dict[str, Any], name: str, rate: str) -> dict[str, Any]:
    """Return the coarse case with the trapped hydrogen in a state variable of this rate."""
    model = variant(base, name, 99, 0.5)
    del model["physics"]["tr"], model["studies"]["main"]["coupling_strategy"]
    model["physics"]["m"]["sources"][0]["production_rate"] = {"expression": f"-({rate})"}
    model["state_variables"] = {
        "c_t": {
            "physics": "m",
            "unit": "mol/m^3",
            "initial": "0 mol/m^3",
            "rate": rate,
            "coupling": "implicit",
        }
    }
    return model


def main() -> None:
    """Write every variant."""
    base = yaml.safe_load((HERE / "model.yaml").read_text(encoding="utf-8"))
    models = []
    for mesh, (cells, step) in MESHES.items():
        models.append(variant(base, f"trap_{mesh}", cells, step))
        free = variant(base, f"free_{mesh}", cells, step)
        del free["physics"]["tr"], free["physics"]["m"]["sources"]
        del free["studies"]["main"]["coupling_strategy"]
        free["parameters"] = {"c0": base["parameters"]["c0"]}
        models.append(free)
    for name in ("short_steps", "full_rate"):
        model = variant(base, name, 99, 0.02)
        model["studies"]["main"]["steps"][0]["span"]["end"] = "30 s"
        if name == "full_rate":
            for label, sign in (("m", "p*c_t - {}"), ("tr", "{} - p*c_t")):
                rate = {"expression": sign.format("k*c_m*(n - c_t)")}
                for source in model["physics"][label]["sources"]:
                    if source["type"] == "species_source":
                        source["production_rate"] = rate
        models.append(model)
    for name, rate in (
        ("state_variable", "k*c_m*n - p*c_t"),
        ("state_full_rate", "k*c_m*(n - c_t) - p*c_t"),
    ):
        models.append(with_state_variable(base, name, rate))
    for mesh, (cells, step) in MESHES.items():
        models.append(with_exchange(base, f"exchange_{mesh}", cells, step, {}))
        models.append(with_exchange(base, f"filled_{mesh}", cells, step, FILLED))
    runs = HERE / "runs"
    runs.mkdir(exist_ok=True)
    for model in models:
        text = yaml.safe_dump(model, sort_keys=False)
        (runs / f"{model['name']}.yaml").write_text(text, encoding="utf-8")
        print(model["name"])


if __name__ == "__main__":
    main()
