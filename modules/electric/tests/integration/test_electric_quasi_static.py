"""Electric currents in a transient step: quasi-static, solved at each instant (ADR 0018).

A bar whose terminal follows U(t) = 1 V + 2 V/s * t, with no initial value given:
at every written instant, the first included, the middle of the bar is at U(t) / 2
and, at the end, the current is U(t_end) sigma A / L. Backward Euler and
Crank-Nicolson give the same answer (the scheme does not apply), and the time of
the current is the end of the span. Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

SIGMA, L = 4.0, 0.1  # S/m, m

MODEL = """\
schema_version: 1
name: ramp
geometry:
  space: 1d
  regions: [bar]
  boundaries: [terminal, ground_end]
  source: {{primitive: interval, size: [10 cm], sides: {{terminal: xmin, ground_end: xmax}}}}
mesh: {{max_size: 1 cm}}
materials:
  m: {{regions: bar, properties: {{electrical_conductivity: 4 S/m}}}}
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - type: electric_potential
        boundaries: terminal
        electric_potential: {{expression: "1[V] + 2[V/s]*t"}}
      - {{type: ground, boundaries: ground_end}}
studies:
  main:
    steps:
      - {{type: transient, scheme: {scheme}, span: {{end: 1 s, step: 0.25 s}}}}
probes:
  middle: {{point: [5 cm]}}
"""


@pytest.mark.parametrize("scheme", ["backward_euler", "crank_nicolson"])
def test_ramped_terminal_is_followed_at_every_instant(
    scheme: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    out = shared_dir / scheme
    report = run(write_model(f"ramp_{scheme}", MODEL.format(scheme=scheme)), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    rows = probe_rows(out / "main_electric_probes.csv")
    times = [float(r["time [s]"]) for r in rows]
    assert times == pytest.approx([0.0, 0.25, 0.5, 0.75, 1.0])
    for row, t in zip(rows, times, strict=True):
        middle = float(row["electric_potential [kg*m**2/A/s**3]"])
        assert middle == pytest.approx((1 + 2 * t) / 2, rel=1e-12)
    currents = {q.boundary: q for q in report.result.boundary_quantities}
    expected = 3.0 * SIGMA / L  # U(1 s) = 3 V, per m^2
    assert currents["ground_end"].value == pytest.approx(expected, rel=1e-12)
    assert currents["terminal"].value == pytest.approx(-expected, rel=1e-12)
    assert currents["ground_end"].time == pytest.approx(1.0)
