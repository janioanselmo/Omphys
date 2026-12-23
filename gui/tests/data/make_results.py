"""Make the results the GUI's tests read: four examples solved on coarse meshes.

Run it where the FEM engine is: ``python gui/tests/data/make_results.py [model ...]`` (all of
them by default). It writes one folder per model here, with the manifest, the VTK files and
the probe tables only. The reference image of the heated
plate is written by ``gui/tests/qt/test_results_scene.py`` (see its docstring).
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from omphys.interfaces.api import run

HERE = Path(__file__).resolve().parent
EXAMPLES = HERE.parents[2] / "examples"

MODELS: dict[str, tuple[tuple[str, str], ...]] = {
    "thermal/heated_plate": (("max_size: 2 mm", "max_size: 4 mm"),),
    "thermal/ramped_wall": (
        ("max_size: 0.5 mm", "max_size: 1 mm"),
        ("step: 5 s", "step: 30 s"),
        ("output_every: 12", "output_every: 2"),
    ),
    "solid/cantilever": (("max_size: 25 mm", "max_size: 50 mm"),),
    "solid/cantilever_modes": (("max_size: 25 mm", "max_size: 50 mm"), ("modes: 6", "modes: 3")),
}
"""Example, and what is changed in its model to keep the files small."""

EXTRA = {
    "thermal/ramped_wall": """
probes:
  front: {point: [0 mm]}
  middle: {point: [10 mm]}
  through: {line: {from: [0 mm], to: [20 mm], points: 9}}
""",
}
"""What is added at the end of a model."""


def main(wanted: list[str]) -> None:
    """Solve the models (all of them if none is named) and keep what the GUI reads."""
    for example, changes in MODELS.items():
        name = example.rsplit("/", 1)[-1]
        if wanted and name not in wanted:
            continue
        text = (EXAMPLES / example / "model.yaml").read_text(encoding="utf-8")
        for old, new in changes:
            if old not in text:
                raise SystemExit(f"{example}: {old!r} is not in the model any more")
            text = text.replace(old, new)
        with tempfile.TemporaryDirectory() as folder:
            model = Path(folder) / "model.yaml"
            text += EXTRA.get(example, "")
            model.write_text(f"{text}\noutput: {{formats: [vtk]}}\n", encoding="utf-8")
            report = run(model)
            if not report.ok or report.output_dir is None:
                raise SystemExit(f"{example}: {report.problems}")
            target = HERE / name
            shutil.rmtree(target, ignore_errors=True)
            target.mkdir()
            for file in sorted(Path(report.output_dir).iterdir()):
                if (
                    file.name == "manifest.json"
                    or file.suffix in {".pvd", ".pvtu", ".vtu"}
                    or file.name.endswith("_probes.csv")
                ):
                    shutil.copyfile(file, target / file.name)


if __name__ == "__main__":
    main(sys.argv[1:])
