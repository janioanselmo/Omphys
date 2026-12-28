"""An adaptive mesh with a perfusion that follows the damage (ADR 0071), against uniform ones.

Run it with the FEM engine::

    python benchmarks/verification/adaptive_mesh/run_damage.py

For each mesh, the true relative error in the energy norm, integrated over the time, the
estimate over it, and the lesion (damage of 1 or more, per unit thickness) over the exact one.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from damage_cases import exact_lesion, solve_damage

STEP = "scheme: crank_nicolson, span: {end: 10 s, step: 1 s}"
MESHES = {
    "adaptive": (0.01, "target_energy_error: 1e-6, max_cells: 4000"),
    "uniform, 5 mm": (0.005, "target_energy_error: 0.999, max_rounds: 1"),
    "uniform, 2.5 mm": (0.0025, "target_energy_error: 0.999, max_rounds: 1"),
    "uniform, 1.25 mm": (0.00125, "target_energy_error: 0.999, max_rounds: 1"),
}


def main() -> None:
    """Print the table; the lesion of the adaptive run is that of its last mesh."""
    print("| perfusion_damage | Mesh | N | Error | Estimated / true | Lesion / exact |")
    print("| --- | --- | --- | --- | --- | --- |")
    for feedback in ("exponential", "stasis"):
        for name, (size, settings) in MESHES.items():
            with tempfile.TemporaryDirectory() as folder:

                def write(stem: str, text: str, folder: str = folder) -> Path:
                    path = Path(folder) / f"{stem}.yaml"
                    path.write_text(text, encoding="utf-8")
                    return path

                rounds, manifest = solve_damage(
                    write, Path(folder) / "results", feedback, STEP, 1, size, settings
                )
            *_, lesion = (
                q["value"]
                for q in manifest["region_quantities"]
                if q["name"] == "lesion_volume" and q["region"] is None
            )
            errors = [e / n for e, n in zip(rounds.errors, rounds.norms, strict=True)]
            for index, n in enumerate(rounds.unknowns):
                last = index == len(errors) - 1
                shown = f"{lesion / exact_lesion(10.0):.3f}" if last else ""
                print(
                    f"| {feedback} | {name} | {n} | {errors[index]:.4f} "
                    f"| {rounds.efficiency[index]:.2f} | {shown} |",
                    flush=True,
                )


if __name__ == "__main__":
    main()
