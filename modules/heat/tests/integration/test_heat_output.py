"""Output of fields of degree 2: XDMF holds them interpolated into P1 at the mesh nodes.

The backend loads the published (P1) formulation by entry point; these tests
replace it with ``HeatFenicsxFormulation(2)``. The field summaries come from
the P2 solution itself.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run
from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation

pytestmark = pytest.mark.integration

K = 14.9  # W/(m*K)
L = 0.1  # m
Q = 1.0e5  # W/m^3
C = 273.15

WALL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [wall]
  boundaries: [left, right]
  source: {{primitive: interval, size: [10 cm], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: 1 cm}}
materials:
  steel:
    regions: wall
    properties:
      thermal_conductivity: {k} W/(m*K)
      density: {rho} kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [left, right], temperature: 20 degC}}
    sources:
      - {{type: heat_source, regions: wall, power_density: {q} W/m^3}}
    initial: {{temperature: 20 degC}}
studies:
  main: {{steps: [{step}]}}
"""


@pytest.fixture(autouse=True)
def _degree_two(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the backend use the heat formulation with P2 elements."""
    import omphys.infrastructure.fenicsx.backend as backend

    monkeypatch.setattr(backend, "load_formulation", lambda *_: HeatFenicsxFormulation(2))


def _files(out: Path, stem: str) -> tuple[Path, Path]:
    xdmf = out / f"{stem}.xdmf"
    return xdmf, xdmf.with_suffix(".h5")


def test_stationary_p2_is_written_and_summarised(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    model = WALL.format(name="p2_steady", k=K, rho=7900, q=Q, step="{type: stationary}")
    out = shared_dir / "out"
    report = run(write_model("p2_steady", model), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None

    xdmf, h5 = _files(out, "main_heat")
    assert set(report.result.files) == {xdmf, h5}
    assert xdmf.is_file() and h5.is_file()
    assert len(re.findall(r"<Time Value=", xdmf.read_text(encoding="utf-8"))) == 1
    # P2 on 10 cells: 11 vertices and 10 midpoints.
    assert report.result.info["unknowns"] == 21

    # T(x) = T0 + Q x (L - x) / (2 k) is quadratic, so P2 reproduces it exactly.
    [field] = report.result.fields
    assert field.minimum == pytest.approx(20 + C, rel=1e-12)
    assert field.maximum == pytest.approx(20 + C + Q * L**2 / (8 * K), rel=1e-10)


def test_transient_p2_writes_a_time_series(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    # With rho c_p = 1 J/(m^3*K) the wall settles (time constant ~7e-5 s) well before 1 s.
    step = "{type: transient, span: {end: 1 s, step: 0.1 s}, output_every: 4}"
    model = WALL.format(name="p2_transient", k=K, rho=1, q=Q, step=step)
    out = shared_dir / "out"
    report = run(write_model("p2_transient", model), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None

    xdmf, h5 = _files(out, "main_heat")
    assert set(report.result.files) == {xdmf, h5}
    assert h5.is_file()
    times = [float(t) for t in re.findall(r'<Time Value="([^"]+)"', xdmf.read_text("utf-8"))]
    # The start, steps 4 and 8, and the last step (10).
    assert times == pytest.approx([0.0, 0.4, 0.8, 1.0])

    [field] = report.result.fields
    assert field.time == pytest.approx(1.0)
    assert field.minimum == pytest.approx(20 + C, rel=1e-12)
    assert field.maximum == pytest.approx(20 + C + Q * L**2 / (8 * K), rel=1e-10)
