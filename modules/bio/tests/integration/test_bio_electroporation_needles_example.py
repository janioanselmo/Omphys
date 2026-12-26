"""The example ``examples/bio/electroporation_needles``: a banana disc between two needles.

The mesh is coarser than the example's, for time. No closed form covers it, so the run is
checked against what must hold, and against the current of a finer mesh:

- **charge:** the current of the needle crosses the middle plane, at every voltage;
- **mesh:** the currents are those of the finest mesh of README.md within 1 %;
- **memory:** back from 500 V to 200 V the field falls everywhere, so the conductivity is that
  of 500 V and the current falls as the voltage, to 200/500 of it; the volumes stay. Not to
  round-off: the highest field is interpolated in each cell (3e-4 here, 4e-5 on the
  example's mesh).
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

ROOT = Path(__file__).parents[4]
EXAMPLE = ROOT / "examples" / "bio" / "electroporation_needles"
FINEST = {1.0: 0.1138, 2.0: 0.3345, 3.0: 0.7956}  # A at 200, 350 and 500 V, README.md


def test_electroporation_needles_example(shared_dir: Path) -> None:
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    if comm.rank == 0:
        text = (EXAMPLE / "model.yaml").read_text(encoding="utf-8")
        for old, new in (("coarse: 2 mm", "coarse: 4 mm"), ("fine: 0.15 mm", "fine: 0.25 mm")):
            assert old in text
            text = text.replace(old, new)
        (shared_dir / "model.yaml").write_text(text, encoding="utf-8")
    comm.barrier()
    report = run(shared_dir / "model.yaml", shared_dir / "out", [ROOT / "data" / "materials"])
    assert report.ok, [str(p) for p in report.problems]

    def rows(name: str) -> list[dict[str, str]]:
        found = None
        if comm.rank == 0:
            with (shared_dir / "out" / name).open(encoding="utf-8", newline="") as stream:
                found = list(csv.DictReader(stream))
        shared: list[dict[str, str]] = comm.bcast(found, root=0)
        return shared

    current = {
        (r["boundary"], float(r["time [s]"])): 2 * float(r["value"])  # half of the disc
        for r in rows("pulses_electric_boundaries.csv")
        if r["quantity"] == "current"
    }
    volume = {
        (r["quantity"], float(r["time [s]"])): 4e9 * float(r["value"])  # mm^3, four quarters
        for r in rows("pulses_electric_regions.csv")
        if not r["region"]
    }
    print({k[1]: v for k, v in current.items() if k[0] == "middle"}, volume)

    for time in (1.0, 2.0, 3.0, 4.0):
        assert current["needle", time] == pytest.approx(-current["middle", time], rel=1e-6)
    for time, finest in FINEST.items():
        assert current["middle", time] == pytest.approx(finest, rel=0.01)
    assert current["middle", 4.0] == pytest.approx(0.4 * current["middle", 3.0], rel=1e-3)
    assert current["middle", 4.0] > 2.5 * current["middle", 1.0]

    for name in ("volume_above_400", "volume_above_600"):
        assert 0 < volume[name, 1.0] < volume[name, 2.0] < volume[name, 3.0]
        assert volume[name, 4.0] == pytest.approx(volume[name, 3.0], rel=1e-9)
    assert volume["volume_above_600", 3.0] < volume["volume_above_400", 3.0]


def test_the_model_of_the_guide(shared_dir: Path) -> None:
    """``docs/how-to/model-electroporation.md``: the currents, areas and survival it gives."""
    import re

    from mpi4py import MPI

    page = (ROOT / "docs" / "how-to" / "model-electroporation.md").read_text(encoding="utf-8")
    [text] = re.findall(r"```yaml\n(schema_version.*?)```", page, re.DOTALL)
    path = shared_dir / "two_needles.yaml"
    if MPI.COMM_WORLD.rank == 0:
        path.write_text(text, encoding="utf-8")
    MPI.COMM_WORLD.barrier()
    report = run(path, shared_dir / "guide")
    assert report.ok, [str(p) for p in report.problems]
    [current] = [
        e["value"]
        for e in report.manifest["boundary_quantities"]
        if e["name"] == "current" and e["boundary"] == "cathode"
    ]
    result = {
        e["name"]: e["value"] for e in report.manifest["region_quantities"] if e["region"] is None
    }
    print(current, result)
    assert current == pytest.approx(64.6, rel=5e-3)  # A/m, at 200 V after 500 V
    assert result["reversible"] == pytest.approx(52.4e-6, rel=0.02)
    assert result["irreversible"] == pytest.approx(7.3e-6, rel=0.03)
    assert result["survival"] == pytest.approx(0.982, abs=2e-3)
