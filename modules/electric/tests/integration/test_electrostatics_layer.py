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
- **Transient steps** (quasi-static): the 1D series with the potential ramped in time, solved
  at each instant with the thickness and the permittivity of that instant: charge on every
  cut and energies at every output instant, the first included; P1 and P2, each scheme. In 2D
  and 3D, plates with the same series, and in 2D a potential that varies along the layer,
  equal at each instant to a stationary step with the data of that instant.
- **Floating conductors and terminals**, on the block system: a metal plate between a
  dielectric with a layer and one without (1D), its potential from its charge and the series
  capacitances, and the closed-form 3 x 3 capacitance matrix, symmetric, rows adding up to
  zero; plates that touch both sides of the layer (2D), whose charge is the sum over the
  sides; concentric spheres with a charged inner one.
- Refused with a message: a surface charge on the layer itself, a floating conductor or the
  capacitance matrix with a layer that varies within the step.

Floating conductors in transient steps: ``test_electrostatics_floating_transient.py``.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import itertools
import math
import re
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


# --------------------------------------------------------------- transient steps
TIMES = (0.0, 0.25, 0.5, 0.75, 1.0)  # s
GROWING = (
    '{expression: "50[um]*(1 + 2*t/1[s])"}',
    '{expression: "3 + t/1[s]"}',
)


def _ramp(t: float) -> float:
    """Potential of the electrode, in V, at t in s."""
    return 2.0 + 8.0 * t


def _transient(name: str, degree: int, more: str = "", growing: bool = False) -> str:
    text = SERIES.format(name=name, between="first, second", degree=degree)
    changes = {
        "electric_potential: 10 V}": 'electric_potential: {expression: "2[V] + 8[V/s]*t"}}',
        "{type: stationary}": f"{{type: transient, span: {{end: 1 s, step: 0.25 s}}{more}}}",
        "probes:": "output: {boundary_series: true}\nprobes:",
    }
    if growing:
        changes["thickness: 50 um"] = f"thickness: {GROWING[0]}"
        changes["relative_permittivity: 3}\n"] = f"relative_permittivity: {GROWING[1]}}}\n"
    for old, new in changes.items():
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


def _series(path: Path) -> dict[tuple[str, str, str], dict[float, float]]:
    """Boundary series of a run: values by instant, for each quantity, boundary and ``from``."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    found: dict[tuple[str, str, str], dict[float, float]] = {}
    for row in comm.bcast(rows, root=0):
        key = (row["quantity"], row["boundary"], row["from"])
        found.setdefault(key, {})[float(row["time [s]"])] = float(row["value"])
    return found


@pytest.mark.parametrize("degree", [1, 2])
@pytest.mark.parametrize(
    ("more", "growing"),
    [
        (", scheme: backward_euler", False),
        (", scheme: crank_nicolson", False),
        (", adaptive: {tolerance: 0.001}", False),
        (", solver: {relative_tolerance: 1e-12}", True),
    ],
    ids=["backward_euler", "crank_nicolson", "adaptive", "growing"],
)
def test_a_transient_step_follows_the_series_at_every_instant(
    more: str,
    growing: bool,
    degree: int,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    out = shared_dir / "ramped_out"
    result = _run(write_model("ramped", _transient("ramped", degree, more, growing)), out)

    def layer(t: float) -> float:
        """``d / (eps0 eps_l)`` at t, in m^2/F."""
        return FILM * (1 + 2 * t) / (EPS0 * (3 + t)) if growing else FILM / (EPS0 * E_FILM)

    def charge(t: float) -> float:
        return _ramp(t) / (D1 / (EPS0 * E1) + layer(t) + D2 / (EPS0 * E2))

    found = _series(out / "main_es_boundaries.csv")
    expected: dict[tuple[str, str, str], Callable[[float], float]] = {
        ("charge", "left", ""): charge,
        ("charge", "right", ""): lambda t: -charge(t),
        ("charge", "joint", "first"): lambda t: -charge(t),
        ("charge", "joint", "second"): charge,
        ("layer_energy", "joint", "first"): lambda t: charge(t) ** 2 * layer(t) / 2,
    }
    worst = 0.0
    for key, exact in expected.items():
        assert sorted(found[key]) == pytest.approx(TIMES)
        worst = max(worst, *(abs(v / exact(t) - 1) for t, v in found[key].items()))
    print(f"P{degree}{more}: largest relative error of charge and layer energy {worst:.2e}")
    assert worst < 1e-9
    rows = probe_rows(out / "main_es_probes.csv")
    assert {float(r["time [s]"]) for r in rows} == set(TIMES)
    for row in rows:
        t = float(row["time [s]"])
        q = charge(t)
        in_first = row["probe"] == "before"
        exact_v = _ramp(t) - q * 1.999e-3 / (EPS0 * E1) if in_first else q * 2.999e-3 / EPS0 / E2
        assert float(row["electric_potential [V]"]) == pytest.approx(exact_v, rel=1e-9)
    energy = _energy(result)  # at the end of the step
    assert energy[None] + charge(1.0) ** 2 * layer(1.0) / 2 == pytest.approx(
        charge(1.0) * _ramp(1.0) / 2, rel=1e-9
    )


BLOCKS = """\
schema_version: 1
name: blocks
geometry:
  space: SPACE
  regions: [first, second]
  boundaries: [left, right]
  interfaces:
    joint: {between: [first, second]}
  source:
    shapes:
      a: {primitive: SHAPE, origin: [0 mm, 0 mmMORE], size: [2 mm, 1 mmSIDE]}
      b: {primitive: SHAPE, origin: [2 mm, 0 mmMORE], size: [3 mm, 1 mmSIDE]}
    regions: {first: a, second: b}
    boundaries: {left: a.xmin, right: b.xmax}
mesh: {max_size: 0.5 mm}
materials:
  a: {regions: first, properties: {relative_permittivity: 2}}
  b: {regions: second, properties: {relative_permittivity: 5}}
physics:
  es:
    type: electrostatics
    boundary_conditions:
      - {type: electric_potential, boundaries: left,
         electric_potential: {expression: "2[V] + 8[V/s]*t"}}
      - {type: ground, boundaries: right}
      - {type: thin_dielectric_layer, boundaries: joint, thickness: THICKNESS,
         relative_permittivity: PERMITTIVITY}
studies:
  main: {steps: [{type: transient, span: {end: 1 s, step: 0.25 s},
                  solver: {relative_tolerance: 1e-12}}]}
output: {boundary_series: true}
"""


@pytest.mark.parametrize("growing", [False, True], ids=["constant", "growing"])
@pytest.mark.parametrize("space", ["2d", "3d"])
def test_plates_with_a_layer_in_a_transient_step(
    space: str, growing: bool, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    solid = space == "3d"
    changes = {
        "SPACE": space,
        "SHAPE": "box" if solid else "rectangle",
        "MORE": ", 0 mm" if solid else "",
        "SIDE": ", 1 mm" if solid else "",
        "THICKNESS": GROWING[0] if growing else "50 um",
        "PERMITTIVITY": GROWING[1] if growing else "3",
    }
    text = BLOCKS
    for old, new in changes.items():
        text = text.replace(old, new)
    _run(write_model("blocks", text), shared_dir / "blocks_out")
    found = _series(shared_dir / "blocks_out" / "main_es_boundaries.csv")
    section = 1e-6 if solid else 1e-3  # m^2, or m (per metre of depth)
    worst = 0.0
    for t in TIMES:
        film = FILM * (1 + 2 * t) / (3 + t) if growing else FILM / E_FILM
        charge = section * EPS0 * _ramp(t) / (D1 / E1 + film + D2 / E2)
        energy = charge**2 * film / (2 * EPS0 * section)
        errors = (
            found["charge", "left", ""][t] / charge - 1,
            found["charge", "right", ""][t] / -charge - 1,
            found["charge", "joint", "second"][t] / charge - 1,
            found["layer_energy", "joint", "first"][t] / energy - 1,
        )
        worst = max(worst, *map(abs, errors))
    print(f"{space}, growing {growing}: charge and layer energy to {worst:.1e}")
    assert worst < 1e-9


def test_a_potential_along_the_layer_at_each_instant(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """2D: the transient step equals a stationary one with the data of each instant."""
    conditions = [
        "{type: electric_potential, boundaries: west, "
        'electric_potential: {expression: "2[V] + cos(pi*y/1[m])*cos(NOW/1[s])*1[V]"}}',
        "{type: ground, boundaries: east}",
        '{type: thin_dielectric_layer, boundaries: joint, thickness: {expression: "1[mm] + '
        'NOW*1[mm/s]"}, relative_permittivity: {expression: "2e-3 + 1e-3*(NOW/1[s])*y/1[m]"}}',
    ]
    text = _squares("along", 2, 0.1, conditions, (1.0, 3.0)) + "\n"
    text = text.replace("formats: []", "formats: [], boundary_series: true")
    step = "transient, span: {end: 1 s, step: 0.5 s}, solver: {relative_tolerance: 1e-12}"
    moving = text.replace("NOW", "t").replace("stationary", step)
    _run(write_model("along", moving), shared_dir / "along")
    found = _series(shared_dir / "along" / "main_es_boundaries.csv")
    worst = 0.0
    for t in (0.0, 0.5, 1.0):
        name = f"along_{round(10 * t)}"
        steady = _run(write_model(name, text.replace("NOW", f"{t!r}[s]")), shared_dir / name)
        [energy] = _boundary(steady, "layer_energy").values()
        charge = _boundary(steady, "charge")["west", None]
        worst = max(
            worst,
            abs(found["layer_energy", "joint", "left"][t] / energy - 1),
            abs(found["charge", "west", ""][t] / charge - 1),
        )
    print(f"potential along the layer: largest difference {worst:.1e}")
    assert worst < 1e-9


# -------------------------------------------------- floating conductors and terminals
PLATE = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [first, second, metal, third]
  boundaries: [left, right]
  interfaces:
    joint: {{between: [{between}]}}
    face_1: {{between: [second, metal]}}
    face_2: {{between: [metal, third]}}
  source:
    primitive: interval
    layers: {{first: 2 mm, second: 3 mm, metal: 1 mm, third: 4 mm}}
    sides: {{left: xmin, right: xmax}}
mesh: {{max_size: 0.5 mm}}
materials:
  a: {{regions: first, properties: {{relative_permittivity: 2}}}}
  b: {{regions: second, properties: {{relative_permittivity: 5}}}}
  c: {{regions: third, properties: {{relative_permittivity: 4}}}}
physics:
  es:
    type: electrostatics
    regions: [first, second, third]
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: left, electric_potential: 10 V{left}}}
      - {{type: ground, boundaries: right{right}}}
      - {{type: floating_potential, boundaries: [face_1, face_2]{plate}}}
      - {{type: thin_dielectric_layer, boundaries: joint, thickness: 50 um,
          relative_permittivity: 3}}
studies:
  main: {{steps: [{{type: {step}}}]}}
"""
C_1 = EPS0 / (D1 / E1 + FILM / E_FILM + D2 / E2)  # F/m^2, first + layer + second
C_2 = EPS0 * 4.0 / 4e-3  # F/m^2, third


def _plate(name: str, degree: int = 1, between: str = "first, second", **more: str) -> str:
    given = {"left": "", "right": "", "plate": "", "step": "stationary", **more}
    return PLATE.format(name=name, degree=degree, between=between, **given)


def _floating(result: Any) -> list[float]:
    """Potentials of the floating conductors, from the run's notes, in V."""
    pattern = re.compile(r"floating conductor \(.*\) at (\S+) V")
    return [float(m.group(1)) for n in result.info["notes"] if (m := pattern.search(n))]


def _matrix(result: Any) -> dict[str, Any]:
    [entry] = [m for m in result.info["matrices"] if m["name"] == "capacitance_matrix"]
    assert entry["symmetry_error"] < 1e-12
    return entry


def _close(found: list[list[float]], expected: list[list[float]], rel: float) -> None:
    scale = max(abs(x) for row in expected for x in row)
    worst = max(
        abs(got - want) / scale
        for rows in zip(found, expected, strict=True)
        for got, want in zip(*rows, strict=True)
    )
    print(f"capacitance matrix: largest error {worst:.2e} of the largest entry")
    assert worst < rel


@pytest.mark.parametrize("degree", [1, 2])
@pytest.mark.parametrize("charge", [0.0, 3e-8])
@pytest.mark.parametrize("between", ["first, second", "second, first"])
def test_floating_plate_next_to_a_thin_layer(
    between: str,
    charge: float,
    degree: int,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    """``C1 (V_f - U) + C2 V_f = Q``, ``C1`` with the layer in series."""
    plate = f", charge: {charge} C" if charge else ""
    path = write_model("plate", _plate("plate", degree, between, plate=plate))
    result = _run(path, shared_dir / "plate_out")
    exact = (C_1 * U + charge) / (C_1 + C_2)
    [potential] = _floating(result)
    print(f"floating plate Q={charge}: V_f/exact - 1 = {potential / exact - 1:.2e}")
    assert potential == pytest.approx(exact, rel=1e-10)
    charges = _boundary(result, "charge")
    q_1, q_2 = C_1 * (U - exact), C_2 * exact  # C/m^2 through each dielectric
    assert charges["left", None] == pytest.approx(q_1, rel=1e-9)
    assert charges["right", None] == pytest.approx(-q_2, rel=1e-9)
    assert charges["joint", "second"] == pytest.approx(q_1, rel=1e-9)
    on_plate = sum(v for (b, _), v in charges.items() if b in ("face_1", "face_2"))
    assert on_plate == pytest.approx(charge, abs=1e-10 * abs(q_2))
    [stored] = _boundary(result, "layer_energy").values()
    assert stored == pytest.approx(q_1**2 * FILM / (2 * EPS0 * E_FILM), rel=1e-9)


@pytest.mark.parametrize("degree", [1, 2])
def test_capacitance_matrix_with_a_thin_layer(
    degree: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = _plate("three", degree, left=", terminal: a", right=", terminal: b")
    result = _run(write_model("two", text), shared_dir / "two_out")  # the plate floats
    series = C_1 * C_2 / (C_1 + C_2)
    entry = _matrix(result)
    assert entry["unit"] == "F/m^2"
    _close(entry["values"], [[series, -series], [-series, series]], 1e-10)
    assert entry["two_terminal_capacitance"] == pytest.approx(series, rel=1e-10)
    assert _floating(result) == [pytest.approx(C_1 * U / (C_1 + C_2), rel=1e-10)]
    text = _plate(
        "three", degree, left=", terminal: a", right=", terminal: b", plate=", terminal: m"
    )
    out = shared_dir / "three_out"
    entry = _matrix(_run(write_model("three", text), out))
    assert entry["rows"] == ["a", "b", "m"]
    exact = [[C_1, 0.0, -C_1], [0.0, C_2, -C_2], [-C_1, -C_2, C_1 + C_2]]
    _close(entry["values"], exact, 1e-10)
    assert entry["ground_capacitance"] == pytest.approx([0, 0, 0], abs=1e-10 * C_1)
    assert Path(entry["file"]) == out / "main_es_capacitance_matrix.csv"


def test_a_transient_step_reports_the_capacitance_matrix(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = _transient("ramped_matrix", 1).replace('t"}}', 't"}, terminal: a}')
    assert "terminal: a" in text
    result = _run(write_model("ramped_matrix", text), shared_dir / "ramped_matrix_out")
    assert _matrix(result)["values"] == [[pytest.approx(C_1, rel=1e-10)]]
    assert _boundary(result, "charge")["left", None] == pytest.approx(C_1 * U, rel=1e-10)


@pytest.mark.parametrize("degree", [1, 2])
def test_plates_that_touch_both_sides_of_a_layer(
    degree: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """2D: ``C = eps0 (1 + 3)`` F/m; the potential is ``V_f y`` in both squares, no jump."""
    charge = 2e-10  # C/m
    conditions = [
        "{type: floating_potential, boundaries: north, terminal: top, charge: 2e-10 C}",
        "{type: ground, boundaries: south, terminal: bottom}",
        "{type: thin_dielectric_layer, boundaries: joint, thickness: 1 mm, "
        "relative_permittivity: 2e-3}",
    ]
    text = _squares("shared", degree, 0.2, conditions, (1.0, 3.0))
    result = _run(write_model("shared", text), shared_dir / "shared_out")
    c = 4 * EPS0
    entry = _matrix(result)
    assert entry["unit"] == "F/m"
    _close(entry["values"], [[c, -c], [-c, c]], 1e-10)
    assert _floating(result) == [pytest.approx(charge / c, rel=1e-10)]
    charges = _boundary(result, "charge")
    assert charges["north", None] == pytest.approx(charge, rel=1e-10)
    assert charges["south", None] == pytest.approx(-charge, rel=1e-10)
    assert charges["joint", "left"] == pytest.approx(0.0, abs=1e-10 * charge)


def test_charged_floating_sphere_with_a_layer(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    held = "{type: electric_potential, boundaries: inner, electric_potential: 10 V}"
    floating = "{type: floating_potential, boundaries: inner, charge: 1e-12 C, terminal: a}"
    assert held in SPHERES
    text = SPHERES.replace(held, floating)
    result = _run(write_model("spheres_floating", text), shared_dir / "spheres_floating")
    r1, r2, r3, d = 1e-3, 2e-3, 4e-3, 1e-4
    elastance = (1 / r1 - 1 / r2) / 2.0 + d / r2**2 + (1 / r2 - 1 / r3) / 5.0  # 1/m
    capacitance = 4 * math.pi * EPS0 / elastance
    [potential] = _floating(result)
    [[found]] = _matrix(result)["values"]
    print(f"floating sphere: V_f/exact - 1 = {potential * capacitance / 1e-12 - 1:.2e}")
    assert found == pytest.approx(capacitance, rel=1e-3)
    assert potential == pytest.approx(1e-12 / found, rel=1e-10)
    assert _boundary(result, "charge")["inner", None] == pytest.approx(1e-12, rel=1e-9)


def _problems(path: Path) -> str:
    return " ".join(str(p) for p in validate(path).problems)


def test_what_a_thin_layer_refuses(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    floating = _plate("floating", step="transient, span: {end: 1 s, step: 0.5 s}")
    assert validate(write_model("layer_floating", floating)).ok
    thicker = floating.replace("thickness: 50 um", f"thickness: {GROWING[0]}")
    path = write_model("layer_floating_growing", thicker)
    assert "one matrix for the whole step" in _problems(path)
    assert not run(path, shared_dir / "layer_floating_growing").ok
    growing = _transient("growing", 1, growing=True)
    terminal = growing.replace("boundaries: right}", "boundaries: right, terminal: t}")
    path = write_model("layer_terminal", terminal)
    assert "computed once per step" in _problems(path)
    assert not run(path, shared_dir / "layer_terminal").ok
    tabulated = _plate("nonlinear").replace(
        "relative_permittivity: 5}",
        'relative_permittivity: {expression: "5 + electric_potential/1[V]"}}',
    )
    report = run(write_model("layer_nonlinear", tabulated), shared_dir / "layer_nonlinear")
    assert "needs a linear problem" in " ".join(str(p) for p in report.problems)
    text = SERIES.format(name="refused", between="first, second", degree=1)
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
