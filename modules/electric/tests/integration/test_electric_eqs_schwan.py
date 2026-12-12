r"""Electroquasistatics (ADR 0044): a cell membrane charging in a uniform field (Schwan).

A spherical cell (cytoplasm and a thin membrane) in a medium, in a box whose top
is raised to a constant potential at :math:`t = 0` (uncharged before): a uniform
field :math:`E` switched on as a step. Schwan's thin-membrane solution gives the
transmembrane voltage

.. math::

    \Delta V(\theta, t) = \tfrac{3}{2} E R \cos\theta \left(1 - e^{-t/\tau}\right),
    \qquad \tau = R C_m \frac{\sigma_i + 2 \sigma_e}{2 \sigma_i \sigma_e},
    \quad C_m = \frac{\varepsilon_m}{d},

for a membrane much thinner than the radius, much less conductive than the
electrolytes, and electrolytes whose own relaxation (:math:`\varepsilon/\sigma`, here
under a nanosecond) is fast. The exact solution of the electroquasistatic
problem without those approximations comes from the Laplace transform: in each
layer the steady potential of concentric spheres, :math:`(A_k \rho + B_k/\rho^2)\cos\theta`,
with the conductivities replaced by :math:`\sigma_k + s \varepsilon_k`, divided by
:math:`s` (the step) and inverted numerically (fixed Talbot contour).

The mesh comes from the PEF benchmark's script (``build_micro_mesh.py``: structured
layers in the shells, the cell in a box 20 times its radius); its outer shell
(the "wall") is given the medium's properties here, so the cell has one shell.
P2, adaptive Crank-Nicolson. Checked at the north pole (the membrane's faces on
the axis), at a few instants: against the exact solution, against Schwan's
formula, and the quasi-static solution (no displacement current), which charges
the membrane at once, against both. Holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import cmath
import importlib.util
import math
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

CASE = Path(__file__).parents[4] / "benchmarks" / "validation" / "pef_flow_chamber_reference"
EPS0 = 8.8541878188e-12  # F/m
UM = 1e-6
RADIUS, WALL, MEMBRANE, BOX = 10.0, 1.0, 0.05, 20.0  # um; the membrane from 9 to 8.95 um
SIGMA_E, SIGMA_M, SIGMA_I = 1.0, 1e-7, 0.5  # S/m: medium, membrane, cytoplasm
EPS_E, EPS_M, EPS_I = 80.0, 5.0, 60.0  # relative permittivities
HEIGHT = 2 * BOX * RADIUS  # um
VOLTAGE = 40.0  # V over 400 um: E = 1 kV/cm
FIELD = VOLTAGE / (HEIGHT * UM)  # V/m
R_OUT, R_IN = (RADIUS - WALL) * UM, (RADIUS - WALL - MEMBRANE) * UM
C_M = EPS0 * EPS_M / (MEMBRANE * UM)  # F/m^2
TAU = R_OUT * C_M * (SIGMA_I + 2 * SIGMA_E) / (2 * SIGMA_I * SIGMA_E)  # 19.9 ns
TIMES = (5e-9, 10e-9, 20e-9, 40e-9, 80e-9)  # s, among the output instants (every 5 ns)

MODEL = """\
schema_version: 1
name: schwan
geometry:
  space: 2d_axisymmetric
  regions: [medium, wall, membrane, cytoplasm]
  boundaries: [top, bottom, outer, axis]
  source: {{mesh: schwan.msh, unit: um}}
materials:
  medium:
    regions: [medium, wall]
    properties: {{electrical_conductivity: {se} S/m, relative_permittivity: {ee}}}
  membrane:
    regions: membrane
    properties: {{electrical_conductivity: {sm} S/m, relative_permittivity: {em}}}
  cytoplasm:
    regions: cytoplasm
    properties: {{electrical_conductivity: {si} S/m, relative_permittivity: {ei}}}
physics:
  electric:
    type: electric_currents
    discretization: {{degree: 2}}
    options: {{formulation: {formulation}}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: top, electric_potential: {voltage} V}}
      - {{type: ground, boundaries: bottom}}
    initial: {{electric_potential: 0 V}}
studies:
  pulse:
    steps:
      - type: transient
        scheme: crank_nicolson
        span: {{end: 80 ns, step: 5 ns}}
        adaptive: {{tolerance: 1e-4, initial_step: 1e-11 s}}
probes:
  outside: {{point: [0 um, {outer} um]}}
  inside: {{point: [0 um, {inner} um]}}
"""


def _mesh_script() -> ModuleType:
    """Import the benchmark's mesh script (not a package)."""
    path = CASE / "build_micro_mesh.py"
    spec = importlib.util.spec_from_file_location("pef_build_micro_mesh", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


def layered_jump(admittances: tuple[complex, ...], radii: tuple[float, ...]) -> complex:
    """Jump of the potential across the first shell at the pole, per unit far-field gradient.

    Concentric layers (medium, shells outside in, core) with complex admittivities
    ``sigma + s eps``: in layer k the potential is (A_k rho + B_k / rho^2) cos theta,
    A_0 = 1 (the far field), B_core = 0; continuity of the potential and of the
    normal current at each radius. Returns phi(radii[0]) - phi(radii[1]) at theta = 0.
    """
    n = len(radii)
    unknowns = 2 * n  # B_0, then (A_k, B_k) for the shells, then A_core
    matrix = np.zeros((unknowns, unknowns), dtype=complex)
    rhs = np.zeros(unknowns, dtype=complex)

    def column(kind: str, k: int) -> int | None:
        if k == 0:
            return 0 if kind == "B" else None
        if k == n:
            return unknowns - 1 if kind == "A" else None
        return 2 * k - 1 + (kind == "B")

    for i, a in enumerate(radii):
        for k, sign in ((i, 1.0), (i + 1, -1.0)):
            y = admittances[k]
            for kind, value, flux in (("A", a, y), ("B", a**-2, -2 * y * a**-3)):
                index = column(kind, k)
                if index is None:
                    if kind == "A" and k == 0:  # the known far field
                        rhs[2 * i] -= sign * value
                        rhs[2 * i + 1] -= sign * flux
                    continue
                matrix[2 * i, index] += sign * value
                matrix[2 * i + 1, index] += sign * flux
    solution = np.linalg.solve(matrix, rhs)
    a1, b1 = solution[column("A", 1)], solution[column("B", 1)]  # in the first shell
    return (a1 * radii[0] + b1 / radii[0] ** 2) - (a1 * radii[1] + b1 / radii[1] ** 2)


def exact_jump(t: float) -> float:
    """Transmembrane voltage at the pole after the step, in V (Laplace, fixed Talbot)."""
    sigmas, eps = (SIGMA_E, SIGMA_M, SIGMA_I), (EPS_E, EPS_M, EPS_I)

    def transform(s: complex) -> complex:
        admittances = tuple(c + s * EPS0 * e for c, e in zip(sigmas, eps, strict=True))
        return FIELD * layered_jump(admittances, (R_OUT, R_IN)) / s

    return talbot(transform, t)


def talbot(transform: Callable[[complex], complex], t: float, terms: int = 24) -> float:
    """Inverse Laplace transform at ``t`` > 0 by the fixed Talbot method (Abate and Valko)."""
    r = 2 * terms / (5 * t)
    total = 0.5 * (transform(r) * math.exp(r * t)).real
    for k in range(1, terms):
        theta = k * math.pi / terms
        cot = math.cos(theta) / math.sin(theta)
        s = r * theta * complex(cot, 1)
        sigma = theta + (theta * cot - 1) * cot
        total += (cmath.exp(t * s) * transform(s) * complex(1, sigma)).real
    return r / terms * total


def schwan(t: float) -> float:
    """Schwan's thin-membrane transmembrane voltage at the pole, in V."""
    return 1.5 * FIELD * R_OUT * (1 - math.exp(-t / TAU))


def test_the_exact_solution_and_its_limits() -> None:
    # Talbot against a known pair: 1/(s (1 + s tau)) <-> 1 - exp(-t/tau).
    assert talbot(lambda s: 1 / (s * (1 + s * TAU)), TAU) == pytest.approx(
        1 - math.exp(-1), rel=1e-8
    )
    steady = FIELD * layered_jump((SIGMA_E, SIGMA_M, SIGMA_I), (R_OUT, R_IN)).real
    assert exact_jump(1e-5) == pytest.approx(steady, rel=1e-6)  # long after: conduction only
    assert steady == pytest.approx(1.5 * FIELD * R_OUT, rel=1e-2)  # an insulating membrane
    # Schwan's formula is the thin-membrane limit: close to the exact one after a while.
    for t in (TAU, 2 * TAU, 4 * TAU):
        assert exact_jump(t) == pytest.approx(schwan(t), rel=2e-2)


def _jumps(out: Path, probe_rows: Callable[[Path], list[dict[str, str]]]) -> dict[float, float]:
    """Transmembrane voltage at the pole, by time, from the two probes."""
    values: dict[tuple[float, str], float] = {}
    for row in probe_rows(out / "pulse_electric_probes.csv"):
        values[float(row["time [s]"]), row["probe"]] = float(row["electric_potential [V]"])
    times = sorted({t for t, _ in values})
    return {t: values[t, "outside"] - values[t, "inside"] for t in times}


def test_membrane_charges_with_the_schwan_time_constant(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    from mpi4py import MPI

    mesh = _mesh_script()
    if MPI.COMM_WORLD.rank == 0:
        geometry = mesh.CellGeometry(RADIUS, WALL, MEMBRANE, BOX * RADIUS, HEIGHT)
        mesh.build(shared_dir / "schwan.msh", geometry, mesh.MeshLevel.of(1, HEIGHT / 15))
    MPI.COMM_WORLD.barrier()
    results = {}
    for formulation in ("electroquasistatic", "quasi_static"):
        text = MODEL.format(
            se=SIGMA_E,
            sm=SIGMA_M,
            si=SIGMA_I,
            ee=EPS_E,
            em=EPS_M,
            ei=EPS_I,
            formulation=formulation,
            voltage=VOLTAGE,
            outer=RADIUS - WALL,
            inner=RADIUS - WALL - MEMBRANE,
        )
        out = shared_dir / formulation
        report = run(write_model(f"schwan_{formulation}", text), out)
        assert report.ok, [str(p) for p in report.problems]
        MPI.COMM_WORLD.barrier()
        results[formulation] = _jumps(out, probe_rows)

    eqs, static = results["electroquasistatic"], results["quasi_static"]
    scale = 1.5 * FIELD * R_OUT  # 1.35 V
    for t in TIMES:
        exact = exact_jump(t)
        [found] = [v for time, v in eqs.items() if time == pytest.approx(t)]
        [held] = [v for time, v in static.items() if time == pytest.approx(t)]
        print(
            f"Schwan t = {t:.0e} s: Omphys {found:.5f} V, exact {exact:.5f} V, "
            f"Schwan {schwan(t):.5f} V, quasi-static {held:.5f} V"
        )
        assert found == pytest.approx(exact, abs=1e-3 * scale)
        if t >= TAU:  # early on, the electrolytes' own capacitance still shows
            assert found == pytest.approx(schwan(t), abs=2e-2 * scale)
        assert held == pytest.approx(exact_jump(1e-5), abs=5e-3 * scale)  # charged at once
    early = TIMES[0]  # tau / 4: the displacement current changes the answer by far
    assert static[min(static, key=lambda x: abs(x - early))] > 3 * exact_jump(early)
