"""``omphys uq`` on a wall with a closed form (ADR 0058); also ``mpirun -n 2``.

Steady wall between a face at T_hot and air at T_air, conductivity k and film
coefficient h uniform and independent. The flux is q = (T_hot - T_air) / (L/k + 1/h).
The indices are compared with

1. those of the closed form on the same samples: the solver adds nothing (P1 is exact here);
2. the exact indices, from the closed form integrated by Gauss-Legendre quadrature.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.application.ports.sensitivity import SensitivityIndex
from omphys.interfaces.uq import sensitivity

pytestmark = pytest.mark.integration
pytest.importorskip("SALib")

DROP, L = 180.0, 0.1  # K, m
K, H = (10.0, 20.0), (20.0, 80.0)  # W/(m*K), W/(m^2*K)

MODEL = """\
schema_version: 1
name: wall
parameters: {k: 14.9 W/(m*K), h: 50 W/(m^2*K)}
geometry:
  space: 1d
  regions: [wall]
  boundaries: [hot_face, cooled_face]
  source: {primitive: interval, size: [10 cm], sides: {hot_face: xmin, cooled_face: xmax}}
mesh: {max_size: 5 cm}
materials:
  steel: {regions: wall, properties: {thermal_conductivity: $k}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot_face, temperature: 200 degC}
      - type: convection
        boundaries: cooled_face
        heat_transfer_coefficient: $h
        external_temperature: 20 degC
studies:
  steady: {steps: [{type: stationary}]}
"""

STUDY = """\
uq_version: 1
model: wall.yaml
method: sobol
samples: 16
parameters:
  k: {type: uniform, min: 10 W/(m*K), max: 20 W/(m*K)}
  h: {type: uniform, min: 20 W/(m^2*K), max: 80 W/(m^2*K)}
results: [boundary.heat.heat_flow.cooled_face]
"""


def flux(k: float, h: float) -> float:
    return DROP / (L / k + 1 / h)


def exact() -> dict[tuple[str, str], float]:
    import numpy as np

    x, w = np.polynomial.legendre.leggauss(20)
    k = K[0] + (K[1] - K[0]) * (x + 1) / 2
    h = H[0] + (H[1] - H[0]) * (x + 1) / 2
    w = w / 2
    q = DROP / (L / k[:, None] + 1 / h[None, :])
    mean = w @ q @ w
    variance = w @ (q - mean) ** 2 @ w
    of_k = w @ (q @ w - mean) ** 2 / variance
    of_h = w @ (w @ q - mean) ** 2 / variance
    return {("S1", "k"): of_k, ("S1", "h"): of_h, ("ST", "k"): 1 - of_h, ("ST", "h"): 1 - of_k}


def test_wall_against_its_closed_form(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    from omphys.application.dto.uq import read_study_file, to_study
    from omphys.domain.shared import Quantity
    from omphys.infrastructure.io.yaml_reader import YamlDocumentReader
    from omphys.infrastructure.uq.salib_engine import SalibSensitivityEngine

    write_model("wall", MODEL)
    path = write_model("study", STUDY)
    report = sensitivity(path, shared_dir / "out")
    assert report.ok, report.problems
    assert report.sweep is not None
    assert len(report.sweep.points) == 16 * 4
    (found,) = report.indices.values()

    file, _ = read_study_file(YamlDocumentReader().read(path).data, path.parent)
    assert file is not None
    declared = {"k": Quantity.parse("1 W/(m*K)"), "h": Quantity.parse("1 W/(m^2*K)")}
    study, _ = to_study(file.document, declared)
    assert study is not None
    engine = SalibSensitivityEngine()
    design = engine.design(study)
    values = [
        flux(*(v.si_value for v in p.overrides.values())) for p in study.sweep(design).points()
    ]
    closed: tuple[SensitivityIndex, ...] = engine.analyse(study, design, values)
    for got, expected in zip(found, closed, strict=True):
        assert got.value == pytest.approx(expected.value, abs=1e-8)
        assert got.half_width == pytest.approx(expected.half_width, abs=1e-8)

    for index in found:
        value = exact()[index.name, index.parameter]
        assert index.half_width is not None
        # Few runs, wide intervals: the solver's accuracy is checked above, by comparison 1.
        assert abs(index.value - value) <= 2 * index.half_width

    again = sensitivity(path, shared_dir / "out")  # every sample is finished: same indices
    assert again.sweep is not None
    assert {p.status for p in again.sweep.points} == {"skipped"}
    assert again.indices == report.indices
