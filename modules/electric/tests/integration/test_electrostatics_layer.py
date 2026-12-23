r"""Thin dielectric layers in electrostatics: a potential that jumps on an interface (ADR 0049).

- **Series capacitor, 1D** (2 mm of eps_r = 2 and 3 mm of eps_r = 5 around a 50 um layer of
  eps_r = 3): the charge ``Q = U / (d1/eps1 + d/eps_l + d2/eps2)`` on the electrodes and
  through the layer (each side), the jump ``Q d / eps_l``, the energy of each region and
  ``layer_energy``, which add up to ``Q U / 2``; P1 and P2, both orders of ``between``. The same
  series with the layer meshed as a region gives the same charge and energies.
- **Meshed layer in the limit, 2D**: two unit squares with a potential that varies along the
  interface, around a film of thickness ``d`` and ``eps_l = d / 0.5 m``: the energy with the film
  meshed converges to the one of the thin layer as ``d^2`` (the field along the film, which
  the condition leaves out).
- **MMS, 2D**: ``V_a = 10 V x sin(pi y)``, ``V_b = sin(pi y) (15 + 10/3 (x - 1)) V``, eps_r 1 and
  3, ``c_l = 2 eps_0 / m``: L2 rates p + 1, the charge through the layer to
  ``-20 eps_0 / pi`` C/m and the layer's energy to ``25 eps_0 / 2`` J/m.
- **Axisymmetric**: concentric spheres with a layer between two dielectric shells, against the
  resistances in series (``d / (eps_l 4 pi R^2)`` for the layer).
- Refused with a message: a transient step, a floating conductor or a terminal next to a
  layer, a surface charge on the layer itself.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run, validate

pytestmark = pytest.mark.integration

EPS0 = 8.8541878188e-12  # F/m
D1, D2, FILM = 2e-3, 3e-3, 50e-6  # m
E1, E2, E_FILM = 2.0, 5.0, 3.0
U = 10.0  # V

SERIES = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [first, second]
  boundaries: [left, right]
  interfaces:
    joint: {{between: [{between}]}}
  source:
    primitive: interval
    layers: {{first: 2 mm, second: 3 mm}}
    sides: {{left: xmin, right: xmax}}
mesh: {{max_size: 0.5 mm}}
materials:
  a: {{regions: first, properties: {{relative_permittivity: 2}}}}
  b: {{regions: second, properties: {{relative_permittivity: 5}}}}
physics:
  es:
    type: electrostatics
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: left, electric_potential: 10 V}}
      - {{type: ground, boundaries: right}}
      - {{type: thin_dielectric_layer, boundaries: joint, thickness: 50 um,
          relative_permittivity: 3}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  before: {{point: [1.999 mm]}}
  after: {{point: [2.001 mm]}}
"""

MESHED = """\
schema_version: 1
name: meshed_series
geometry:
  space: 1d
  regions: [first, film, second]
  boundaries: [left, right]
  source:
    primitive: interval
    layers: {first: 2 mm, film: 50 um, second: 3 mm}
    sides: {left: xmin, right: xmax}
mesh: {max_size: 0.5 mm}
materials:
  a: {regions: first, properties: {relative_permittivity: 2}}
  f: {regions: film, properties: {relative_permittivity: 3}}
  b: {regions: second, properties: {relative_permittivity: 5}}
physics:
  es:
    type: electrostatics
    boundary_conditions:
      - {type: electric_potential, boundaries: left, electric_potential: 10 V}
      - {type: ground, boundaries: right}
studies:
  main: {steps: [{type: stationary}]}
"""


def _run(path: Path, out: Path) -> Any:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    return report.result


def _boundary(result: Any, name: str) -> dict[tuple[str, str | None], float]:
    """Values of a boundary quantity by boundary and, on interfaces, the side it is seen from."""
    return {
        (q.boundary, None if q.sides is None else str(q.sides[0])): q.value
        for q in result.boundary_quantities
        if q.name == name
    }


def _energy(result: Any) -> dict[str | None, float]:
    return {q.region: q.value for q in result.region_quantities if q.name == "electric_energy"}


def _series_charge() -> float:
    """Charge per unit area of the series, in C/m^2."""
    return EPS0 * U / (D1 / E1 + FILM / E_FILM + D2 / E2)


@pytest.mark.parametrize(
    ("between", "degree"), [("first, second", 1), ("second, first", 1), ("first, second", 2)]
)
def test_series_capacitor_with_a_thin_layer(
    between: str,
    degree: int,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    name = f"layer_{between.split(',')[0]}_p{degree}"
    out = shared_dir / name
    text = SERIES.format(name=name, between=between, degree=degree)
    result = _run(write_model(name, text), out)
    q = _series_charge()
    charges = _boundary(result, "charge")
    print(f"{name}: Q {charges['left', None]!r}, exact {q!r}")
    assert charges["left", None] == pytest.approx(q, rel=1e-10)
    assert charges["right", None] == pytest.approx(-q, rel=1e-10)
    # D leaves the first region into the layer: seen from it, the far side holds -Q
    assert charges["joint", "first"] == pytest.approx(-q, rel=1e-10)
    assert charges["joint", "second"] == pytest.approx(q, rel=1e-10)
    rows = {r["probe"]: r for r in probe_rows(out / "main_es_probes.csv")}
    before = float(rows["before"]["electric_potential [V]"]) - q / (EPS0 * E1) * 1e-6
    after = float(rows["after"]["electric_potential [V]"]) + q / (EPS0 * E2) * 1e-6
    assert before - after == pytest.approx(q * FILM / (EPS0 * E_FILM), rel=1e-9)
    energy = _energy(result)
    [layer] = _boundary(result, "layer_energy").values()
    assert energy["first"] == pytest.approx(q**2 * D1 / (2 * EPS0 * E1), rel=1e-9)
    assert energy["second"] == pytest.approx(q**2 * D2 / (2 * EPS0 * E2), rel=1e-9)
    assert layer == pytest.approx(q**2 * FILM / (2 * EPS0 * E_FILM), rel=1e-9)
    assert energy[None] + layer == pytest.approx(q * U / 2, rel=1e-9)
    [quantity] = [x for x in result.boundary_quantities if x.name == "layer_energy"]
    assert quantity.unit == "J/m^2"


def test_the_meshed_layer_gives_the_same_series(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    result = _run(write_model("meshed_series", MESHED), shared_dir / "meshed_series")
    q = _series_charge()
    assert _boundary(result, "charge")["left", None] == pytest.approx(q, rel=1e-9)
    assert _energy(result)["film"] == pytest.approx(q**2 * FILM / (2 * EPS0 * E_FILM), rel=1e-9)


SQUARES = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [{regions}]
  boundaries: [west, east, south, north]
  interfaces: {{{interfaces}}}
  source:
    shapes:
{shapes}
    regions: {{{shape_regions}}}
    boundaries:
      west: a.xmin
      east: b.xmax
      south: [{south}]
      north: [{north}]
mesh: {{max_size: {size} m}}
materials:
{materials}
physics:
  es:
    type: electrostatics
    discretization: {{degree: {degree}}}
    boundary_conditions:
{conditions}
{sources}
studies:
  main: {{steps: [{{type: stationary}}]}}
output: {{formats: []}}
"""


def _squares(
    name: str,
    degree: int,
    size: float,
    conditions: list[str],
    permittivities: tuple[float, float],
    film: tuple[float, float] | None = None,
    sources: str = "",
) -> str:
    """Unit squares ``left`` and ``right`` side by side, with a ``film`` (d, eps_l) between."""
    d = 0.0 if film is None else film[0]
    boxes = {"a": ("left", 0.0, 1.0, permittivities[0])}
    if film is not None:
        boxes["f"] = ("film", 1.0, d, film[1])
    boxes["b"] = ("right", 1.0 + d, 1.0, permittivities[1])
    return SQUARES.format(
        name=name,
        degree=degree,
        size=size,
        regions=", ".join(region for region, *_ in boxes.values()),
        interfaces="" if film else "joint: {between: [left, right]}",
        shapes="\n".join(
            f"      {shape}: {{primitive: rectangle, origin: [{x!r} m, 0 m], "
            f"size: [{w!r} m, 1 m]}}"
            for shape, (_, x, w, _) in boxes.items()
        ),
        shape_regions=", ".join(f"{region}: {shape}" for shape, (region, *_) in boxes.items()),
        south=", ".join(f"{shape}.ymin" for shape in boxes),
        north=", ".join(f"{shape}.ymax" for shape in boxes),
        materials="\n".join(
            f"  m_{shape}: {{regions: {region}, properties: {{relative_permittivity: {eps!r}}}}}"
            for shape, (region, _, _, eps) in boxes.items()
        ),
        conditions="\n".join(f"      - {c}" for c in conditions),
        sources=sources,
    )


def test_a_meshed_layer_converges_to_the_thin_one(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """2D, potential varying along the interface: the energy differs by O(d^2)."""
    held = [
        "{type: electric_potential, boundaries: west, "
        'electric_potential: {expression: "2[V] + cos(pi*y/1[m])*1[V]"}}',
        "{type: ground, boundaries: east}",
    ]
    layer = (
        "{type: thin_dielectric_layer, boundaries: joint, thickness: 1 mm, "
        "relative_permittivity: 2e-3}"
    )  # c_l = 2 eps0 / m
    size, permittivities = 0.05, (1.0, 3.0)
    text = _squares("thin_2d", 2, size, [*held, layer], permittivities)
    result = _run(write_model("thin_2d", text), shared_dir / "thin_2d")
    [stored] = _boundary(result, "layer_energy").values()
    thin = _energy(result)[None] + stored
    differences = []
    for d in (0.2, 0.1, 0.05):
        name = f"film_{round(1000 * d)}"
        text = _squares(name, 2, size, held, permittivities, film=(d, 2 * d))
        meshed = _energy(_run(write_model(name, text), shared_dir / name))[None]
        differences.append(abs(meshed / thin - 1))
    rates = [math.log2(a / b) for a, b in itertools.pairwise(differences)]
    print(f"meshed film against thin layer: {differences}, rates {rates}")
    assert rates[-1] == pytest.approx(2.0, abs=0.2)
    assert differences[-1] < 2e-3


EXACT = "sin(pi*y/1[m])*if(x < 1[m], 10[V]*x/1[m], 15[V] + 10/3*(x/1[m] - 1)*1[V])"
SOURCES = f"""\
    sources:
      - type: space_charge_density
        regions: left
        space_charge_density:
          {{expression: "{EPS0!r}*10*pi^2*x/1[m]*sin(pi*y/1[m])*1[C/m^3]"}}
      - type: space_charge_density
        regions: right
        space_charge_density:
          {{expression: "{EPS0!r}*3*pi^2*(15 + 10/3*(x/1[m] - 1))*sin(pi*y/1[m])*1[C/m^3]"}}
"""


def _solve_mms(path: Path, degree: int) -> tuple[float, list[Any]]:
    """L2 error of the broken potential, in V m, and the boundary quantities."""
    import numpy as np
    import ufl
    import yaml
    from dolfinx import fem
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.backend import FenicsxSolverBackend
    from omphys.infrastructure.gmsh.mesher import GmshMesher

    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    model = report.model
    source = yaml.safe_load(path.read_text(encoding="utf-8"))["geometry"]["source"]
    meshed = GmshMesher().mesh(model, source, path.parent)
    states: dict[str, Any] = {}
    result = FenicsxSolverBackend()._solve_one(
        model,
        meshed,
        model.physics[0],
        model.studies[0].steps[0],
        path.parent / f"{path.stem}_out",
        "main_es",
        states,
    )
    field = states["es"]
    mesh = field.function_space.mesh
    x = ufl.SpatialCoordinate(mesh)
    right = 15.0 + 10.0 / 3.0 * (x[0] - 1.0)
    exact = ufl.sin(ufl.pi * x[1]) * ufl.conditional(ufl.lt(x[0], 1.0), 10 * x[0], right)
    dx = ufl.dx(domain=mesh, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((field - exact) ** 2 * dx))
    return float(np.sqrt(mesh.comm.allreduce(local, op=MPI.SUM))), list(result[4])


@pytest.mark.parametrize("degree", [1, 2])
def test_mms_with_a_thin_layer(degree: int, write_model: Callable[[str, str], Path]) -> None:
    conditions = [
        "{type: electric_potential, boundaries: [west, east, south, north], "
        f'electric_potential: {{expression: "{EXACT}"}}}}',
        "{type: thin_dielectric_layer, boundaries: joint, thickness: 1 mm, "
        "relative_permittivity: 2e-3}",
    ]
    errors, charges, energies = [], [], []
    for cells in (4, 8, 16):
        name = f"layer_mms_p{degree}_{cells}"
        text = _squares(name, degree, 1 / cells, conditions, (1.0, 3.0), sources=SOURCES)
        error, quantities = _solve_mms(write_model(name, text), degree)
        errors.append(error)
        charges.append(
            next(v for n, _, _, v, _, s in quantities if n == "charge" and s == ("left", "right"))
        )
        energies.append(next(v for n, _, _, v, _, _ in quantities if n == "layer_energy"))
    rates = [math.log2(a / b) for a, b in itertools.pairwise(errors)]
    print(f"layer MMS P{degree}: L2 errors {errors}, rates {rates}")
    assert rates[-1] == pytest.approx(degree + 1, abs=0.2), errors
    # D_x = -10 eps0 sin(pi y) C/m^2 leaves the left square; the charge has the other sign
    exact = 20 * EPS0 / math.pi
    print(f"layer MMS P{degree}: charge {[c / exact - 1 for c in charges]}")
    assert charges[-1] == pytest.approx(exact, rel=1e-2)
    assert abs(charges[-1] - exact) < abs(charges[0] - exact) / 4
    assert energies[-1] == pytest.approx(12.5 * EPS0, rel=1e-2)  # (1/2) 2 eps0 25 sin^2


SPHERES = """\
schema_version: 1
name: spheres_layer
geometry:
  space: 2d_axisymmetric
  regions: [core, shell]
  boundaries: [inner, outer]
  interfaces:
    film: {between: [core, shell]}
  source:
    primitive: disk
    inner_radius: 1 mm
    layers: {core: 1 mm, shell: 2 mm}
    sides: {inner: inner, outer: outer}
mesh: {max_size: 0.05 mm}
materials:
  a: {regions: core, properties: {relative_permittivity: 2}}
  b: {regions: shell, properties: {relative_permittivity: 5}}
physics:
  es:
    type: electrostatics
    discretization: {degree: 2}
    boundary_conditions:
      - {type: electric_potential, boundaries: inner, electric_potential: 10 V}
      - {type: ground, boundaries: outer}
      - {type: thin_dielectric_layer, boundaries: film, thickness: 0.1 mm,
         relative_permittivity: 1}
studies:
  main: {steps: [{type: stationary}]}
"""


def test_concentric_spheres_with_a_layer(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    result = _run(write_model("spheres_layer", SPHERES), shared_dir / "spheres_layer")
    r1, r2, r3, d = 1e-3, 2e-3, 4e-3, 1e-4
    elastance = (1 / r1 - 1 / r2) / 2.0 + d / r2**2 + (1 / r2 - 1 / r3) / 5.0  # 1/m
    exact = 4 * math.pi * EPS0 * U / elastance
    charges = _boundary(result, "charge")
    print(f"spheres with a layer: Q/exact - 1 = {charges['inner', None] / exact - 1:.2e}")
    assert charges["inner", None] == pytest.approx(exact, rel=1e-3)
    assert charges["film", "core"] == pytest.approx(-charges["inner", None], rel=1e-8)
    assert charges["outer", None] == pytest.approx(-charges["inner", None], rel=1e-8)


def _problems(path: Path) -> str:
    return " ".join(str(p) for p in validate(path).problems)


def test_what_a_thin_layer_refuses(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = SERIES.format(name="refused", between="first, second", degree=1)
    transient = "{type: transient, span: {end: 1 s, step: 0.5 s}}"
    assert "stationary steps only" in _problems(
        write_model("layer_transient", text.replace("{type: stationary}", transient))
    )
    floating = text.replace(
        "{type: ground, boundaries: right}", "{type: floating_potential, boundaries: right}"
    )
    assert "not solved together" in _problems(write_model("layer_floating", floating))
    terminal = text.replace("boundaries: right}", "boundaries: right, terminal: t}")
    assert "not solved together" in _problems(write_model("layer_terminal", terminal))
    charged = text.replace(
        "      - {type: ground, boundaries: right}\n",
        "      - {type: ground, boundaries: right}\n"
        "      - {type: surface_charge_density, boundaries: joint, "
        "surface_charge_density: 1e-9 C/m^2}\n",
    )
    assert charged != text
    report = run(write_model("layer_charged", charged), shared_dir / "layer_charged")
    assert not report.ok
    print([str(p) for p in report.problems])
    assert "joint" in " ".join(str(p) for p in report.problems)
