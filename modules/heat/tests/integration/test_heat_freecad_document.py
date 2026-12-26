"""Conduction in the solids of a FreeCAD document is that in the same solids from STEP (ADR 0067).

A plate with a hole and a foam on it, heated on one side of the plate and cooled on the other
end of the foam, with a contact resistance between them. The faces are those of the binders of
the document; in the STEP file, written by FreeCAD too, they are selected by box. Also under
``mpirun -n 2``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

DATA = Path(__file__).parents[4] / "core" / "tests" / "data" / "freecad"

MODEL = """\
schema_version: 1
name: stack
geometry:
  space: 3d
  regions: [plate, foam]
  boundaries: [heated, cooled]
  interfaces: {{contact: {{between: [plate, foam]}}}}
  source: {source}
mesh: {{max_size: 2 mm}}
materials:
  steel: {{regions: plate, properties: {{thermal_conductivity: 16 W/(m*K)}}}}
  foam: {{regions: foam, properties: {{thermal_conductivity: 2 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: heated, temperature: 400 K}}
      - {{type: temperature, boundaries: cooled, temperature: 300 K}}
      - {{type: thermal_contact, boundaries: contact, contact_resistance: 1e-3 m^2*K/W}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

FREECAD = {
    "freecad": str(DATA / "part.FCStd"),
    "regions": {"plate": "Plate", "foam": "Foam"},
    "boundaries": {"heated": "Heated", "cooled": "Cooled"},
    "interfaces": {"contact": "Contact"},
}
STEP = {
    "cad": "stack.step",
    "regions": {
        "plate": {"box": [["0 mm", "0 mm", "0 mm"], ["40 mm", "20 mm", "10 mm"]]},
        "foam": {"box": [["0 mm", "0 mm", "10 mm"], ["40 mm", "20 mm", "15 mm"]]},
    },
    "boundaries": {
        "heated": {"box": [["0 mm", "0 mm", "0 mm"], ["0 mm", "20 mm", "10 mm"]]},
        "cooled": {"box": [["40 mm", "0 mm", "10 mm"], ["40 mm", "20 mm", "15 mm"]]},
    },
}


def _write_stack(path: Path) -> None:
    """Write the STEP file without the third solid, which this model does not have."""
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")  # an earlier test may leave M
        occ = gmsh.model.occ
        solids = occ.importShapes(str(DATA / "part.step"), highestDimOnly=True)
        occ.synchronize()
        far = [s for s in solids if gmsh.model.getBoundingBox(*s)[0] > 50]
        assert len(far) == 1
        occ.remove(far, recursive=True)
        occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def test_the_solution_is_that_of_the_step_file(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    comm.bcast(_write_stack(shared_dir / "stack.step") if comm.rank == 0 else None, root=0)
    values: dict[str, list[float]] = {}
    for name, source in (("freecad", FREECAD), ("step", STEP)):
        model = write_model(name, MODEL.format(source=json.dumps(source)))
        report = run(model, shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        flows = [q.value for q in report.result.boundary_quantities]
        geometry = report.manifest["geometry"]
        sizes = [
            geometry["regions"]["plate"]["volume_m3"],
            geometry["interfaces"]["contact"]["area_m2"],
        ]
        values[name] = [*sizes, *flows]
        assert len(flows) > 1
        if name == "freecad":
            assert geometry["format"] == "freecad"
            assert len(geometry["sha256"]) == 64
            assert geometry["interfaces"]["contact"]["selector"] == "Contact"
    # The faces come in another order, so the two meshes are not the same one.
    assert values["freecad"] == pytest.approx(values["step"], rel=5e-3)
