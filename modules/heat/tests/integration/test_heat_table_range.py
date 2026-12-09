"""The run manifest says when the temperature leaves a material table (ADR 0024, section 5).

The wall of ``test_heat_tabulated.py``: 5 cm, 500 K on one face, convection
(200 W/(m^2 K), 300 K) on the other. Whatever the conductivity between 10
and 30 W/(m K), the Biot number h L / k is at least 1/3, so the cooled face
stays below 450 K and the field spans [T_s, 500 K] with T_s < 450 K.

- k(T) tabulated in 450-480 K: both ends are left; the warning gives the
  table's ends and the field's range, which here is the field summary's.
- k(T) in 250-600 K: no warning, no ``warnings`` section.
- Transient, c_p(T) in 250-400 K, from 300 K: the hot face reaches 500 K.
- Transient from 600 K with c_p(T) in 250-550 K: the final field is inside
  the table, but its initial value was not; the range covers the whole step.
- A constant property with ``valid_for`` in temperature: ``outside_valid_for``.

They run in serial and under ``mpirun -n 2`` (the 10-cell wall leaves a process
with few or no cells of a region near the ends).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

WALL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [wall]
  boundaries: [hot, cooled]
  source: {{primitive: interval, size: [5 cm], sides: {{hot: xmin, cooled: xmax}}}}
mesh: {{max_size: 5 mm}}
materials:
  m:
    regions: wall
    properties:
      thermal_conductivity: {k}
      density: {density}
      heat_capacity: {c_p}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: hot, temperature: 500 K}}
      - type: convection
        boundaries: cooled
        heat_transfer_coefficient: 200 W/(m^2*K)
        external_temperature: 300 K
    initial: {{temperature: {initial}}}
studies:
  main: {{steps: [{step}]}}
"""

TRANSIENT = "{type: transient, span: {end: 2 s, step: 0.1 s}, output_every: 20}"


def _k(a: str, b: str) -> str:
    return f"{{table: {{temperature: [{a}, {b}], value: [10 W/(m*K), 30 W/(m*K)]}}}}"


def _wall(
    name: str,
    k: str = "20 W/(m*K)",
    c_p: str = "1 J/(kg*K)",
    density: str = "1000 kg/m^3",
    initial: str = "300 K",
    step: str = "{type: stationary}",
) -> str:
    return WALL.format(name=name, k=k, c_p=c_p, density=density, initial=initial, step=step)


def _run(write_model: Callable[[str, str], Path], shared_dir: Path, name: str, text: str) -> Any:
    report = run(write_model(name, text), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    return report


def test_steady_temperature_outside_a_conductivity_table_is_recorded(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    report = _run(write_model, shared_dir, "k_out", _wall("k_out", k=_k("450 K", "480 K")))
    [field] = report.result.fields
    assert field.minimum < 450.0
    assert field.maximum == pytest.approx(500.0, rel=1e-12)
    [warning] = report.manifest["warnings"]
    low, high = warning.pop("range_of_field")
    assert warning == {
        "study": "main",
        "step": 1,
        "physics": "heat",
        "material": "model/m",  # an inline material: model/<label>
        "property": "thermal_conductivity",
        "regions": ["wall"],
        "field": "temperature",
        "unit": "K",
        "kind": "extrapolated",
        "range_of_table": [450.0, 480.0],
    }
    # One region over the whole domain: the field's range is the field summary's.
    assert low == pytest.approx(field.minimum, rel=1e-12)
    assert high == pytest.approx(field.maximum, rel=1e-12)


def test_steady_temperature_inside_the_table_records_nothing(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    report = _run(write_model, shared_dir, "k_in", _wall("k_in", k=_k("250 K", "600 K")))
    assert "warnings" not in report.manifest
    assert report.result.warnings == ()


def test_transient_crossing_the_end_of_a_heat_capacity_table_is_recorded(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    c_p = "{table: {temperature: [250 K, 400 K], value: [1 J/(kg*K), 2 J/(kg*K)]}}"
    text = _wall("cp_out", c_p=c_p, step=TRANSIENT)
    report = _run(write_model, shared_dir, "cp_out", text)
    assert report.manifest["engine"]["nonlinear_storage"] == ["heat"]
    [warning] = report.manifest["warnings"]
    assert warning["property"] == "heat_capacity"
    assert warning["kind"] == "extrapolated"
    assert warning["range_of_table"] == [250.0, 400.0]
    low, high = warning["range_of_field"]
    assert high == pytest.approx(500.0, rel=1e-12)  # the hot face
    assert low == pytest.approx(300.0, abs=1.0)  # the initial value (within the undershoot)


def test_transient_range_covers_the_whole_step(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    c_p = "{table: {temperature: [250 K, 550 K], value: [1 J/(kg*K), 2 J/(kg*K)]}}"
    text = _wall("cooling", c_p=c_p, initial="600 K", step=TRANSIENT)
    report = _run(write_model, shared_dir, "cooling", text)
    [field] = report.result.fields
    assert field.maximum < 550.0  # the final field is inside the table
    [warning] = report.manifest["warnings"]
    assert warning["property"] == "heat_capacity"
    assert warning["range_of_table"] == [250.0, 550.0]
    low, high = warning["range_of_field"]
    assert high == pytest.approx(600.0, rel=1e-12)  # the initial value
    assert low <= field.minimum


def test_constant_property_outside_its_valid_for_is_recorded(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    k = "{value: 20 W/(m*K), valid_for: {temperature: [0 degC, 200 degC]}}"
    report = _run(write_model, shared_dir, "valid", _wall("valid", k=k))
    [field] = report.result.fields
    [warning] = report.manifest["warnings"]
    assert warning["kind"] == "outside_valid_for"
    assert warning["property"] == "thermal_conductivity"
    assert warning["valid_for"] == pytest.approx([273.15, 473.15])
    assert warning["range_of_field"] == pytest.approx([field.minimum, field.maximum], rel=1e-12)


LAYERS = """\
schema_version: 1
name: layers
geometry:
  space: 1d
  regions: [inner, outer]
  boundaries: [hot, cold]
  source:
    primitive: interval
    layers: {inner: 5 mm, outer: 45 mm}
    sides: {hot: xmin, cold: xmax}
mesh: {max_size: 5 mm}
materials:
  a:
    regions: inner
    properties:
      thermal_conductivity:
        table: {temperature: [300 K, 450 K], value: [10 W/(m*K), 30 W/(m*K)]}
  b:
    regions: outer
    properties:
      thermal_conductivity:
        table: {temperature: [250 K, 600 K], value: [1 W/(m*K), 1 W/(m*K)]}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: 500 K}
      - {type: temperature, boundaries: cold, temperature: 300 K}
studies:
  main: {steps: [{type: stationary}]}
"""


def test_the_range_is_taken_over_the_material_regions_only(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    # The inner layer (k held at 30 W/(m K) above 450 K) takes 200 K x R_inner / R_total,
    # with R = 5 mm / 30 and 45 mm / 1: the junction is at about 499.26 K. The field
    # spans 300-500 K, inside b's table; over a's layer it spans 499.26-500 K. Under
    # mpirun -n 2 one process owns few or no cells of the thin inner layer.
    report = _run(write_model, shared_dir, "layers", LAYERS)
    [field] = report.result.fields
    assert field.minimum == pytest.approx(300.0, rel=1e-12)
    [warning] = report.manifest["warnings"]
    assert warning["material"] == "model/a"
    assert warning["regions"] == ["inner"]
    assert warning["range_of_table"] == [300.0, 450.0]
    junction = 500.0 - 200.0 * (0.005 / 30) / (0.005 / 30 + 0.045)
    assert warning["range_of_field"] == pytest.approx([junction, 500.0], rel=1e-9)
