"""``omphys sweep`` on heat models with closed-form solutions (ADR 0031); also ``mpirun -n 2``.

1. A 1D wall swept over its conductivity and its thickness (a product of two
   values each): at every point the cooled face's temperature and the heat
   flux match the series resistance L/k + 1/h. The thickness also sets the
   mesh size (``$(L/8)``) and the probe's position (``$L``); the hot face's
   temperature is an expression with parameters.
2. A 2D plate whose width is swept: each point is meshed again, and the heat
   flow through the hot side grows with the width (k ΔT W / L per metre of depth).
3. A slab read from a STEP file, solved again when the file changes and its name does not.

Meshes are tiny (P1 is nodally exact for these linear solutions).
"""

from __future__ import annotations

import csv
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import sweep

pytestmark = pytest.mark.integration

T_HOT, T_AIR, H = 473.15, 293.15, 50.0  # K, K, W/(m^2*K)

WALL = """\
schema_version: 1
name: wall_sweep
parameters:
  k: 14.9 W/(m*K)
  L: 10 cm
  T_hot: 200 degC
  G: 1 K/m
sweep:
  parameters:
    k: [10 W/(m*K), 40 W/(m*K)]
    L: {start: 5 cm, stop: 20 cm, num: 2}
  results: ["probe.*", "boundary.*"]
geometry:
  space: 1d
  regions: [wall]
  boundaries: [hot_face, cooled_face]
  source: {primitive: interval, size: [$L], sides: {hot_face: xmin, cooled_face: xmax}}
mesh: {max_size: $(L/8)}
materials:
  steel: {regions: wall, properties: {thermal_conductivity: $k}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      # G*x vanishes on the hot face (x = 0): the expression reads two parameters.
      - {type: temperature, boundaries: hot_face, temperature: {expression: "T_hot + G*x"}}
      - type: convection
        boundaries: cooled_face
        heat_transfer_coefficient: 50 W/(m^2*K)
        external_temperature: 20 degC
studies:
  steady: {steps: [{type: stationary}]}
probes:
  cooled: {point: [$L]}
"""

PLATE = """\
schema_version: 1
name: plate_sweep
parameters:
  W: 2 cm
sweep:
  parameters:
    W: [2 cm, 4 cm]
  results: ["boundary.heat.heat_flow.hot", "mesh.cells"]
geometry:
  space: 2d
  regions: [plate]
  boundaries: [hot, cold]
  source: {primitive: rectangle, size: [5 cm, $W], sides: {hot: xmin, cold: xmax}}
mesh: {max_size: 1 cm}
materials:
  copper: {regions: plate, properties: {thermal_conductivity: 400 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: 100 degC}
      - {type: temperature, boundaries: cold, temperature: 0 degC}
studies:
  steady: {steps: [{type: stationary}]}
"""


SLAB = """\
schema_version: 1
name: slab_sweep
parameters:
  k: 1 W/(m*K)
sweep:
  parameters:
    k: [1 W/(m*K), 2 W/(m*K)]
  results: ["boundary.heat.heat_flow.hot"]
geometry:
  space: 3d
  regions: [slab]
  boundaries: [hot, cold]
  source:
    cad: slab.step
    boundaries: {hot: {plane: {x: 0 m}}, cold: {plane: {x: 10 mm}}}
mesh: {max_size: 5 mm}
materials:
  m: {regions: slab, properties: {thermal_conductivity: $k}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: 100 degC}
      - {type: temperature, boundaries: cold, temperature: 0 degC}
studies:
  steady: {steps: [{type: stationary}]}
"""


def test_wall_swept_over_conductivity_and_thickness(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    path = write_model("wall_sweep", WALL)
    out = shared_dir / "wall"
    report = sweep(path, out)
    assert report.ok, report.problems
    assert len(report.points) == 4
    for point in report.summary["points"]:
        k = point["parameters"]["k"]["value"]
        length = point["parameters"]["L"]["value"]
        flux = (T_HOT - T_AIR) / (length / k + 1 / H)
        results = point["results"]
        assert results["probe.cooled.heat.temperature"]["value"] == pytest.approx(
            T_AIR + flux / H, rel=1e-10
        )
        assert results["boundary.heat.heat_flow.cooled_face"]["value"] == pytest.approx(
            flux, rel=1e-9
        )
        assert results["boundary.heat.heat_flow.hot_face"]["value"] == pytest.approx(
            -flux, rel=1e-9
        )
        manifest = json.loads((out / point["folder"] / "manifest.json").read_text("utf-8"))
        assert manifest["parameters"]["L"]["value"] == length
        assert manifest["mesh"]["cells"] == 8  # max_size L/8
    with (out / "sweep.csv").open(encoding="utf-8") as stream:
        rows = list(csv.reader(stream))
    assert len(rows) == 5
    assert rows[0][:5] == ["point", "folder", "status", "k [W/(m*K)]", "L [m]"]

    again = sweep(path, out)  # every point finished: nothing is solved
    assert [p.status for p in again.points] == ["skipped"] * 4


def test_plate_width_is_remeshed_at_each_point(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    path = write_model("plate_sweep", PLATE)
    report = sweep(path, shared_dir / "plate")
    assert report.ok, report.problems
    flows, cells = [], []
    for point in report.summary["points"]:
        width = point["parameters"]["W"]["value"]
        flow = point["results"]["boundary.heat.heat_flow.hot"]["value"]
        assert flow == pytest.approx(-400.0 * 100.0 * width / 0.05, rel=1e-9)
        flows.append(flow)
        cells.append(point["results"]["mesh.cells"]["value"])
    assert flows[1] == pytest.approx(2 * flows[0], rel=1e-9)
    assert cells[1] > cells[0]


@pytest.mark.parametrize("jobs", [1, 2])
def test_a_changed_cad_file_is_solved_again(
    write_model: Callable[[str, str], Path],
    step_file: Callable[..., Path],
    shared_dir: Path,
    jobs: int,
) -> None:
    from mpi4py import MPI

    if jobs > 1 and MPI.COMM_WORLD.size > 1:
        pytest.skip("--jobs is not for mpirun")
    path = write_model("slab_sweep", SLAB)

    def flows(width: float) -> None:
        step_file("slab", [("slab", (0, 0, 0), (10, width, 10))])
        report = sweep(path, shared_dir / "slab", jobs=jobs)
        assert report.ok, [o.problems for o in report.points]
        assert [p.status for p in report.points] == ["done"] * 2
        for point in report.summary["points"]:
            k = point["parameters"]["k"]["value"]
            flow = point["results"]["boundary.heat.heat_flow.hot"]["value"]
            assert flow == pytest.approx(-k * 100 * width * 1e-3, rel=1e-6)
        notes = report.summary.get("notes", [])
        changed = "point(s) 0, 1 solved again: the geometry file slab.step has changed"
        assert notes == ([changed] if width > 10 else [])

    flows(10)
    again = sweep(path, shared_dir / "slab", jobs=jobs)
    assert [p.status for p in again.points] == ["skipped"] * 2
    flows(20)
