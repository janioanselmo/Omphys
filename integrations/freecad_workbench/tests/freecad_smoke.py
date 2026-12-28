"""Smoke test inside a real FreeCAD, without its GUI: build, solve, load the results.

Run it with FreeCAD's command-line program (not with pytest; FreeCAD has its own
Python), from the repository root::

    FreeCADCmd integrations/freecad_workbench/tests/freecad_smoke.py      # Linux
    & "C:\\Program Files\\FreeCAD 26.3\\bin\\freecadcmd.exe" `
        integrations\\freecad_workbench\\tests\\freecad_smoke.py          # Windows

The engine is reached as the add-on reaches it (WSL2 on Windows by default; set
``OMPHYS_SMOKE_MODE=native`` to use ``omphys`` and ``gmsh`` on the ``PATH``, and
``OMPHYS_SMOKE_WSL=<distribution>`` to choose the WSL distribution). With
``OMPHYS_SMOKE_MODE=docker``, ``OMPHYS_SMOKE_DOCKER_IMAGE`` names the engine image; on Linux
and macOS every file of the run must then belong to the current user.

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
- **hyperelastic**: the rollers of **solid** and x = 100 mm moved by 30 mm, with the
  solver's ``MaterialModel`` ``neo_hookean`` and ``StressField`` ``discontinuous``: a
  uniaxial stretch of 1.3, whose lateral stretch and von Mises stress follow from a
  traction-free side (one scalar equation);
- **incompressible**: a rubber (E = 3 MPa, nu = 0.5) stretched by 1.3 the same way, with
  ``MaterialModel`` ``incompressible_neo_hookean``, ``Formulation`` ``mixed`` and
  ``ElementDegree`` 2: the lateral stretch is 1 / sqrt(1.3) and the von Mises stress
  mu (1.3^2 - 1 / 1.3). The displacement grows with its amplitude in a Transient
  analysis; in one stationary step Newton's method does not converge from rest;
- **mixed_elastic**: the same rubber, ``linear_elastic`` and ``mixed``, stretched by 1.05
  in one step: the lateral strain is -nu 0.05 and the von Mises stress E 0.05;
- **saint_venant_kirchhoff**: the steel stretched by 1.3 in one step: the Green strains
  are E_x = (1.3^2 - 1) / 2 and -nu E_x, the axial second Piola-Kirchhoff stress E E_x;
- **ramp**: the bar of **solid** in a Transient analysis, its force growing with an
  amplitude to 40 kN in 2 s, and a pressure on y = 20 mm of 50 MPa times 0, 2 and 1 at 0, 1
  and 2 s: the plane stress state of each instant, the last one shown first;
- **joule**: 1 V across the bar (sigma = 1e6 S/m) and 300 K on the faces y = 0
  and y = 20 mm: q = sigma (V / L)^2 = 1e8 W/m^3, 400 K in the middle (P2);
- **thermal_stress**: the rollers of **solid** plus one on x = 100 mm (the bar
  held in x at both ends), 400 K on the faces y = 20 mm and z = 20 mm and an
  initial (stress-free) temperature of 300 K: thermal expansion makes
  sigma_xx = -E alpha dT = -240 MPa, a von Mises stress of 240 MPa, no axial
  displacement and u_y = (1 + nu) alpha dT y (0.0312 mm at y = 20 mm);
- **current**: a ``ConstraintCurrentDensity`` (mode Normal, 1e7 A/m^2 into the
  body) on x = 0 and 0 V on x = 100 mm: 0 to 1 V, and the current density
  pipeline (``current_density``, J = -sigma grad V) is (1e7, 0, 0) A/m^2;
- **bioheat** (ADR 0039): an *Omphys physics* ``bioheat`` (Pennes, k = 5 W/m/K,
  perfusion 5e-4 1/s, metabolism 700 W/m^3, blood at 37 degC) with the skin at
  34 degC on x = 0: T = T_eq + (T_s - T_eq) cosh(m (L - x)) / cosh(m L), 307.15 K
  to 309.12 K, and the solver's ``ExtraYaml`` adds a probe the summary lists;
- **pde** (ADR 0039): an *Omphys physics* ``pde`` (-c u'' = f, c = 50 W/(m*K),
  f = 1e5 W/m^3) with two *Omphys boundary conditions* (u = 0 K on x = 0, an
  inward flux of 1000 W/m^2 on x = 100 mm): u from 0 to 12 K, P2 exact.

The ``bioheat`` case needs an engine with the ``bio`` module (Omphys 1.0.0 or later).
``OMPHYS_SMOKE_EXECUTABLE`` sets the add-on's ``Executable`` preference (another
``omphys`` in the engine's environment), ``OMPHYS_SMOKE_FOLDER`` the folder that gets the
working folders (the system's temporary folder by default). Run it with
``FREECAD_USER_HOME`` set to a scratch folder to keep your own FreeCAD settings untouched.

Prints ``SMOKE OK`` and exits 0, or prints what failed and exits 1. Pass case
names as arguments to run only some (``heat solid hyperelastic incompressible mixed_elastic
saint_venant_kirchhoff ramp joule thermal_stress current bioheat pde``).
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

from omphys_freecad import objects as omphys_objects  # noqa: E402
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
    if os.environ.get("OMPHYS_SMOKE_EXECUTABLE"):
        parameters.SetString("Executable", os.environ["OMPHYS_SMOKE_EXECUTABLE"])
    if os.environ.get("OMPHYS_SMOKE_DOCKER_IMAGE"):
        parameters.SetString("DockerImage", os.environ["OMPHYS_SMOKE_DOCKER_IMAGE"])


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
    _rollers(document, analysis, box, ROLLERS)
    force = ObjectsFem.makeConstraintForce(document, "ConstraintForce")
    force.References = [(box, "Face2")]
    force.Force = "40000 N"
    analysis.addObject(force)
    return analysis, _finish(document, analysis, box)


def _build_ramp(document: Any) -> tuple[Any, Any]:
    analysis, solver = _build_solid(document)
    force = next(o for o in analysis.Group if o.Name == "ConstraintForce")
    box = force.References[0][0]
    press = ObjectsFem.makeConstraintPressure(document, "Press")
    press.References = [(box, "Face4")]
    press.Pressure = "50 MPa"
    analysis.addObject(press)
    force.AmplitudeValues = ["0, 0", "2, 1"]
    press.AmplitudeValues = ["0, 0", "1, 2", "2, 1"]
    force.EnableAmplitude = press.EnableAmplitude = True
    solver.AnalysisType = "Transient"
    solver.EndTime = "2 s"
    solver.TimeStep = "1 s"
    document.recompute()
    return analysis, solver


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


ROLLERS = {"RollerX": ("Face1", "x"), "RollerY": ("Face3", "y"), "RollerZ": ("Face5", "z")}
"""Symmetry planes x = 0, y = 0, z = 0: the box may stretch and shrink freely."""


def _rollers(document: Any, analysis: Any, box: Any, faces: dict[str, tuple[str, str]]) -> None:
    """Displacement constraints holding each face along one axis, the others free."""
    for name, (face, axis) in faces.items():
        roller = ObjectsFem.makeConstraintDisplacement(document, name)
        roller.References = [(box, face)]
        setattr(roller, f"{axis}Free", False)
        setattr(roller, f"{axis}Displacement", 0.0)
        analysis.addObject(roller)


STRETCH = 1.3
"""Axial stretch of the hyperelastic cases."""

RUBBER_STRETCH = 1.05
"""Axial stretch of the **mixed_elastic** case (small strains)."""

RAMP_STEPS = 10
"""Time steps in which the **incompressible** case applies its stretch."""


def _build_stretched(document: Any, stretch: float, degree: int) -> tuple[Any, Any]:
    box, analysis = _analysis(document)
    _rollers(document, analysis, box, ROLLERS)
    pull = ObjectsFem.makeConstraintDisplacement(document, "Pull")
    pull.References = [(box, "Face2")]
    pull.xFree = False
    pull.xDisplacement = f"{(stretch - 1.0) * 100.0} mm"
    analysis.addObject(pull)
    return analysis, _finish(document, analysis, box, degree)


def _build_hyperelastic(document: Any) -> tuple[Any, Any]:
    analysis, solver = _build_stretched(document, STRETCH, 1)
    solver.MaterialModel = "neo_hookean"
    solver.StressField = "discontinuous"
    return analysis, solver


def _build_saint_venant_kirchhoff(document: Any) -> tuple[Any, Any]:
    analysis, solver = _build_stretched(document, STRETCH, 1)
    solver.MaterialModel = "saint_venant_kirchhoff"
    return analysis, solver


def _build_mixed_elastic(document: Any) -> tuple[Any, Any]:
    return _build_rubber(document, RUBBER_STRETCH)


def _build_incompressible(document: Any) -> tuple[Any, Any]:
    analysis, solver = _build_rubber(document, STRETCH)
    solver.MaterialModel = "incompressible_neo_hookean"
    pull = next(o for o in analysis.Group if o.Name == "Pull")
    pull.EnableAmplitude = True
    pull.AmplitudeValues = ["0, 0", "1, 1"]
    solver.AnalysisType = "Transient"
    solver.EndTime = "1 s"
    solver.TimeStep = f"{1.0 / RAMP_STEPS} s"
    solver.OutputEvery = RAMP_STEPS
    return analysis, solver


def _build_rubber(document: Any, stretch: float) -> tuple[Any, Any]:
    analysis, solver = _build_stretched(document, stretch, 2)
    material = next(o for o in analysis.Group if o.Name == "MaterialSolid")
    card = dict(material.Material)
    card.update({"Name": "Rubber", "YoungsModulus": "3 MPa", "PoissonRatio": "0.5"})
    material.Material = card
    solver.Formulation = "mixed"
    return analysis, solver


def _build_thermal_stress(document: Any) -> tuple[Any, Any]:
    box, analysis = _analysis(document)
    _rollers(document, analysis, box, {**ROLLERS, "EndX": ("Face2", "x")})
    hot = ObjectsFem.makeConstraintTemperature(document, "Hot")
    hot.References = [(box, ("Face4", "Face6"))]
    hot.Temperature = 400.0
    analysis.addObject(hot)
    initial = ObjectsFem.makeConstraintInitialTemperature(document, "StressFree")
    # FreeCAD 1.x calls it initialTemperature; 26.3 InitialTemperature.
    name = "initialTemperature" if hasattr(initial, "initialTemperature") else "InitialTemperature"
    setattr(initial, name, 300.0)
    analysis.addObject(initial)
    return analysis, _finish(document, analysis, box)


def _build_current(document: Any) -> tuple[Any, Any]:
    box, analysis = _analysis(document)
    inlet = ObjectsFem.makeConstraintCurrentDensity(document, "Inlet")
    inlet.References = [(box, "Face1")]
    inlet.Mode = "Normal"
    inlet.NormalCurrentDensity_re = "1e7 A/m^2"
    analysis.addObject(inlet)
    make_potential = getattr(ObjectsFem, "makeConstraintElectrostaticPotential", None)
    if make_potential is None:
        make_potential = ObjectsFem.makeConstraintElectromagnetic
    ground = make_potential(document, "Ground")
    ground.References = [(box, "Face2")]
    ground.Potential = "0 V"
    ground.PotentialEnabled = True
    analysis.addObject(ground)
    return analysis, _finish(document, analysis, box)


TISSUE = {
    "ThermalConductivity": "5 W/m/K",
    "Density": "1090 kg/m^3",
    "SpecificHeat": "3421 J/kg/K",
}
BIO_SKIN = 307.15  # K


def _build_bioheat(document: Any) -> tuple[Any, Any]:
    box, analysis = _analysis(document)
    material = next(o for o in analysis.Group if o.Name == "MaterialSolid")
    card = dict(material.Material)
    card.update(TISSUE)
    material.Material = card
    skin = ObjectsFem.makeConstraintTemperature(document, "Skin")
    skin.References = [(box, "Face1")]
    skin.Temperature = BIO_SKIN
    analysis.addObject(skin)
    tissue = omphys_objects.create_physics(document, "bioheat")
    tissue.BloodDensity = "1050 kg/m^3"
    tissue.BloodHeatCapacity = "3617 J/(kg*K)"
    tissue.ArterialTemperature = "37 degC"
    tissue.BloodPerfusionRate = "5e-4 1/s"
    tissue.MetabolicHeat = "700 W/m^3"
    analysis.addObject(tissue)
    solver = _finish(document, analysis, box, degree=2)
    solver.ExtraYaml = ["probes:", "  deep: {point: [100 mm, 10 mm, 10 mm]}"]
    return analysis, solver


def _build_pde(document: Any) -> tuple[Any, Any]:
    box = document.addObject("Part::Box", "Box")
    box.Length, box.Width, box.Height = 100.0, 20.0, 20.0
    document.recompute()
    analysis = ObjectsFem.makeAnalysis(document, "Analysis")
    equation = omphys_objects.create_physics(document, "pde", "Poisson")
    equation.Unit = "K"
    equation.SourceUnit = "W/m^3"
    equation.Diffusion = "50 W/(m*K)"
    equation.Source = "1e5 W/m^3"
    analysis.addObject(equation)
    left = omphys_objects.create_boundary(document, "Left")
    left.References = [(box, "Face1")]
    left.Value = "0 K"
    analysis.addObject(left)
    right = omphys_objects.create_boundary(document, "Right")
    right.References = [(box, "Face2")]
    right.Kind = "flux"
    right.Value = "1000 W/m^2"
    right.Physics = equation
    analysis.addObject(right)
    return analysis, _finish(document, analysis, box, degree=2)


def _foreign_files(folder: Path) -> list[str]:
    """Files of a run that are not the current user's (a container may run as another one)."""
    if not hasattr(os, "getuid"):  # Windows
        return []
    paths = [folder, *folder.rglob("*")]
    print(f"{len(paths) - 1} files and folders in {folder}")
    return [
        str(path)
        for path in paths
        if path.stat().st_uid != os.getuid() or not os.access(path, os.R_OK | os.W_OK)
    ]


def _solve(name: str, build: Callable[[Any], tuple[Any, Any]]) -> tuple[Any, list[str]]:
    from femsolver import run

    document = FreeCAD.newDocument(f"OmphysSmoke_{name}")
    analysis, solver = build(document)
    folder = tempfile.mkdtemp(
        prefix=f"omphys_smoke_{name}_", dir=os.environ.get("OMPHYS_SMOKE_FOLDER") or None
    )
    machine = run.getMachine(solver, folder)
    machine.reset()
    machine.target = run.RESULTS
    machine.start()
    machine.join()
    print(machine.status)
    if machine.failed:
        return analysis, [f"{name}: the solver machine failed"]
    foreign = _foreign_files(Path(folder))
    return analysis, [f"{name}: not the current user's: {foreign}"] if foreign else []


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


def _check_ramp(analysis: Any) -> list[str]:
    pipeline = next((p for n, p in _pipelines(analysis).items() if n.endswith("main_solid")), None)
    if pipeline is None:
        return ["ramp: no displacement pipeline"]
    frames = pipeline.getEnumerationsOfProperty("Frame")
    print(f"ramp: shows {pipeline.Frame} of {frames}")
    if len(frames) != 3 or pipeline.Frame != frames[-1]:
        return [f"ramp: shows {pipeline.Frame} of {frames}, expected the last of three"]
    problems = []
    for index, pull, push in ((2, 100e6, 50e6), (1, 50e6, 100e6)):  # Pa, along x and -y
        pipeline.Frame = index
        pipeline.recompute()
        x = (pull + 0.3 * push) / 200e9 * 0.1  # m, u_x at x = L
        y = -(push + 0.3 * pull) / 200e9 * 0.02  # m, u_y at y = W
        found_x = _range(pipeline, "displacement", 0)[1]
        found_y = _range(pipeline, "displacement", 1)[0]
        print(f"ramp: at {frames[index]} u_x {found_x:.6g} m (expected {x:.6g}); "
              f"u_y {found_y:.6g} m (expected {y:.6g})")  # fmt: skip
        if abs(found_x - x) > 1e-6 * x or abs(found_y - y) > -1e-6 * y:
            problems.append(f"ramp: at {frames[index]} u {found_x}, {found_y} m, not {x}, {y}")
    return problems


def _check_stretched(name: str, analysis: Any, b: float, von_mises: float) -> list[str]:
    """Compare with the lateral stretch ``b`` and the von Mises stress of the closed form."""
    pipelines = _pipelines(analysis)
    displacement = next((p for n, p in pipelines.items() if n.endswith("main_solid")), None)
    stress = next((p for n, p in pipelines.items() if n.endswith("von_mises_stress")), None)
    if displacement is None or stress is None:
        return [f"{name}: expected displacement and stress pipelines, got {sorted(pipelines)}"]
    lateral = (b - 1.0) * 0.02  # m, u_y at y = W
    uy_low, _ = _range(displacement, "displacement", 1)
    vm_low, vm_high = _range(stress, "von_mises_stress")
    print(f"{name}: u_y down to {uy_low:.6g} m (expected {lateral:.6g}); von Mises "
          f"{vm_low:.6g} to {vm_high:.6g} Pa (expected {von_mises:.6g})")  # fmt: skip
    problems = []
    if abs(uy_low - lateral) > 1e-6 * abs(lateral):
        problems.append(f"{name}: u_y {uy_low} m, expected {lateral} m")
    if max(abs(vm_low - von_mises), abs(vm_high - von_mises)) > 1e-6 * von_mises:
        problems.append(f"{name}: von Mises {vm_low} to {vm_high}, expected {von_mises}")
    return problems


def _check_hyperelastic(analysis: Any) -> list[str]:
    import math

    mu, lam = 200e9 / 2.6, 200e9 * 0.3 / (1.3 * 0.4)
    # Side free of traction: mu (b^2 - 1) + lam ln(STRETCH b^2) = 0, increasing in b.
    below, above = 0.5, 1.0
    for _ in range(60):
        b = (below + above) / 2.0
        if mu * (b**2 - 1.0) + lam * math.log(STRETCH * b**2) > 0.0:
            above = b
        else:
            below = b
    von_mises = mu * (STRETCH**2 - b**2) / (STRETCH * b**2)
    return _check_stretched("hyperelastic", analysis, b, von_mises)


def _check_incompressible(analysis: Any) -> list[str]:
    mu = 3e6 / 3.0  # E / (2 (1 + nu)), nu = 0.5
    von_mises = mu * (STRETCH**2 - 1.0 / STRETCH)
    return _check_stretched("incompressible", analysis, STRETCH**-0.5, von_mises)


def _check_mixed_elastic(analysis: Any) -> list[str]:
    strain = RUBBER_STRETCH - 1.0
    return _check_stretched("mixed_elastic", analysis, 1.0 - 0.5 * strain, 3e6 * strain)


def _check_saint_venant_kirchhoff(analysis: Any) -> list[str]:
    green = (STRETCH**2 - 1.0) / 2.0
    b = (1.0 - 2.0 * 0.3 * green) ** 0.5
    # Cauchy stress F S F^T / J of the axial S = E green.
    von_mises = STRETCH * 200e9 * green / b**2
    return _check_stretched("saint_venant_kirchhoff", analysis, b, von_mises)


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


def _check_thermal_stress(analysis: Any) -> list[str]:
    pipelines = _pipelines(analysis)
    names = sorted(pipelines)
    print(f"thermal_stress: pipelines {names}")
    heat = next((p for n, p in pipelines.items() if n.endswith("main_heat")), None)
    displacement = next((p for n, p in pipelines.items() if n.endswith("main_solid")), None)
    stress = next((p for n, p in pipelines.items() if n.endswith("von_mises_stress")), None)
    note = _note(analysis)
    if heat is None or displacement is None or stress is None or not note:
        return [f"thermal_stress: expected heat, solid and von Mises pipelines, got {names}"]
    sigma = 200e9 * 12e-6 * 100.0  # Pa, |sigma_xx| = E alpha dT
    lateral = 1.3 * 12e-6 * 100.0 * 0.02  # m, u_y at y = W
    t_low, t_high = _range(heat, "temperature")
    ux_low, ux_high = _range(displacement, "displacement", 0)
    uy_low, uy_high = _range(displacement, "displacement", 1)
    vm_low, vm_high = _range(stress, "von_mises_stress")
    print(f"thermal_stress: T {t_low:.6f} to {t_high:.6f} K; u_x {ux_low:.3g} to {ux_high:.3g} m; "
          f"u_y {uy_low:.6g} to {uy_high:.6g} m (expected 0 to {lateral:.6g}); "
          f"von Mises {vm_low:.6g} to {vm_high:.6g} Pa (expected {sigma:.6g})")  # fmt: skip
    problems = []
    if abs(t_low - 400.0) > 1e-6 or abs(t_high - 400.0) > 1e-6:
        problems.append(f"thermal_stress: temperature {t_low} to {t_high} K, expected 400 K")
    if max(abs(ux_low), abs(ux_high)) > 1e-12:
        problems.append(f"thermal_stress: u_x {ux_low} to {ux_high} m, expected 0")
    if abs(uy_low) > 1e-12 or abs(uy_high - lateral) > 1e-12:
        problems.append(f"thermal_stress: u_y {uy_low} to {uy_high} m, expected 0 to {lateral}")
    if abs(vm_high - sigma) > 1e-6 * sigma or vm_low < (1 - 1e-6) * sigma:
        problems.append(f"thermal_stress: von Mises {vm_low} to {vm_high} Pa, expected {sigma}")
    if "reaction_force_x" not in note:
        problems.append("thermal_stress: no reaction force in the run summary")
    return problems


def _check_current(analysis: Any) -> list[str]:
    pipelines = _pipelines(analysis)
    names = sorted(pipelines)
    print(f"current: pipelines {names}")
    electric = next((p for n, p in pipelines.items() if n.endswith("main_electric")), None)
    density = next((p for n, p in pipelines.items() if n.endswith("current_density")), None)
    if electric is None or density is None or "electric.current" not in _note(analysis):
        return [f"current: expected potential and current density pipelines, got {names}"]
    v_low, v_high = _range(electric, "electric_potential")
    jx_low, jx_high = _range(density, "current_density", 0)
    j_low, j_high = _range(density, "current_density")  # magnitude
    print(f"current: potential {v_low:.6g} to {v_high:.6g} V; J_x {jx_low:.6g} to "
          f"{jx_high:.6g} A/m^2; |J| {j_low:.6g} to {j_high:.6g} A/m^2")  # fmt: skip
    problems = []
    if abs(v_low) > 1e-9 or abs(v_high - 1.0) > 1e-9:
        problems.append(f"current: potential {v_low} to {v_high} V, expected 0 to 1 V")
    if abs(jx_low - 1e7) > 10.0 or abs(jx_high - 1e7) > 10.0 or abs(j_high - 1e7) > 10.0:
        problems.append(f"current: J_x {jx_low} to {jx_high} A/m^2, expected 1e7 A/m^2")
    return problems


def _check_bioheat(analysis: Any) -> list[str]:
    import math

    pipelines = _pipelines(analysis)
    heat = next((p for n, p in pipelines.items() if n.endswith("main_bioheat")), None)
    note = _note(analysis)
    if heat is None or not note:
        return [f"bioheat: expected a main_bioheat pipeline and a note, got {sorted(pipelines)}"]
    h_v = 5e-4 * 1050.0 * 3617.0
    m = math.sqrt(h_v / 5.0)
    t_eq = 310.15 + 700.0 / h_v
    deep = t_eq + (BIO_SKIN - t_eq) / math.cosh(m * 0.1)
    low, high = _range(heat, "temperature")
    print(f"bioheat: temperature {low:.6f} to {high:.6f} K (expected {BIO_SKIN} to {deep:.6f})")
    problems = []
    if abs(low - BIO_SKIN) > 1e-6 or abs(high - deep) > 2e-3:
        problems.append(f"bioheat: temperature {low} to {high} K, expected {BIO_SKIN} to {deep}")
    if "bioheat.temperature at deep" not in note:
        problems.append("bioheat: the ExtraYaml probe is not in the run summary")
    return problems


def _check_pde(analysis: Any) -> list[str]:
    pipelines = _pipelines(analysis)
    field = next((p for n, p in pipelines.items() if n.endswith("main_Poisson")), None)
    if field is None or not _note(analysis):
        return [f"pde: expected a main_Poisson pipeline and a note, got {sorted(pipelines)}"]
    low, high = _range(field, "u")
    print(f"pde: u {low:.9g} to {high:.9g} K (expected 0 to 12)")
    if abs(low) > 1e-6 or abs(high - 12.0) > 1e-6:
        return [f"pde: u {low} to {high} K, expected 0 to 12 K"]
    return []


CASES: dict[str, tuple[Callable[[Any], tuple[Any, Any]], Callable[[Any], list[str]]]] = {
    "heat": (_build_heat, _check_heat),
    "solid": (_build_solid, _check_solid),
    "hyperelastic": (_build_hyperelastic, _check_hyperelastic),
    "incompressible": (_build_incompressible, _check_incompressible),
    "mixed_elastic": (_build_mixed_elastic, _check_mixed_elastic),
    "saint_venant_kirchhoff": (_build_saint_venant_kirchhoff, _check_saint_venant_kirchhoff),
    "ramp": (_build_ramp, _check_ramp),
    "joule": (_build_joule, _check_joule),
    "thermal_stress": (_build_thermal_stress, _check_thermal_stress),
    "current": (_build_current, _check_current),
    "bioheat": (_build_bioheat, _check_bioheat),
    "pde": (_build_pde, _check_pde),
}


def _arguments() -> list[str]:
    """Return the arguments after this file's own.

    FreeCAD leaves the path in ``sys.argv`` as it was typed, while ``__file__`` is absolute
    (with mixed separators on Windows): only the file names compare equal.
    """
    names = [Path(argument).name for argument in sys.argv]
    here = Path(__file__).name
    return sys.argv[names.index(here) + 1 :] if here in names else []


def main(names: list[str]) -> int:
    import vtkmodules.vtkCommonDataModel  # noqa: F401 - lets FreeCAD hand out VTK data

    unknown = [name for name in names if name not in CASES]
    if unknown:
        print(f"SMOKE FAILED: unknown cases {unknown}; choose from {list(CASES)}")
        return 1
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
    _code = main(_arguments())
    sys.stdout.flush()
    sys.exit(_code)
