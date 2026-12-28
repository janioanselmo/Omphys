"""An electrode connected and disconnected during a run (ADR 0069); serial and ``mpirun -n 2``.

Four metal needles in a disc of tissue, in plane 2D. Each has a core at its potential, a thin ring
(the switch), whose conductivity is an expression of time, and a metal shell. The lower pair is on
at 1 s, the upper one at 2 s. A needle that is off floats: one potential, no net current.

The reference has no switch: the rings are metal and the cores of the idle needles have no
condition, so that they float exactly. Same shapes and mesh sizes, one linear stationary step.
"""

from __future__ import annotations

import csv
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

NEEDLES = {  # centre (mm), potential of the core (V), instant when it is on (s)
    "a1": (-3.0, -2.5, 100, 1),
    "a2": (3.0, -2.5, 0, 1),
    "b1": (-3.0, 2.5, 100, 2),
    "b2": (3.0, 2.5, 0, 2),
}
LINEAR = "0.1 S/m"
MEMORY = '{expression: "0.1[S/m]*(1 + peak/2e4[V/m])"}'
STATE = """
state_variables:
  peak: {physics: electric, unit: V/m, maximum: "norm(grad(electric_potential))"}
"""


def _model(
    switched: bool, tissue: str = LINEAR, state: str = "", mesh: str = "", degree: int = 2
) -> str:
    shapes, regions, leads, conditions = [], [], [], []
    for name, (x, y, volts, instant) in NEEDLES.items():
        for part, radius in (("shell", 0.5), ("ring", 0.35), ("core", 0.2)):
            shapes.append(
                f"      {name}_{part}_disk: "
                f"{{primitive: disk, radius: {radius} mm, center: [{x} mm, {y} mm]}}"
            )
        regions += [
            f"      {name}_shell: {{difference: [{name}_shell_disk, {name}_ring_disk]}}",
            f"      {name}_ring: {{difference: [{name}_ring_disk, {name}_core_disk]}}",
        ]
        sigma = "1e6 S/m"
        if switched:
            on = f"abs(t - {instant}[s]) < 0.5[s]"
            sigma = f'{{expression: "if({on}, 1e6[S/m], 1e-9[S/m])"}}'
        leads.append(
            f"  {name}_lead: {{regions: {name}_ring, "
            f"properties: {{electrical_conductivity: {sigma}}}}}"
        )
        if switched or instant == 1:
            conditions.append(
                f"      - {{type: electric_potential, boundaries: {name}_core, "
                f"electric_potential: {volts} V}}"
            )
    shells = ", ".join(f"{n}_shell" for n in NEEDLES)
    rings = ", ".join(f"{n}_ring" for n in NEEDLES)
    cores = ", ".join(f"{n}_core" for n in NEEDLES)
    named = "\n".join(f"      {n}_core: {n}_core_disk.outer" for n in NEEDLES)
    step = (
        "{type: transient, span: {start: 1 s, end: 2 s, step: 1 s}}"
        if switched
        else "{type: stationary}"
    )
    return "\n".join(
        [
            "schema_version: 1",
            "name: switched",
            "geometry:",
            "  space: 2d",
            f"  regions: [tissue, {shells}, {rings}]",
            f"  boundaries: [{cores}]",
            "  source:",
            "    shapes:",
            "      disc: {primitive: disk, radius: 15 mm}",
            *shapes,
            "    regions:",
            "      tissue: {difference: [disc, "
            + ", ".join(f"{n}_shell_disk" for n in NEEDLES)
            + "]}",
            *regions,
            "    boundaries:",
            named,
            "mesh:",
            mesh
            or "  max_size: 1.5 mm\n"
            f"  refinements: {{near: {{boundaries: [{cores}], size: 0.12 mm, transition: 3 mm}}}}",
            "materials:",
            f"  soft: {{regions: tissue, properties: {{electrical_conductivity: {tissue}}}}}",
            f"  metal: {{regions: [{shells}], properties: {{electrical_conductivity: 1e6 S/m}}}}",
            *leads,
            "physics:",
            "  electric:",
            "    type: electric_currents",
            f"    discretization: {{degree: {degree}}}",
            "    boundary_conditions:",
            *conditions,
            state,
            f"studies: {{main: {{steps: [{step}]}}}}",
            "output: {boundary_series: true}" if switched else "",
            "probes:",
            "  idle_1: {point: [-3 mm, 2.07 mm]}",
            "  idle_2: {point: [3 mm, 2.07 mm]}",
            "  centre: {point: [0 mm, 0 mm]}",
        ]
    )


def _currents(folder: Path) -> dict[tuple[float, str], float]:
    """Outward current (A/m) by instant and core, on every process."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    found = None
    if comm.rank == 0:
        path = folder / "main_electric_boundaries.csv"
        with path.open(encoding="utf-8", newline="") as stream:
            found = {
                (float(row["time [s]"]), row["boundary"].removesuffix("_core")): float(
                    row["value"]
                )
                for row in csv.DictReader(stream)
                if row["quantity"] == "current"
            }
    result: dict[tuple[float, str], float] = comm.bcast(found, root=0)
    return result


def test_a_disconnected_electrode_floats(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    """The run with switches gives the currents and potentials of needles that float."""
    values = {}
    for name in ("switched", "floating"):
        report = run(write_model(name, _model(name == "switched")), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        rows = probe_rows(shared_dir / name / "main_electric_probes.csv")
        values[name] = {
            row["probe"]: float(row["electric_potential [V]"])
            for row in rows
            if name == "floating" or float(row["time [s]"]) == 1.0
        }
        flows = {q.boundary: q.value for q in report.result.boundary_quantities}
    current = flows["a2_core"]
    assert current > 1.0
    assert values["switched"] == pytest.approx(values["floating"], rel=1e-6)
    assert values["floating"]["idle_1"] > 55.0 > 45.0 > values["floating"]["idle_2"]

    found = _currents(shared_dir / "switched")
    assert found[1.0, "a2"] == pytest.approx(current, rel=1e-6)
    assert found[1.0, "a1"] == pytest.approx(-current, rel=1e-6)
    assert found[2.0, "b2"] == pytest.approx(current, rel=1e-3)  # the mirror image, another mesh
    for instant, idle in ((1.0, ("b1", "b2")), (2.0, ("a1", "a2"))):
        assert all(abs(found[instant, name]) < 1e-6 * current for name in idle)


def test_the_highest_field_adds_up_over_two_pairs(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """The second pair finds the tissue that the first one changed: a larger current."""
    report = run(write_model("memory", _model(True, MEMORY, STATE)), shared_dir / "memory")
    assert report.ok, [str(p) for p in report.problems]
    found = _currents(shared_dir / "memory")
    first, second = found[1.0, "a2"], found[2.0, "b2"]
    assert found[1.0, "a1"] == pytest.approx(-first, rel=1e-6)
    assert found[2.0, "b1"] == pytest.approx(-second, rel=1e-6)
    assert max(abs(found[1.0, "b1"]), abs(found[2.0, "a1"])) < 1e-6 * first
    assert second > 1.01 * first


def test_an_adaptive_mesh_serves_every_state(
    write_model: Callable[[str, str], Path], shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One mesh for the step (ADR 0071): as fine at the pair of the start as at the other."""
    import numpy as np
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx import adaptive

    meshes = []
    refine = adaptive.refine_mesh

    def kept(mesh: Any, marked: Any) -> Any:
        meshes.append(refine(mesh, marked))
        return meshes[-1]

    monkeypatch.setattr(adaptive, "refine_mesh", kept)
    mesh = "  max_size: 1.5 mm\n  adaptive: {target_energy_error: 0.12}"
    path = write_model("adaptive", _model(True, mesh=mesh, degree=1))
    report = run(path, shared_dir / "adaptive")
    assert report.ok, [str(p) for p in report.problems]
    assert report.manifest["engine"]["adaptive"]["target_reached"]
    final = meshes[-1].handle.mesh
    owned = final.topology.index_map(2).size_local
    centres = final.geometry.x[final.geometry.dofmaps[0][:owned]].mean(axis=1)
    near = {}
    for name, (x, y, _, _) in NEEDLES.items():
        found = int((np.hypot(centres[:, 0] - x / 1e3, centres[:, 1] - y / 1e3) < 1e-3).sum())
        near[name] = MPI.COMM_WORLD.allreduce(found)
    first, second = near["a1"] + near["a2"], near["b1"] + near["b2"]
    assert first == pytest.approx(second, rel=0.2)
