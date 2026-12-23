r"""Maxwell force on conductors (ADR 0049, decision 5; option ``maxwell_force: conductors``).

Closed forms, through ``omphys run`` or the backend:

- **Parallel plates** in 1D, 2D and 3D: ``eps A U^2 / (2 d^2)``, attractive, to round-off.
- **Two dielectrics in series**, 1D: each plate feels ``D^2 / (2 eps)`` with the permittivity
  next to it, not the force on the interface between the dielectrics; **space charge**
  between grounded plates: ``rho^2 d^2 / (8 eps)``, inwards.
- **Floating plate** left out of the physics' regions, and plates with a **thin layer**
  between them (1D): ``Q^2 / (2 eps)`` per unit area on each face.
- **Eccentric cylinders** (plane 2D): ``(U^2 / 2) dC/de`` with
  ``C = 2 pi eps / arccosh((a^2 + b^2 - e^2) / (2 a b))``; error of order h^2 (the circles are
  polygons), equal and opposite forces on the two cylinders.
- **Half of a coaxial line**: the force normal to the symmetry plane, ``eps E_a^2 a``, which
  needs the term on the uncharged wall.
- **Disc above a grounded plane** in a can (axisymmetric): the plane's force balances the rest.
- **Plate with sharp corners** in a grounded box: against the derivative of the energy with
  respect to the plate's position (central difference), next to the force from the
  surface integral of the discrete stress, far less accurate on the same meshes.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run, validate

pytestmark = pytest.mark.integration

EPS0 = 8.8541878188e-12  # F/m
U = 100.0  # V

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [{regions}]
  boundaries: [{boundaries}]
  source:
{source}
mesh: {{max_size: {size}}}
materials:
{materials}
physics:
  es:
    type: electrostatics
    options: {{maxwell_force: conductors}}
    discretization: {{degree: {degree}}}
    boundary_conditions:
{conditions}
{sources}
studies:
  main: {{steps: [{{type: stationary}}]}}
output: {{formats: []}}
"""


def _model(
    name: str,
    space: str,
    source: str,
    boundaries: str,
    conditions: list[str],
    size: str,
    degree: int = 1,
    regions: dict[str, float] | None = None,
    sources: str = "",
) -> str:
    regions = regions or {"gap": 1.0}
    return MODEL.format(
        name=name,
        space=space,
        source=source,
        boundaries=boundaries,
        conditions="\n".join(f"      - {c}" for c in conditions),
        size=size,
        degree=degree,
        regions=", ".join(regions),
        materials="\n".join(
            f"  m_{region}: {{regions: {region}, properties: {{relative_permittivity: {eps!r}}}}}"
            for region, eps in regions.items()
        ),
        sources=sources,
    )


def _held(boundary: str, volts: float = U) -> str:
    return f"{{type: electric_potential, boundaries: {boundary}, electric_potential: {volts} V}}"


def _forces(quantities: Any) -> dict[tuple[str, str], float]:
    """Forces by (axis, boundary)."""
    prefix = "maxwell_force_"
    return {
        (q.name.removeprefix(prefix), q.boundary): q.value
        for q in quantities
        if q.name.startswith(prefix)
    }


def _run(path: Path, out: Path) -> Any:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    return report.result


def _backend(
    path: Path,
) -> tuple[dict[tuple[str, str], float], dict[tuple[int, str], float], float]:
    """Solve; return the forces, those of the surface integral of the stress, and the energy."""
    import ufl
    import yaml
    from dolfinx import fem
    from mpi4py import MPI

    from omphys.domain.shared import Identifier
    from omphys.infrastructure.fenicsx.backend import (
        FenicsxSolverBackend,
        integrate_over_boundaries,
    )
    from omphys.infrastructure.fenicsx.context import FenicsxContext
    from omphys.infrastructure.gmsh.mesher import GmshMesher
    from omphys_electric.infrastructure.fenicsx import ELECTROSTATICS_FENICSX

    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    model = report.model
    source = yaml.safe_load(path.read_text(encoding="utf-8"))["geometry"]["source"]
    meshed = GmshMesher().mesh(model, source, path.parent)
    setup, step = model.physics[0], model.studies[0].steps[0]
    states: dict[str, Any] = {}
    out = path.parent / f"{path.stem}_out"
    result = FenicsxSolverBackend()._solve_one(model, meshed, setup, step, out, "main_es", states)
    u = states["es"]
    context = FenicsxContext(model, meshed, setup, step)
    [energy] = ELECTROSTATICS_FENICSX.region_quantities(context, setup, u)
    local = fem.assemble_scalar(context.form(energy.integrand * context.dx()))
    total = float(context.mesh.comm.allreduce(local, op=MPI.SUM))
    field, normal = -ufl.grad(u), -ufl.FacetNormal(context.mesh)  # out of the conductor
    surface = {}
    for i in range(context.dimension):
        stress = EPS0 * (
            field[i] * ufl.dot(field, normal) - ufl.inner(field, field) * normal[i] / 2
        )
        for name, value in integrate_over_boundaries(context, stress):
            surface[i, name] = value
    assert Identifier("es") == setup.label
    prefix = "maxwell_force_"
    forces = {
        (n.removeprefix(prefix), b): v for n, b, _, v, _, _ in result[4] if n.startswith(prefix)
    }
    return forces, surface, total


PLATES = {  # primitive, size, mesh size, area, unit
    "1d": ("interval", "[1 cm]", "2 mm", 1.0, "N/m^2"),
    "2d": ("rectangle", "[1 cm, 4 cm]", "3 mm", 0.04, "N/m"),
    "3d": ("box", "[1 cm, 4 cm, 2 cm]", "5 mm", 8e-4, "N"),
}


@pytest.mark.parametrize("space", ["1d", "2d", "3d"])
def test_parallel_plates(
    space: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    primitive, extent, size, area, unit = PLATES[space]
    source = (
        f"    primitive: {primitive}\n    size: {extent}\n    sides: {{left: xmin, right: xmax}}"
    )
    name = f"force_plates_{space}"
    conditions = [_held("left"), "{type: ground, boundaries: right}"]
    text = _model(name, space, source, "left, right", conditions, size, regions={"gap": 4.0})
    result = _run(write_model(name, text), shared_dir / name)
    forces = _forces(result.boundary_quantities)
    exact = 4.0 * EPS0 * area * (U / 0.01) ** 2 / 2
    print(f"{name}: {forces}, exact {exact!r}")
    assert forces["x", "left"] == pytest.approx(exact, rel=1e-10)  # pulled into the gap
    assert forces["x", "right"] == pytest.approx(-exact, rel=1e-10)
    for (axis, _), value in forces.items():
        assert axis == "x" or abs(value) < 1e-10 * exact
    units = {q.unit for q in result.boundary_quantities if q.name == "maxwell_force_x"}
    assert units == {unit}


INTERVAL = "    primitive: interval\n    size: [1 cm]\n    sides: {left: xmin, right: xmax}"
TWO_LAYERS = (
    "    primitive: interval\n    layers: {first: 1 mm, second: 3 mm}\n"
    "    sides: {left: xmin, right: xmax}"
)


def test_the_force_on_the_interface_between_dielectrics_is_left_out(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = _model(
        "force_layers",
        "1d",
        TWO_LAYERS,
        "left, right",
        [_held("left"), "{type: ground, boundaries: right}"],
        "0.25 mm",
        regions={"first": 2.0, "second": 5.0},
    )
    result = _run(write_model("force_layers", text), shared_dir / "force_layers")
    forces = _forces(result.boundary_quantities)
    d = EPS0 * U / (1e-3 / 2.0 + 3e-3 / 5.0)
    assert forces["x", "left"] == pytest.approx(d**2 / (2 * EPS0 * 2.0), rel=1e-9)
    assert forces["x", "right"] == pytest.approx(-(d**2) / (2 * EPS0 * 5.0), rel=1e-9)


FLOATING = """\
schema_version: 1
name: force_floating
geometry:
  space: 1d
  regions: [first, plate, second]
  boundaries: [left, right]
  interfaces:
    face_1: {between: [first, plate]}
    face_2: {between: [plate, second]}
  source:
    primitive: interval
    layers: {first: 1 mm, plate: 0.5 mm, second: 3 mm}
    sides: {left: xmin, right: xmax}
mesh: {max_size: 0.25 mm}
materials:
  a: {regions: [first, plate, second], properties: {relative_permittivity: 2}}
physics:
  es:
    type: electrostatics
    regions: [first, second]
    options: {maxwell_force: conductors}
    boundary_conditions:
      - {type: electric_potential, boundaries: left, electric_potential: 100 V}
      - {type: ground, boundaries: right}
      - {type: floating_potential, boundaries: [face_1, face_2], charge: 1e-6 C}
studies:
  main: {steps: [{type: stationary}]}
"""


def test_floating_plate_left_out_of_the_physics(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    result = _run(write_model("force_floating", FLOATING), shared_dir / "force_floating")
    forces = _forces(result.boundary_quantities)
    charges = {q.boundary: q.value for q in result.boundary_quantities if q.name == "charge"}
    eps = 2 * EPS0
    c1, c2 = eps / 1e-3, eps / 3e-3
    held = (1e-6 + c1 * U) / (c1 + c2)
    q1, q2 = c1 * (held - U), c2 * held  # on each face; the field pulls each one outwards
    assert charges["face_1"] == pytest.approx(q1, rel=1e-9)
    assert forces["x", "face_1"] == pytest.approx(-(q1**2) / (2 * eps), rel=1e-9)
    assert forces["x", "face_2"] == pytest.approx(q2**2 / (2 * eps), rel=1e-9)
    assert forces["x", "left"] == pytest.approx(q1**2 / (2 * eps), rel=1e-9)


def test_force_next_to_a_thin_layer(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = _model(
        "force_film",
        "1d",
        TWO_LAYERS,
        "left, right",
        [
            _held("left"),
            "{type: ground, boundaries: right}",
            "{type: thin_dielectric_layer, boundaries: film, thickness: 0.1 mm, "
            "relative_permittivity: 1}",
        ],
        "0.25 mm",
        regions={"first": 2.0, "second": 5.0},
    ).replace("  source:\n", "  interfaces: {film: {between: [first, second]}}\n  source:\n")
    result = _run(write_model("force_film", text), shared_dir / "force_film")
    forces = _forces(result.boundary_quantities)
    d = EPS0 * U / (1e-3 / 2.0 + 1e-4 + 3e-3 / 5.0)
    assert forces["x", "left"] == pytest.approx(d**2 / (2 * EPS0 * 2.0), rel=1e-9)
    assert forces["x", "right"] == pytest.approx(-(d**2) / (2 * EPS0 * 5.0), rel=1e-9)


def test_space_charge_between_grounded_plates(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    rho = 1e-5  # C/m^3
    sources = (
        "    sources:\n"
        f"      - {{type: space_charge_density, regions: gap, space_charge_density: {rho} C/m^3}}"
    )
    text = _model(
        "force_charge",
        "1d",
        INTERVAL,
        "left, right",
        ["{type: ground, boundaries: [left, right]}"],
        "1 mm",
        degree=2,
        sources=sources,
    )
    result = _run(write_model("force_charge", text), shared_dir / "force_charge")
    forces = _forces(result.boundary_quantities)
    exact = (rho * 0.01) ** 2 / (8 * EPS0)
    assert forces["x", "left"] == pytest.approx(exact, rel=1e-9)
    assert forces["x", "right"] == pytest.approx(-exact, rel=1e-9)


def _cylinders(e: float, half: bool = False) -> str:
    """Region between a wire (1 mm) at x = e (mm) and a shell (4 mm), whole or y > 0."""
    cut = ", low" if half else ""
    low = (
        "      low: {primitive: rectangle, origin: [-5 mm, -5 mm], size: [10 mm, 5 mm]}\n"
        if half
        else ""
    )
    return (
        "    shapes:\n"
        "      shell: {primitive: disk, radius: 4 mm}\n"
        f"      wire: {{primitive: disk, radius: 1 mm, center: [{e} mm, 0 mm]}}\n"
        f"{low}"
        f"    regions: {{gap: {{difference: [shell, wire{cut}]}}}}\n"
        "    boundaries: {inner: wire.outer, outer: shell.outer}"
    )


WIRE = [_held("inner"), "{type: ground, boundaries: outer}"]


def test_eccentric_cylinders(write_model: Callable[[str, str], Path]) -> None:
    a, b, e = 1e-3, 4e-3, 1.5e-3
    x = (a * a + b * b - e * e) / (2 * a * b)
    exact = math.pi * EPS0 * U**2 * e / (a * b * math.acosh(x) ** 2 * math.sqrt(x * x - 1))
    errors = []
    for size in (0.4, 0.2, 0.1):
        name = f"force_eccentric_{round(100 * size)}"
        text = _model(name, "2d", _cylinders(1.5), "inner, outer", WIRE, f"{size} mm", degree=2)
        forces, surface, _ = _backend(write_model(name, text))
        errors.append(forces["x", "inner"] / exact - 1)
        print(
            f"{name}: {errors[-1]:.2e}, surface integral {surface[0, 'inner'] / exact - 1:.2e}, "
            f"F_y / F_x {forces['y', 'inner'] / exact:.1e}"
        )
        # nothing else holds the field: action and reaction, to round-off
        assert forces["x", "outer"] == pytest.approx(-forces["x", "inner"], rel=1e-9)
        assert abs(forces["y", "inner"]) < 1e-2 * exact
    assert abs(errors[-1]) < 2e-3
    assert abs(errors[-1]) < abs(errors[0]) / 8


def test_half_of_a_coaxial_line(write_model: Callable[[str, str], Path]) -> None:
    """The force normal to the symmetry plane: the wall where D . n = 0 has its own term."""
    text = _model(
        "force_half", "2d", _cylinders(0.0, half=True), "inner, outer", WIRE, "0.1 mm", degree=2
    )
    forces, _, _ = _backend(write_model("force_half", text))
    a, b = 1e-3, 4e-3
    exact = EPS0 * (U / (a * math.log(b / a))) ** 2 * a  # (1/2) eps E_a^2 over the diameter 2a
    print(f"half coax: F_y {forces['y', 'inner'] / exact - 1:.2e}")
    assert forces["y", "inner"] == pytest.approx(exact, rel=5e-3)
    assert abs(forces["x", "inner"]) < 5e-3 * exact


DISC = (
    "    shapes:\n"
    "      can: {primitive: rectangle, size: [20 mm, 20 mm]}\n"
    "      plate: {primitive: rectangle, origin: [0 mm, 3 mm], size: [6 mm, 1 mm]}\n"
    "    regions: {gap: {difference: [can, plate]}}\n"
    "    boundaries:\n"
    "      disc: [plate.xmax, plate.ymin, plate.ymax]\n"
    "      floor: can.ymin\n"
    "      rest: [can.xmax, can.ymax]"
)


def test_disc_in_a_grounded_can(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    text = _model(
        "force_disc",
        "2d_axisymmetric",
        DISC,
        "disc, floor, rest",
        [_held("disc"), "{type: ground, boundaries: [floor, rest]}"],
        "0.5 mm",
        degree=2,
    )
    result = _run(write_model("force_disc", text), shared_dir / "force_disc")
    forces = _forces(result.boundary_quantities)
    assert {axis for axis, _ in forces} == {"z"}
    total = sum(forces.values())
    ideal = EPS0 * math.pi * 6e-3**2 * (U / 3e-3) ** 2 / 2
    print(f"disc: {forces}, sum {total:.1e}, ideal plates {ideal:.4e} N")
    assert forces["z", "disc"] < 0 < forces["z", "floor"]
    assert abs(total) < 1e-9 * abs(forces["z", "disc"])
    assert ideal < forces["z", "floor"] < 2 * ideal


def _box(height: float) -> str:
    """Plate 4 mm x 1 mm with its lower face at ``height`` (mm) in a 10 mm box."""
    return (
        "    shapes:\n"
        "      box: {primitive: rectangle, size: [10 mm, 10 mm]}\n"
        f"      plate: {{primitive: rectangle, origin: [3 mm, {height!r} mm], "
        "size: [4 mm, 1 mm]}\n"
        "    regions: {gap: {difference: [box, plate]}}\n"
        "    boundaries:\n"
        "      plate: [plate.xmin, plate.xmax, plate.ymin, plate.ymax]\n"
        "      box: [box.xmin, box.xmax, box.ymin, box.ymax]"
    )


def test_sharp_corners_against_the_derivative_of_the_energy(
    write_model: Callable[[str, str], Path],
) -> None:
    held = [_held("plate"), "{type: ground, boundaries: box}"]

    def solve(height: float, size: float, degree: int) -> tuple[float, float, float]:
        name = f"force_box_{round(1000 * height)}_{round(1000 * size)}_p{degree}"
        text = _model(name, "2d", _box(height), "plate, box", held, f"{size} mm", degree=degree)
        forces, surface, energy = _backend(write_model(name, text))
        return forces["y", "plate"], surface[1, "plate"], energy

    step = 0.1  # mm; fourth-order central difference
    energy = {k: solve(2.0 + k * step, 0.1, 3)[2] for k in (-2, -1, 1, 2)}
    slope = (8 * (energy[1] - energy[-1]) - (energy[2] - energy[-2])) / (12 * step * 1e-3)
    volume, surface = [], []
    for size in (0.8, 0.4, 0.2):
        force, stress, _ = solve(2.0, size, 1)
        volume.append(force / slope - 1)  # at given potentials F = + dW/dy
        surface.append(stress / slope - 1)
    fine = solve(2.0, 0.1, 3)[0] / slope - 1
    print(f"corners, P1: volume {volume}, surface {surface}; P3 at 0.1 mm {fine:.2e}")
    assert slope < 0  # pulled to the nearer wall
    assert abs(fine) < 5e-3
    assert abs(volume[-1]) < abs(volume[0]) / 3
    assert abs(volume[-1]) < abs(surface[-1]) / 3


def test_a_permittivity_that_varies_is_refused(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = _model(
        "force_varies",
        "1d",
        INTERVAL,
        "left, right",
        [_held("left"), "{type: ground, boundaries: right}"],
        "2 mm",
    ).replace("relative_permittivity: 1.0", 'relative_permittivity: {expression: "2 + x/1[m]"}')
    report = run(write_model("force_varies", text), shared_dir / "force_varies")
    assert not report.ok
    assert "constant in each region" in " ".join(str(p) for p in report.problems)
