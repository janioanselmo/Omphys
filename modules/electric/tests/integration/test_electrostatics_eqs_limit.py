r"""Electrostatics against the electroquasistatic physics without conduction (ADR 0049, item 8).

The same plane model, a wire off the centre of a grounded shell with two dielectrics, solved
by ``electrostatics`` and by one backward-Euler step of ``electric_currents`` with
``formulation: electroquasistatic`` (ADR 0044), from V = 0:

- with sigma = 0 the step is the electrostatic problem: the potential along a line and the
  charge on each electrode (the total current into it times the step) agree to round-off;
- with a small sigma they differ by O(sigma dt / eps): halving sigma halves the difference;
- the opposite limit, sigma dt >> eps, does *not* approach electrostatics: it is the
  conduction solution, which divides the voltage by the conductivities.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EPS0 = 8.8541878188e-12  # F/m
DT = 1e-3  # s

GEOMETRY = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [coating, medium]
  boundaries: [wire, shell]
  source:
    shapes:
      outer: {{primitive: disk, radius: 5 mm}}
      cover: {{primitive: disk, radius: 2 mm, center: [1 mm, 0 mm]}}
      core: {{primitive: disk, radius: 1 mm, center: [1 mm, 0 mm]}}
    regions:
      coating: {{difference: [cover, core]}}
      medium: {{difference: [outer, cover]}}
    boundaries: {{wire: core.outer, shell: outer.outer}}
mesh: {{max_size: 0.4 mm}}
materials:
  a: {{regions: coating, properties: {{relative_permittivity: 2{sigma_a}}}}}
  b: {{regions: medium, properties: {{relative_permittivity: 8{sigma_b}}}}}
physics:
  es:
    type: {physics}
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: wire, electric_potential: 10 V}}
      - {{type: ground, boundaries: shell}}
{extra}
studies:
  main: {{steps: [{step}]}}
probes:
  across: {{line: {{from: [2.1 mm, 0 mm], to: [4.9 mm, 0 mm], points: 15}}}}
"""


def _solve(
    name: str,
    sigma: float | None,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> tuple[list[float], dict[str, float]]:
    """Potential along the line, in V, and the charge on each electrode, in C/m.

    ``sigma`` in S/m (10 times larger in the medium); ``None`` for electrostatics.
    """
    if sigma is None:
        text = GEOMETRY.format(
            name=name,
            physics="electrostatics",
            sigma_a="",
            sigma_b="",
            extra="",
            step="{type: stationary}",
        )
    else:
        span = f"{{end: {DT} s, step: {DT} s}}"
        text = GEOMETRY.format(
            name=name,
            physics="electric_currents",
            sigma_a=f", electrical_conductivity: {sigma!r} S/m",
            sigma_b=f", electrical_conductivity: {10 * sigma!r} S/m",
            extra="    options: {formulation: electroquasistatic}\n"
            "    initial: {electric_potential: 0 V}",
            step=f"{{type: transient, scheme: backward_euler, span: {span}}}",
        )
    out = shared_dir / name
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    rows = probe_rows(out / "main_es_probes.csv")
    if sigma is not None:
        rows = [r for r in rows if float(r["time [s]"]) == pytest.approx(DT)]
    assert len(rows) == 15
    line = [float(r["electric_potential [V]"]) for r in rows]
    if sigma is None:
        charges = {q.boundary: q.value for q in report.result.boundary_quantities}
    else:  # the current is positive leaving the domain; the charge arrives with -I dt
        charges = {
            q.boundary: -q.value * DT
            for q in report.result.boundary_quantities
            if q.name == "current" and q.sides is None
        }
    return line, charges


def test_eqs_without_conduction_is_electrostatics(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    line, charges = _solve("es_limit", None, write_model, shared_dir, probe_rows)

    def difference(sigma: float) -> tuple[float, float]:
        name = f"eqs_{sigma:g}".replace(".", "_").replace("-", "m").replace("+", "")
        other, moved = _solve(name, sigma, write_model, shared_dir, probe_rows)
        worst = max(abs(a - b) for a, b in zip(line, other, strict=True))
        return worst / 10.0, abs(moved["wire"] / charges["wire"] - 1)

    potential, charge = difference(0.0)
    print(f"EQS sigma = 0: potential {potential:.1e} of U, charge {charge:.1e}")
    assert potential < 1e-10
    assert charge < 1e-9
    small = 1e-3 * EPS0 / DT  # sigma dt / eps0 = 1e-3
    first, second = difference(small), difference(small / 2)
    print(f"EQS small sigma: {first}, halved {second}")
    for a, b in zip(first, second, strict=True):
        assert 0 < a < 1e-2
        assert a / b == pytest.approx(2.0, rel=0.02)
    conduction, _ = difference(1e4 * EPS0 / DT)
    print(f"EQS conduction: potential {conduction:.2e} of U away from electrostatics")
    assert conduction > 1e-2
