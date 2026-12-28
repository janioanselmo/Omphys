"""One adaptive mesh for a transient step of heat transfer (ADR 0071), against exact solutions.

The error is in the energy norm, integrated over the time. The whole study is in
``benchmarks/verification/adaptive_mesh/run_transient.py``. Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

sys.path.insert(
    0, str(Path(__file__).resolve().parents[4] / "benchmarks" / "verification" / "adaptive_mesh")
)

from transient_cases import THERMOSTAT, model_text, solve_transient, two_steps

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
TWICE = "target_energy_error: 1e-6, max_rounds: 2, marking: 1"


@pytest.mark.parametrize("scheme", ["backward_euler", "crank_nicolson"])
def test_the_estimate_does_not_depend_on_the_time_step(
    write_model: Write, shared_dir: Path, scheme: str
) -> None:
    """The exact solution is linear in time, so the error is that of the mesh whatever the step."""
    found = []
    for name, end, step in (("long", 0.1, 0.025), ("short", 1e-3, 1e-4), ("tiny", 1e-5, 1e-6)):
        text = model_text(
            "linear", f"scheme: {scheme}, span: {{end: {end} s, step: {step} s}}", settings=TWICE
        )
        rounds, manifest = solve_transient(write_model, shared_dir / name, "linear", text)
        assert all(0.85 < value < 1.1 for value in rounds.efficiency)
        relative = [
            r["estimated_relative_energy_error"] for r in manifest["engine"]["adaptive"]["rounds"]
        ]
        assert relative[2] == pytest.approx(relative[0] / 4, rel=0.15)  # P1: halves with the cells
        found.append(relative)
    for relative in found[1:]:
        assert relative == pytest.approx(found[0], rel=0.03)


@pytest.mark.parametrize("case", ["nonlinear", "advected", "radiating", "axisymmetric", "ring"])
def test_other_equations_and_shapes(write_model: Write, shared_dir: Path, case: str) -> None:
    """A conductivity of the temperature, a velocity, a radiating side, a cylinder, circles."""
    text = model_text(case, "span: {end: 0.1 s, step: 0.05 s}", size=0.125, settings=TWICE)
    rounds, _ = solve_transient(write_model, shared_dir / "out", case, text)
    assert all(0.7 < value < 1.5 for value in rounds.efficiency)
    assert rounds.errors[2] == pytest.approx(rounds.errors[0] / 4, rel=0.2)


def test_the_layer_under_a_wall_takes_the_cells(write_model: Write, shared_dir: Path) -> None:
    """The temperature of the wall oscillates; far from it nothing happens."""
    step = "scheme: crank_nicolson, span: {end: 0.5 s, step: 0.02 s}"
    text = model_text("layer", step, size=0.125, settings="target_energy_error: 0.3")
    refined, manifest = solve_transient(write_model, shared_dir / "a", "layer", text)
    text = model_text("layer", step, size=0.02, settings="target_energy_error: 0.99")
    uniform, _ = solve_transient(write_model, shared_dir / "b", "layer", text)
    assert manifest["engine"]["adaptive"]["target_reached"]
    assert len(uniform.unknowns) == 1
    assert refined.errors[-1] / refined.norms[-1] < 1.1 * uniform.errors[0] / uniform.norms[0]
    assert refined.unknowns[-1] < uniform.unknowns[0] / 4
    assert refined.work < uniform.work / 1.5  # the runs on the coarser meshes included


def test_an_event_that_moves_the_heat_at_the_end(
    write_model: Write, shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The source changes place at 0.9 s of 1 s: both places get small cells."""
    import numpy as np
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx import adaptive

    meshes = []
    refine = adaptive.refine_mesh

    def kept(mesh: Any, marked: Any) -> Any:
        meshes.append(refine(mesh, marked))
        return meshes[-1]

    monkeypatch.setattr(adaptive, "refine_mesh", kept)
    step = "scheme: crank_nicolson, span: {end: 1 s, step: 0.1 s}"
    text = model_text("switched", step, size=0.0625, settings="target_energy_error: 0.2")
    rounds, manifest = solve_transient(write_model, shared_dir / "out", "switched", text)
    assert manifest["engine"]["adaptive"]["target_reached"]
    assert all(0.7 < value < 1.3 for value in rounds.efficiency)
    [change] = manifest["engine"]["events"]  # those of the last mesh only
    assert change["time_s"] == pytest.approx(0.9)
    final = meshes[-1].handle.mesh
    owned = final.topology.index_map(2).size_local
    centres = final.geometry.x[final.geometry.dofmaps[0][:owned]].mean(axis=1)[:, :2]
    near = [
        MPI.COMM_WORLD.allreduce(int((np.hypot(*(centres - c).T) < 0.12).sum()))
        for c in (0.25, 0.5, 0.75)
    ]
    assert min(near[0], near[2]) > 2 * near[1]


def test_an_event_that_follows_the_solution_does_not_stop_the_rounds(
    write_model: Write, shared_dir: Path
) -> None:
    """A thermostat may switch at other instants on each mesh; the mesh only gets finer."""
    text = THERMOSTAT.replace("SIZE", "0.0625").replace("SETTINGS", "target_energy_error: 0.15")
    report = run(write_model("thermostat", text), shared_dir / "out")
    assert report.ok, report.problems
    found = report.manifest["engine"]["adaptive"]
    assert found["target_reached"]
    relative = [r["estimated_relative_energy_error"] for r in found["rounds"]]
    assert len(relative) > 2
    assert relative == sorted(relative, reverse=True)
    switched = report.manifest["engine"]["events"]
    assert {round(c["value"], 9) for c in switched} == {0.0, 1.0}


def test_two_steps_have_an_error_each(write_model: Write, shared_dir: Path) -> None:
    """The second goes on from the first, on the same mesh."""
    spans = ("end: 0.1 s, step: 0.05 s", "start: 0.1 s, end: 0.4 s, step: 0.1 s")
    text = two_steps("linear", *spans, 0.25, TWICE)
    rounds, manifest = solve_transient(write_model, shared_dir / "out", "linear", text)
    assert all(0.85 < value < 1.1 for value in rounds.efficiency)
    entries = manifest["engine"]["adaptive"]["rounds"]
    assert len(entries) == 3
    for number, entry in enumerate(entries):
        assert [(e["study"], e["step"]) for e in entry["steps"]] == [("main", 1), ("main", 2)]
        given = [e["estimated_energy_error"] for e in entry["steps"]]
        assert given == rounds.estimates[2 * number : 2 * number + 2]
        relative = [e["estimated_relative_energy_error"] for e in entry["steps"]]
        assert entry["estimated_relative_energy_error"] == max(relative)
        assert entry["unknowns"] == entry["steps"][0]["unknowns"]


def test_a_short_step_counts_as_much_as_a_long_one(write_model: Write, shared_dir: Path) -> None:
    """The heat is elsewhere in the second step, a ninth as long: it reaches the target too."""
    spans = ("end: 0.9 s, step: 0.1 s", "start: 0.9 s, end: 1 s, step: 0.02 s")
    text = two_steps("switched", *spans, 0.0625, "target_energy_error: 0.2")
    rounds, manifest = solve_transient(write_model, shared_dir / "out", "switched", text)
    found = manifest["engine"]["adaptive"]
    assert found["target_reached"]
    for errors, norms in ((rounds.errors[-2:], rounds.norms[-2:]),):
        assert all(e < 0.25 * n for e, n in zip(errors, norms, strict=True))


def test_what_the_run_writes(write_model: Write, shared_dir: Path) -> None:
    """The files are those of the last mesh, from the start of the step to its end."""
    more = "probes:\n  p: {point: [0.5 m, 0.5 m]}\n"
    text = model_text(
        "still",
        "span: {end: 0.2 s, step: 0.1 s}, adaptive: {tolerance: 1e-3}",
        size=0.0625,
        settings="target_energy_error: 0.3",
        more=more,
    )
    rounds, manifest = solve_transient(write_model, shared_dir / "out", "still", text)
    found = manifest["engine"]["adaptive"]
    assert found["norm"] == "energy, integrated over time"
    assert found["time_error"] == "not estimated"
    assert found["target_reached"]
    assert len(found["rounds"]) > 1
    assert manifest["mesh"]["vertices"] == rounds.unknowns[-1]
    assert rounds.steps[-1] > 2  # steps of any length: each weighs by its own
    assert all(0.8 < value < 1.2 for value in rounds.efficiency)
    assert any(
        "error of the time steps is not estimated" in n for n in manifest["engine"]["notes"]
    )
    [probe] = manifest["probes"]
    [table] = (shared_dir / "out").glob("**/*probe*.csv")
    lines = table.read_text(encoding="utf-8").splitlines()
    times = [float(line.split(",")[0]) for line in lines[-3:]]
    assert times == pytest.approx([0.0, 0.1, 0.2])
    assert probe["value"] > 300


@pytest.mark.parametrize("step", ["0.1 s", "1e-9 s"])
def test_a_uniform_field_has_no_error(write_model: Write, shared_dir: Path, step: str) -> None:
    """The round-off of the temperature over a short step is not an error of the mesh."""
    text = model_text("still", f"span: {{end: {step}, step: {step}}}", settings=TWICE)
    head, tail = text.split("    initial:")
    text = f"{head}    initial: {{temperature: 300 K}}\nstudies:{tail.split('studies:')[1]}"
    report = run(write_model("uniform", text), shared_dir / "out")
    assert report.ok, report.problems
    [entry] = report.manifest["engine"]["adaptive"]["rounds"]
    assert entry["estimated_relative_energy_error"] == 0.0


def test_the_run_without_it_is_as_before(write_model: Write, shared_dir: Path) -> None:
    step = "span: {end: 0.2 s, step: 0.1 s}"
    fields = []
    for name, settings in (("plain", ""), ("reached", "target_energy_error: 0.99")):
        text = model_text("still", step, size=0.0625, settings=settings)
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, report.problems
        fields.append([(f["min"], f["max"]) for f in report.manifest["fields"]])
    assert fields[0] == fields[1]
