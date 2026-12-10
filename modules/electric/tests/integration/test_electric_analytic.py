"""Closed-form electric currents through ``omphys run`` (ADR 0018, verification plan).

- Bar with a voltage between its ends, in 1D, 2D and 3D: R = L / (sigma A), so the
  boundary ``current`` is U sigma A / L (out through the grounded end, in through
  the other), in A/m^2, A/m or A by dimension.
- Bar fed with a normal current density J at one end: the current out of the
  grounded end is J A and the fed end sits at J L / sigma.
- Two layers in series (1D): j = U / (L1 / sigma1 + L2 / sigma2) and the
  junction at U - j L1 / sigma1.
- Uniform current source in a bar grounded at both ends: Q L / 2 leaves each end
  (exactly, consistent current) and the middle is at Q L^2 / (8 sigma) (P2 exact).
- Coaxial cylinders (2d_axisymmetric): V(r) = V1 ln(r2 / r) / ln(r2 / r1) and
  I = 2 pi sigma H V1 / ln(r2 / r1).
- Conductivity tabulated in the potential, linear (Kirchhoff): j = (1/L) times
  the integral of sigma(V) dV from 0 to U, exact at the nodes in 1D.
- The derived field ``current_density`` (J = -sigma grad V, A/m^2): sigma U / L
  along the bar and zero across, in 1D, 2D and 3D, P1 and P2 (to round-off), and
  the Kirchhoff j with sigma(V) (to 1e-9).

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.application.ports.simulation import BoundaryQuantity
from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

SIGMA = 5.0e6  # S/m
L = 0.1  # m

BAR = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [bar]
  boundaries: [terminal, ground_end]
  source:
    primitive: {primitive}
    size: {size}
    sides: {{terminal: xmin, ground_end: xmax}}
mesh: {{max_size: {max_size}}}
materials:
  m: {{regions: bar, properties: {{electrical_conductivity: {sigma}}}}}
physics:
  electric:
    type: electric_currents
    discretization: {{degree: {degree}}}
    boundary_conditions:
{conditions}
{extra}
studies:
  main: {{steps: [{step}]}}
{probes}
"""

GEOMETRIES = {  # primitive, size, max_size, area of an end (1 in 1D, depth 1 m in 2D)
    "1d": ("interval", "[10 cm]", "1 cm", 1.0),
    "2d": ("rectangle", "[10 cm, 4 cm]", "1 cm", 0.04),
    "3d": ("box", "[10 cm, 4 cm, 2 cm]", "1 cm", 0.04 * 0.02),
}
UNITS = {"1d": "A/m^2", "2d": "A/m", "3d": "A"}


def _bar(
    name: str,
    space: str,
    conditions: list[str],
    extra: str = "",
    degree: int = 1,
    sigma: str = f"{SIGMA} S/m",
    step: str = "{type: stationary}",
    probes: str = "",
) -> str:
    primitive, size, max_size, _ = GEOMETRIES[space]
    return BAR.format(
        name=name,
        space=space,
        primitive=primitive,
        size=size,
        max_size=max_size,
        sigma=sigma,
        degree=degree,
        conditions="\n".join(f"      - {c}" for c in conditions),
        extra=extra,
        step=step,
        probes=probes,
    )


def _currents(path: Path, out: Path) -> tuple[dict[str, BoundaryQuantity], float, float]:
    """Run a model; return the currents by boundary and the potential's range (V)."""
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    found: dict[str, BoundaryQuantity] = {}
    for q in report.result.boundary_quantities:
        assert (q.physics, q.name) == ("electric", "current")
        found[q.boundary] = q
    [field] = [f for f in report.result.fields if f.name == "electric_potential"]
    return found, field.minimum, field.maximum


@pytest.mark.parametrize("space", ["1d", "2d", "3d"])
def test_bar_resistance_gives_the_current(
    space: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    voltage = 0.02
    conditions = [
        f"{{type: electric_potential, boundaries: terminal, electric_potential: {voltage} V}}",
        "{type: ground, boundaries: ground_end}",
    ]
    name = f"bar_{space}"
    currents, low, high = _currents(write_model(name, _bar(name, space, conditions)), shared_dir)
    area = GEOMETRIES[space][3]
    expected = voltage / (L / (SIGMA * area))  # U / R
    print(f"bar {space}: {currents['ground_end'].value!r} {UNITS[space]}, exact {expected!r}")
    assert currents["ground_end"].value == pytest.approx(expected, rel=1e-10)
    assert currents["terminal"].value == pytest.approx(-expected, rel=1e-10)
    assert currents["ground_end"].unit == UNITS[space]
    assert (low, high) == pytest.approx((0.0, voltage), abs=1e-14)


@pytest.mark.parametrize("space", ["1d", "2d", "3d"])
@pytest.mark.parametrize("degree", [1, 2])
def test_bar_current_density_field(
    space: str, degree: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    # J = -sigma grad V = sigma U / L along x, zero across: the derived field
    # current_density (A/m^2 in every dimension, DG of degree p - 1) holds it to
    # round-off, and is written to a file (P2: also the lossless VTX folder).
    voltage = 0.02
    conditions = [
        f"{{type: electric_potential, boundaries: terminal, electric_potential: {voltage} V}}",
        "{type: ground, boundaries: ground_end}",
    ]
    name = f"density_{space}_p{degree}"
    out = shared_dir / name
    report = run(write_model(name, _bar(name, space, conditions, degree=degree)), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    fields = {f.name: f for f in report.result.fields}
    density = fields["current_density"]
    expected = SIGMA * voltage / L
    print(f"J {space} P{degree}: {density.minimum!r} to {density.maximum!r}, exact {expected!r}")
    assert density.unit == "A/m^2"
    assert density.maximum == pytest.approx(expected, rel=1e-12)
    low = expected if space == "1d" else 0.0  # the cross components are zero
    assert density.minimum == pytest.approx(low, abs=1e-12 * expected)
    assert (out / "main_electric_current_density.xdmf").is_file()
    assert (out / "main_electric_current_density.bp").exists() is (degree > 1)


def test_bar_fed_with_a_current_density(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    density = 2.0e6  # A/m^2
    conditions = [
        "{type: normal_current_density, boundaries: terminal, "
        f"current_density: {density} A/m^2}}",
        "{type: ground, boundaries: ground_end}",
    ]
    currents, low, high = _currents(write_model("fed", _bar("fed", "3d", conditions)), shared_dir)
    area = GEOMETRIES["3d"][3]
    assert currents["ground_end"].value == pytest.approx(density * area, rel=1e-10)
    assert currents["terminal"].value == pytest.approx(-density * area, rel=1e-10)
    assert high == pytest.approx(density * L / SIGMA, rel=1e-10)
    assert low == pytest.approx(0.0, abs=1e-14)


LAYERS = """\
schema_version: 1
name: layers
geometry:
  space: 1d
  regions: [copper, steel]
  boundaries: [terminal, ground_end]
  source:
    primitive: interval
    layers: {copper: 10 mm, steel: 20 mm}
    sides: {terminal: xmin, ground_end: xmax}
mesh: {max_size: 2 mm}
materials:
  cu: {regions: copper, properties: {electrical_conductivity: 5.96e7 S/m}}
  st: {regions: steel, properties: {electrical_conductivity: 1.45e6 S/m}}
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: electric_potential, boundaries: terminal, electric_potential: 1 mV}
      - {type: ground, boundaries: ground_end}
studies:
  main: {steps: [{type: stationary}]}
probes:
  junction: {point: [10 mm]}
"""


def test_layers_in_series(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    voltage, l1, l2, s1, s2 = 1e-3, 0.01, 0.02, 5.96e7, 1.45e6
    out = shared_dir / "layers"
    currents, _, _ = _currents(write_model("layers", LAYERS), out)
    density = voltage / (l1 / s1 + l2 / s2)
    assert currents["ground_end"].value == pytest.approx(density, rel=1e-10)
    assert currents["terminal"].value == pytest.approx(-density, rel=1e-10)
    [row] = probe_rows(out / "main_electric_probes.csv")
    junction = float(row["electric_potential [V]"])
    assert junction == pytest.approx(voltage - density * l1 / s1, rel=1e-10)


def test_uniform_source_leaves_through_both_ends(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    source, sigma = 1.0e8, 100.0  # A/m^3, S/m
    conditions = ["{type: ground, boundaries: [terminal, ground_end]}"]
    extra = (
        f"    sources: [{{type: current_source, regions: bar, current_source: {source} A/m^3}}]"
    )
    text = _bar("source", "1d", conditions, extra, degree=2, sigma=f"{sigma} S/m")
    currents, low, high = _currents(write_model("source", text), shared_dir)
    assert currents["terminal"].value == pytest.approx(source * L / 2, rel=1e-12)
    assert currents["ground_end"].value == pytest.approx(source * L / 2, rel=1e-12)
    assert high == pytest.approx(source * L**2 / (8 * sigma), rel=1e-10)
    assert low == pytest.approx(0.0, abs=1e-12)


COAX = """\
schema_version: 1
name: coax{degree}
geometry:
  space: 2d_axisymmetric
  regions: [dielectric]
  boundaries: [inner, outer]
  source:
    primitive: rectangle
    origin: [1 mm, 0 m]
    size: [4 mm, 2 mm]
    sides: {{inner: xmin, outer: xmax}}
mesh: {{max_size: {max_size}}}
materials:
  m: {{regions: dielectric, properties: {{electrical_conductivity: 2 S/m}}}}
physics:
  electric:
    type: electric_currents
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: inner, electric_potential: 5 V}}
      - {{type: ground, boundaries: outer}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  middle: {{point: [3 mm, 1 mm]}}
"""


@pytest.mark.parametrize(("degree", "rel"), [(1, 5e-4), (2, 1e-7)])
def test_coaxial_cylinders_axisymmetric(
    degree: int,
    rel: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    r1, r2, height, sigma, v1 = 1e-3, 5e-3, 2e-3, 2.0, 5.0
    out = shared_dir / f"coax{degree}"
    path = write_model(f"coax{degree}", COAX.format(degree=degree, max_size="0.1 mm"))
    currents, _, _ = _currents(path, out)
    expected = 2 * math.pi * sigma * height * v1 / math.log(r2 / r1)
    [row] = probe_rows(out / "main_electric_probes.csv")
    middle = float(row["electric_potential [V]"])
    exact_middle = v1 * math.log(r2 / 3e-3) / math.log(r2 / r1)
    print(
        f"coax P{degree}: current {currents['outer'].value!r} A, exact {expected!r}; "
        f"V(3 mm) {middle!r}, exact {exact_middle!r}"
    )
    assert currents["outer"].unit == "A"
    assert currents["outer"].value == pytest.approx(expected, rel=rel)
    assert currents["inner"].value == pytest.approx(-expected, rel=rel)
    assert middle == pytest.approx(exact_middle, rel=rel)


@pytest.mark.parametrize("degree", [1, 2])
def test_conductivity_tabulated_in_the_potential(
    degree: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """sigma(V) linear from 1 S/m at 0 V to 3 S/m at 10 V: the integral to 10 V is 20 A/m."""
    conditions = [
        "{type: electric_potential, boundaries: terminal, electric_potential: 10 V}",
        "{type: ground, boundaries: ground_end}",
    ]
    sigma = "{table: {electric_potential: [0 V, 10 V], value: [1 S/m, 3 S/m]}}"
    step = "{type: stationary, solver: {relative_tolerance: 1e-12}}"
    name = f"kirchhoff{degree}"
    text = _bar(name, "1d", conditions, degree=degree, sigma=sigma, step=step)
    report = run(write_model(name, text), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    currents = {e["boundary"]: e["value"] for e in report.manifest["boundary_quantities"]}
    density = 20.0 / L
    assert currents["ground_end"] == pytest.approx(density, rel=1e-9)
    assert currents["terminal"] == pytest.approx(-density, rel=1e-9)
    [field] = [f for f in report.manifest["fields"] if f["name"] == "current_density"]
    print(f"kirchhoff P{degree}: J {field['min']!r} to {field['max']!r}, exact {density!r}")
    # The projection of sigma(V_h) dV_h/dx = d G(V_h)/dx (G the Kirchhoff transform)
    # holds the constant j (measured to 4e-15 with P1 and P2).
    assert field["min"] == pytest.approx(density, rel=1e-9)
    assert field["max"] == pytest.approx(density, rel=1e-9)
