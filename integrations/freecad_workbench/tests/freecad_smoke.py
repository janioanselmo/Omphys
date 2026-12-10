"""Smoke test inside a real FreeCAD, without its GUI: build, solve, load the results.

Run it with FreeCAD's command-line program (not with pytest; FreeCAD has its own
Python), from the repository root::

    FreeCADCmd integrations/freecad_workbench/tests/freecad_smoke.py      # Linux
    & "C:\\Program Files\\FreeCAD 26.3\\bin\\freecadcmd.exe" `
        integrations\\freecad_workbench\\tests\\freecad_smoke.py          # Windows

The engine is reached as the add-on reaches it (WSL2 on Windows by default; set
``OMPHYS_SMOKE_MODE=native`` to use ``omphys`` and ``gmsh`` on the ``PATH``, and
``OMPHYS_SMOKE_WSL=<distribution>`` to choose the WSL distribution).

Each case makes a 100 x 20 x 20 mm Part box, a FEM analysis with a solid
material, FEM constraints, a Gmsh mesh object and the Omphys solver, and runs
FEM's solver machine (Check, Prepare, Solve, Results) as the task panel does,
then reads the result pipelines back:

- **heat**: 400 K on the face at x = 0 and 5000 W/m^2 into the face at
  x = 100 mm (k = 50 W/m/K): 400 to 410 K (hotter where heat enters), and the
  pipeline lies on the box (0 to 100 mm);
- **solid**: rollers on the faces x = 0, y = 0, z = 0 and a 40 kN force on the
  face x = 100 mm, along its ``DirectionVector`` (the outward normal by default):
  uniaxial stress F / A = 100 MPa, so u_x = 0.05 mm at the end (E = 200 GPa) and
  a von Mises stress of 100 MPa;
- **joule**: 1 V across the bar (sigma = 1e6 S/m) and 300 K on the faces y = 0
  and y = 20 mm: q = sigma (V / L)^2 = 1e8 W/m^3, 400 K in the middle (P2).

Prints ``SMOKE OK`` and exits 0, or prints what failed and exits 1. Pass case
names as arguments to run only some (``heat solid joule``).
"""

from __future__ import annotations

import os
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

ADDON = Path(__file__).resolve().parents[1]
if str(ADDON) not in sys.path:
    sys.path.insert(0, str(ADDON))

import FreeCAD  # noqa: E402
import ObjectsFem  # noqa: E402

from omphys_freecad import solver as omphys_solver  # noqa: E402
from omphys_freecad.runner import PARAMETER_GROUP  # noqa: E402

STEEL = {
    "Name": "Steel",
    "ThermalConductivity": "50 W/m/K",
    "Density": "7800 kg/m^3",
    "SpecificHeat": "500 J/kg/K",
    "YoungsModulus": "200000 MPa",
    "PoissonRatio": "0.3",
    "ThermalExpansionCoefficient": "0.000012 m/m/K",
    "ElectricalConductivity": "1e6 S/m",
}


def _configure() -> None:
    parameters = FreeCAD.ParamGet(PARAMETER_GROUP)
    if os.environ.get("OMPHYS_SMOKE_MODE"):
        parameters.SetString("Mode", os.environ["OMPHYS_SMOKE_MODE"])
    if os.environ.get("OMPHYS_SMOKE_WSL"):
        parameters.SetString("WslDistribution", os.environ["OMPHYS_SMOKE_WSL"])


def _analysis(document: Any) -> tuple[Any, Any]:
    """A box, an analysis with a steel material; return (box, analysis)."""
    box = document.addObject("Part::Box", "Box")
    box.Length, box.Width, box.Height = 100.0, 20.0, 20.0
    document.recompute()
    analysis = ObjectsFem.makeAnalysis(document, "Analysis")
    material = ObjectsFem.makeMaterialSolid(document, "MaterialSolid")
    card = dict(material.Material)
    card.update(STEEL)
    material.Material = card
    analysis.addObject(material)
    return box, analysis


def _finish(document: Any, analysis: Any, box: Any, degree: int = 1) -> Any:
    mesh = ObjectsFem.makeMeshGmsh(document, "FEMMeshGmsh")
    mesh.Shape = box
    mesh.CharacteristicLengthMax = "10 mm"
    analysis.addObject(mesh)
    solver = omphys_solver.create(document)
    solver.ElementDegree = str(degree)
    analysis.addObject(solver)
    document.recompute()
    return solver


def _build_heat(document: Any) -> tuple[Any, Any]:
    box, analysis = _analysis(document)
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
    return analysis, _finish(document, analysis, box)


def _build_solid(document: Any) -> tuple[Any, Any]:
    box, analysis = _analysis(document)
    for face, axis in (("Face1", "x"), ("Face3", "y"), ("Face5", "z")):
        roller = ObjectsFem.makeConstraintDisplacement(document, f"Roller{axis.upper()}")
        roller.References = [(box, face)]
        setattr(roller, f"{axis}Free", False)
        setattr(roller, f"{axis}Displacement", 0.0)
        analysis.addObject(roller)
    force = ObjectsFem.makeConstraintForce(document, "ConstraintForce")
    force.References = [(box, "Face2")]
    force.Force = "40000 N"
    analysis.addObject(force)
    return analysis, _finish(document, analysis, box)


def _build_joule(document: Any) -> tuple[Any, Any]:
    box, analysis = _analysis(document)
    # FreeCAD 1.x; 26.3 calls it makeConstraintElectromagnetic.
    make_potential = getattr(ObjectsFem, "makeConstraintElectrostaticPotential", None)
    if make_potential is None:
        make_potential = ObjectsFem.makeConstraintElectromagnetic
    for face, volt in (("Face1", "1 V"), ("Face2", "0 V")):
        potential = make_potential(document, f"Potential{face}")
        potential.References = [(box, face)]
        potential.Potential = volt
        potential.PotentialEnabled = True
        analysis.addObject(potential)
    cooled = ObjectsFem.makeConstraintTemperature(document, "Cooled")
    cooled.References = [(box, ("Face3", "Face4"))]
    cooled.Temperature = 300.0
    analysis.addObject(cooled)
    return analysis, _finish(document, analysis, box, degree=2)


def _solve(name: str, build: Callable[[Any], tuple[Any, Any]]) -> tuple[Any, list[str]]:
    from femsolver import run

    document = FreeCAD.newDocument(f"OmphysSmoke_{name}")
    analysis, solver = build(document)
    folder = tempfile.mkdtemp(prefix=f"omphys_smoke_{name}_")
    machine = run.getMachine(solver, folder)
    machine.reset()
    machine.target = run.RESULTS
    machine.start()
    machine.join()
    print(machine.status)
    if machine.failed:
        return analysis, [f"{name}: the solver machine failed"]
    return analysis, []


def _pipelines(analysis: Any) -> dict[str, Any]:
    return {obj.Name: obj for obj in analysis.Group if obj.isDerivedFrom("Fem::FemPostPipeline")}


def _note(analysis: Any) -> str:
    notes = [obj for obj in analysis.Group if obj.isDerivedFrom("App::TextDocument")]
    return str(notes[0].Text) if len(notes) == 1 else ""


def _range(pipeline: Any, field: str, component: int = -1) -> tuple[float, float]:
    low, high = pipeline.getDataSet().GetPointData().GetArray(field).GetRange(component)
    return float(low), float(high)


def _check_heat(analysis: Any) -> list[str]:
    pipelines = _pipelines(analysis)
    if len(pipelines) != 1 or not _note(analysis):
        return [f"heat: {len(pipelines)} pipelines and no single text document"]
    (pipeline,) = pipelines.values()
    bounds = pipeline.getDataSet().GetBounds()
    low, high = _range(pipeline, "temperature")
    print(f"heat: bounds (mm) {bounds}; temperature {low:.6f} to {high:.6f} K")
    problems = []
    if abs(bounds[1] - 100.0) > 1e-6 or abs(bounds[0]) > 1e-6:
        problems.append(
            f"heat: the pipeline is not on the box in mm: x {bounds[0]} to {bounds[1]}"
        )
    if abs(low - 400.0) > 1e-6 or abs(high - 410.0) > 1e-6:
        problems.append(f"heat: temperature {low} to {high} K, expected 400 to 410 K")
    return problems


def _check_solid(analysis: Any) -> list[str]:
    force = next(obj for obj in analysis.Group if obj.Name == "ConstraintForce")
    direction = force.DirectionVector
    print(f"solid: force DirectionVector {direction}")
    pipelines = _pipelines(analysis)
    names = sorted(pipelines)
    print(f"solid: pipelines {names}")
    displacement = next((p for n, p in pipelines.items() if n.endswith("main_solid")), None)
    stress = next((p for n, p in pipelines.items() if n.endswith("von_mises_stress")), None)
    if displacement is None or stress is None or not _note(analysis):
        return [f"solid: expected displacement and von Mises pipelines and a note, got {names}"]
    stress_x = 40000.0 / 400e-6 * direction.x  # Pa, along x
    expected = stress_x / 200e9 * 0.1  # m, at x = L
    low, high = _range(displacement, "displacement", 0)
    vm_low, vm_high = _range(stress, "von_mises_stress")
    print(f"solid: u_x {low:.6g} to {high:.6g} m (expected 0 to {expected:.6g}); "
          f"von Mises {vm_low:.6g} to {vm_high:.6g} Pa")  # fmt: skip
    problems = []
    if abs(max(abs(low), abs(high)) - abs(expected)) > 1e-9:
        problems.append(f"solid: u_x {low} to {high} m, expected 0 to {expected} m")
    if abs(vm_high - abs(stress_x)) > 1e-3 * abs(stress_x) or vm_low < 0.999 * abs(stress_x):
        problems.append(f"solid: von Mises {vm_low} to {vm_high} Pa, expected {abs(stress_x)}")
    if "reaction_force_x" not in _note(analysis):
        problems.append("solid: no reaction force in the run summary")
    return problems


def _check_joule(analysis: Any) -> list[str]:
    pipelines = _pipelines(analysis)
    heat = next((p for n, p in pipelines.items() if n.endswith("main_heat")), None)
    electric = next((p for n, p in pipelines.items() if n.endswith("main_electric")), None)
    if heat is None or electric is None:
        return [f"joule: expected heat and electric pipelines, got {sorted(pipelines)}"]
    low, high = _range(heat, "temperature")
    v_low, v_high = _range(electric, "electric_potential")
    print(f"joule: temperature {low:.6f} to {high:.6f} K; potential {v_low:.6g} to {v_high:.6g} V")
    problems = []
    if abs(low - 300.0) > 1e-6 or abs(high - 400.0) > 1e-3:
        problems.append(f"joule: temperature {low} to {high} K, expected 300 to 400 K")
    if abs(v_low) > 1e-9 or abs(v_high - 1.0) > 1e-9:
        problems.append(f"joule: potential {v_low} to {v_high} V, expected 0 to 1 V")
    if "electric.current" not in _note(analysis):
        problems.append("joule: no current in the run summary")
    return problems


CASES: dict[str, tuple[Callable[[Any], tuple[Any, Any]], Callable[[Any], list[str]]]] = {
    "heat": (_build_heat, _check_heat),
    "solid": (_build_solid, _check_solid),
    "joule": (_build_joule, _check_joule),
}


def main(names: list[str]) -> int:
    import vtkmodules.vtkCommonDataModel  # noqa: F401 - lets FreeCAD hand out VTK data

    _configure()
    problems: list[str] = []
    for name in names or list(CASES):
        build, check = CASES[name]
        analysis, failed = _solve(name, build)
        problems += failed or check(analysis)
        print(_note(analysis))
    for problem in problems:
        print("SMOKE FAILED:", problem)
    if problems:
        return 1
    print("SMOKE OK")
    return 0


# FreeCADCmd runs the file under its own module name, so no ``if __name__`` guard; it may
# exit without flushing standard output. Its own arguments come before the file name.
# ``freecad_gui_smoke.py`` imports this file for its cases: then nothing runs here.
if not any(Path(argument).name == "freecad_gui_smoke.py" for argument in sys.argv):
    _arguments = sys.argv[sys.argv.index(__file__) + 1 :] if __file__ in sys.argv else []
    _code = main([argument for argument in _arguments if argument in CASES])
    sys.stdout.flush()
    sys.exit(_code)
