"""The example ``examples/bio/electroporation_tumor``: a tumor under the skin between two plates.

A coarser mesh and voltages of 100 V in 100 V, for time. The checks:

- **charge:** what enters by one plate leaves by the other;
- **published curve:** the part of the tumor above 400 and 800 V/cm, next to the curves that
  Corovic et al. (2013) computed with another program (their Figure 9A, read by us). The model
  is not theirs to the last length, so the bounds are wide: they are the differences of
  README.md, rounded up;
- **intact tissues:** when the conductivities do not rise, no part of the tumor passes 400 V/cm
  even at 600 V, as they found. The problem is then linear: the current follows the voltage.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

ROOT = Path(__file__).parents[4]
EXAMPLE = ROOT / "examples" / "bio" / "electroporation_tumor" / "model.yaml"
OPENED = {200.0: 0.08, 300.0: 0.95, 400.0: 1.0}
"""Part of the tumor above 400 V/cm at each voltage (V), from the article."""
DESTROYED = {300.0: 0.0, 500.0: 0.40, 600.0: 0.87}
"""The same above 800 V/cm."""


def solve(folder: Path, name: str, opens: int, voltages: int) -> dict[tuple[str, float], float]:
    """Run the example and return its currents (A) and parts of the tumor, by voltage (V)."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    file = folder / f"{name}.yaml"
    if comm.rank == 0:
        text = EXAMPLE.read_text(encoding="utf-8")
        for old, new in (
            ("fine: 0.4 mm ", "fine: 0.5 mm "),
            ("coarse: 1.5 mm ", "coarse: 2 mm "),
            ("voltage_step: 50 V", "voltage_step: 100 V"),
            ("opens: 1 ", f"opens: {opens} "),
            ("end: 14 s", f"end: {voltages} s"),
        ):
            assert text.count(old) == 1, old
            text = text.replace(old, new)
        file.write_text(text, encoding="utf-8")
    comm.barrier()
    report = run(file, folder / name, [ROOT / "data" / "materials"])
    assert report.ok, [str(p) for p in report.problems]
    found: dict[tuple[str, float], float] | None = None
    if comm.rank == 0:
        found = {}
        with (folder / name / "pulses_electric_boundaries.csv").open(encoding="utf-8") as stream:
            for row in csv.DictReader(stream):
                if row["quantity"] == "current":
                    found[row["boundary"], 100 * float(row["time [s]"])] = float(row["value"])
        with (folder / name / "pulses_electric_regions.csv").open(encoding="utf-8") as stream:
            for row in csv.DictReader(stream):
                if row["region"] == "tumor":
                    found[row["quantity"], 100 * float(row["time [s]"])] = float(row["value"])
    shared: dict[tuple[str, float], float] = comm.bcast(found, root=0)
    return shared


def test_the_opened_part_of_the_tumor_follows_the_published_curve(shared_dir: Path) -> None:
    got = solve(shared_dir, "opens", opens=1, voltages=6)
    print(got)
    for voltage in (100.0, 300.0, 600.0):
        assert got["plus", voltage] == pytest.approx(-got["minus", voltage], rel=1e-6)
    for voltage, part in OPENED.items():
        assert got["opened", voltage] == pytest.approx(part, abs=0.08)
    for voltage, part in DESTROYED.items():
        assert got["destroyed", voltage] == pytest.approx(part, abs=0.10)
    assert got["conductivity", 100.0] == pytest.approx(0.3, rel=1e-3)
    assert 0.7 < got["conductivity", 600.0] <= 0.75 * (1 + 1e-9)
    assert got["minus", 600.0] > 2 * 6 * got["minus", 100.0]


def test_nothing_opens_when_the_conductivities_do_not_rise(shared_dir: Path) -> None:
    got = solve(shared_dir, "intact", opens=0, voltages=6)
    print(got)
    assert got["opened", 600.0] == 0.0
    assert got["conductivity", 600.0] == pytest.approx(0.3, rel=1e-12)
    assert got["minus", 600.0] == pytest.approx(6 * got["minus", 100.0], rel=1e-6)
