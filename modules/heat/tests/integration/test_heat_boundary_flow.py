"""Heat flow through each named boundary, ``integral of -k grad(T) . n ds`` (positive outwards).

Closed-form checks, also run under ``mpirun -n 2``:

- Wall between two fixed temperatures (1D, 2D and 3D): the field is linear, so
  P1 is exact and each face carries k (T_1 - T_2) / L times its area (per unit
  depth in 2D, per unit area in 1D), with opposite signs.
- Wall with fixed temperature and convection (2D): both faces carry
  q = (T_0 - T_inf) / (L / k + 1 / h).
- Wall with a uniform source between two faces at the same temperature: the
  field is quadratic, so P2 is exact, each face carries Q V / 2 out and the sum
  is the power Q V (energy balance). P1 takes the secant slope of the last
  cell: in 1D each face gives Q (L - h) / 2, first order in the cell size h.
- Pipe wall (2d_axisymmetric) between two fixed temperatures:
  Q = 2 pi k (T_1 - T_2) H / ln(r_2 / r_1) in through the inner face and out
  through the outer one.
- Wall with k(T) linear in T (Kirchhoff): q = h (T_s - T_inf) on both faces.
- A long transient reaches the steady flow; the value is at the final time.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.application.ports.simulation import BoundaryQuantity
from omphys.interfaces.api import run
from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation

pytestmark = pytest.mark.integration

K = 14.9  # W/(m*K)
L = 0.1  # m
T_HOT, T_COLD = 473.15, 293.15  # K

WALL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [wall]
  boundaries: [hot_face, cooled_face]
  source:
    primitive: {primitive}
    size: {size}
    sides: {{hot_face: xmin, cooled_face: xmax}}
mesh: {{max_size: {max_size}}}
materials:
  steel:
    regions: wall
    properties:
      thermal_conductivity: {k} W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
{conditions}
{extra}
studies:
  main: {{steps: [{step}]}}
"""

GEOMETRIES = {  # primitive, size, max_size, area of a face (1 in 1D, depth 1 m in 2D)
    "1d": ("interval", "[10 cm]", "1 cm", 1.0),
    "2d": ("rectangle", "[10 cm, 4 cm]", "1 cm", 0.04),
    "3d": ("box", "[10 cm, 4 cm, 4 cm]", "2 cm", 0.04 * 0.04),
}
UNITS = {"1d": "W/m^2", "2d": "W/m", "3d": "W"}

FIXED = [
    f"{{type: temperature, boundaries: hot_face, temperature: {T_HOT} K}}",
    f"{{type: temperature, boundaries: cooled_face, temperature: {T_COLD} K}}",
]


def _wall(
    name: str,
    space: str,
    conditions: list[str],
    extra: str = "",
    step: str = "{type: stationary}",
) -> str:
    primitive, size, max_size, _ = GEOMETRIES[space]
    return WALL.format(
        name=name,
        space=space,
        primitive=primitive,
        size=size,
        max_size=max_size,
        k=K,
        conditions="\n".join(f"      - {c}" for c in conditions),
        extra=extra,
        step=step,
    )


def _flows(path: Path, out: Path) -> dict[str, BoundaryQuantity]:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    flows = {q.boundary: q for q in report.result.boundary_quantities}
    assert all(q.name == "heat_flow" and q.physics == "heat" for q in flows.values())
    entries = report.manifest["boundary_quantities"]
    assert [(e["boundary"], e["value"]) for e in entries] == [
        (q.boundary, q.value) for q in report.result.boundary_quantities
    ]
    return flows


@pytest.fixture
def degree(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> int:
    """Make the backend use the heat formulation of the parametrized degree."""
    import omphys.infrastructure.fenicsx.backend as backend

    value: int = request.param
    monkeypatch.setattr(backend, "load_formulation", lambda *_: HeatFenicsxFormulation(value))
    return value


@pytest.mark.parametrize("space", ["1d", "2d", "3d"])
def test_wall_between_fixed_temperatures(
    space: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    flows = _flows(
        write_model(f"fixed_{space}", _wall(f"fixed_{space}", space, FIXED)), shared_dir
    )
    expected = K * (T_HOT - T_COLD) / L * GEOMETRIES[space][3]
    assert flows["hot_face"].value == pytest.approx(-expected, rel=1e-9)
    assert flows["cooled_face"].value == pytest.approx(expected, rel=1e-9)
    assert flows["hot_face"].unit == UNITS[space]
    assert flows["hot_face"].time is None
    assert (flows["hot_face"].study, flows["hot_face"].step) == ("main", 1)


def test_wall_with_convection(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    h, t_inf = 50.0, 293.15
    conditions = [
        f"{{type: temperature, boundaries: hot_face, temperature: {T_HOT} K}}",
        "{type: convection, boundaries: cooled_face, heat_transfer_coefficient: "
        f"{h} W/(m^2*K), external_temperature: {t_inf} K}}",
    ]
    flows = _flows(write_model("convection", _wall("convection", "2d", conditions)), shared_dir)
    q = (T_HOT - t_inf) / (L / K + 1 / h) * GEOMETRIES["2d"][3]
    assert flows["hot_face"].value == pytest.approx(-q, rel=1e-9)
    assert flows["cooled_face"].value == pytest.approx(q, rel=1e-9)


SOURCE = "    sources: [{type: heat_source, regions: wall, power_density: 1e5 W/m^3}]"
POWER = 1.0e5  # W/m^3
BOTH_COLD = [
    f"{{type: temperature, boundaries: hot_face, temperature: {T_COLD} K}}",
    f"{{type: temperature, boundaries: cooled_face, temperature: {T_COLD} K}}",
]


@pytest.mark.parametrize("degree", [2], indirect=True)
@pytest.mark.parametrize("space", ["1d", "3d"])
def test_source_power_leaves_through_the_faces_exactly_with_p2(
    degree: int, space: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    name = f"source_{space}"
    flows = _flows(write_model(name, _wall(name, space, BOTH_COLD, SOURCE)), shared_dir)
    power = POWER * L * GEOMETRIES[space][3]  # Q V
    assert flows["hot_face"].value == pytest.approx(power / 2, rel=1e-9)
    assert flows["cooled_face"].value == pytest.approx(power / 2, rel=1e-9)
    total = flows["hot_face"].value + flows["cooled_face"].value
    assert total == pytest.approx(power, rel=1e-9)


@pytest.mark.parametrize("degree", [1], indirect=True)
def test_source_with_p1_takes_the_secant_slope_of_the_last_cell(
    degree: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    flows = _flows(
        write_model("source_p1", _wall("source_p1", "1d", BOTH_COLD, SOURCE)), shared_dir
    )
    cell = 0.01  # m: 10 equal cells
    for face in ("hot_face", "cooled_face"):
        assert flows[face].value == pytest.approx(POWER * (L - cell) / 2, rel=1e-9)


PIPE = """\
schema_version: 1
name: {name}
geometry:
  space: 2d_axisymmetric
  regions: [pipe]
  boundaries: [inner, outer]
  source:
    primitive: rectangle
    origin: [{r1} m, 0 m]
    size: [{width} m, {height} m]
    sides: {{inner: xmin, outer: xmax}}
mesh: {{max_size: {max_size} m}}
materials:
  m: {{regions: pipe, properties: {{thermal_conductivity: {k} W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: inner, temperature: {t1} K}}
      - {{type: temperature, boundaries: outer, temperature: {t2} K}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


@pytest.mark.parametrize(("degree", "rel"), [(1, 1e-2), (2, 3e-5)], indirect=["degree"])
def test_pipe_wall_carries_the_logarithmic_heat_flow(
    degree: int, rel: float, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """The flow converges at the rate of the gradient: order p for Pp elements."""
    import numpy as np

    r1, r2, height, k, t1, t2 = 0.05, 0.08, 0.01, 0.5, 450.0, 290.0
    expected = 2 * math.pi * k * (t1 - t2) * height / math.log(r2 / r1)
    sizes = (0.002, 0.001, 0.0005)
    errors: dict[str, list[float]] = {"inner": [], "outer": []}
    for size in sizes:
        name = f"pipe_flow{degree}_{int(size * 1e4)}"
        model = PIPE.format(
            name=name, r1=r1, width=r2 - r1, height=height, max_size=size, k=k, t1=t1, t2=t2
        )
        flows = _flows(write_model(name, model), shared_dir / name)
        assert flows["inner"].unit == "W"
        errors["inner"].append(abs(flows["inner"].value + expected) / expected)
        errors["outer"].append(abs(flows["outer"].value - expected) / expected)
    for face, values in errors.items():
        rate = np.polyfit(np.log(sizes), np.log(values), 1)[0]
        assert rate == pytest.approx(degree, abs=0.2), (face, rate, values)
        assert values[-1] < rel, (face, values)


KIRCHHOFF = """\
schema_version: 1
name: kirchhoff_flow
geometry:
  space: 1d
  regions: [wall]
  boundaries: [hot, cooled]
  source: {primitive: interval, size: [5 cm], sides: {hot: xmin, cooled: xmax}}
mesh: {max_size: 5 mm}
materials:
  m:
    regions: wall
    properties:
      thermal_conductivity:
        table: {temperature: [250 K, 600 K], value: [10 W/(m*K), 30 W/(m*K)]}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: 500 K}
      - type: convection
        boundaries: cooled
        heat_transfer_coefficient: 200 W/(m^2*K)
        external_temperature: 300 K
studies:
  main: {steps: [{type: stationary}]}
"""


@pytest.mark.parametrize(("degree", "rel"), [(1, 1e-2), (2, 1e-4)], indirect=["degree"])
def test_tabulated_conductivity_wall_matches_kirchhoff(
    degree: int, rel: float, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    t1, t_inf, h, length = 500.0, 300.0, 200.0, 0.05

    def k(t: float) -> float:
        return 10.0 + 20.0 * (t - 250.0) / 350.0

    def imbalance(ts: float) -> float:  # conduction (exact for k linear in T) - convection
        return 0.5 * (k(ts) + k(t1)) * (t1 - ts) / length - h * (ts - t_inf)

    low, high = t_inf, t1
    for _ in range(200):
        mid = 0.5 * (low + high)
        low, high = (mid, high) if imbalance(mid) > 0 else (low, mid)
    q = h * (0.5 * (low + high) - t_inf)
    flows = _flows(write_model(f"kirchhoff_flow{degree}", KIRCHHOFF), shared_dir)
    assert flows["hot"].value == pytest.approx(-q, rel=rel)
    assert flows["cooled"].value == pytest.approx(q, rel=rel)


def test_long_transient_reaches_the_steady_flow_at_its_final_time(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    # alpha = k / (rho c_p) ~ 1.5e-5 m^2/s: L^2 / alpha ~ 670 s; 20000 s is steady.
    step = "{type: transient, span: {end: 20000 s, step: 500 s}}"
    extra = f"    initial: {{temperature: {T_COLD} K}}"
    model = _wall("transient", "1d", FIXED, extra, step)
    flows = _flows(write_model("transient", model), shared_dir)
    expected = K * (T_HOT - T_COLD) / L
    assert flows["hot_face"].time == pytest.approx(20000.0)
    assert flows["hot_face"].value == pytest.approx(-expected, rel=1e-6)
    assert flows["cooled_face"].value == pytest.approx(expected, rel=1e-6)
