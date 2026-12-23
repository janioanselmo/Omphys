"""Each entry of the manifest's ``fields`` says its study, its step and its files.

One small model per path that writes fields: a physics on its own in several steps, a coupled
group, a contact interface, inertia with modes and buckling, and a state variable. For each, every
file with a field belongs to exactly one entry of ``fields`` or ``modes`` (but the velocity and the
acceleration, which have none), and the range of an entry is that of the values in its VTK file.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
EXAMPLES = Path(__file__).resolve().parents[4] / "examples"
BOTH = "output: {formats: [xdmf, vtk]}\n"

WALL = (
    BOTH
    + """\
schema_version: 1
name: wall
geometry:
  space: 1d
  regions: [wall]
  boundaries: [hot, cold]
  source: {primitive: interval, size: [10 cm], sides: {hot: xmin, cold: xmax}}
mesh: {max_size: 1 cm}
materials:
  steel:
    regions: wall
    properties:
      {thermal_conductivity: 15 W/(m*K), density: 7900 kg/m^3, heat_capacity: 480 J/(kg*K)}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: {expression: "300[K] + 1[K/s]*t"}}
      - {type: temperature, boundaries: cold, temperature: 280 K}
studies:
  warm: {steps: [{type: stationary}, {type: transient, span: {end: 60 s, step: 10 s}}]}
  again: {steps: [{type: stationary}]}
"""
)

BEAM = (
    BOTH
    + """\
schema_version: 1
name: beam
geometry:
  space: 2d
  regions: [beam]
  boundaries: [clamped, tip]
  source: {primitive: rectangle, size: [1 m, 100 mm], sides: {clamped: xmin, tip: xmax}}
mesh: {max_size: 50 mm}
materials:
  steel:
    regions: beam
    properties: {youngs_modulus: 200 GPa, poissons_ratio: 0, density: 7850 kg/m^3}
physics:
  solid:
    type: solid_mechanics_plane_stress
    dynamics: dynamic
    boundary_conditions:
      - {type: fixed, boundaries: clamped}
      - {type: traction, boundaries: tip, traction_x: -1 MPa}
studies:
  modes:
    steps: [{type: stationary}, {type: buckling, modes: 2}, {type: eigenfrequency, modes: 2}]
  moving: {steps: [{type: transient, span: {end: 1 ms, step: 0.5 ms}}]}
"""
)

STATE = (
    BOTH
    + """\
schema_version: 1
name: state
geometry:
  space: 1d
  regions: [bar]
  boundaries: [start, end]
  source: {primitive: interval, size: [1 m], sides: {start: xmin, end: xmax}}
mesh: {max_size: 0.1 m}
materials: {}
physics:
  u:
    type: pde
    equation:
      {form: coefficient, field: u, unit: "1", source_unit: 1/m^2, coefficients: {diffusion: 1}}
    boundary_conditions:
      - {type: dirichlet, boundaries: start, u: 0}
      - {type: dirichlet, boundaries: end, u: 1}
state_variables:
  p: {physics: u, initial: 1, rate: "-1[1/s]*p"}
studies:
  main: {steps: [{type: transient, span: {end: 1 s, step: 0.5 s}}]}
"""
)


def _solve(write_model: Write, text: str) -> dict[str, Any]:
    from mpi4py import MPI

    model = write_model("model", text)
    report = run(model, model.parent / "out")
    assert report.ok, report.problems
    MPI.COMM_WORLD.barrier()  # the files below are written by several processes
    manifest: dict[str, Any] = json.loads(json.dumps(report.manifest))
    return manifest


def _check(manifest: dict[str, Any], without: Collection[str] = ()) -> None:
    """Each file belongs to one entry, and each entry's range is in its VTK file."""
    pyvista = pytest.importorskip("pyvista")
    owned = [file for entry in manifest["fields"] for file in entry["files"]]
    owned += {mode["file"] for mode in manifest.get("modes", ())}
    assert len(owned) == len(set(owned))
    written = {f for f in manifest["files"] if Path(f).suffix in (".xdmf", ".bp", ".pvd")}
    assert set(owned) <= written
    modes = {Path(m["file"]).stem for m in manifest.get("modes", ())}
    alone = {Path(f).stem for f in written - set(owned)} - modes
    assert alone == set(without)
    for entry in manifest["fields"]:
        assert list(entry)[:4] == ["study", "step", "physics", "name"]
        assert {Path(f).suffix for f in entry["files"]} >= {".xdmf", ".pvd"}
        (collection,) = (f for f in entry["files"] if f.endswith(".pvd"))
        reader = pyvista.get_reader(collection)
        reader.set_active_time_value(reader.time_values[-1])
        values = np.concatenate(
            [np.asarray(block.point_data[entry["name"]]) for block in reader.read()]
        )
        if values.ndim == 2:  # VTK vectors have three components, zero out of the plane
            values = values[:, :2]
        size = max(abs(entry["min"]), abs(entry["max"]), 1e-300)
        assert float(values.min()) == pytest.approx(entry["min"], abs=1e-9 * size)
        assert float(values.max()) == pytest.approx(entry["max"], abs=1e-9 * size)


def _places(manifest: dict[str, Any]) -> list[tuple[Any, ...]]:
    return [(e["study"], e["step"], e["physics"], e["name"]) for e in manifest["fields"]]


def test_stationary_and_transient_steps(write_model: Write) -> None:
    manifest = _solve(write_model, WALL)
    assert _places(manifest) == [
        ("warm", 1, "heat", "temperature"),
        ("warm", 2, "heat", "temperature"),
        ("again", 1, "heat", "temperature"),
    ]
    assert [e["max"] for e in manifest["fields"]] == pytest.approx([300, 360, 300])
    names = [[Path(f).name for f in e["files"]] for e in manifest["fields"]]
    assert names == [
        ["warm_step1_heat.xdmf", "warm_step1_heat.pvd"],
        ["warm_step2_heat.xdmf", "warm_step2_heat.pvd"],
        ["again_heat.xdmf", "again_heat.pvd"],
    ]
    _check(manifest)


def test_without_field_files(write_model: Write) -> None:
    manifest = _solve(write_model, WALL.replace("[xdmf, vtk]", "[]"))
    assert [e["files"] for e in manifest["fields"]] == [[], [], []]
    assert [e["step"] for e in manifest["fields"]] == [1, 2, 1]


def test_a_coupled_group_and_its_derived_fields(write_model: Write) -> None:
    text = (EXAMPLES / "multiphysics" / "joule_wire" / "model.yaml").read_text(encoding="utf-8")
    text = text.replace("degree: 2", "degree: 1").replace("max_size: 0.25 mm", "max_size: 1 mm")
    step = "      - type: stationary\n        coupling: {tolerance: 1e-8}\n"
    assert text.count(step) == 1
    manifest = _solve(write_model, text.replace(step, 2 * step) + BOTH)
    places = _places(manifest)
    assert ("steady", 1, "heat", "temperature") in places
    assert ("steady", 2, "electric", "electric_potential") in places
    assert len(places) == len(set(places)) > 4  # derived fields too
    _check(manifest)


def test_a_field_broken_on_a_contact_interface(write_model: Write) -> None:
    folder = EXAMPLES / "electric" / "busbar_joint"
    text = (folder / "model.yaml").read_text(encoding="utf-8")
    step_file = str(folder / "bars.step")
    text = text.replace("cad: bars.step", f"cad: {step_file!r}")
    text = text.replace("max_size: 2.5 mm", "max_size: 10 mm").replace("degree: 2", "degree: 1")
    text = text.replace("formats: [vtk]", "formats: [xdmf, vtk]")
    manifest = _solve(write_model, text)
    potential = manifest["fields"][0]
    assert potential["name"] == "electric_potential"
    # XDMF holds one continuous field per file: one for each side of the joint.
    assert len([f for f in potential["files"] if f.endswith(".xdmf")]) == 2
    _check(manifest)


def test_modes_buckling_and_inertia(write_model: Write) -> None:
    manifest = _solve(write_model, BEAM)
    assert {(e["study"], e["step"]) for e in manifest["fields"]} == {("modes", 1), ("moving", 1)}
    assert {(m["step"], m["kind"]) for m in manifest["modes"]} == {
        (2, "buckling"),
        (3, "eigenfrequency"),
    }
    _check(manifest, {"moving_solid_velocity"})


def test_a_state_variable(write_model: Write) -> None:
    manifest = _solve(write_model, STATE)
    assert _places(manifest) == [("main", 1, "u", "u"), ("main", 1, "u", "p")]
    _check(manifest)
