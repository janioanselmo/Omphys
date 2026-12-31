"""Adaptive mesh between curved walls (ADR 0062), against exact solutions.

The nodes that refinement adds go onto the walls; on the chords of the first mesh the error
would stop falling. The whole study is in ``benchmarks/verification/adaptive_mesh``.
Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import math
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run, validate

sys.path.insert(
    0, str(Path(__file__).resolve().parents[4] / "benchmarks" / "verification" / "adaptive_mesh")
)

from curved_cases import SOURCES, curved_text, solve_curved
from transient_cases import model_text, solve_transient

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
SETTINGS = "target_energy_error: 1e-4, max_cells: {}, marking: {}"


@pytest.mark.parametrize(
    ("case", "degree", "cells", "efficiency"),
    [
        ("ring", 1, 5000, (0.8, 1.1)),
        ("ring", 2, 2500, (0.45, 0.9)),
        ("layers", 1, 5000, (0.7, 1.1)),
    ],
)
def test_the_best_rate_is_reached_between_circles(
    write_model: Write,
    shared_dir: Path,
    case: str,
    degree: int,
    cells: int,
    efficiency: tuple[float, float],
) -> None:
    """The interface between the two materials of ``layers`` is a circle too."""
    rounds, manifest, flow = solve_curved(
        write_model, shared_dir / "out", case, degree, settings=SETTINGS.format(cells, 0.5)
    )
    assert rounds.rate > 0.94 * degree / 2
    assert all(efficiency[0] < value < efficiency[1] for value in rounds.efficiency)
    assert abs(flow) < {1: 2e-3, 2: 2e-4}[degree]
    curved = manifest["engine"]["adaptive"]["curved_sides"]
    assert curved["nodes_moved"] > 50
    assert curved["nodes_left"] == 0
    assert 0 < curved["largest_gap_m"] < 0.02
    [note] = [n for n in manifest["engine"]["notes"] if "curved sides" in n]
    assert "stay off" not in note
    assert "cells_held_back" not in curved
    assert ("mesh.geometric_order: 2" in note) == (degree > 1)


def test_on_the_chords_the_error_stops_falling(write_model: Write, shared_dir: Path) -> None:
    """What the nodes on the walls are for: the same run, without moving them."""
    settings = SETTINGS.format(2500, 0.5)
    chords, _, flow = solve_curved(
        write_model, shared_dir / "out", "ring", 2, settings=settings, chords=True
    )
    assert chords.rate < 0.1
    assert chords.efficiency[-1] < 0.1  # and the estimate does not see it
    assert abs(flow) > 1e-2


def test_uniform_refinement_loses_half_an_order_in_p2(
    write_model: Write, shared_dir: Path
) -> None:
    """Straight cells inside a circle: 3/4 instead of 1, with the nodes on the circle or not."""
    rounds, _, _ = solve_curved(
        write_model, shared_dir / "out", "ring", 2, settings=SETTINGS.format(5000, 1)
    )
    assert 0.7 < rounds.rate < 0.85


@pytest.mark.parametrize("case", ["pipe", "shell"])
def test_in_3d(write_model: Write, shared_dir: Path, case: str) -> None:
    settings = SETTINGS.format(20000, 0.5)
    rounds, manifest, flow = solve_curved(
        write_model, shared_dir / "out", case, size=0.4, settings=settings
    )
    assert rounds.rate > 0.33
    assert all(0.7 < value < 1.0 for value in rounds.efficiency)
    assert abs(flow) < 0.03
    assert manifest["mesh"]["quality"]["sicn"]["min"] > 0.1


@pytest.mark.parametrize(
    ("case", "cells", "marking", "rate"),
    [("ring", 1500, 0.5, 0.95), ("ring", 2500, 1, 0.95), ("layers", 1200, 0.5, 0.9)],
)
def test_curved_cells_keep_the_order_of_p2(
    write_model: Write, shared_dir: Path, case: str, cells: int, marking: float, rate: float
) -> None:
    """No sliver between the cells and the circles: the estimate has all of the error."""
    settings = SETTINGS.format(cells, marking)
    rounds, manifest, flow = solve_curved(
        write_model, shared_dir / "out", case, 2, settings=settings, order=2
    )
    assert rounds.rate > rate
    assert all(0.9 < value < 1.1 for value in rounds.efficiency)
    assert abs(flow) < 5e-5
    assert manifest["geometry"]["geometric_order"] == 2
    assert manifest["engine"]["adaptive"]["curved_sides"]["cells_held_back"] == 0
    [note] = [n for n in manifest["engine"]["notes"] if "curved sides" in n]
    assert "the cells are curved" in note
    assert "geometric_order" not in note


def test_curved_cells_in_3d(write_model: Write, shared_dir: Path) -> None:
    settings = SETTINGS.format(8000, 0.5)
    rounds, _, flow = solve_curved(
        write_model, shared_dir / "out", "pipe", 2, 0.4, settings, order=2
    )
    assert len(rounds.errors) > 1
    assert all(0.85 < value < 1.05 for value in rounds.efficiency)
    assert abs(flow) < 1e-3


def test_curved_cells_of_a_cad_file(
    write_model: Write, shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sixth of ``pipe``, from a STEP file in millimetres."""
    from mpi4py import MPI

    def write(name: str, text: str) -> Path:
        path = write_model(name, text)
        if MPI.COMM_WORLD.rank == 0:
            import gmsh

            gmsh.initialize()
            try:
                gmsh.option.setNumber("General.Terminal", 0)
                gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
                occ = gmsh.model.occ
                whole, hole = (
                    occ.addCylinder(0, 0, 0, 0, 0, 500, radius, angle=math.pi / 3)
                    for radius in (1000, 300)
                )
                part, _ = occ.cut([(3, whole)], [(3, hole)])
                occ.rotate(part, 0, 0, 0, 0, 0, 1, -math.pi / 6)
                occ.synchronize()
                gmsh.write(str(path.parent / "sector.step"))
            finally:
                gmsh.finalize()
        MPI.COMM_WORLD.barrier()
        return path

    def box(low: str, high: str) -> str:
        return f"{{box: [[{low}, -0.6 m, -0.1 m], [{high}, 0.6 m, 0.6 m]]}}"

    source = (
        f"{{cad: sector.step, boundaries: {{hot: {box('0.2 m', '0.31 m')}, "
        f"cold: {box('0.8 m', '1.1 m')}}}}}"
    )
    monkeypatch.setitem(SOURCES, "pipe", ("3d", "body", source))
    rounds, manifest, flow = solve_curved(
        write, shared_dir / "out", "pipe", 2, 0.4, SETTINGS.format(4000, 0.5), order=2
    )
    assert len(rounds.errors) > 1
    assert all(0.85 < value < 1.05 for value in rounds.efficiency)
    assert 6 * (1 + flow) == pytest.approx(1, abs=2e-3)
    assert manifest["geometry"]["geometric_order"] == 2


def test_curved_cells_of_an_axisymmetric_model(
    write_model: Write, shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The shell between two spheres, by its half section."""
    source = (
        "{primitive: annulus, outer_radius: 1 m, inner_radius: 0.3 m, "
        "sides: {hot: inner, cold: outer}}"
    )
    monkeypatch.setitem(SOURCES, "shell", ("2d_axisymmetric", "body", source))
    rounds, _, flow = solve_curved(
        write_model, shared_dir / "out", "shell", 2, 0.4, SETTINGS.format(1500, 0.5), order=2
    )
    assert rounds.rate > 0.9
    assert all(0.9 < value < 1.1 for value in rounds.efficiency)
    assert abs(flow) < 1e-4


def test_curved_cells_in_a_transient_step(write_model: Write, shared_dir: Path) -> None:
    """The field is linear in time, so all of the error is that of the mesh (ADR 0071)."""
    text = model_text(
        "ring",
        "span: {end: 0.1 s, step: 0.05 s}",
        2,
        0.5,
        "target_energy_error: 1e-6, max_rounds: 1, marking: 1",
    ).replace("mesh: {", "mesh: {geometric_order: 2, ")
    rounds, _ = solve_transient(write_model, shared_dir / "out", "ring", text)
    assert all(0.9 < value < 1.1 for value in rounds.efficiency)
    assert rounds.errors[1] < 0.35 * rounds.errors[0]


def test_flat_sides_give_the_same_with_either_order(write_model: Write, shared_dir: Path) -> None:
    text = """\
schema_version: 1
name: flat
geometry:
  space: 2d
  regions: [body]
  boundaries: [wall]
  source: {primitive: rectangle, size: [1 m, 1 m], sides: {wall: [xmin, xmax, ymin, ymax]}}
mesh: {max_size: 0.5 m, geometric_order: 1, adaptive: {target_energy_error: 0.02}}
materials: {m: {regions: body, properties: {thermal_conductivity: 1 W/(m*K)}}}
physics:
  heat:
    type: heat_transfer
    discretization: {degree: 2}
    boundary_conditions: [{type: temperature, boundaries: wall, temperature: 300 K}]
    sources: [{type: heat_source, power_density: 1 W/m^3}]
studies: {main: {steps: [{type: stationary}]}}
output: {formats: []}
"""
    found = []
    for order in (1, 2):
        chosen = text.replace("geometric_order: 1", f"geometric_order: {order}")
        report = run(write_model(f"flat_{order}", chosen), shared_dir / f"out{order}")
        assert report.ok, report.problems
        engine = report.manifest["engine"]
        assert "curved_sides" not in engine["adaptive"]
        rounds = engine["adaptive"]["rounds"]
        cells = [r["cells"] for r in rounds] + [report.manifest["mesh"]["cells"]]
        found.append((cells, [r["estimated_relative_energy_error"] for r in rounds]))
    assert found[0][0] == found[1][0]
    # With several processes MUMPS gives other last bits now and then.
    assert found[0][1] == pytest.approx(found[1][1], rel=1e-9)
    assert len(found[0][1]) > 1


def test_the_heat_is_conserved_on_curved_cells(write_model: Write, shared_dir: Path) -> None:
    """Insulated walls: what the source gives stays, on the mesh of every round."""
    text = """\
schema_version: 1
name: kept
geometry:
  space: 2d
  regions: [body]
  boundaries: [wall]
  source: {primitive: annulus, outer_radius: 1 m, inner_radius: 0.2 m, sides: {wall: outer}}
mesh:
  max_size: 0.4 m
  geometric_order: 2
  adaptive: {target_energy_error: 0.02}
materials:
  m:
    regions: body
    properties:
      {thermal_conductivity: 1 W/(m*K), density: 1 kg/m^3, heat_capacity: 1 J/(kg*K)}
physics:
  heat:
    type: heat_transfer
    discretization: {degree: 2}
    initial: {temperature: 300 K}
    sources:
      - {type: heat_source, power_density: {expression: "1[W/m^5]*x^2"}}
studies: {main: {steps: [{type: transient, span: {end: 0.1 s, step: 0.02 s}}]}}
output:
  formats: []
  region_integrals:
    stored: {expression: "(temperature - 300[K])*1[J/(m^3*K)]"}
    given: {expression: "0.1[W*s/m^5]*x^2", physics: heat}
"""
    report = run(write_model("kept", text), shared_dir / "out")
    assert report.ok, report.problems
    assert len(report.manifest["engine"]["adaptive"]["rounds"]) > 1
    kept = {q["name"]: q["value"] for q in report.manifest["region_quantities"]}
    assert kept["stored"] == pytest.approx(kept["given"], rel=1e-9)
    assert kept["given"] == pytest.approx(0.1 * math.pi / 4 * (1 - 0.2**4), rel=1e-5)


def test_radiation_between_surfaces_is_still_refused(write_model: Write) -> None:
    text = curved_text("ring", 1, 0.5, "target_energy_error: 0.1", 2)
    text = text.replace(
        "studies:",
        "      - {type: surface_to_surface, boundaries: hot, emissivity: 0.5}\nstudies:",
    )
    report = validate(write_model("radiating", text))
    problems = " ".join(str(p) for p in report.problems)
    assert "mesh.adaptive does not support surface_to_surface" in problems
