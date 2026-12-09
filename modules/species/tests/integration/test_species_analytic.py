"""Closed-form species transport through ``omphys run`` (CLAUDE.md, rule 6).

- Diffusion into a semi-infinite medium from a fixed concentration (transient):
  c = c0 erfc(x / (2 sqrt(D t))), and the molar flow into it, c0 sqrt(D / (pi t)).
- Steady diffusion-reaction in a slab, fixed concentration at one face and
  impermeable at the other: c = c0 cosh(m (L - x)) / cosh(m L), m = sqrt(k / D),
  with the flow D c0 m tanh(m L) consumed inside.
- Steady advection-diffusion in 1D between two fixed concentrations:
  c = (e^Pe - e^(Pe x / L)) / (e^Pe - 1); Galerkin at a low cell Péclet number,
  and at a high one SUPG (exact at the nodes) against plain Galerkin (oscillates);
  SUPG on by default (no ``streamline_stabilization``) gives the explicit factor 1,
  also at the low Péclet number.
- Slab with mass transfer at one face (1D, 2D, 3D, so the flow units); slab fed
  with a molar flux; uniform production between two faces at zero concentration
  (R L / 2 per face, P2 exact); radial diffusion through a cylindrical shell
  (2d_axisymmetric); advection with an outflow and a reaction (Danckwerts).
- Coefficients that depend on time go through Newton's method and give the
  same solution; SUPG with a time-dependent velocity in a transient is refused when
  asked for and off by default (the Danckwerts case with ``u(t)``).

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

COLUMN = "concentration [mol/m**3]"

BAR = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [bar]
  boundaries: [left, right]
  source:
    primitive: {primitive}
    size: {size}
    sides: {{left: xmin, right: xmax}}
mesh: {{max_size: {max_size}}}
materials:
  m: {{regions: bar, properties: {{diffusivity: {diffusivity} m^2/s}}}}
physics:
  species:
    type: species_transport
    discretization: {{degree: {degree}}}
    boundary_conditions:
{conditions}
{extra}
studies:
  main: {{steps: [{step}]}}
{probes}
"""

GEOMETRIES = {  # primitive, size, area of an end (1 in 1D, depth 1 m in 2D)
    "1d": ("interval", "[{length}]", 1.0),
    "2d": ("rectangle", "[{length}, 4 cm]", 0.04),
    "3d": ("box", "[{length}, 4 cm, 2 cm]", 0.04 * 0.02),
}
UNITS = {"1d": "mol/(m^2*s)", "2d": "mol/(m*s)", "3d": "mol/s"}


def _bar(
    name: str,
    conditions: list[str],
    *,
    space: str = "1d",
    length: str = "1 m",
    max_size: str = "0.05 m",
    diffusivity: float = 1.0,
    degree: int = 1,
    sources: list[str] | None = None,
    initial: str = "",
    step: str = "{type: stationary}",
    probes: str = "",
) -> str:
    primitive, size, _ = GEOMETRIES[space]
    extra = ""
    if sources:
        extra = "    sources:\n" + "\n".join(f"      - {s}" for s in sources)
    if initial:
        extra += f"\n    initial: {{concentration: {initial}}}"
    return BAR.format(
        name=name,
        space=space,
        primitive=primitive,
        size=size.format(length=length),
        max_size=max_size,
        diffusivity=diffusivity,
        degree=degree,
        conditions="\n".join(f"      - {c}" for c in conditions),
        extra=extra,
        step=step,
        probes=probes,
    )


def _flows(path: Path, out: Path) -> tuple[dict[str, BoundaryQuantity], float, float]:
    """Run a model; return the molar flows by boundary and the concentration's range."""
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    found: dict[str, BoundaryQuantity] = {}
    for q in report.result.boundary_quantities:
        assert (q.physics, q.name) == ("species", "molar_flow")
        found[q.boundary] = q
    [field] = report.result.fields
    return found, field.minimum, field.maximum


def _points(xs: list[float]) -> str:
    entries = ", ".join(f"p{i}: {{point: [{x} m]}}" for i, x in enumerate(xs))
    return f"probes: {{{entries}}}"


def _last_values(rows: list[dict[str, str]]) -> list[float]:
    """Probe values at the last time written, in the order of the probes."""
    last = max(float(r.get("time [s]", 0.0) or 0.0) for r in rows)
    chosen = [r for r in rows if float(r.get("time [s]", 0.0) or 0.0) == last]
    chosen.sort(key=lambda r: int(r["probe"][1:]))
    return [float(r[COLUMN]) for r in chosen]


# ---------------------------------------------------------------- erfc


@pytest.mark.parametrize(
    ("scheme", "stepping", "rel"),
    [
        ("backward_euler", "step: 0.01 s", 3e-3),
        ("crank_nicolson", "step: 0.5 s}, adaptive: {tolerance: 1e-6", 1e-3),
    ],
)
def test_diffusion_into_a_semi_infinite_medium(
    scheme: str,
    stepping: str,
    rel: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    c0, d, end = 2.0, 1e-5, 10.0  # mol/m^3, m^2/s, s; diffusion length 2 sqrt(D t) = 2 cm
    xs = [0.005, 0.01, 0.02, 0.03]
    name = f"erfc_{scheme}"
    step = f"{{type: transient, span: {{end: {end} s, {stepping}}}, scheme: {scheme}}}"
    text = _bar(
        name,
        [f"{{type: concentration, boundaries: left, concentration: {c0} mol/m^3}}"],
        length="10 cm",
        max_size="0.5 mm",
        diffusivity=d,
        degree=2,
        initial="0 mol/m^3",
        step=step,
        probes=_points(xs),
    )
    out = shared_dir / name
    flows, _, _ = _flows(write_model(name, text), out)
    values = _last_values(probe_rows(out / "main_species_probes.csv"))
    exact = [c0 * math.erfc(x / (2 * math.sqrt(d * end))) for x in xs]
    flow = flows["left"]
    assert flow.time is not None
    inflow = c0 * math.sqrt(d / (math.pi * flow.time))
    print(f"erfc {scheme}: c {values} exact {exact}; inflow {-flow.value!r} exact {inflow!r}")
    assert values == pytest.approx(exact, rel=rel)
    assert flows["right"].value == pytest.approx(0.0, abs=1e-12)
    # Backward Euler: the flow at the end; Crank-Nicolson: a second-order value at mid-step.
    assert -flow.value == pytest.approx(inflow, rel=1e-3 if scheme == "backward_euler" else 1e-4)


# ---------------------------------------------------------------- cosh


@pytest.mark.parametrize(("degree", "rel"), [(1, 2e-3), (2, 1e-5)])
def test_diffusion_reaction_in_a_slab(
    degree: int,
    rel: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    c0, d, k, length = 2.0, 1e-6, 0.01, 0.01  # m L = 1
    m = math.sqrt(k / d)
    xs = [0.0, 0.0025, 0.005, 0.01]
    name = f"cosh{degree}"
    text = _bar(
        name,
        [f"{{type: concentration, boundaries: left, concentration: {c0} mol/m^3}}"],
        length="1 cm",
        max_size="0.25 mm",
        diffusivity=d,
        degree=degree,
        sources=[f"{{type: reaction, rate_constant: {k} 1/s}}"],
        probes=_points(xs),
    )
    out = shared_dir / name
    flows, _, _ = _flows(write_model(name, text), out)
    values = _last_values(probe_rows(out / "main_species_probes.csv"))
    exact = [c0 * math.cosh(m * (length - x)) / math.cosh(m * length) for x in xs]
    inflow = d * c0 * m * math.tanh(m * length)
    print(f"cosh P{degree}: c {values} exact {exact}; flow {flows['left'].value!r} {-inflow!r}")
    assert values == pytest.approx(exact, rel=rel)
    assert flows["left"].value == pytest.approx(-inflow, rel=rel)
    assert flows["right"].value == pytest.approx(0.0, abs=1e-15)


# ---------------------------------------------------------------- advection-diffusion


def _stabilization(supg: str) -> str:
    """The ``streamline_stabilization`` entry of an advection source ("default": none)."""
    return "" if supg == "default" else f", streamline_stabilization: {supg}"


def _advection_diffusion(pe: float, x: float) -> float:
    """c(0) = 1, c(1) = 0 for u / D = Pe on a unit length; written to avoid overflow."""
    return (1 - math.exp(pe * (x - 1))) / (1 - math.exp(-pe))


@pytest.mark.parametrize(
    ("pe", "max_size", "supg", "atol"),
    [
        (20.0, "0.01 m", "0", 2e-3),
        (20.0, "0.01 m", "default", 1e-10),
        (200.0, "0.05 m", "1", 1e-10),
        (200.0, "0.05 m", "default", 1e-10),
    ],
)
def test_advection_diffusion_1d(
    pe: float,
    max_size: str,
    supg: str,
    atol: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    u = 1.0  # m/s; D = u L / Pe
    h = float(max_size.split()[0])
    xs = [round(i * h, 10) for i in range(round(1 / h) + 1)]  # the nodes
    name = f"advdiff_{int(pe)}_{supg}"
    text = _bar(
        name,
        [
            "{type: concentration, boundaries: left, concentration: 1 mol/m^3}",
            "{type: concentration, boundaries: right, concentration: 0 mol/m^3}",
        ],
        max_size=max_size,
        diffusivity=u / pe,
        sources=[f"{{type: advection, velocity_x: {u} m/s{_stabilization(supg)}}}"],
        probes=_points(xs),
    )
    out = shared_dir / name
    flows, low, high = _flows(write_model(name, text), out)
    values = _last_values(probe_rows(out / "main_species_probes.csv"))
    exact = [_advection_diffusion(pe, x) for x in xs]
    error = max(abs(a - b) for a, b in zip(values, exact, strict=True))
    flux = u / (1 - math.exp(-pe))  # N = u c - D c', the same everywhere
    print(
        f"advection-diffusion Pe {pe} SUPG {supg}: nodal error {error:.2e}; "
        f"flows {flows['left'].value!r} {flows['right'].value!r}, exact -/+{flux!r}"
    )
    assert error < atol
    assert flows["left"].value + flows["right"].value == pytest.approx(0.0, abs=1e-10)
    assert flows["left"].value == pytest.approx(-flux, rel=2e-3 if supg == "0" else 1e-2)
    assert low >= -1e-10 and high <= 1 + 1e-10


def test_galerkin_oscillates_at_a_high_cell_peclet_number(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = _bar(
        "wiggles",
        [
            "{type: concentration, boundaries: left, concentration: 1 mol/m^3}",
            "{type: concentration, boundaries: right, concentration: 0 mol/m^3}",
        ],
        diffusivity=1 / 200,
        sources=["{type: advection, velocity_x: 1 m/s, streamline_stabilization: 0}"],
    )
    _, low, high = _flows(write_model("wiggles", text), shared_dir / "wiggles")
    print(f"Galerkin at cell Peclet 5: range [{low!r}, {high!r}]")
    assert low < -0.1 or high > 1.1  # what SUPG removes


# ---------------------------------------------------------------- boundary conditions


@pytest.mark.parametrize("space", ["1d", "2d", "3d"])
def test_mass_transfer_through_a_slab(
    space: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    c0, c_ext, d, k_m, length = 3.0, 1.0, 2e-9, 1e-6, 0.1  # L/D = 5e7 s/m, 1/k_m = 1e6 s/m
    conditions = [
        f"{{type: concentration, boundaries: left, concentration: {c0} mol/m^3}}",
        "{type: mass_transfer, boundaries: right, "
        f"mass_transfer_coefficient: {k_m} m/s, external_concentration: {c_ext} mol/m^3}}",
    ]
    name = f"transfer_{space}"
    text = _bar(name, conditions, space=space, length="10 cm", max_size="1 cm", diffusivity=d)
    flows, low, high = _flows(write_model(name, text), shared_dir / name)
    area = GEOMETRIES[space][2]
    density = (c0 - c_ext) / (length / d + 1 / k_m)
    print(f"mass transfer {space}: {flows['right'].value!r}, exact {density * area!r}")
    assert flows["right"].unit == UNITS[space]
    assert flows["right"].value == pytest.approx(density * area, rel=1e-10)
    assert flows["left"].value == pytest.approx(-density * area, rel=1e-10)
    assert low == pytest.approx(c_ext + density / k_m, rel=1e-10)
    assert high == pytest.approx(c0, rel=1e-12)


def test_slab_fed_with_a_molar_flux(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    flux, d, length = 1e-6, 1e-9, 0.01  # mol/(m^2 s), m^2/s, m
    conditions = [
        f"{{type: molar_flux, boundaries: left, molar_flux: {flux} mol/(m^2*s)}}",
        "{type: concentration, boundaries: right, concentration: 0 mol/m^3}",
    ]
    text = _bar("fed", conditions, length="1 cm", max_size="1 mm", diffusivity=d)
    flows, low, high = _flows(write_model("fed", text), shared_dir / "fed")
    assert flows["right"].value == pytest.approx(flux, rel=1e-10)
    assert flows["left"].value == pytest.approx(-flux, rel=1e-10)
    assert high == pytest.approx(flux * length / d, rel=1e-10)
    assert low == pytest.approx(0.0, abs=1e-12)


def test_uniform_production_leaves_through_both_faces(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    production, d, length = 0.5, 1e-3, 0.1  # mol/(m^3 s), m^2/s, m
    text = _bar(
        "production",
        ["{type: concentration, boundaries: [left, right], concentration: 0 mol/m^3}"],
        length="10 cm",
        max_size="1 cm",
        diffusivity=d,
        degree=2,
        sources=[f"{{type: species_source, production_rate: {production} mol/(m^3*s)}}"],
    )
    flows, _, high = _flows(write_model("production", text), shared_dir / "production")
    assert flows["left"].value == pytest.approx(production * length / 2, rel=1e-12)
    assert flows["right"].value == pytest.approx(production * length / 2, rel=1e-12)
    assert high == pytest.approx(production * length**2 / (8 * d), rel=1e-12)


SHELL = """\
schema_version: 1
name: shell{degree}
geometry:
  space: 2d_axisymmetric
  regions: [wall]
  boundaries: [inner, outer]
  source:
    primitive: rectangle
    origin: [1 mm, 0 m]
    size: [4 mm, 2 mm]
    sides: {{inner: xmin, outer: xmax}}
mesh: {{max_size: 0.1 mm}}
materials:
  m: {{regions: wall, properties: {{diffusivity: 1e-9 m^2/s}}}}
physics:
  species:
    type: species_transport
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: concentration, boundaries: inner, concentration: 5 mol/m^3}}
      - {{type: concentration, boundaries: outer, concentration: 0 mol/m^3}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  middle: {{point: [3 mm, 1 mm]}}
"""


@pytest.mark.parametrize(("degree", "rel"), [(1, 5e-4), (2, 1e-7)])
def test_radial_diffusion_through_a_cylindrical_shell(
    degree: int,
    rel: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    r1, r2, height, d, c1 = 1e-3, 5e-3, 2e-3, 1e-9, 5.0
    out = shared_dir / f"shell{degree}"
    flows, _, _ = _flows(write_model(f"shell{degree}", SHELL.format(degree=degree)), out)
    expected = 2 * math.pi * d * height * c1 / math.log(r2 / r1)
    [row] = probe_rows(out / "main_species_probes.csv")
    middle = float(row[COLUMN])
    exact_middle = c1 * math.log(r2 / 3e-3) / math.log(r2 / r1)
    print(f"shell P{degree}: flow {flows['outer'].value!r} mol/s, exact {expected!r}")
    assert flows["outer"].unit == "mol/s"
    assert flows["outer"].value == pytest.approx(expected, rel=rel)
    assert flows["inner"].value == pytest.approx(-expected, rel=rel)
    assert middle == pytest.approx(exact_middle, rel=rel)


def _danckwerts(u: float, d: float, k: float, length: float) -> tuple[float, float]:
    """c(L) and the inflow N(0) for c(0) = 1, c'(L) = 0 (outflow), without overflow."""
    root = math.sqrt(u * u + 4 * k * d)
    l1, l2 = (u + root) / (2 * d), (u - root) / (2 * d)
    ratio = l2 / l1 * math.exp((l2 - l1) * length)  # A / B
    b = 1 / (1 - ratio)
    a = 1 - b
    c_end = b * math.exp(l2 * length) * (1 - l2 / l1)
    return c_end, u - d * (a * l1 + b * l2)


@pytest.mark.parametrize("velocity", ["0.5 m/s", '{expression: "0.5[m/s] + 0[m/s^2]*t"}'])
def test_outflow_with_advection_and_reaction(
    velocity: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    u, d, k = 0.5, 0.01, 0.1
    timed = not velocity.endswith("m/s")  # then Newton's method, in a transient to steady state
    rate = '{expression: "0.1[1/s] + 0[1/s^2]*t"}' if timed else "0.1 1/s"
    name = "danckwerts_timed" if timed else "danckwerts"
    step = "{type: transient, span: {end: 1000 s, step: 100 s}}" if timed else None
    text = _bar(
        name,
        [
            "{type: concentration, boundaries: left, concentration: 1 mol/m^3}",
            "{type: outflow, boundaries: right}",
        ],
        max_size="2 mm",
        diffusivity=d,
        degree=2,
        sources=[
            f"{{type: advection, velocity_x: {velocity}}}",
            f"{{type: reaction, rate_constant: {rate}}}",
        ],
        **({"initial": "1 mol/m^3", "step": step} if step else {}),
    )
    flows, low, _ = _flows(write_model(name, text), shared_dir / name)
    c_end, inflow = _danckwerts(u, d, k, 1.0)
    print(f"{name}: c(L) {low!r} exact {c_end!r}; flows {flows['left'].value!r} {-inflow!r}")
    assert low == pytest.approx(c_end, rel=1e-6)
    assert flows["right"].value == pytest.approx(u * c_end, rel=1e-6)
    assert flows["left"].value == pytest.approx(-inflow, rel=1e-6)


def test_supg_with_a_time_dependent_velocity_is_refused_in_a_transient(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = _bar(
        "refused",
        ["{type: concentration, boundaries: left, concentration: 1 mol/m^3}"],
        sources=[
            '{type: advection, velocity_x: {expression: "1[m/s^2]*t"}, '
            "streamline_stabilization: 1}"
        ],
        initial="0 mol/m^3",
        step="{type: transient, span: {end: 1 s, step: 0.5 s}}",
    )
    report = run(write_model("refused", text), shared_dir / "refused")
    assert not report.ok
    assert any("does not depend on time" in str(p) for p in report.problems)


def test_velocity_component_outside_the_space_is_refused(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = _bar(
        "component",
        ["{type: concentration, boundaries: left, concentration: 1 mol/m^3}"],
        sources=["{type: advection, velocity_y: 1 m/s}"],
    )
    report = run(write_model("component", text), shared_dir / "component")
    assert not report.ok
    assert any("velocity_y not in the model's space" in str(p) for p in report.problems)
