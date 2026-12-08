"""Output of fields of degree 2: XDMF at the mesh nodes, and VTX at degree 2 without loss.

The backend loads the published (P1) formulation by entry point; the P2 tests
replace it with ``HeatFenicsxFormulation(2)``. The field summaries come from
the P2 solution itself. The VTX files are read back with the ADIOS2 C library
(see ``read_vtx`` in ``conftest.py``) and compared with the exact solution,
which P2 reproduces.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from omphys.interfaces.api import run
from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation

pytestmark = pytest.mark.integration

K = 14.9  # W/(m*K)
L = 0.1  # m
Q = 1.0e5  # W/m^3
C = 273.15
T0 = 20 + C  # K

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

ReadVtx = Callable[[Path, str], list[dict[str, np.ndarray]]]


@pytest.fixture
def degree_two(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the backend use the heat formulation with P2 elements."""
    import omphys.infrastructure.fenicsx.backend as backend

    monkeypatch.setattr(backend, "load_formulation", lambda *_: HeatFenicsxFormulation(2))


def exact(x: np.ndarray) -> np.ndarray:
    """Steady temperature of the wall, T0 + Q x (L - x) / (2 k), quadratic in x."""
    return T0 + Q * x * (L - x) / (2 * K)


def _files(out: Path, stem: str) -> tuple[Path, Path, Path]:
    xdmf = out / f"{stem}.xdmf"
    return xdmf, xdmf.with_suffix(".h5"), xdmf.with_suffix(".bp")


@pytest.mark.usefixtures("degree_two")
def test_stationary_p2_is_written_and_summarised(
    write_model: Callable[[str, str], Path], shared_dir: Path, vtx_steps: ReadVtx
) -> None:
    model = WALL.format(name="p2_steady", k=K, rho=7900, q=Q, step="{type: stationary}")
    out = shared_dir / "out"
    report = run(write_model("p2_steady", model), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None

    xdmf, h5, bp = _files(out, "main_heat")
    assert report.result.files == (xdmf, h5, bp)
    assert xdmf.is_file() and h5.is_file()
    assert len(re.findall(r"<Time Value=", xdmf.read_text(encoding="utf-8"))) == 1
    # P2 on 10 cells: 11 vertices and 10 midpoints.
    assert report.result.info["unknowns"] == 21
    assert "notes" not in report.result.info
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert str(bp) in manifest["files"]

    # T(x) is quadratic, so P2 reproduces it exactly.
    [field] = report.result.fields
    assert field.minimum == pytest.approx(T0, rel=1e-12)
    assert field.maximum == pytest.approx(T0 + Q * L**2 / (8 * K), rel=1e-10)

    # The VTX file holds the P2 field itself: its values at the P2 nodes (vertices
    # and midpoints) are the exact solution there, to round-off.
    assert bp.is_dir()
    assert {"md.idx", "data.0"} <= {p.name for p in bp.iterdir()}
    [step] = vtx_steps(bp, "temperature")
    assert step["time"] == 0.0
    x = step["geometry"][:, 0]
    assert len(x) >= 21  # more under MPI: each process writes its ghost nodes too
    assert len(np.unique(np.round(x, 12))) == 21
    np.testing.assert_allclose(step["temperature"], exact(x), rtol=1e-12)


@pytest.mark.usefixtures("degree_two")
def test_transient_p2_writes_a_time_series(
    write_model: Callable[[str, str], Path], shared_dir: Path, vtx_steps: ReadVtx
) -> None:
    # With rho c_p = 1 J/(m^3*K) the wall settles (time constant ~7e-5 s) well before 1 s.
    step = "{type: transient, span: {end: 1 s, step: 0.1 s}, output_every: 4}"
    model = WALL.format(name="p2_transient", k=K, rho=1, q=Q, step=step)
    out = shared_dir / "out"
    report = run(write_model("p2_transient", model), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None

    xdmf, h5, bp = _files(out, "main_heat")
    assert report.result.files == (xdmf, h5, bp)
    assert h5.is_file()
    times = [float(t) for t in re.findall(r'<Time Value="([^"]+)"', xdmf.read_text("utf-8"))]
    # The start, steps 4 and 8, and the last step (10).
    assert times == pytest.approx([0.0, 0.4, 0.8, 1.0])

    [field] = report.result.fields
    assert field.time == pytest.approx(1.0)
    assert field.minimum == pytest.approx(T0, rel=1e-12)
    assert field.maximum == pytest.approx(T0 + Q * L**2 / (8 * K), rel=1e-10)

    # The VTX file has the same instants as the XDMF file, at degree 2.
    steps = vtx_steps(bp, "temperature")
    assert [s["time"] for s in steps] == pytest.approx([0.0, 0.4, 0.8, 1.0])
    np.testing.assert_array_equal(steps[0]["temperature"], T0)  # the initial condition
    for later in steps[1:]:
        x = later["geometry"][:, 0]
        np.testing.assert_allclose(later["temperature"], exact(x), rtol=1e-10)


def test_p1_gets_no_vtx_file(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    model = WALL.format(name="p1_steady", k=K, rho=7900, q=Q, step="{type: stationary}")
    out = shared_dir / "out"
    report = run(write_model("p1_steady", model), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None

    xdmf, h5, bp = _files(out, "main_heat")
    assert report.result.files == (xdmf, h5)
    assert not bp.exists()
    assert not list(out.glob("*.bp"))
    assert report.result.info["unknowns"] == 11


@pytest.mark.usefixtures("degree_two")
def test_p2_without_adios2_skips_the_vtx_file_with_a_note(
    write_model: Callable[[str, str], Path], shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import dolfinx

    from omphys.infrastructure.fenicsx.output import VTX_SKIPPED

    monkeypatch.setattr(dolfinx, "has_adios2", False)
    model = WALL.format(name="p2_no_adios2", k=K, rho=7900, q=Q, step="{type: stationary}")
    out = shared_dir / "out"
    report = run(write_model("p2_no_adios2", model), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None

    xdmf, h5, bp = _files(out, "main_heat")
    assert report.result.files == (xdmf, h5)
    assert not bp.exists()
    assert report.result.info["notes"] == [VTX_SKIPPED]
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["engine"]["notes"] == [VTX_SKIPPED]
