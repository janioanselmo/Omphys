"""Make the results the GUI's tests read: five examples solved on coarse meshes, sweeps, studies.

Run it where the FEM engine is: ``python gui/tests/data/make_results.py [model ...]`` (all of
them by default). It writes one folder per model here, with the manifest, the VTK files and
the probe tables and the nodes of the names only. The reference image of the heated
plate is written by ``gui/tests/qt/test_results_scene.py`` (see its docstring).

``from_1_x/<version>`` has what the packages of a 1.x wrote, for the test that a later window opens
it: run by a Python with that version, and with the examples of its tag::

    git archive v1.3.0 -- examples | tar x -C OLD
    python gui/tests/data/make_results.py --of-1-x OLD/examples

These are never made again with other code: they are what users have.
Only the name of the temporary folder was shortened in them, to ``/tmp``.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from omphys import __version__
from omphys.interfaces.api import progress_stream, run, sweep

HERE = Path(__file__).resolve().parent
EXAMPLES = HERE.parents[2] / "examples"

MODELS: dict[str, tuple[tuple[str, str], ...]] = {
    "thermal/heated_plate": (("max_size: 2 mm", "max_size: 4 mm"),),
    "thermal/ramped_wall": (
        ("max_size: 0.5 mm", "max_size: 1 mm"),
        ("step: 5 s", "step: 30 s"),
        ("output_every: 12", "output_every: 2"),
    ),
    "thermal/hot_water_pipe": (("max_size: 2 mm", "max_size: 4 mm"),),
    "solid/cantilever": (("max_size: 25 mm", "max_size: 50 mm"),),
    "solid/cantilever:jumps": (
        ("max_size: 25 mm", "max_size: 50 mm"),
        ("degree: 2}", "degree: 2}\n    options: {stress_field: discontinuous}"),
        (
            "{from: [0 m, 50 mm], to: [2 m, 50 mm], points: 11}",
            "{from: [3 mm, 7 mm], to: [1.98 m, 93 mm], points: 14}",
        ),
    ),
    "solid/cantilever_modes": (("max_size: 25 mm", "max_size: 50 mm"), ("modes: 6", "modes: 3")),
}
"""Example, and what is changed in its model to keep the files small.

The same example again has a word of its own after a colon.
"""

EXTRA = {
    "thermal/ramped_wall": """
probes:
  front: {point: [0 mm]}
  middle: {point: [10 mm]}
  through: {line: {from: [0 mm], to: [20 mm], points: 9}}
""",
}
"""What is added at the end of a model."""

SWEEPS: dict[str, tuple[tuple[str, str], ...]] = {
    "wall_sweep": (("name: wall_sweep", "name: wall_sweep\noutput: {formats: []}"),),
    # A probe 15 cm deep: outside the wall of 10 cm, which only the mesh can tell.
    "wall_sweep_failed": (
        ("name: wall_sweep", "name: wall_sweep_failed\noutput: {formats: [vtk]}"),
        ("k: [14.9 W/(m*K), 50 W/(m*K), 237 W/(m*K)]", "k: [14.9 W/(m*K), 50 W/(m*K)]"),
        ("L: {start: 5 cm, stop: 20 cm, num: 4}", "L: [10 cm, 20 cm]"),
        ("cooled: {point: [$L]}", "cooled: {point: [$L]}\n  deep: {point: [15 cm]}"),
    ),
}
"""Sweeps of ``examples/thermal/wall_sweep``, with what is changed; their progress is kept too."""


STUDIES: dict[str, str] = {
    "wall_sobol": """\
uq_version: 1
model: model.yaml
method: sobol
samples: 8
second_order: true
parameters:
  k: {type: uniform, min: 10 W/(m*K), max: 20 W/(m*K)}
  h: {type: uniform, min: 20 W/(m^2*K), max: 80 W/(m^2*K)}
results: ["probe.*", "boundary.heat.heat_flow.*", "domain.*"]
""",
    "wall_morris": """\
uq_version: 1
model: model.yaml
method: morris
samples: 4
parameters:
  k: {type: uniform, min: 10 W/(m*K), max: 20 W/(m*K)}
  h: {type: uniform, min: 20 W/(m^2*K), max: 80 W/(m^2*K)}
  T_hot: {type: normal, mean: 200 degC, std: 5 K, min: 190 degC, max: 210 degC}
results: ["probe.*", "boundary.heat.heat_flow.*"]
""",
}
"""Sensitivity studies of ``examples/thermal/wall_sweep`` (they need SALib, ``omphys[uq]``)."""


def keep(source: Path, target: Path) -> None:
    """Copy what the GUI reads of a results folder."""
    target.mkdir()
    for file in sorted(source.iterdir()):
        if file.is_dir():
            keep(file, target / file.name)
        elif (
            file.name in {"manifest.json", "sweep.json", "sweep.csv"}
            or file.suffix in {".pvd", ".pvtu", ".vtu"}
            or file.name.endswith(("_probes.csv", "_names.npz"))
        ):
            shutil.copyfile(file, target / file.name)


def solve_sweep(name: str, changes: tuple[tuple[str, str], ...]) -> None:
    """Solve a sweep and keep its tables, its points' results and its progress events."""
    text = (EXAMPLES / "thermal" / "wall_sweep" / "model.yaml").read_text(encoding="utf-8")
    for old, new in changes:
        if old not in text:
            raise SystemExit(f"{name}: {old!r} is not in the model any more")
        text = text.replace(old, new)
    with tempfile.TemporaryDirectory() as folder:
        model = Path(folder) / "model.yaml"
        model.write_text(text, encoding="utf-8")
        events = Path(folder) / "progress.jsonl"
        with events.open("w", encoding="utf-8") as stream:
            report = sweep(model, progress=progress_stream(stream))
        if report.output_dir is None or not report.points:
            raise SystemExit(f"{name}: {report.problems}")
        shutil.rmtree(HERE / name, ignore_errors=True)
        keep(Path(report.output_dir), HERE / name)
        shutil.copyfile(events, HERE / name / "progress.jsonl")


def solve_study(name: str, text: str) -> None:
    """Run a sensitivity study and keep its tables and its progress events, not its samples."""
    from omphys.interfaces.uq import sensitivity

    with tempfile.TemporaryDirectory() as folder:
        shutil.copyfile(
            EXAMPLES / "thermal" / "wall_sweep" / "model.yaml", Path(folder) / "model.yaml"
        )
        study = Path(folder) / "uq.yaml"
        study.write_text(text, encoding="utf-8")
        events = Path(folder) / "progress.jsonl"
        with events.open("w", encoding="utf-8") as stream:
            report = sensitivity(study, progress=progress_stream(stream))
        if not report.ok or report.output_dir is None:
            raise SystemExit(f"{name}: {report.problems}")
        target = HERE / name
        shutil.rmtree(target, ignore_errors=True)
        target.mkdir()
        for file in ("uq.json", "uq.csv", "sweep.json", "sweep.csv"):
            shutil.copyfile(report.output_dir / file, target / file)
        shutil.copyfile(events, target / "progress.jsonl")


OF_1_X = ["heated_plate", "ramped_wall", "cantilever", "cantilever_modes", "wall_sweep_failed"]


def main(wanted: list[str]) -> None:
    """Solve the models (all of them if none is named) and keep what the GUI reads."""
    if wanted[:1] == ["--of-1-x"]:
        global EXAMPLES, HERE
        EXAMPLES, HERE = Path(wanted[1]), HERE / "from_1_x" / __version__
        HERE.mkdir(parents=True)  # stops if it is there
        wanted = OF_1_X
    for example, changes in MODELS.items():
        name = example.rsplit("/", 1)[-1].replace(":", "_")
        if wanted and name not in wanted:
            continue
        text = (EXAMPLES / example.split(":")[0] / "model.yaml").read_text(encoding="utf-8")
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
            shutil.rmtree(HERE / name, ignore_errors=True)
            keep(Path(report.output_dir), HERE / name)
    for name, changes in SWEEPS.items():
        if not wanted or name in wanted:
            solve_sweep(name, changes)
    for name, study in STUDIES.items():
        if not wanted or name in wanted:
            solve_study(name, study)


if __name__ == "__main__":
    main(sys.argv[1:])
