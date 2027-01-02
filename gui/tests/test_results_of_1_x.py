"""Results that Omphys 1.x wrote open in the window of today, with their fields (test C5).

The folders of ``data/from_1_x`` were written by the packages of each version, with the examples of
its tag (``data/make_results.py``). Do not make them again with other code: if one does not open,
the window has to go on reading it.
"""

from __future__ import annotations

import csv
import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

from omphys_gui.model.plots import probe_plot, probe_series, quantity_tables, read_probes
from omphys_gui.model.report import about, mesh_words
from omphys_gui.model.results import RunResults, missing_files, open_results
from omphys_gui.model.run_folders import read_manifest
from omphys_gui.model.sweep import open_sweep, sweep_plot

DATA = Path(__file__).parent / "data" / "from_1_x"
VERSIONS = ["1.0.0", "1.3.0", "1.6.3"]
STEADY = {
    "heated_plate": {("steady", "heat", "temperature", "K", 1)},
    "cantilever": {
        ("steady", "solid", "displacement", "m", 3),
        ("steady", "solid", "von_mises_stress", "Pa", 1),
    },
}

versions = pytest.mark.parametrize("version", VERSIONS)


def _open(version: str, name: str) -> RunResults:
    results = open_results(DATA / version / name)
    assert results.manifest["omphys_version"] == version  # a folder of that version, no copy
    assert (results.model, results.notes) == (name, ())
    assert all(missing_files(frame) == () for field in results.fields for frame in field.frames)
    return results


def test_the_folders_are_those_listed() -> None:
    assert sorted(f.name for f in DATA.iterdir()) == VERSIONS


@versions
@pytest.mark.parametrize("name", STEADY)
def test_the_fields_of_a_steady_run(version: str, name: str) -> None:
    results = _open(version, name)
    fields = {(f.study, f.physics, f.name, f.unit, f.components) for f in results.fields}
    assert fields == STEADY[name]
    said = {e["name"]: (e["min"], e["max"]) for e in results.manifest["fields"]}
    assert all((f.minimum, f.maximum) == said[f.name] for f in results.fields if f.name in said)
    assert read_manifest(DATA / version / name) == results.manifest


@versions
@pytest.mark.parametrize("name", [*STEADY, "ramped_wall", "cantilever_modes"])
def test_the_values_are_read_from_the_files(version: str, name: str) -> None:
    pytest.importorskip("pyvista")
    from omphys_gui.view3d.results import load_frame

    for field in _open(version, name).fields:
        mesh = load_frame(field, field.frames[-1])
        values = np.asarray(mesh[field.name])
        assert values.reshape(len(values), -1).shape[1] == field.components
        assert np.isfinite(values).all() and np.ptp(values) > 0.0
        if field.name == "temperature":  # a stress is averaged at the nodes in the files
            assert field.minimum is not None and field.maximum is not None
            assert (values.min(), values.max()) == pytest.approx((field.minimum, field.maximum))


@versions
def test_the_instants_and_the_probes_of_a_transient_run(version: str) -> None:
    results = _open(version, "ramped_wall")
    [field] = results.fields
    assert [f.value for f in field.frames] == pytest.approx([60.0 * k for k in range(11)])
    series = probe_series(results)
    assert {(s.quantity, s.unit, s.line) for s in series} == {
        ("temperature", "K", False),
        ("temperature", "K", True),
    }
    for one in series:
        data = read_probes(one)
        assert len(data.times) == 11
        assert np.isfinite([c.y for c in probe_plot(one, data).curves]).all()


@versions
def test_the_modes_have_their_frequencies(version: str) -> None:
    results = _open(version, "cantilever_modes")
    [field] = results.fields
    assert field.modes and field.warps
    labels = [f"mode {m['mode']}: {m['frequency']:.4g} Hz" for m in results.manifest["modes"]]
    assert len(labels) == 3 and [f.label for f in field.frames] == labels


@versions
@pytest.mark.parametrize("name", [*STEADY, "ramped_wall", "cantilever_modes"])
def test_the_tables_and_the_words_of_the_report(version: str, name: str) -> None:
    manifest = _open(version, name).manifest
    tables = quantity_tables(manifest)
    assert tables and all(table.rows for table in tables)
    assert f"{manifest['mesh']['cells']} cells" in mesh_words(manifest)
    told = about(manifest, "2.0.0", datetime(2027, 1, 2, tzinfo=UTC))
    assert f"Omphys {version}, DOLFINx" in told[0]


@versions
def test_a_sweep_with_points_that_failed(version: str) -> None:
    folder = DATA / version / "wall_sweep_failed"
    sweep = open_sweep(folder)
    assert json.loads((folder / "sweep.json").read_text(encoding="utf-8"))["omphys_version"] == (
        version
    )
    assert sweep.model == "wall_sweep_failed"
    assert [p.status for p in sweep.points].count("failed") == 2
    assert all(p.why for p in sweep.points if p.status == "failed")
    with (folder / "sweep.csv").open(encoding="utf-8", newline="") as stream:
        assert len(list(csv.reader(stream))) == len(sweep.points) + 1
    name = next(c for c, _ in sweep.columns if c.startswith("probe."))
    assert sweep_plot(sweep, name, "L", "k").plot.curves
    solved = next(p for p in sweep.points if p.status == "done")
    assert open_results(sweep.folder_of(solved)).fields
