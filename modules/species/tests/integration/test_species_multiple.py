"""Several species in one model, coupled by reactions (ADR 0035; CLAUDE.md, rule 6).

Each species is a ``species_transport`` setup with its own ``field``; a
reaction A -> B of rate k c_A is a ``reaction`` on A and a ``species_source``
on B whose production reads ``c_a``. Everything goes through ``omphys run``
(the backend orders the solves, or iterates a group of species that read each
other, ADR 0018), and holds under ``mpirun -n 2``.

- **Manufactured solutions** for a reversible pair A <-> B (two-way coupled
  group, solved segregated to a tight tolerance) on the unit square, zero on
  the boundary: a = sin(pi x) sin(pi y), b = 16 x (1 - x) y (1 - y). The error
  is the RMS over a grid of probes; rates P1 -> 2, P2 -> 3.
- **Steady consecutive reaction in a slab** (one-way, A then B): A fixed at
  x = 0 and consumed at k1 c_A; B produced at k1 c_A, consumed at k2 c_B and
  held at zero at x = 0 (swept away); both impermeable at x = L. With
  m_i = sqrt(k_i / D_i) and alpha = k1 c0 / (cosh(m1 L) (k2 - D_B m1^2)):
  c_A = c0 cosh(m1 (L - x)) / cosh(m1 L),
  c_B = alpha (cosh(m1 (L - x)) - cosh(m1 L) cosh(m2 (L - x)) / cosh(m2 L)),
  and the molar flows at x = 0. The same with A's consumption written as a
  production that reads its own concentration (Newton's method).
- **Batch consecutive reaction A -> B ->** (transient, uniform): c_A = e^(-k1 t),
  c_B = k1 / (k2 - k1) (e^(-k1 t) - e^(-k2 t)); Crank-Nicolson keeps order 2 in
  B too, so the coupling term is time-centred.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Rows = Callable[[Path], list[dict[str, str]]]


def _run(path: Path, out: Path) -> dict[tuple[str, str], float]:
    """Run a model; return the molar flows by (physics, boundary)."""
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    assert sorted({f.name for f in report.result.fields}) == ["c_a", "c_b"]
    return {(q.physics, q.boundary): q.value for q in report.result.boundary_quantities}


def _column(rows: list[dict[str, str]], field: str) -> list[float]:
    """Values of a field at the last time written, in the order of the probes."""
    last = max(float(r.get("time [s]", 0.0) or 0.0) for r in rows)
    chosen = [r for r in rows if float(r.get("time [s]", 0.0) or 0.0) == last]
    chosen.sort(key=lambda r: int(r["probe"][1:]))
    return [float(r[f"{field} [mol/m**3]"]) for r in chosen]


# ---------------------------------------------------------------- MMS

D_A, D_B, K_F, K_B = 1.0, 0.5, 2.0, 1.0  # m^2/s, m^2/s, 1/s, 1/s
A_EXACT = "sin(pi*x/1[m])*sin(pi*y/1[m])"
B_EXACT = "16*(x/1[m])*(1 - x/1[m])*(y/1[m])*(1 - y/1[m])"
B_FORCING = "(x/1[m])*(1 - x/1[m]) + (y/1[m])*(1 - y/1[m])"  # -lap(b) / 32, in 1/m^2

# Placeholders in capitals, replaced by :func:`_fill` (YAML braces stay as they are).
MMS = """\
schema_version: 1
name: mms_pair
geometry:
  space: 2d
  regions: [square]
  boundaries: [wall]
  source: {primitive: rectangle, size: [1 m, 1 m], sides: {wall: [xmin, xmax, ymin, ymax]}}
mesh: {max_size: SIZE m}
materials:
  m: {regions: square, properties: {diffusivity: D_A m^2/s}}
physics:
  a:
    type: species_transport
    field: c_a
    discretization: {degree: DEGREE}
    boundary_conditions:
      - {type: concentration, boundaries: wall, concentration: 0 mol/m^3}
    sources:
      - {type: reaction, rate_constant: K_F 1/s}
      - type: species_source
        production_rate:
          expression: >-
            K_B[1/s]*c_b + (G_A*A_EXACT - K_B*B_EXACT)*1[mol/(m^3*s)]
  b:
    type: species_transport
    field: c_b
    discretization: {degree: DEGREE}
    boundary_conditions:
      - {type: concentration, boundaries: wall, concentration: 0 mol/m^3}
    sources:
      - {type: diffusion, diffusivity: D_B m^2/s}
      - {type: reaction, rate_constant: K_B 1/s}
      - type: species_source
        production_rate:
          expression: >-
            K_F[1/s]*c_a + (G_B*(B_FORCING) + K_B*B_EXACT - K_F*A_EXACT)*1[mol/(m^3*s)]
studies:
  main:
    steps:
      - STEP
probes: {PROBES}
"""


def _fill(template: str, values: dict[str, object]) -> str:
    """Replace each placeholder (longest first, so A_EXACT is not read as part of another)."""
    for key in sorted(values, key=len, reverse=True):
        template = template.replace(key, str(values[key]))
    return template


GRID = [(0.1 + 0.8 * i / 6, 0.1 + 0.8 * j / 6) for i in range(7) for j in range(7)]


SEGREGATED = "{type: stationary, coupling: {tolerance: 1e-11, max_iterations: 100}}"
MONOLITHIC = "{type: stationary, coupling_strategy: monolithic}"


def _mms_errors(
    degree: int,
    size: float,
    write_model: Callable[[str, str], Path],
    shared: Path,
    rows: Rows,
    step: str = SEGREGATED,
) -> tuple[float, float]:
    """RMS errors of c_a and c_b over the probe grid."""
    name = f"mms_pair_p{degree}_{size}_{'mono' if step == MONOLITHIC else 'seg'}"
    probes = ", ".join(f"p{n}: {{point: [{x} m, {y} m]}}" for n, (x, y) in enumerate(GRID))
    text = _fill(
        MMS,
        {
            "SIZE": size,
            "DEGREE": degree,
            "D_A": D_A,
            "D_B": D_B,
            "K_F": K_F,
            "K_B": K_B,
            "G_A": 2 * math.pi**2 * D_A + K_F,
            "G_B": 32 * D_B,
            "A_EXACT": A_EXACT,
            "B_EXACT": B_EXACT,
            "B_FORCING": B_FORCING,
            "PROBES": probes,
            "STEP": step,
        },
    )
    out = shared / name
    _run(write_model(name, text), out)
    a = _column(rows(out / "main_a_probes.csv"), "c_a")
    b = _column(rows(out / "main_b_probes.csv"), "c_b")
    exact_a = [math.sin(math.pi * x) * math.sin(math.pi * y) for x, y in GRID]
    exact_b = [16 * x * (1 - x) * y * (1 - y) for x, y in GRID]

    def rms(values: list[float], exact: list[float]) -> float:
        return math.sqrt(sum((v - e) ** 2 for v, e in zip(values, exact, strict=True)) / len(GRID))

    return rms(a, exact_a), rms(b, exact_b)


@pytest.mark.parametrize(("degree", "sizes"), [(1, (0.1, 0.05, 0.025)), (2, (0.2, 0.1, 0.05))])
def test_reversible_pair_converges_at_the_optimal_rate(
    degree: int,
    sizes: tuple[float, ...],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Rows,
) -> None:
    errors = [_mms_errors(degree, h, write_model, shared_dir, probe_rows) for h in sizes]
    rates = [
        tuple(math.log(coarse[i] / fine[i]) / math.log(2) for i in range(2))
        for coarse, fine in pairwise(errors)
    ]
    print(f"MMS pair P{degree}: errors (a, b) {errors}; rates {rates}")
    for rate_a, rate_b in rates[-1:]:
        assert rate_a == pytest.approx(degree + 1, abs=0.3)
        assert rate_b == pytest.approx(degree + 1, abs=0.3)


def test_reversible_pair_monolithic_agrees_with_segregated(
    write_model: Callable[[str, str], Path], shared_dir: Path, probe_rows: Rows
) -> None:
    segregated = _mms_errors(1, 0.05, write_model, shared_dir, probe_rows)
    monolithic = _mms_errors(1, 0.05, write_model, shared_dir, probe_rows, MONOLITHIC)
    print(f"MMS pair P1 h = 0.05: segregated {segregated}, monolithic {monolithic}")
    assert monolithic == pytest.approx(segregated, rel=1e-6)


# ---------------------------------------------------------------- slab

C0, LENGTH = 2.0, 1.0  # mol/m^3, m
DA, DB, K1, K2 = 1.0, 0.5, 4.0, 1.0  # m1 = 2, m2 = sqrt(2); k2 - D_B m1^2 = -1

SLAB = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [slab]
  boundaries: [surface, centre]
  source: {{primitive: interval, size: [1 m], sides: {{surface: xmin, centre: xmax}}}}
mesh: {{max_size: 0.01 m}}
materials:
  m: {{regions: slab, properties: {{diffusivity: {da} m^2/s}}}}
physics:
  a:
    type: species_transport
    field: c_a
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: concentration, boundaries: surface, concentration: {c0} mol/m^3}}
    sources:
      - {consumption}
  b:
    type: species_transport
    field: c_b
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: concentration, boundaries: surface, concentration: 0 mol/m^3}}
    sources:
      - {{type: diffusion, diffusivity: {db} m^2/s}}
      - {{type: reaction, rate_constant: {k2} 1/s}}
      - {{type: species_source, production_rate: {{expression: "{k1}[1/s]*c_a"}}}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes: {{{probes}}}
"""

CONSUMPTION = {
    "reaction": f"{{type: reaction, rate_constant: {K1} 1/s}}",
    "own_production": (
        f'{{type: species_source, production_rate: {{expression: "-{K1}[1/s]*c_a"}}}}'
    ),
}


def _slab_exact(x: float) -> tuple[float, float]:
    m1, m2 = math.sqrt(K1 / DA), math.sqrt(K2 / DB)
    alpha = K1 * C0 / (math.cosh(m1 * LENGTH) * (K2 - DB * m1**2))
    a = C0 * math.cosh(m1 * (LENGTH - x)) / math.cosh(m1 * LENGTH)
    b = alpha * (
        math.cosh(m1 * (LENGTH - x))
        - math.cosh(m1 * LENGTH) * math.cosh(m2 * (LENGTH - x)) / math.cosh(m2 * LENGTH)
    )
    return a, b


@pytest.mark.parametrize("consumption", sorted(CONSUMPTION))
def test_steady_consecutive_reaction_in_a_slab(
    consumption: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Rows,
) -> None:
    xs = [0.1, 0.25, 0.5, 0.75, 1.0]
    name = f"slab_{consumption}"
    probes = ", ".join(f"p{n}: {{point: [{x} m]}}" for n, x in enumerate(xs))
    text = SLAB.format(
        name=name,
        da=DA,
        db=DB,
        k1=K1,
        k2=K2,
        c0=C0,
        consumption=CONSUMPTION[consumption],
        probes=probes,
    )
    out = shared_dir / name
    flows = _run(write_model(name, text), out)
    a = _column(probe_rows(out / "main_a_probes.csv"), "c_a")
    b = _column(probe_rows(out / "main_b_probes.csv"), "c_b")
    exact = [_slab_exact(x) for x in xs]
    m1, m2 = math.sqrt(K1 / DA), math.sqrt(K2 / DB)
    alpha = K1 * C0 / (math.cosh(m1 * LENGTH) * (K2 - DB * m1**2))
    inflow_a = DA * C0 * m1 * math.tanh(m1 * LENGTH)
    slope_b = alpha * (
        -m1 * math.sinh(m1 * LENGTH) + m2 * math.cosh(m1 * LENGTH) * math.tanh(m2 * LENGTH)
    )
    outflow_b = DB * slope_b  # N . n at x = 0, outward normal -x
    print(
        f"slab {consumption}: c_a {a} c_b {b} exact {exact}; flows {flows} "
        f"exact A {-inflow_a!r} B {outflow_b!r}"
    )
    assert a == pytest.approx([e[0] for e in exact], rel=1e-6)
    assert b == pytest.approx([e[1] for e in exact], rel=1e-5)
    assert flows[("a", "surface")] == pytest.approx(-inflow_a, rel=1e-6)
    assert flows[("b", "surface")] == pytest.approx(outflow_b, rel=1e-5)


# ---------------------------------------------------------------- batch

BATCH = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [reactor]
  boundaries: [ends]
  source: {{primitive: interval, size: [1 m], sides: {{ends: [xmin, xmax]}}}}
mesh: {{max_size: 0.25 m}}
materials:
  m: {{regions: reactor, properties: {{diffusivity: 1e-3 m^2/s}}}}
physics:
  a:
    type: species_transport
    field: c_a
    initial: {{c_a: 1 mol/m^3}}
    sources:
      - {{type: reaction, rate_constant: 2 1/s}}
  b:
    type: species_transport
    field: c_b
    initial: {{c_b: 0 mol/m^3}}
    sources:
      - {{type: reaction, rate_constant: 1 1/s}}
      - {{type: species_source, production_rate: {{expression: "2[1/s]*c_a"}}}}
studies:
  main:
    steps:
      - type: transient
        span: {{end: 1 s, step: {dt} s}}
        scheme: crank_nicolson
        coupling: {{tolerance: 1e-12, max_iterations: 50}}
probes: {{p0: {{point: [0.5 m]}}}}
"""


def test_batch_consecutive_reaction_is_second_order_in_time(
    write_model: Callable[[str, str], Path], shared_dir: Path, probe_rows: Rows
) -> None:
    exact_a, exact_b = math.exp(-2.0), 2.0 * (math.exp(-1.0) - math.exp(-2.0))
    errors = []
    for dt in (0.1, 0.05, 0.025):
        name = f"batch_{dt}"
        out = shared_dir / name
        _run(write_model(name, BATCH.format(name=name, dt=dt)), out)
        [a] = _column(probe_rows(out / "main_a_probes.csv"), "c_a")
        [b] = _column(probe_rows(out / "main_b_probes.csv"), "c_b")
        errors.append((abs(a - exact_a), abs(b - exact_b)))
    rates = [math.log(c[i] / f[i]) / math.log(2) for c, f in pairwise(errors) for i in (0, 1)]
    print(f"batch A -> B -> (CN): errors (a, b) {errors}; rates {rates}")
    assert errors[-1][0] < 2e-4 and errors[-1][1] < 2e-4
    assert all(rate == pytest.approx(2.0, abs=0.1) for rate in rates)
