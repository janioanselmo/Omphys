"""Tables written by ``omphys fluid`` in a heat model (ADR 0059): ``data/water_layer``.

A still water layer between 10 degC and 90 degC, transient until it is steady.

- Tables with an interpolation error of at most 1e-3 (``water_tabulated``) against the same model
  with tables 100 times more accurate (``water_fine``):
  temperatures and heat flow differ by no more than the tables do.
- The steady heat flux against Kirchhoff's transformation, ``q L`` = integral of
  ``k dT``, taken from the fine table (exact for a piecewise linear ``k``).

Neither file needs CoolProp to be read; ``core/tests`` checks that ``omphys fluid``
still writes them.
"""

from __future__ import annotations

import csv
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path

import pytest

from omphys.domain.materials import MaterialId, TabulatedModel
from omphys.domain.shared import Quantity
from omphys.infrastructure.material_db import YamlMaterialLibrary
from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

CASE = Path(__file__).parent / "data" / "water_layer"
LIBRARY = CASE / "materials"
T_LOW, T_HIGH, LENGTH = 283.15, 363.15, 0.01
TOLERANCE = 1e-3


def _solve(path: Path, out: Path, materials: Path) -> tuple[list[tuple[float, float]], float]:
    """Time and temperature in the middle, and the final heat flow out of the bottom."""
    report = run(path, out, [materials])
    assert report.ok, report.problems
    assert report.result is not None
    assert not report.result.warnings
    with (out / "heating_heat_probes.csv").open(encoding="utf-8") as stream:
        rows = [
            (float(row["time [s]"]), float(row["temperature [K]"]))
            for row in csv.DictReader(stream)
        ]
    flows = {q.boundary: q.value for q in report.result.boundary_quantities}
    return rows, flows["bottom"]


def test_tables_of_a_real_fluid_give_the_solution_of_much_finer_ones(
    shared_dir: Path, write_model: Callable[[str, str], Path]
) -> None:
    text = (CASE / "model.yaml").read_text(encoding="utf-8")
    coarse, flow = _solve(write_model("coarse", text), shared_dir / "coarse", LIBRARY)
    fine_text = text.replace("fluids/water_tabulated", "fluids/water_fine")
    assert fine_text != text
    fine, fine_flow = _solve(write_model("fine", fine_text), shared_dir / "fine", LIBRARY)

    k = YamlMaterialLibrary([LIBRARY]).get(MaterialId("fluids/water_fine"))
    table = k.get_property("thermal_conductivity").model
    assert isinstance(table, TabulatedModel)
    inside = [p.si_value for p in table.points if T_LOW < p.si_value < T_HIGH]
    values = [(t, table.evaluate(Quantity(t, "K")).si_value) for t in (T_LOW, *inside, T_HIGH)]
    flux = sum((b - a) * (ka + kb) / 2 for (a, ka), (b, kb) in pairwise(values)) / LENGTH

    largest = max(abs(a - b) for (_, a), (_, b) in zip(coarse, fine, strict=True))
    print(
        f"largest difference {largest:.2e} K over {len(fine)} instants; flow {flow!r}, "
        f"fine {fine_flow!r}, Kirchhoff {flux!r}"
    )
    assert len(fine) == 21
    assert 0 < largest < TOLERANCE * (T_HIGH - T_LOW)
    assert fine_flow == pytest.approx(flux, rel=1e-5)
    assert flow == pytest.approx(fine_flow, rel=TOLERANCE)
