"""One analytic case per thermal constraint, through the add-on and a real Omphys run.

Each case builds a FEM analysis with fake FreeCAD objects (``conftest.py``) on a
100 x 20 x 20 mm box whose end faces carry the constraints and whose sides are
insulated, so the temperature is one-dimensional along x. The add-on's own
tasks then do what FreeCAD's solver panel does: **Prepare** (``model.yaml``,
``shape.brep``, ``mesh.geo``, the engine's Gmsh, ``omphys validate``),
**Solve** (``omphys run``) and **Results** (the VTK files copied to mm and the
manifest). The temperature read back from those files is compared with the
closed form at every mesh node, which checks the translation of each
constraint, its unit and **the sign of the heat flux** (ADR 0021,
"Consequences").

Where Omphys runs:

- ``omphys`` and ``gmsh`` on the ``PATH`` (the FEM CI job, a conda environment):
  natively;
- ``OMPHYS_TEST_WSL=<distribution>`` (Windows): through WSL2, as the add-on runs
  by default on Windows, e.g.
  ``$env:OMPHYS_TEST_WSL="Ubuntu-26.04"; uv run pytest -m integration
  integrations/freecad_workbench/tests/test_analytic_cases.py``.

Skipped under ``mpirun``: each case starts its own engine process.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from omphys_freecad import tasks
from omphys_freecad._runner.process import run_process
from omphys_freecad.results import (
    field_name,
    pieces,
    read_collection,
    read_manifest,
    read_point_vectors,
)
from omphys_freecad.runner import RunnerConfig, gmsh_command

pytestmark = pytest.mark.integration

LENGTH = 0.1
"""Length of the box along x, in m (100 mm)."""

AREA = 0.02 * 0.02
"""Cross-section of the box, in m^2."""

CONDUCTIVITY = 50.0
"""Thermal conductivity, in W/(m*K)."""

SIGMA = 5.670374419e-8
"""Stefan-Boltzmann constant, in W/(m^2*K^4)."""

BOX_GEO = """SetFactory("OpenCASCADE");
Box(1) = {0, 0, 0, 100, 20, 20};
Save "box.brep";
"""
# Gmsh numbers the faces of an OpenCASCADE box as FreeCAD's Part box does:
# Face1 x = 0, Face2 x = L, Face3 y = 0, Face4 y = W, Face5 z = 0, Face6 z = H.


def _engine() -> RunnerConfig | None:
    distribution = os.environ.get("OMPHYS_TEST_WSL", "").strip()
    if distribution:
        return RunnerConfig(mode="wsl", wsl_distribution=distribution)
    if shutil.which("omphys") and shutil.which("gmsh"):
        return RunnerConfig(mode="native")
    return None


def _under_mpi() -> bool:
    sizes = (os.environ.get(name, "1") for name in ("PMI_SIZE", "OMPI_COMM_WORLD_SIZE"))
    return any(size.isdigit() and int(size) > 1 for size in sizes)


@pytest.fixture(scope="module")
def engine() -> RunnerConfig:
    config = _engine()
    if config is None:
        pytest.skip("no Omphys engine: put omphys and gmsh on the PATH or set OMPHYS_TEST_WSL")
    if _under_mpi():
        pytest.skip("each case starts its own engine process; not under mpirun")
    return config


@pytest.fixture(scope="module")
def box_brep(engine: RunnerConfig, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The box as BREP, made by the engine's Gmsh (what FreeCAD would export)."""
    folder = tmp_path_factory.mktemp("box")
    (folder / "box.geo").write_text(BOX_GEO, encoding="utf-8")
    lines: list[str] = []
    command, cwd = gmsh_command(engine, ["box.geo", "-parse_and_exit"], str(folder))
    assert run_process(command, cwd, lines.append).ok, "".join(lines)
    return folder / "box.brep"


def _material(fc: Any) -> Any:
    return fc.material(
        "MaterialSolid",
        card={
            "Name": "Steel",
            "ThermalConductivity": f"{CONDUCTIVITY} W/m/K",
            "Density": "7800 kg/m^3",
            "SpecificHeat": "500 J/kg/K",
        },
    )


def _solve(
    fc: Any,
    engine: RunnerConfig,
    brep: Path,
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    constraints: Callable[[Any], list[Any]],
    degree: int = 1,
    **solver_properties: Any,
) -> tuple[list[float], list[float], dict[str, Any]]:
    """Run the add-on's tasks; return x (m) and T (K) at the last instant, and the manifest."""
    manifest = _run_tasks(
        fc,
        engine,
        brep,
        folder,
        monkeypatch,
        _material(fc),
        constraints,
        degree,
        **solver_properties,
    )
    copy = folder / "results" / "freecad"
    (pvd,) = copy.glob("*.pvd")
    points, temperatures = _field(pvd, "temperature")
    xs = [point[0] for point in points]
    return xs, [value[0] for value in temperatures], manifest


def _run_tasks(
    fc: Any,
    engine: RunnerConfig,
    brep: Path,
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    material: Any,
    constraints: Callable[[Any], list[Any]],
    degree: int = 1,
    **solver_properties: Any,
) -> dict[str, Any]:
    """Run Check, Prepare, Solve and Results on the box; return the run manifest."""
    monkeypatch.setattr(tasks, "runner_config", lambda: engine)
    box = fc.Part(solid_volume=100.0 * 20.0 * 20.0, brep=brep, face_area=20.0 * 20.0)  # mm
    solver = fc.solver(ElementDegree=str(degree), **solver_properties)
    members = [
        fc.mesh(box, CharacteristicLengthMax=fc.Quantity(10.0, "mm")),
        material,
        *constraints(box),
        solver,
    ]
    analysis = SimpleNamespace(Label="Wall", Group=members)
    solver.getParentGroup = lambda: analysis
    for cls in (tasks.Check, tasks.Prepare, tasks.Solve, tasks.Results):
        task = cls()
        task.solver = solver
        task.directory = str(folder)
        task.run()
        assert not task.failed, "".join(task.status)
    return read_manifest(folder / "results" / "manifest.json")


def _field(pvd: Path, name: str) -> tuple[list[tuple[float, ...]], list[tuple[float, ...]]]:
    """Points (m) and values of a field at the last instant of FreeCAD's copy (in mm)."""
    copy = pvd.parent
    last = read_collection(pvd)[-1].file
    points: list[tuple[float, ...]] = []
    values: list[tuple[float, ...]] = []
    for piece in pieces(copy / last):
        piece_points, piece_values = read_point_vectors(copy / piece, name)
        points += [tuple(c / 1000.0 for c in point) for point in piece_points]
        values += piece_values
    assert points, "no VTK piece came back"
    return points, values


def _flow(manifest: dict[str, Any], boundary: str) -> float:
    return next(
        float(item["value"])
        for item in manifest["boundary_quantities"]
        if item["boundary"] == boundary
    )


def _assert_profile(
    xs: list[float], temperatures: list[float], exact: Callable[[float], float], tol: float
) -> None:
    worst = max(abs(t - exact(x)) for x, t in zip(xs, temperatures, strict=True))
    print(f"largest nodal error {worst:.3g} K over {len(xs)} nodes")
    assert worst < tol, f"largest nodal error {worst:.3g} K"


def test_imposed_temperatures(
    fc: Any, engine: RunnerConfig, box_brep: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def constraints(box: Any) -> list[Any]:
        return [
            fc.temperature("ConstraintTemperature", [(box, ("Face1",))], 400.0),
            fc.temperature("ConstraintTemperature001", [(box, ("Face2",))], 300.0),
        ]

    xs, ts, manifest = _solve(fc, engine, box_brep, tmp_path, monkeypatch, constraints)
    _assert_profile(xs, ts, lambda x: 400.0 - 100.0 * x / LENGTH, 1e-6)
    flow = CONDUCTIVITY * 100.0 / LENGTH * AREA  # 20 W, outward positive in the manifest
    assert _flow(manifest, "ConstraintTemperature") == pytest.approx(-flow, rel=1e-6)
    assert _flow(manifest, "ConstraintTemperature001") == pytest.approx(flow, rel=1e-6)


def test_heat_flux_into_the_body_is_positive(
    fc: Any, engine: RunnerConfig, box_brep: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flux = 5000.0  # W/m^2, FreeCAD's DistributedHeatFlux: positive into the body

    def constraints(box: Any) -> list[Any]:
        return [
            fc.heat_flux(
                "ConstraintHeatflux",
                [(box, ("Face1",))],
                "Flux",
                DistributedHeatFlux=fc.Quantity(flux, "W/m^2"),
            ),
            fc.temperature("ConstraintTemperature", [(box, ("Face2",))], 300.0),
        ]

    xs, ts, manifest = _solve(fc, engine, box_brep, tmp_path, monkeypatch, constraints)
    # Heat enters at x = 0, so the face there is hotter: 310 K, not 290 K.
    _assert_profile(xs, ts, lambda x: 300.0 + flux * (LENGTH - x) / CONDUCTIVITY, 1e-6)
    assert max(ts) == pytest.approx(310.0, abs=1e-6)
    assert _flow(manifest, "ConstraintTemperature") == pytest.approx(flux * AREA, rel=1e-6)


def test_convection(
    fc: Any, engine: RunnerConfig, box_brep: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    film, ambient, hot = 100.0, 300.0, 400.0

    def constraints(box: Any) -> list[Any]:
        return [
            fc.temperature("ConstraintTemperature", [(box, ("Face1",))], hot),
            fc.heat_flux(
                "ConstraintHeatflux",
                [(box, ("Face2",))],
                "Convection",
                FilmCoef=fc.Quantity(film, "W/(m^2*K)"),
                AmbientTemp=fc.Quantity(ambient, "K"),
            ),
        ]

    xs, ts, manifest = _solve(fc, engine, box_brep, tmp_path, monkeypatch, constraints)
    conductance = CONDUCTIVITY / LENGTH
    cold = (conductance * hot + film * ambient) / (conductance + film)  # 383.33 K
    _assert_profile(xs, ts, lambda x: hot + (cold - hot) * x / LENGTH, 1e-6)
    flow = film * (cold - ambient) * AREA
    assert _flow(manifest, "ConstraintHeatflux") == pytest.approx(flow, rel=1e-6)


def test_radiation(
    fc: Any, engine: RunnerConfig, box_brep: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    emissivity, ambient, hot = 0.8, 300.0, 600.0

    def constraints(box: Any) -> list[Any]:
        return [
            fc.temperature("ConstraintTemperature", [(box, ("Face1",))], hot),
            fc.heat_flux(
                "ConstraintHeatflux",
                [(box, ("Face2",))],
                "Radiation",
                Emissivity=emissivity,
                AmbientTemp=fc.Quantity(ambient, "K"),
            ),
        ]

    xs, ts, _ = _solve(fc, engine, box_brep, tmp_path, monkeypatch, constraints)

    def balance(cold: float) -> float:  # conduction in = radiation out
        return CONDUCTIVITY / LENGTH * (hot - cold) - emissivity * SIGMA * (cold**4 - ambient**4)

    low, high = ambient, hot
    for _ in range(200):
        middle = 0.5 * (low + high)
        low, high = (middle, high) if balance(middle) > 0 else (low, middle)
    cold = 0.5 * (low + high)
    _assert_profile(xs, ts, lambda x: hot + (cold - hot) * x / LENGTH, 1e-5)


@pytest.mark.parametrize("mode", ["Total Power", "Dissipation Rate"])
def test_body_heat_source(
    fc: Any,
    engine: RunnerConfig,
    box_brep: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
) -> None:
    density = 7800.0
    power_density = 1.0e6  # W/m^3, from 40 W in 4e-5 m^3 or 128.2 W/kg x 7800 kg/m^3

    def constraints(box: Any) -> list[Any]:
        source = fc.body_heat(
            "ConstraintBodyHeatSource",
            [],
            mode,
            TotalPower=fc.Quantity(power_density * LENGTH * AREA, "W"),
            DissipationRate=fc.Quantity(power_density / density, "W/kg"),
        )
        return [
            fc.temperature("ConstraintTemperature", [(box, ("Face1", "Face2"))], 300.0),
            source,
        ]

    # The solution is quadratic in x: P2 holds it exactly.
    xs, ts, manifest = _solve(fc, engine, box_brep, tmp_path, monkeypatch, constraints, degree=2)
    _assert_profile(
        xs, ts, lambda x: 300.0 + power_density * x * (LENGTH - x) / (2 * CONDUCTIVITY), 1e-6
    )
    assert max(ts) == pytest.approx(325.0, abs=1e-6)
    total = power_density * LENGTH * AREA  # 40 W leave through the two ends
    assert _flow(manifest, "ConstraintTemperature") == pytest.approx(total, rel=1e-6)


def test_a_transient_reaches_the_steady_state_and_every_frame_comes_back(
    fc: Any, engine: RunnerConfig, box_brep: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Diffusion time L^2 / alpha = 0.01 / (50 / (7800 * 500)) = 780 s; after ten of them
    # (backward Euler, one step each) the bar is linear to about 1e-10 K.
    def constraints(box: Any) -> list[Any]:
        return [
            fc.initial(300.0),
            fc.temperature("ConstraintTemperature", [(box, ("Face1",))], 400.0),
            fc.temperature("ConstraintTemperature001", [(box, ("Face2",))], 300.0),
        ]

    xs, ts, manifest = _solve(
        fc,
        engine,
        box_brep,
        tmp_path,
        monkeypatch,
        constraints,
        AnalysisType="Transient",
        EndTime=fc.Quantity(7800.0, "s"),
        TimeStep=fc.Quantity(780.0, "s"),
    )
    _assert_profile(xs, ts, lambda x: 400.0 - 100.0 * x / LENGTH, 1e-6)
    frames = read_collection(tmp_path / "results" / "freecad" / "main_heat.pvd")
    assert [frame.time for frame in frames][-1] == pytest.approx(7800.0)
    assert len(frames) >= 10
    assert all((tmp_path / "results" / "freecad" / frame.file).is_file() for frame in frames)
    assert manifest["fields"][0]["max"] == pytest.approx(400.0)


# ---------------------------------------------------------------------------- solid, electric

YOUNG = 200e9
"""Young's modulus, in Pa (FreeCAD card text: 200000 MPa)."""

POISSON = 0.3

DENSITY = 7900.0
"""Density, in kg/m^3."""

EXPANSION = 12e-6
"""Coefficient of thermal expansion, in 1/K (FreeCAD card text: 0.000012 m/m/K)."""

SIGMA_E = 1e6
"""Electrical conductivity, in S/m."""


def _steel(fc: Any) -> Any:
    return fc.material(
        "MaterialSolid",
        card={
            "Name": "Steel",
            "YoungsModulus": "200000 MPa",
            "PoissonRatio": "0.3",
            "Density": f"{DENSITY} kg/m^3",
            "ThermalConductivity": f"{CONDUCTIVITY} W/m/K",
            "SpecificHeat": "500 J/kg/K",
            "ThermalExpansionCoefficient": "0.000012 m/m/K",
            "ElectricalConductivity": f"{SIGMA_E} S/m",
        },
    )


def _quantity(manifest: dict[str, Any], boundary: str, name: str) -> float:
    return next(
        float(item["value"])
        for item in manifest["boundary_quantities"]
        if item["boundary"] == boundary and item["name"] == name
    )


def _rollers(fc: Any, box: Any) -> list[Any]:
    """Symmetry planes x = 0, y = 0, z = 0: the box may stretch and shrink freely."""
    return [
        fc.displacement("RollerX", [(box, ("Face1",))], x=0.0),
        fc.displacement("RollerY", [(box, ("Face3",))], y=0.0),
        fc.displacement("RollerZ", [(box, ("Face5",))], z=0.0),
    ]


def _assert_vectors(
    points: list[tuple[float, ...]],
    values: list[tuple[float, ...]],
    exact: Callable[[tuple[float, ...]], tuple[float, float, float]],
    tol: float,
    what: str,
) -> float:
    worst = max(
        max(abs(v - e) for v, e in zip(value, exact(point), strict=True))
        for point, value in zip(points, values, strict=True)
    )
    print(f"largest nodal error of {what}: {worst:.3g} over {len(points)} nodes")
    assert worst < tol, f"largest nodal error of {what}: {worst:.3g}"
    return worst


@pytest.mark.parametrize("load", ["force", "pressure"])
def test_bar_under_traction_or_compression(
    fc: Any,
    engine: RunnerConfig,
    box_brep: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    load: str,
) -> None:
    # 40 kN pulling the end x = L (ConstraintForce along +x over 400 mm^2), or 100 MPa
    # pushing on it (ConstraintPressure, positive pushes): uniaxial stress of +-100 MPa.
    stress = 40e3 / AREA if load == "force" else -100e6

    def constraints(box: Any) -> list[Any]:
        end = (
            fc.force("Load", [(box, ("Face2",))], 40e3, (1.0, 0.0, 0.0))
            if load == "force"
            else fc.pressure("Load", [(box, ("Face2",))], 100e6)
        )
        return [*_rollers(fc, box), end]

    manifest = _run_tasks(fc, engine, box_brep, tmp_path, monkeypatch, _steel(fc), constraints)
    strain = stress / YOUNG
    copy = tmp_path / "results" / "freecad"
    points, values = _field(copy / "main_solid.pvd", "displacement")
    _assert_vectors(
        points,
        values,
        lambda p: (strain * p[0], -POISSON * strain * p[1], -POISSON * strain * p[2]),
        1e-12,
        "displacement (m)",
    )
    _, von_mises = _field(copy / "main_solid_von_mises_stress.pvd", "von_mises_stress")
    worst = max(abs(value[0] - abs(stress)) for value in von_mises) / abs(stress)
    print(f"von Mises relative error {worst:.3g}")
    assert worst < 1e-6
    force = stress * AREA
    assert _quantity(manifest, "RollerX", "reaction_force_x") == pytest.approx(-force, rel=1e-6)
    assert _quantity(manifest, "Load", "reaction_force_x") == pytest.approx(force, rel=1e-6)


def test_self_weight_is_held_by_the_support(
    fc: Any, engine: RunnerConfig, box_brep: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def constraints(box: Any) -> list[Any]:
        return [*_rollers(fc, box), fc.self_weight(9.81, (1.0, 0.0, 0.0))]

    manifest = _run_tasks(fc, engine, box_brep, tmp_path, monkeypatch, _steel(fc), constraints)
    weight = DENSITY * 9.81 * LENGTH * AREA  # 3.10 N along +x
    # The support pulls the body back: the reaction is the weight, against gravity.
    assert _quantity(manifest, "RollerX", "reaction_force_x") == pytest.approx(-weight, rel=1e-6)


def test_free_thermal_expansion(
    fc: Any, engine: RunnerConfig, box_brep: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 400 K everywhere (the faces opposite the rollers), stress-free at 300 K: the box
    # grows by alpha * 100 K in every direction, without stress (thermal_expansion).
    def constraints(box: Any) -> list[Any]:
        hot = fc.temperature("Hot", [(box, ("Face2", "Face4", "Face6"))], 400.0)
        return [*_rollers(fc, box), hot, fc.initial(300.0)]

    manifest = _run_tasks(fc, engine, box_brep, tmp_path, monkeypatch, _steel(fc), constraints)
    strain = EXPANSION * 100.0
    copy = tmp_path / "results" / "freecad"
    points, values = _field(copy / "main_solid.pvd", "displacement")
    _assert_vectors(
        points, values, lambda p: (strain * p[0], strain * p[1], strain * p[2]), 1e-12, "u (m)"
    )
    assert abs(_quantity(manifest, "RollerX", "reaction_force_x")) < 1e-6


def test_joule_heating_of_a_bar(
    fc: Any, engine: RunnerConfig, box_brep: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1 V along the bar (sigma 1e6 S/m): E = 10 V/m, J = 1e7 A/m^2, I = 4000 A and
    # q = sigma E^2 = 1e8 W/m^3, removed through the faces y = 0 and y = W held at 300 K:
    # T = 300 K + q y (W - y) / (2 k), 400 K in the middle; 2000 W through each face.
    voltage, width = 1.0, 0.02
    heating = SIGMA_E * (voltage / LENGTH) ** 2

    def constraints(box: Any) -> list[Any]:
        return [
            fc.potential("Terminal", [(box, ("Face1",))], voltage),
            fc.potential("Ground", [(box, ("Face2",))], 0.0),
            fc.temperature("Cooled", [(box, ("Face3", "Face4"))], 300.0),
        ]

    manifest = _run_tasks(
        fc, engine, box_brep, tmp_path, monkeypatch, _steel(fc), constraints, degree=2
    )
    copy = tmp_path / "results" / "freecad"
    points, values = _field(copy / "main_heat.pvd", "temperature")
    worst = max(
        abs(value[0] - (300.0 + heating * p[1] * (width - p[1]) / (2 * CONDUCTIVITY)))
        for p, value in zip(points, values, strict=True)
    )
    print(f"largest nodal temperature error {worst:.3g} K")
    assert worst < 1e-6
    points, values = _field(copy / "main_electric.pvd", "electric_potential")
    worst = max(
        abs(value[0] - voltage * (1 - p[0] / LENGTH))
        for p, value in zip(points, values, strict=True)
    )
    print(f"largest nodal potential error {worst:.3g} V")
    assert worst < 1e-9
    current = SIGMA_E * voltage / LENGTH * AREA
    # Current enters at the terminal and leaves at the ground (positive leaving).
    assert _quantity(manifest, "Terminal", "current") == pytest.approx(-current, rel=1e-6)
    assert _quantity(manifest, "Ground", "current") == pytest.approx(current, rel=1e-6)
    total = heating * LENGTH * AREA
    assert _quantity(manifest, "Cooled", "heat_flow") == pytest.approx(total, rel=1e-6)


def test_thermal_stress_of_a_bar_held_at_both_ends(
    fc: Any, engine: RunnerConfig, box_brep: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The bar of the free case, heated from 300 K (stress-free) to 400 K everywhere, but
    # now held in x at both ends (rollers on x = 0 and x = L; y = 0 and z = 0 symmetry
    # planes): u_x = 0, so sigma_xx = -E alpha dT = -240 MPa (compression), sigma_yy =
    # sigma_zz = 0; the sides grow by (1 + nu) alpha dT; von Mises 240 MPa; each end
    # pushes on the bar with |sigma_xx| A = 96 kN.
    def constraints(box: Any) -> list[Any]:
        hot = fc.temperature("Hot", [(box, ("Face4", "Face6"))], 400.0)
        end = fc.displacement("EndX", [(box, ("Face2",))], x=0.0)
        return [*_rollers(fc, box), end, hot, fc.initial(300.0)]

    manifest = _run_tasks(fc, engine, box_brep, tmp_path, monkeypatch, _steel(fc), constraints)
    stress = -YOUNG * EXPANSION * 100.0
    lateral = (1.0 + POISSON) * EXPANSION * 100.0
    copy = tmp_path / "results" / "freecad"
    points, values = _field(copy / "main_solid.pvd", "displacement")
    _assert_vectors(
        points, values, lambda p: (0.0, lateral * p[1], lateral * p[2]), 1e-12, "u (m)"
    )
    _, von_mises = _field(copy / "main_solid_von_mises_stress.pvd", "von_mises_stress")
    worst = max(abs(value[0] - abs(stress)) for value in von_mises) / abs(stress)
    print(f"von Mises relative error {worst:.3g}")
    assert worst < 1e-6
    force = stress * AREA  # -96 kN: the walls push the bar inwards
    assert _quantity(manifest, "EndX", "reaction_force_x") == pytest.approx(force, rel=1e-6)
    assert _quantity(manifest, "RollerX", "reaction_force_x") == pytest.approx(-force, rel=1e-6)


def test_current_density_into_a_bar(
    fc: Any, engine: RunnerConfig, box_brep: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # ConstraintCurrentDensity (Normal, 1e7 A/m^2 entering) on x = 0 and 0 V on x = L
    # (sigma 1e6 S/m): J = (1e7, 0, 0) A/m^2 everywhere, V = J (L - x) / sigma (1 V at
    # x = 0), and the 4000 A that enter leave through the ground.
    density = 1e7

    def constraints(box: Any) -> list[Any]:
        return [
            fc.current_density("Inlet", [(box, ("Face1",))], density),
            fc.potential("Ground", [(box, ("Face2",))], 0.0),
        ]

    manifest = _run_tasks(fc, engine, box_brep, tmp_path, monkeypatch, _steel(fc), constraints)
    copy = tmp_path / "results" / "freecad"
    points, values = _field(copy / "main_electric.pvd", "electric_potential")
    worst = max(
        abs(value[0] - density * (LENGTH - p[0]) / SIGMA_E)
        for p, value in zip(points, values, strict=True)
    )
    print(f"largest nodal potential error {worst:.3g} V")
    assert worst < 1e-9
    current = density * AREA
    assert _quantity(manifest, "Ground", "current") == pytest.approx(current, rel=1e-6)
    # The derived field J = -sigma grad V comes back as its own collection (DG0 for P1,
    # written per cell corner), which Results loads into a pipeline coloured by it.
    assert field_name(copy / "main_electric_current_density.pvd") == "current_density"
    points, values = _field(copy / "main_electric_current_density.pvd", "current_density")
    _assert_vectors(points, values, lambda p: (density, 0.0, 0.0), 1e-6 * density, "J (A/m^2)")
