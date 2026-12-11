"""The electric field as derived fields, sampled on probes, and region aggregates (ADR 0039).

- Two layers in series (1D, P1 and P2): the field is uniform in each layer,
  E_i = j / sigma_i with j = U / (L1 / sigma1 + L2 / sigma2); ``electric_field``
  and ``electric_field_norm`` hold it to round-off, the probes sample it, and the
  region aggregates (``output.region_aggregates``) give, per layer, min = max =
  mean = E_i, the mean potential of each layer (V is linear in each), and over
  both layers the extremes and the length-weighted mean.
- Coaxial cylinders (2d_axisymmetric): |E| = U / (r ln(r2 / r1)), whose mean
  with the weight 2 pi r is 2 U / ((r1 + r2) ln(r2 / r1)); the extremes are at
  the electrodes.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

SIGMA_CU, SIGMA_ST = 5.96e7, 1.45e6  # S/m
L_CU, L_ST, U = 0.01, 0.02, 1e-3  # m, m, V

LAYERS = """\
schema_version: 1
name: layers
geometry:
  space: 1d
  regions: [copper, steel]
  boundaries: [terminal, ground_end]
  source:
    primitive: interval
    layers: {{copper: 10 mm, steel: 20 mm}}
    sides: {{terminal: xmin, ground_end: xmax}}
mesh: {{max_size: 2 mm}}
materials:
  cu: {{regions: copper, properties: {{electrical_conductivity: 5.96e7 S/m}}}}
  st: {{regions: steel, properties: {{electrical_conductivity: 1.45e6 S/m}}}}
physics:
  electric:
    type: electric_currents
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: terminal, electric_potential: 1 mV}}
      - {{type: ground, boundaries: ground_end}}
studies:
  main: {{steps: [{{type: stationary}}]}}
output: {{region_aggregates: {aggregates}}}
probes:
  in_copper: {{point: [5 mm]}}
  in_steel: {{point: [21 mm]}}
"""


def _aggregates(report: Any) -> dict[tuple[str, str | None], float]:
    assert report.result is not None
    return {(q.name, q.region): q.value for q in report.result.region_quantities}


@pytest.mark.parametrize("degree", [1, 2])
def test_field_of_two_layers_in_series(
    degree: int,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    out = shared_dir / f"layers{degree}"
    text = LAYERS.format(degree=degree, aggregates="[electric_potential, electric_field_norm]")
    report = run(write_model(f"layers{degree}", text), out)
    assert report.ok, [str(p) for p in report.problems]
    j = U / (L_CU / SIGMA_CU + L_ST / SIGMA_ST)
    e_cu, e_st = j / SIGMA_CU, j / SIGMA_ST
    v_junction = U - e_cu * L_CU
    fields = {f.name: f for f in report.result.fields}  # type: ignore[union-attr]
    assert fields["electric_field"].unit == "V/m"
    assert fields["electric_field"].minimum == pytest.approx(e_cu, rel=1e-9)
    assert fields["electric_field"].maximum == pytest.approx(e_st, rel=1e-9)
    assert fields["electric_field_norm"].maximum == pytest.approx(e_st, rel=1e-9)

    rows = {
        r["probe"]: r for r in probe_rows(out / "main_electric_electric_field_norm_probes.csv")
    }
    assert float(rows["in_copper"]["electric_field_norm [V/m]"]) == pytest.approx(e_cu, rel=1e-9)
    assert float(rows["in_steel"]["electric_field_norm [V/m]"]) == pytest.approx(e_st, rel=1e-9)
    probes = {
        (p.field, p.probe): p
        for p in report.result.probes  # type: ignore[union-attr]
    }
    assert probes["electric_field", "in_steel"].maximum == pytest.approx(e_st, rel=1e-9)
    assert probes["electric_field", "in_steel"].unit == "V/m"

    found = _aggregates(report)
    print(f"layers P{degree}: aggregates {found}")
    for region, value in (("copper", e_cu), ("steel", e_st)):
        for kind in ("min", "max", "mean"):
            assert found[f"electric_field_norm_{kind}", region] == pytest.approx(value, rel=1e-9)
    assert found["electric_field_norm_min", None] == pytest.approx(e_cu, rel=1e-9)
    assert found["electric_field_norm_max", None] == pytest.approx(e_st, rel=1e-9)
    mean = (e_cu * L_CU + e_st * L_ST) / (L_CU + L_ST)
    assert found["electric_field_norm_mean", None] == pytest.approx(mean, rel=1e-9)
    assert found["electric_potential_mean", "copper"] == pytest.approx(
        (U + v_junction) / 2, rel=1e-9
    )
    assert found["electric_potential_mean", "steel"] == pytest.approx(v_junction / 2, rel=1e-9)
    assert found["electric_potential_max", None] == pytest.approx(U, rel=1e-12)
    assert found["electric_potential_min", None] == pytest.approx(0.0, abs=1e-15)
    assert ("current_density_max", "copper") not in found  # a vector field, and not asked
    entries = [e for e in report.manifest["region_quantities"] if e["region"] == "steel"]
    assert {e["name"] for e in entries} == {
        f"{f}_{k}"
        for f in ("electric_potential", "electric_field_norm")
        for k in ("min", "max", "mean")
    }


COAX = """\
schema_version: 1
name: coax
geometry:
  space: 2d_axisymmetric
  regions: [dielectric]
  boundaries: [inner, outer]
  source:
    primitive: rectangle
    origin: [1 mm, 0 m]
    size: [4 mm, 2 mm]
    sides: {inner: xmin, outer: xmax}
mesh: {max_size: 0.1 mm}
materials:
  m: {regions: dielectric, properties: {electrical_conductivity: 2 S/m}}
physics:
  electric:
    type: electric_currents
    discretization: {degree: 2}
    boundary_conditions:
      - {type: electric_potential, boundaries: inner, electric_potential: 5 V}
      - {type: ground, boundaries: outer}
studies:
  main: {steps: [{type: stationary}]}
output: {region_aggregates: all}
"""


def test_mean_field_of_coaxial_cylinders_is_weighted_by_the_radius(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    r1, r2, u = 1e-3, 5e-3, 5.0
    report = run(write_model("coax_aggregates", COAX), shared_dir / "coax_aggregates")
    assert report.ok, [str(p) for p in report.problems]
    found = _aggregates(report)
    log = math.log(r2 / r1)
    mean = 2 * u / ((r1 + r2) * log)
    print(f"coax: |E| mean {found['electric_field_norm_mean', 'dielectric']!r}, exact {mean!r}")
    assert found["electric_field_norm_mean", "dielectric"] == pytest.approx(mean, rel=1e-6)
    assert found["electric_field_norm_max", None] == pytest.approx(u / (r1 * log), rel=1e-2)
    assert found["electric_field_norm_min", None] == pytest.approx(u / (r2 * log), rel=1e-3)
    assert found["electric_potential_max", "dielectric"] == pytest.approx(u, rel=1e-12)
