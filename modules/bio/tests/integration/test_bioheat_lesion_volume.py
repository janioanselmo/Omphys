r"""Lesion volume :math:`\int [\Omega \geq 1] dx` in the run manifest (ADR 0032 5.2, ADR 0038).

With ``thermal_damage: arrhenius`` the manifest's ``region_quantities`` hold
``lesion_volume`` per damaged region and in total, at the end of each transient
step (m in 1D). Henriques' skin parameters (A = 3.1e98 1/s, E_a = 628 kJ/mol;
illustrative):

- **uniform temperature**, two layers with A and A/100: the damage is uniform
  in each, so the lesion is all of the first and none of the second (exact
  cellwise; nodal, the interface node carries the larger rate, so the second
  layer's lesion is less than one cell), and nothing before the damage reaches
  1; also in a coupled cluster (``joule_heating`` with no voltage);
- **linear temperature** :math:`T(x) = T_0 + (T_1 - T_0) x / L` held for a time
  :math:`t` (faces fixed, no perfusion, started from the profile, so the field
  is exact): :math:`\Omega = A e^{-E_a/(R T)} t` is 1 at
  :math:`T^* = E_a / (R \ln(A t))`, so the lesion is
  :math:`V = L (T_1 - T^*) / (T_1 - T_0)`; the volume converges with the mesh.

Each check holds under ``mpirun -n 2`` (the volumes are summed over processes).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

A, E_A, R = 3.1e98, 6.28e5, 8.314462618  # 1/s, J/mol, J/(mol*K)

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [hot, cool]
  boundaries: [left, right]
  source: {{primitive: interval, layers: {{hot: 10 mm, cool: 10 mm}}, \
sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: {max_size!r} m}}
materials:
  hot:
    regions: hot
    properties:
{tissue}      damage_frequency_factor: 3.1e98 1/s
  cool:
    regions: cool
    properties:
{tissue}      damage_frequency_factor: {cool_factor} 1/s
physics:
  tissue:
    type: bioheat
    discretization: {{degree: {degree}}}
    options: {{thermal_damage: arrhenius, damage_field: {field}}}
    parameters:
      blood_density: 1050 kg/m^3
      blood_heat_capacity: 3617 J/(kg*K)
      arterial_temperature: 37 degC
{conditions}    initial: {{temperature: {initial}}}
{extra_physics}studies:
  main:
    steps:
      - {{type: transient, span: {{end: {end!r} s, step: {step!r} s}}, scheme: backward_euler}}
"""

TISSUE = """\
      thermal_conductivity: 0.37 W/(m*K)
      density: 1109 kg/m^3
      heat_capacity: 3391 J/(kg*K)
      blood_perfusion_rate: 0 1/s
      damage_activation_energy: 628 kJ/mol
"""
UNIFORM = 52.0 + 273.15  # K


def _lesion(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    name: str,
    **given: Any,
) -> dict[str | None, float]:
    """Run the model; return the lesion volume by region (``None``: total), in m."""
    values: dict[str, Any] = {
        "max_size": 1e-3,
        "degree": 1,
        "field": "nodal",
        "conditions": "",
        "initial": f"{UNIFORM!r} K",
        "end": 600.0,
        "step": 60.0,
        "extra_material": "",  # one more property line, in both materials
        "extra_physics": "",
        "cool_factor": "3.1e96",
    }
    values.update(given)
    out = shared_dir / name
    tissue = TISSUE + values.pop("extra_material")
    report = run(write_model(name, MODEL.format(name=name, tissue=tissue, **values)), out)
    assert report.ok, [str(p) for p in report.problems]
    entries = report.manifest["region_quantities"]
    assert all(
        e["name"] == "lesion_volume" and e["unit"] == "m" and e["physics"] == "tissue"
        for e in entries
    ), entries
    assert all(e["time"] == pytest.approx(values["end"]) for e in entries)
    volumes = {e["region"]: e["value"] for e in entries}
    assert set(volumes) == {"hot", "cool", None}
    assert volumes[None] == pytest.approx(volumes["hot"] + volumes["cool"], rel=1e-14)
    return volumes


def _damage(a: float, temperature: float, time: float) -> float:
    return a * math.exp(-E_A / (R * temperature)) * time


@pytest.mark.parametrize("field", ["nodal", "cellwise"])
def test_uniform_temperature_damages_all_or_nothing(
    field: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    assert _damage(A, UNIFORM, 600.0) > 1 > _damage(A / 100, UNIFORM, 600.0)
    volumes = _lesion(write_model, shared_dir, f"uniform_{field}", field=field)
    print(f"uniform {field}: {volumes}")
    assert volumes["hot"] == pytest.approx(0.01, rel=1e-12)
    if field == "cellwise":
        assert volumes["cool"] == 0.0
    else:  # the interface node carries the hot layer's rate: less than one cell
        assert 0.0 <= volumes["cool"] < 1e-3


def test_no_lesion_before_the_damage_reaches_one(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    assert _damage(A, UNIFORM, 60.0) < 1
    volumes = _lesion(write_model, shared_dir, "early", end=60.0, step=30.0)
    assert volumes == {"hot": 0.0, "cool": 0.0, None: 0.0}


def test_coupled_cluster_reports_the_lesion(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    extra_physics = """\
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: ground, boundaries: [left, right]}
couplings:
  joule:
    type: joule_heating
    physics: {electric: electric, heat: tissue}
"""
    volumes = _lesion(
        write_model,
        shared_dir,
        "coupled",
        field="cellwise",
        extra_material="      electrical_conductivity: 0.2 S/m\n",
        extra_physics=extra_physics,
    )
    assert volumes == {"hot": pytest.approx(0.01, rel=1e-12), "cool": 0.0, None: volumes["hot"]}


T_0, T_1, LENGTH, HELD = 313.15, 343.15, 0.02, 60.0  # K, K, m, s


def _linear(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    degree: int,
    field: str,
    cells: int,
) -> dict[str | None, float]:
    gradient = (T_1 - T_0) / LENGTH
    conditions = (
        "    boundary_conditions:\n"
        f"      - {{type: temperature, boundaries: left, temperature: {T_0!r} K}}\n"
        f"      - {{type: temperature, boundaries: right, temperature: {T_1!r} K}}\n"
    )
    volumes = _lesion(
        write_model,
        shared_dir,
        f"linear_p{degree}_{field}_{cells}",
        max_size=LENGTH / cells,
        degree=degree,
        field=field,
        conditions=conditions,
        initial=f'{{expression: "{T_0!r}[K] + {gradient!r}[K/m]*x"}}',
        end=HELD,
        step=HELD / 2,
        cool_factor="3.1e98",  # one tissue in two layers
    )
    return volumes


@pytest.mark.parametrize(("degree", "field"), [(1, "nodal"), (2, "nodal"), (1, "cellwise")])
def test_linear_temperature_lesion_converges(
    degree: int, field: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    threshold = E_A / (R * math.log(A * HELD))  # K
    edge = LENGTH * (threshold - T_0) / (T_1 - T_0)
    assert 0 < edge < LENGTH / 2  # the lesion is all of the cool layer and part of the hot
    exact = LENGTH - edge
    sizes, errors = [], []
    for cells in (20, 40, 80, 160):
        volumes = _linear(write_model, shared_dir, degree, field, cells)
        assert volumes["cool"] == pytest.approx(LENGTH / 2, rel=1e-12)
        sizes.append(LENGTH / cells)
        errors.append(abs(volumes[None] - exact))
    print(f"lesion P{degree} {field}: exact {exact:.9g} m; errors {errors}")
    assert all(e <= 0.5 * h for e, h in zip(errors, sizes, strict=True))  # within half a cell
    assert max(errors[2:]) < min(errors[:2]) or max(errors) < 1e-3 * sizes[0]
