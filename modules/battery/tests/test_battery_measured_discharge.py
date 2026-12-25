"""What the comparison with measured discharges reads, and that the example uses it."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from typing import Any

import pytest

FOLDER = Path(__file__).parents[1] / "benchmarks" / "lgm50_discharge"


@pytest.fixture(scope="module")
def compare() -> Any:
    """The script of the comparison; its simulation is not run here."""
    spec = importlib.util.spec_from_file_location("lgm50_compare", FOLDER / "compare.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # a dataclass looks for its module
    spec.loader.exec_module(module)
    yield module
    del sys.modules[spec.name]


def test_the_measurements_are_three_cells_at_three_rates(compare: Any) -> None:
    records = compare.read()
    assert set(records) == {(rate, "discharge") for rate in compare.RATES} | {("1C", "rest")}
    for (rate, part), cells in records.items():
        assert len(cells) == 3
        for record in cells.values():
            assert record.time == sorted(record.time)
            if part == "discharge":
                charge = compare.RATES[rate] * record.time[-1] / 3600
                assert charge == pytest.approx(4.93, abs=0.01)  # A*h
                assert record.voltage[-1] == pytest.approx(2.5, abs=1e-3)


def test_the_example_has_the_values_of_the_comparison(compare: Any) -> None:
    text = compare.EXAMPLE.read_text(encoding="utf-8")
    records = compare.read()
    values = [compare.cooling(rest)[1] for rest in records["1C", "rest"].values()]
    assert f"  h: {sum(values) / 3:.1f} W/(m^2*K)" in text
    discharges = records["1C", "discharge"].values()
    assert f"  T_start: {sum(r.cell[0] for r in discharges) / 3:.1f} degC" in text
    chamber = sum(compare.average(r.time, r.chamber) for r in discharges) / 3
    assert f"  T_air: {chamber:.1f} degC" in text
    table = re.search(r"value: \[(.*?)\]", text)
    assert table is not None
    assert [int(v) for v in re.findall(r"(\d+) J", table[1])] == [
        value for _, value in compare.HEAT_CAPACITY
    ]
    assert f"principal: [{compare.CONDUCTIVITY} W/(m*K)" in text
