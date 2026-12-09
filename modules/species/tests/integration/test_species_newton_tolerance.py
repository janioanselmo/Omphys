"""Newton's method on a species slab with small, realistic data (ticket NEWTON_ABSOLUTE_TOLERANCE).

A 1 cm slab, ``D = 1e-9 m^2/s``, fed at ``c0 = 0.05 mol/m^3`` on one face and
impermeable on the other, consumes the species at a rate of order
``5e-5 mol/(m^3 s)``. Its residual starts near 1e-11 (in mol/s), so the old
absolute tolerance of 1e-10 accepted the initial value, the feed concentration,
without a single iteration (ADR 0029). The default criterion is now scale-free:

- first order, ``k c`` with ``k = 6.25e-7 1/s`` (power law of order 1, solved by
  Newton's method): ``c(L) = c0 / cosh(L sqrt(k / D))``, exact;
- Michaelis-Menten, ``V c / (K + c)`` with ``V = 5e-5 mol/(m^3 s)`` and
  ``K = 1 mol/m^3``: ``c(L)`` from the first integral of ``D c'' = r(c)`` with
  ``c'(L) = 0``, ``L = int_{c(L)}^{c0} ds / sqrt(2 G(s) / D)``,
  ``G(s) = V (s - c_L - K ln((K + s) / (K + c_L)))``, by Gauss quadrature.

An explicit, loose ``absolute_tolerance`` still applies, and warns.
Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

COLUMN = "concentration [mol/m**3]"
D, L, C0 = 1e-9, 0.01, 0.05  # m^2/s, m, mol/m^3
K_FIRST = 6.25e-7  # 1/s: L sqrt(k / D) = 0.25
V_MAX, K_M = 5e-5, 1.0  # mol/(m^3 s), mol/m^3: Thiele L^2 V / (D K) = 5

SLAB = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [slab]
  boundaries: [fed, closed]
  source: {{primitive: interval, size: [1 cm], sides: {{fed: xmin, closed: xmax}}}}
mesh: {{max_size: 0.1 mm}}
materials:
  m: {{regions: slab, properties: {{diffusivity: 1e-9 m^2/s}}}}
physics:
  species:
    type: species_transport
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: concentration, boundaries: fed, concentration: 0.05 mol/m^3}}
    sources:
      - {source}
studies:
  main:
    steps:
      - {{type: stationary{solver}}}
probes: {{end: {{point: [1 cm]}}}}
"""

FIRST_ORDER = "{type: power_law_reaction, rate_constant: 6.25e-7 1/s, order: 1}"
MICHAELIS_MENTEN = (
    "{type: michaelis_menten, maximum_rate: 5e-5 mol/(m^3*s), michaelis_constant: 1 mol/m^3}"
)


def _michaelis_menten_end() -> float:
    """``c(L)`` of the Michaelis-Menten slab, from its first integral."""
    import numpy as np

    nodes, weights = np.polynomial.legendre.leggauss(200)

    def length(c_l: float) -> float:
        top = math.sqrt(C0 - c_l)  # s = c_l + t^2 removes the 1/sqrt singularity
        t = 0.5 * top * (nodes + 1)
        g = V_MAX * (t**2 - K_M * np.log1p(t**2 / (K_M + c_l)))
        return float(0.5 * top * np.sum(weights * 2 * t / np.sqrt(2 * g / D)))

    low, high = 1e-6, C0 * (1 - 1e-9)  # length falls as c_l rises
    for _ in range(200):
        middle = 0.5 * (low + high)
        low, high = (middle, high) if length(middle) > L else (low, middle)
    return 0.5 * (low + high)


def _end(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
    name: str,
    source: str,
    solver: str = "",
) -> tuple[float, int]:
    out = shared_dir / name
    text = SLAB.format(name=name, source=source, solver=solver)
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    [row] = probe_rows(out / "main_species_probes.csv")
    return float(row[COLUMN]), int(report.result.info["newton_iterations"])


def test_reference_of_the_michaelis_menten_slab() -> None:
    # For c << K the kinetics is first order with k = V / K, which consumes more.
    linear = C0 / math.cosh(L * math.sqrt(V_MAX / K_M / D))
    end = _michaelis_menten_end()
    assert linear < end < linear * 1.05


@pytest.mark.parametrize(
    ("case", "source"),
    [("first_order", FIRST_ORDER), ("michaelis_menten", MICHAELIS_MENTEN)],
)
def test_small_residuals_converge_with_the_default_tolerances(
    case: str,
    source: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    if case == "first_order":
        expected = C0 / math.cosh(L * math.sqrt(K_FIRST / D))
    else:
        expected = _michaelis_menten_end()
    value, iterations = _end(write_model, shared_dir, probe_rows, f"slab_{case}", source)
    print(f"{case}: c(L) {value!r} expected {expected!r}, {iterations} Newton iterations")
    assert iterations >= 1  # before: 0 (first order) and 1 (Michaelis-Menten)
    assert value == pytest.approx(expected, rel=1e-6)


def test_a_loose_explicit_absolute_tolerance_applies_and_warns(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    solver = ", solver: {absolute_tolerance: 1e-10}"
    with pytest.warns(RuntimeWarning, match="stopped by solver.absolute_tolerance"):
        value, iterations = _end(
            write_model, shared_dir, probe_rows, "slab_loose", MICHAELIS_MENTEN, solver
        )
    print(f"loose atol: c(L) {value!r}, {iterations} Newton iterations")
    assert iterations == 1
    assert abs(value / _michaelis_menten_end() - 1) > 1e-3  # what the user asked for
