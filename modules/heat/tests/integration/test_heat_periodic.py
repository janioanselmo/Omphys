"""Periodic conditions on steady heat conduction (ADR 0052, decision 8; CLAUDE.md, rule 6).

The constraint is the core's (``constraints:`` in the model, ``dolfinx_mpc`` in
the FEniCSx backend); heat is the physics that exercises it.

1. MMS periodic in x: ``T = 300 + 10 w``, ``w = sin(2 pi x) cos(pi y) + y cos(2 pi x)``
   (x, y in m) on the unit square, Dirichlet from ``T`` on y = 0 and y = 1. ``w``
   is periodic in x but its x-derivative is not zero at x = 0, 1, so a natural
   condition there would give another field. L2 rates P1 -> 2, P2 -> 3; H1
   rates P1 -> 1, P2 -> 2. Also in 3D, periodic in x and y (edges and corners
   compose to one source corner).
2. Analytic steady heat in a periodic strip ``[0, L] x [0, H]``:
   ``-k Lap(T) = q0 (1 + cos(alpha x))``, ``alpha = 2 pi / L``, ``T = T0`` on
   y = 0 and y = H; ``T - T0 = q0 y (H - y)/(2k) + q0/(k alpha^2)
   (1 - cosh(alpha (y - H/2))/cosh(alpha H/2)) cos(alpha x)``; and with
   ``sin(alpha x)``, a phase that natural conditions would not produce.
4. Nonlinear: ``k(T) = 2 (1 + 0.01 (T - 300))`` W/(m K) with the MMS of case 1
   (Newton's method on the constrained system).
7. Non-matching meshes: case 2 from a mesh file whose periodic sides have
   different divisions; masters are interpolated on the source.

Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.infrastructure.fenicsx.backend import FenicsxSolverBackend
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx_mpc")

# -- 1 and 4: MMS ------------------------------------------------------------------------------

A, B, Y = "(2*pi*x/1[m])", "(pi*y/1[m])", "(y/1[m])"
W = f"(sin({A})*cos({B}) + {Y}*cos({A}))"
EXACT = f"300[K] + 10[K]*{W}"
LAPLACIAN = f"(5*pi^2*sin({A})*cos({B}) + 4*pi^2*{Y}*cos({A}))"  # -Lap(w), m^-2 dropped
GRAD_SQUARED = (
    f"((2*pi*cos({A})*cos({B}) - 2*pi*{Y}*sin({A}))^2 + (cos({A}) - pi*sin({A})*sin({B}))^2)"
)
LINEAR = ("2 W/(m*K)", f"2[W/(m*K)]*10[K/m^2]*{LAPLACIAN}")
NONLINEAR = (
    '{expression: "2[W/(m*K)]*(1 + 0.01[1/K]*(temperature - 300[K]))"}',
    f"2[W/(m*K)]*(1 + 0.1*{W})*10[K/m^2]*{LAPLACIAN}"
    f" - 0.02[W/(m*K^2)]*100[K^2/m^2]*{GRAD_SQUARED}",
)

SQUARE = """\
schema_version: 1
name: periodic_mms
geometry:
  space: 2d
  regions: [cell]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{left: xmin, right: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: {size} m}}
constraints:
  cell_x: {{type: periodic, source: left, target: right, translation: [1 m, 0 m]}}
materials:
  m: {{regions: cell, properties: {{thermal_conductivity: {k}}}}}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - type: temperature
        boundaries: [bottom, top]
        temperature: {{expression: "{exact}"}}
    sources:
      - type: heat_source
        regions: cell
        power_density: {{expression: "{source}"}}
studies:
  main: {{steps: [{{type: stationary, solver: {{relative_tolerance: 1e-10}}}}]}}
"""


def _solve(path: Path, out: Path) -> tuple[Any, list[dict[str, Any]]]:
    """Mesh and solve the model's only physics with the backend; return the field and record."""
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    states: dict[str, Any] = {}
    constrained: list[dict[str, Any]] = []
    FenicsxSolverBackend()._solve_one(
        model,
        mesh,
        model.physics[0],
        model.studies[0].steps[0],
        out,
        "main_heat",
        states,
        constrained=constrained,
    )
    return states["heat"], constrained


def _errors(uh: Any, exact: Any, degree: int) -> tuple[float, float]:
    """L2 error and H1 seminorm error of ``uh`` against the UFL expression ``exact``."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    domain = uh.function_space.mesh
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    e = uh - exact
    values = [
        fem.assemble_scalar(fem.form(e**2 * dx)),
        fem.assemble_scalar(fem.form(ufl.inner(ufl.grad(e), ufl.grad(e)) * dx)),
    ]
    l2, h1 = (float(np.sqrt(domain.comm.allreduce(v, op=MPI.SUM))) for v in values)
    return l2, h1


def _square_exact(uh: Any) -> Any:
    import ufl

    x = ufl.SpatialCoordinate(uh.function_space.mesh)
    a, b = 2 * ufl.pi * x[0], ufl.pi * x[1]
    return 300 + 10 * (ufl.sin(a) * ufl.cos(b) + x[1] * ufl.cos(a))


def _rates(errors: list[tuple[float, float]], dofs: list[int], dimension: int) -> list[float]:
    """Rates in h of each error, from a least-squares fit against the unknowns (h ~ N^(-1/d))."""
    import numpy as np

    return [
        float(-dimension * np.polyfit(np.log(dofs), np.log([e[i] for e in errors]), 1)[0])
        for i in range(2)
    ]


@pytest.mark.parametrize(
    ("degree", "sizes", "material"),
    [
        (1, (1 / 8, 1 / 16, 1 / 32), LINEAR),
        (2, (1 / 4, 1 / 8, 1 / 16), LINEAR),
        (1, (1 / 8, 1 / 16, 1 / 32), NONLINEAR),
        (2, (1 / 4, 1 / 8, 1 / 16), NONLINEAR),
    ],
    ids=["p1", "p2", "p1-nonlinear", "p2-nonlinear"],
)
def test_mms_periodic_in_x_converges_at_the_optimal_rates(
    degree: int,
    sizes: tuple[float, ...],
    material: tuple[str, str],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    errors, dofs = [], []
    for n, size in enumerate(sizes):
        name = f"mms_{degree}_{len(material[0])}_{n}"
        text = SQUARE.format(
            size=size, degree=degree, k=material[0], exact=EXACT, source=material[1]
        )
        uh, [record] = _solve(write_model(name, text), shared_dir / name)
        errors.append(_errors(uh, _square_exact(uh), degree))
        dofs.append(uh.function_space.dofmap.index_map.size_global)
        assert record["masters"] == "matching"  # Gmsh meshed the two sides alike
        assert record["constraints"][0]["largest_gap_m"] < 1e-12
        assert record["slave_dofs"] > 0
    l2, h1 = _rates(errors, dofs, 2)
    print(f"periodic MMS P{degree} {material[0][:8]}: L2 {l2:.3f}, H1 {h1:.3f}, {errors}")
    assert l2 == pytest.approx(degree + 1, abs=0.2), (l2, errors, dofs)
    assert h1 == pytest.approx(degree, abs=0.2), (h1, errors, dofs)


A3, B3, Z3 = "(2*pi*x/1[m])", "(2*pi*y/1[m])", "(z/1[m])"
W3 = f"(sin({A3})*cos({B3})*(1 + {Z3}) + cos({A3} + {B3})*{Z3})"
CELL = f"""\
schema_version: 1
name: periodic_cell
geometry:
  space: 3d
  regions: [cell]
  boundaries: [left, right, front, back, bottom, top]
  source:
    primitive: box
    size: [1 m, 1 m, 0.5 m]
    sides: {{{{left: xmin, right: xmax, front: ymin, back: ymax, bottom: zmin, top: zmax}}}}
mesh: {{{{max_size: {{size}} m}}}}
constraints:
  cell_x: {{{{type: periodic, source: left, target: right, translation: [1 m, 0 m, 0 m]}}}}
  cell_y: {{{{type: periodic, source: front, target: back, translation: [0 m, 1 m, 0 m]}}}}
materials:
  m: {{{{regions: cell, properties: {{{{thermal_conductivity: 1 W/(m*K)}}}}}}}}
physics:
  heat:
    type: heat_transfer
    discretization: {{{{degree: 2}}}}
    boundary_conditions:
      - type: temperature
        boundaries: [bottom, top]
        temperature: {{{{expression: "300[K] + 10[K]*{W3}"}}}}
    sources:
      - type: heat_source
        regions: cell
        power_density: {{{{expression: "1[W/(m*K)]*10[K/m^2]*8*pi^2*{W3}"}}}}
studies:
  main: {{{{steps: [{{{{type: stationary}}}}]}}}}
"""


def test_mms_periodic_in_x_and_y_in_3d(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    import ufl

    errors, dofs = [], []
    for n, size in enumerate((1 / 3, 1 / 6)):
        uh, [record] = _solve(write_model(f"cell_{n}", CELL.format(size=size)), shared_dir / "c")
        x = ufl.SpatialCoordinate(uh.function_space.mesh)
        a, b = 2 * ufl.pi * x[0], 2 * ufl.pi * x[1]
        exact = 300 + 10 * (ufl.sin(a) * ufl.cos(b) * (1 + x[2]) + ufl.cos(a + b) * x[2])
        errors.append(_errors(uh, exact, 2))
        dofs.append(uh.function_space.dofmap.index_map.size_global)
        assert [c["name"] for c in record["constraints"]] == ["cell_x", "cell_y"]
        assert record["masters"] == "matching"  # an edge node maps to the one source edge
    l2, h1 = _rates(errors, dofs, 3)
    print(f"periodic MMS 3D P2: L2 {l2:.3f}, H1 {h1:.3f}, {errors}")
    assert l2 == pytest.approx(3.0, abs=0.35), (l2, errors, dofs)
    assert h1 == pytest.approx(2.0, abs=0.35), (h1, errors, dofs)


# -- 2 and 7: analytic periodic strip ----------------------------------------------------------

K, Q0, LENGTH, HEIGHT, T0 = 2.0, 1000.0, 1.0, 0.5, 300.0  # W/(m*K), W/m^3, m, m, K
ALPHA = 2 * math.pi / LENGTH
PROBES = [(0.1, 0.1), (0.35, 0.25), (0.6, 0.4), (0.85, 0.2)]

STRIP = """\
schema_version: 1
name: strip
geometry:
  space: 2d
  regions: [strip]
  boundaries: [left, right, bottom, top]
  source:
{source}
mesh: {{max_size: 0.0625 m}}
constraints:
  strip_x: {{type: periodic, source: left, target: right, translation: [1 m, 0 m]}}
materials:
  m: {{regions: strip, properties: {{thermal_conductivity: 2 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: temperature, boundaries: [bottom, top], temperature: 300 K}}
    sources:
      - type: heat_source
        regions: strip
        power_density: {{expression: "1000[W/m^3]*(1 + {wave}(2*pi*x/1[m]))"}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
{probes}
"""

PRIMITIVE = """\
primitive: rectangle
size: [1 m, 0.5 m]
sides: {left: xmin, right: xmax, bottom: ymin, top: ymax}"""


def _strip_exact(x: float, y: float, wave: str) -> float:
    """``T(x, y)`` of case 2 (K), with ``cos`` or ``sin`` in the source."""
    mean = Q0 * y * (HEIGHT - y) / (2 * K)
    shape = 1 - math.cosh(ALPHA * (y - HEIGHT / 2)) / math.cosh(ALPHA * HEIGHT / 2)
    phase = math.cos(ALPHA * x) if wave == "cos" else math.sin(ALPHA * x)
    return T0 + mean + Q0 / (K * ALPHA**2) * shape * phase


def _strip(source: str, wave: str) -> str:
    indented = "\n".join(f"    {line}" for line in source.splitlines())
    probes = "\n".join(f"  p{i}: {{point: [{x} m, {y} m]}}" for i, (x, y) in enumerate(PROBES))
    return STRIP.format(source=indented, wave=wave, probes=probes)


def _probes(path: Path) -> list[float]:
    """Temperatures at the probes, read on rank 0 and shared."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    values = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            values = [float(r["temperature [K]"]) for r in csv.DictReader(stream)]
    found: list[float] = comm.bcast(values, root=0)
    return found


def _run_strip(
    name: str, source: str, wave: str, write_model: Callable[[str, str], Path], folder: Path
) -> tuple[Any, list[float]]:
    report = run(write_model(name, _strip(source, wave)), folder / name)
    assert report.ok, [str(p) for p in report.problems]
    return report, _probes(folder / name / "main_heat_probes.csv")


@pytest.mark.parametrize("wave", ["cos", "sin"])
def test_analytic_periodic_strip(
    wave: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    report, values = _run_strip(f"strip_{wave}", PRIMITIVE, wave, write_model, shared_dir)
    gaps = [v - _strip_exact(x, y, wave) for (x, y), v in zip(PROBES, values, strict=True)]
    largest = max(map(abs, gaps))
    print(f"periodic strip ({wave}), matching meshes: largest probe error {largest:.2e} K")
    assert largest < 1e-2, gaps  # the wave's amplitude is 12.7 K
    [entry] = report.manifest["engine"]["constraints"]
    assert entry["physics"] == "heat"
    assert (entry["study"], entry["step"], entry["masters"]) == ("main", 1, "matching")
    assert entry["constraints"][0]["translation_m"] == [1.0, 0.0]
    flows = {q.boundary for q in report.result.boundary_quantities} if report.result else set()
    assert not flows & {"left", "right"}  # no reaction on eliminated degrees of freedom


def _strip_file(folder: Path, level: int = 1) -> str:
    """Write ``strip<level>.msh`` (rank 0); return its name.

    The strip with ``8 level`` facets on the left and ``11 level`` on the right.
    """
    from mpi4py import MPI

    path = folder / f"strip{level}.msh"
    if MPI.COMM_WORLD.rank == 0 and not path.exists():
        import gmsh

        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            geo = gmsh.model.geo
            corners = [(0, 0), (LENGTH, 0), (LENGTH, HEIGHT), (0, HEIGHT)]
            points = [geo.addPoint(x, y, 0, 0.06 / level) for x, y in corners]
            bottom, right, top, left = (
                geo.addLine(points[i], points[(i + 1) % 4]) for i in range(4)
            )
            surface = geo.addPlaneSurface([geo.addCurveLoop([bottom, right, top, left])])
            geo.synchronize()
            gmsh.model.mesh.setTransfiniteCurve(left, 8 * level + 1)
            gmsh.model.mesh.setTransfiniteCurve(right, 11 * level + 1)
            for name, tag in (("bottom", bottom), ("right", right), ("top", top), ("left", left)):
                gmsh.model.addPhysicalGroup(1, [tag], name=name)
            gmsh.model.addPhysicalGroup(2, [surface], name="strip")
            gmsh.model.mesh.generate(2)
            gmsh.write(str(path))
        finally:
            gmsh.finalize()
    MPI.COMM_WORLD.barrier()
    return path.name


def test_non_matching_meshes_from_a_mesh_file(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    largest = []
    for level in (1, 2):
        mesh = _strip_file(shared_dir, level)
        report, values = _run_strip(
            f"strip_file{level}", f"mesh: {mesh}", "sin", write_model, shared_dir
        )
        [entry] = report.manifest["engine"]["constraints"]
        assert entry["masters"] == "interpolated"
        assert entry["constraints"][0]["largest_gap_m"] < 1e-12  # straight sides
        gaps = [v - _strip_exact(x, y, "sin") for (x, y), v in zip(PROBES, values, strict=True)]
        largest.append(max(map(abs, gaps)))
    print(f"periodic strip, non-matching meshes: largest probe errors {largest} K")
    assert largest[0] < 5e-2
    assert largest[1] < largest[0] / 4  # at least second order in h


def test_a_wrong_translation_is_refused(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = _strip(f"mesh: {_strip_file(shared_dir)}", "cos").replace(
        "translation: [1 m,", "translation: [0.9 m,"
    )
    report = run(write_model("strip_wrong", text), shared_dir / "wrong")
    assert not report.ok
    message = " ".join(str(p) for p in report.problems)
    assert "constraint strip_x: the translation does not map right onto left" in message
    assert "largest gap 0.1 m" in message


def test_a_transient_step_is_refused_until_its_pull_request(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = (
        _strip(PRIMITIVE, "cos")
        .replace(
            "thermal_conductivity: 2 W/(m*K)",
            "thermal_conductivity: 2 W/(m*K), density: 1 kg/m^3, heat_capacity: 1 J/(kg*K)",
        )
        .replace("    sources:", "    initial: {temperature: 300 K}\n    sources:")
        .replace("{type: stationary}", "{type: transient, span: {end: 1 s, step: 0.5 s}}")
    )
    report = run(write_model("strip_transient", text), shared_dir / "transient")
    assert not report.ok
    message = " ".join(str(p) for p in report.problems)
    assert "periodic constraint strip_x on physics heat: a transient step is not supported" in (
        message
    )
