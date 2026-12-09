"""Smoke test inside a real FreeCAD, without its GUI: build, solve, load the results.

Run it with FreeCAD's command-line program (not with pytest; FreeCAD has its own
Python), from the repository root::

    FreeCADCmd integrations/freecad_workbench/tests/freecad_smoke.py      # Linux
    & "C:\\Program Files\\FreeCAD 26.3\\bin\\freecadcmd.exe" `
        integrations\\freecad_workbench\\tests\\freecad_smoke.py          # Windows

The engine is reached as the add-on reaches it (WSL2 on Windows by default; set
``OMPHYS_SMOKE_MODE=native`` to use ``omphys`` and ``gmsh`` on the ``PATH``, and
``OMPHYS_SMOKE_WSL=<distribution>`` to choose the WSL distribution).

It makes a 100 x 20 x 20 mm Part box, a FEM analysis with a solid material
(k = 50 W/m/K), 400 K on the face at x = 0, 5000 W/m^2 into the face at
x = 100 mm, a Gmsh mesh object and the Omphys solver, and runs FEM's solver
machine (Check, Prepare, Solve, Results) as the task panel does. It then reads
the result pipeline back: the temperature must be the 1D closed form
(400 K + 5000 * 0.1 / 50 = 410 K at x = 100 mm: hotter where heat enters) and the
pipeline must lie on the box (0 to 100 mm). Prints ``SMOKE OK`` and exits 0,
or prints what failed and exits 1.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from typing import Any

ADDON = Path(__file__).resolve().parents[1]
if str(ADDON) not in sys.path:
    sys.path.insert(0, str(ADDON))

import FreeCAD  # noqa: E402
import ObjectsFem  # noqa: E402

from omphys_freecad import solver as omphys_solver  # noqa: E402
from omphys_freecad.runner import PARAMETER_GROUP  # noqa: E402


def _configure() -> None:
    parameters = FreeCAD.ParamGet(PARAMETER_GROUP)
    if os.environ.get("OMPHYS_SMOKE_MODE"):
        parameters.SetString("Mode", os.environ["OMPHYS_SMOKE_MODE"])
    if os.environ.get("OMPHYS_SMOKE_WSL"):
        parameters.SetString("WslDistribution", os.environ["OMPHYS_SMOKE_WSL"])


def _build(document: Any) -> tuple[Any, Any]:
    box = document.addObject("Part::Box", "Box")
    box.Length, box.Width, box.Height = 100.0, 20.0, 20.0
    document.recompute()

    analysis = ObjectsFem.makeAnalysis(document, "Analysis")
    material = ObjectsFem.makeMaterialSolid(document, "MaterialSolid")
    card = dict(material.Material)
    card.update(
        Name="Steel",
        ThermalConductivity="50 W/m/K",
        Density="7800 kg/m^3",
        SpecificHeat="500 J/kg/K",
    )
    material.Material = card
    analysis.addObject(material)

    hot = ObjectsFem.makeConstraintTemperature(document, "ConstraintTemperature")
    hot.References = [(box, "Face1")]
    hot.Temperature = 400.0
    analysis.addObject(hot)

    flux = ObjectsFem.makeConstraintHeatflux(document, "ConstraintHeatflux")
    flux.References = [(box, "Face2")]
    if hasattr(flux, "DistributedHeatFlux"):  # FreeCAD 26.3
        flux.ConstraintType = "Flux"
        flux.DistributedHeatFlux = "5000 W/m^2"
    else:  # FreeCAD 1.x
        flux.ConstraintType = "DFlux"
        flux.DFlux = "5000 W/m^2"
    analysis.addObject(flux)

    mesh = ObjectsFem.makeMeshGmsh(document, "FEMMeshGmsh")
    mesh.Shape = box
    mesh.CharacteristicLengthMax = "10 mm"
    analysis.addObject(mesh)

    solver = omphys_solver.create(document)
    analysis.addObject(solver)
    document.recompute()
    return analysis, solver


def main() -> int:
    import vtkmodules.vtkCommonDataModel  # noqa: F401 - lets FreeCAD hand out VTK data
    from femsolver import run

    _configure()
    document = FreeCAD.newDocument("OmphysSmoke")
    analysis, solver = _build(document)
    folder = tempfile.mkdtemp(prefix="omphys_smoke_")
    machine = run.getMachine(solver, folder)
    machine.reset()
    machine.target = run.RESULTS
    machine.start()
    machine.join()
    print(machine.status)
    if machine.failed:
        print("SMOKE FAILED: the solver machine failed")
        return 1

    pipelines = [obj for obj in analysis.Group if obj.isDerivedFrom("Fem::FemPostPipeline")]
    notes = [obj for obj in analysis.Group if obj.isDerivedFrom("App::TextDocument")]
    if len(pipelines) != 1 or len(notes) != 1:
        print(f"SMOKE FAILED: {len(pipelines)} pipelines and {len(notes)} text documents")
        return 1
    data = pipelines[0].getDataSet()
    bounds = data.GetBounds()
    low, high = data.GetPointData().GetArray("temperature").GetRange()
    print(f"bounds (mm): {bounds}; temperature: {low:.6f} to {high:.6f} K")
    problems = []
    if abs(bounds[1] - 100.0) > 1e-6 or abs(bounds[0]) > 1e-6:
        problems.append(f"the pipeline is not on the box in mm: x from {bounds[0]} to {bounds[1]}")
    if abs(low - 400.0) > 1e-6 or abs(high - 410.0) > 1e-6:
        problems.append(f"temperature {low} to {high} K, expected 400 to 410 K")
    for problem in problems:
        print("SMOKE FAILED:", problem)
    if problems:
        return 1
    print(notes[0].Text)
    print("SMOKE OK")
    return 0


# FreeCADCmd runs the file under its own module name, so no ``if __name__`` guard; it may
# exit without flushing standard output.
_code = main()
sys.stdout.flush()
sys.exit(_code)
