"""A total current over outer faces, ``total_current`` (ADR 0092); serial and ``mpirun -n 2``.

- A resistor fed with I at one end: the fed end is at I L / (sigma A), in 2D and 3D, and the
  current out of the grounded end is I.
- The same with the electroquasistatic formulation, whose current varies in time.
- One current over two faces of different areas equals the density I / (A1 + A2) written by hand.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
SIGMA, L, CURRENT = 5.0e6, 0.1, 250.0  # S/m, m, A

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [bar]
  boundaries: [fed, side, ground_end]
  source:
    primitive: {primitive}
    size: {size}
    sides: {{fed: xmin, side: ymin, ground_end: xmax}}
mesh: {{max_size: 2 cm}}
materials:
  m:
    regions: bar
    properties: {{electrical_conductivity: 5e6 S/m, relative_permittivity: 1}}
physics:
  electric:
    type: electric_currents
{extra}    boundary_conditions:
      - {{type: ground, boundaries: ground_end}}
      - {{{condition}}}
studies:
  main: {{steps: [{step}]}}
"""

BOX = {"space": "3d", "primitive": "box", "size": "[10 cm, 4 cm, 2 cm]"}
PLATE = {"space": "2d", "primitive": "rectangle", "size": "[10 cm, 4 cm]"}


def _solve(
    write: Write,
    out: Path,
    name: str,
    condition: str,
    shape: dict[str, str],
    step: str = "{type: stationary}",
    extra: str = "",
) -> tuple[dict[str, float], float]:
    """Run a model; return the current out through each face and the highest potential."""
    text = MODEL.format(name=name, condition=condition, step=step, extra=extra, **shape)
    report = run(write(name, text), out / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    currents = {q.boundary: q.value for q in report.result.boundary_quantities}
    [field] = [f for f in report.result.fields if f.name == "electric_potential"]
    return currents, field.maximum


@pytest.mark.parametrize(("shape", "area"), [(PLATE, 0.04), (BOX, 0.0008)])
def test_resistor_fed_with_a_current(
    shape: dict[str, str], area: float, write_model: Write, shared_dir: Path
) -> None:
    condition = f"type: total_current, boundaries: fed, current: {CURRENT} A"
    name = f"resistor_{shape['space']}"
    currents, highest = _solve(write_model, shared_dir, name, condition, shape)
    assert currents["fed"] == pytest.approx(-CURRENT, rel=1e-12)
    assert currents["ground_end"] == pytest.approx(CURRENT, rel=1e-9)
    assert highest == pytest.approx(CURRENT * L / (SIGMA * area), rel=1e-9)


def test_a_current_that_varies_in_time(write_model: Write, shared_dir: Path) -> None:
    currents, _ = _solve(
        write_model,
        shared_dir,
        "pulse",
        'type: total_current, boundaries: fed, current: {expression: "100[A/s] * t"}',
        PLATE,
        "{type: transient, span: {end: 1 s, step: 0.5 s}}",
        "    options: {formulation: electroquasistatic}\n    initial: {electric_potential: 0 V}\n",
    )
    assert currents["fed"] == pytest.approx(-100.0, rel=1e-9)
    assert currents["ground_end"] == pytest.approx(100.0, rel=1e-9)


def test_two_faces_share_it_by_area(write_model: Write, shared_dir: Path) -> None:
    density = CURRENT / (0.0008 + 0.002)
    total = f"type: total_current, boundaries: [fed, side], current: {CURRENT} A"
    by_hand = (
        "type: normal_current_density, boundaries: [fed, side], "
        f"current_density: {density!r} A/m^2"
    )
    currents, highest = _solve(write_model, shared_dir, "shared", total, BOX)
    same, high = _solve(write_model, shared_dir, "by_hand", by_hand, BOX)
    assert currents == pytest.approx(same, rel=1e-10)
    assert highest == pytest.approx(high, rel=1e-12)
    assert currents["side"] == pytest.approx(-density * 0.002, rel=1e-11)
