"""The models of the how-to guides on state variables and events run as the guides say.

``docs/how-to/add-an-ode-at-every-point.md`` (ADR 0042) and
``docs/how-to/set-a-value-with-events.md`` (ADR 0043) are run as written (1D, a few
seconds each) and the files, manifest entries and numbers they describe are checked.
They also run under ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run, validate

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")

HOW_TO = Path(__file__).parents[3] / "docs" / "how-to"


@pytest.fixture
def shared_dir(tmp_path: Path) -> Path:
    """A folder seen by every MPI process (rank 0's ``tmp_path``)."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    return Path(comm.bcast(str(tmp_path) if comm.rank == 0 else None, root=0))


def _write(path: Path, text: str) -> Path:
    """Write ``text`` once (rank 0) and return ``path`` on every process."""
    from mpi4py import MPI

    if MPI.COMM_WORLD.rank == 0:
        path.write_text(text, encoding="utf-8")
    MPI.COMM_WORLD.barrier()
    return path


def _model(page: str, folder: Path) -> Path:
    """Write the first complete model of a how-to page to ``folder`` and return its path."""
    text = (HOW_TO / page).read_text(encoding="utf-8")
    [body] = [
        b for b in re.findall(r"```yaml\n(.*?)```", text, re.DOTALL) if "schema_version" in b
    ]
    name = re.search(r"^name: (\S+)", body, re.MULTILINE)
    assert name is not None
    return _write(folder / f"{name.group(1)}.yaml", body)


def _run(path: Path, out: Path) -> dict[str, Any]:
    from mpi4py import MPI

    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    MPI.COMM_WORLD.barrier()
    manifest: dict[str, Any] = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    return manifest


def test_curing_slab(shared_dir: Path) -> None:
    path = _model("add-an-ode-at-every-point.md", shared_dir)
    out = shared_dir / "out"
    _run(path, out)
    for name in (  # the table "What the run writes"
        "oven_heat.xdmf",
        "oven_heat_probes.csv",
        "oven_heat_cure.xdmf",
        "oven_heat_cure_probes.csv",
        "oven_heat_cure_regions.csv",
        "oven_heat_regions.csv",
    ):
        assert (out / name).is_file(), name
    with (out / "oven_heat_cure_regions.csv").open(encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    assert {r["quantity"] for r in rows} == {"cure_min", "cure_max", "cure_mean"}
    last = {r["quantity"]: float(r["value"]) for r in rows if r["region"] == "resin"}
    assert 0.0 < last["cure_min"] < last["cure_mean"] < last["cure_max"] <= 1.0
    with (out / "oven_heat_regions.csv").open(encoding="utf-8") as file:
        fraction = [r for r in csv.DictReader(file) if r["quantity"] == "cured_fraction"]
    assert 0.0 < float(fraction[-1]["value"]) < 1.0  # the heated side has cured, not all
    # The guide's message for a rate of the wrong dimension.
    text = path.read_text(encoding="utf-8").replace('rate: "A*exp', 'rate: "exp')
    wrong = _write(shared_dir / "wrong.yaml", text)
    problems = [str(p) for p in validate(wrong).problems]
    assert any(
        "the rate has the dimension of dimensionless, not that of 1 per second" in p
        for p in problems
    ), problems


def test_sampled_thermostat(shared_dir: Path) -> None:
    path = _model("set-a-value-with-events.md", shared_dir)
    manifest = _run(path, shared_dir / "out")
    changes = manifest["engine"]["events"]  # "listed under engine.events"
    assert [c["time_s"] for c in changes] == pytest.approx([30.0 * k for k in range(1, 41)])
    assert {(c["study"], c["event"], c["variable"]) for c in changes} == {
        ("heating", "read_sensor", "sensed")
    }
    # The thermostat holds the sensor around 60 degC (333.15 K) once it gets there.
    late = [c["value"] for c in changes if c["time_s"] >= 600.0]
    assert min(late) > 325.0
    assert max(late) < 345.0
