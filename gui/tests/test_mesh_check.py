"""What a finer mesh changes, without Qt nor engine (ADR 0078)."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from omphys_gui.model import language
from omphys_gui.model.mesh_check import (
    MARK_FILE,
    CannotCheckError,
    Size,
    clear,
    compare,
    cost,
    keep,
    lasting,
    model_folder,
    other_mesh,
    percent,
    prepare,
    results_folder,
    values,
    verdict,
    written,
)
from omphys_gui.model.results import RunResults
from omphys_gui.model.shown_units import Measured, ShownUnits

BOX = {"primitive": "box", "size": ["1 m", "1 m", "1 m"]}


def manifest(cells: int = 1000, space: str = "2d", **entries: Any) -> dict[str, Any]:
    """Return the manifest of a run, with the model it keeps."""
    content = {
        "schema_version": 1,
        "name": "m",
        "geometry": {"space": space, "regions": ["r"], "source": entries.pop("source", BOX)},
        "mesh": entries.pop("mesh", {"max_size": "10 mm"}),
        "physics": entries.pop("physics", {"p": {"type": "t"}}),
        **entries.pop("content", {}),
    }
    return {
        "omphys_version": "1.7.0",
        "model": {"name": "m", "file": "model.yaml", "content": content},
        "elapsed_s": 20.0,
        "mesh": {"cells": cells},
        "physics": {"p": {"type": "t", "discretization": {"degree": 1}}},
        "engine": {"unknowns": cells},
        **entries,
    }


def results(data: dict[str, Any], folder: Path = Path("none")) -> RunResults:
    return RunResults(folder, data, ())


def field(low: float, high: float, name: str = "stress", unit: str = "Pa", **more: Any) -> Any:
    place = {"study": "s", "step": 1, "physics": "p", "name": name, "unit": unit}
    return {**place, "min": low, "max": high, **more}


def quantity(value: float, boundary: str, name: str = "flow", unit: str = "W") -> Any:
    place = {"study": "s", "step": 1, "physics": "p", "name": name, "boundary": boundary}
    return {**place, "unit": unit, "value": value}


def probe(value: Any, name: str = "a", **more: Any) -> Any:
    place = {"study": "s", "step": 1, "physics": "p", "field": "temperature", "probe": name}
    return {**place, "kind": "point", "unit": "K", "value": value, **more}


# --------------------------------------------------------------------------- the other mesh


def _mesh(mesh: Any, space: str = "2d", **more: Any) -> Any:
    before = manifest(space=space, mesh=mesh, **more)
    same = copy.deepcopy(before)
    other = other_mesh(before)
    assert before == same  # the run shown keeps its model
    return other.content["mesh"], other


def test_sizes_by_hand_are_divided_in_the_whole_family() -> None:
    zones = {
        "own": {"box": [["0 m", "0 m"], ["1 mm", "1 mm"]], "size": "1 mm", "transition": "3 mm"},
        "free": {"boundaries": ["b"], "size": "2 mm", "distance": "4 mm"},
    }
    mesh, other = _mesh({"max_size": "10 mm", "min_size": "1 mm", "refinements": zones})
    assert (mesh["max_size"], mesh["min_size"]) == ("5 mm", "0.5 mm")
    assert mesh["refinements"]["own"] == {**zones["own"], "size": "0.5 mm"}
    # What the engine takes without one, 2 (10 - 2) mm, so that the zone ends in the same place.
    free = {**zones["free"], "size": "1 mm", "transition": "0.016 m"}
    assert mesh["refinements"]["free"] == free
    assert other.finer and other.ratio == 4


def test_in_3d_the_cells_are_not_eight_times_as_many() -> None:
    mesh, other = _mesh({"max_size": "8 mm"}, "3d")
    assert mesh == {"max_size": "5 mm"} and other.ratio == pytest.approx(4.096)


def test_a_level_goes_to_the_next_and_the_last_to_the_one_below() -> None:
    zone = {"z": {"regions": ["r"], "size": "2 mm"}}
    mesh, other = _mesh({"level": "normal", "refinements": zone, "optimize": True})
    assert mesh["level"] == "fine" and mesh["optimize"] is True
    assert mesh["refinements"]["z"]["size"] == "1 mm" and other.finer
    mesh, other = _mesh({"level": "very_fine", "refinements": zone})
    assert mesh["level"] == "fine" and mesh["refinements"]["z"]["size"] == "3 mm"
    assert not other.finer and other.ratio == 0.25


@pytest.mark.parametrize("mesh", [None, {}, {"min_size": "1 mm"}])
def test_a_model_without_sizes_gets_a_level(mesh: Any) -> None:
    assert _mesh(mesh)[0] == {"level": "normal"}


def test_a_mesh_that_adapts_gets_half_the_error() -> None:
    asked = {"adaptive": {"target_energy_error": 0.04, "max_cells": 1000}, "max_size": "1 cm"}
    mesh, other = _mesh(asked, engine={"unknowns": 9, "adaptive": {"rounds": [{}, {}]}})
    assert mesh["max_size"] == "1 cm" and other.adaptive
    adaptive = mesh["adaptive"]
    assert (adaptive["target_energy_error"], adaptive["max_cells"]) == (0.02, 4000)
    # The first mesh was good enough: half the error could still be met by the same one.
    mesh, _ = _mesh(asked, engine={"unknowns": 9, "adaptive": {"rounds": [{}]}})
    assert mesh["max_size"] == "0.5 cm"


def test_what_cannot_be_checked_says_why() -> None:
    with pytest.raises(CannotCheckError, match="ready from a file"):
        other_mesh(manifest(source={"mesh": "part.msh"}))
    with pytest.raises(CannotCheckError, match="another program"):
        other_mesh(manifest(content={"co_simulation": {"type": "x"}}))
    old = manifest()
    del old["model"]["content"]
    with pytest.raises(CannotCheckError, match="older version"):
        other_mesh(old)
    with pytest.raises(CannotCheckError, match="cannot be read"):
        other_mesh(manifest(mesh={"max_size": "small"}))


def test_the_copy_is_read_as_the_same_values(tmp_path: Path) -> None:
    from omphys.infrastructure.io.yaml_reader import YamlDocumentReader

    content = {
        "a": 1e-05, "b": "1e-05", "c": "on", "d": [None, True, "çã"], "e": "0.1 m", "f": 1e30
    }  # fmt: skip
    file = tmp_path / "copy.yaml"
    file.write_text(written(content), encoding="utf-8")
    assert YamlDocumentReader().read(file).data == content


@pytest.mark.parametrize(
    "example", ["thermal/reentrant_corner", "thermal/circuit_board", "bio/muscle_slab"]
)
def test_the_finer_model_of_an_example_is_valid(examples: Path, example: str) -> None:
    from omphys.application.use_cases.run_model import model_content
    from omphys.interfaces.api import validate_text

    folder = examples / example
    first = validate_text((folder / "model.yaml").read_text(encoding="utf-8"), folder)
    data = manifest()
    data["model"]["content"] = model_content(first.data)
    report = validate_text(written(other_mesh(data).content), folder)
    assert report.ok, report.problems


# --------------------------------------------------------------------------- the folders


def test_only_what_a_check_made_is_removed(tmp_path: Path) -> None:
    first = tmp_path / "results" / "m"
    first.mkdir(parents=True)
    folder = results_folder(first)
    assert folder.name == "m_finer_mesh"
    prepare(folder, "model.yaml")
    (folder / "manifest.json").write_text("{}", encoding="utf-8")
    assert results_folder(first) == folder  # its own is used again
    prepare(folder, "model.yaml")
    assert [p.name for p in folder.iterdir()] == [MARK_FILE]
    clear(folder)
    assert not folder.exists()
    prepare(folder, "model.yaml")
    assert results_folder(folder).name == "m_finer_mesh_2"  # checked again, finer
    clear(folder)
    folder.mkdir()
    (folder / "thesis.docx").write_text("mine", encoding="utf-8")
    clear(folder)
    assert (folder / "thesis.docx").is_file()
    assert results_folder(first).name == "m_finer_mesh_2"


def test_the_folder_of_the_model_is_found_near_its_results(tmp_path: Path) -> None:
    folder = tmp_path / "results" / "m" / "point_000"
    folder.mkdir(parents=True)
    own = tmp_path / "model.yaml"
    with pytest.raises(CannotCheckError, match=r"model\.yaml"):
        model_folder(results(manifest(), folder), None)
    own.write_text("", encoding="utf-8")
    assert model_folder(results(manifest(), folder), None) == tmp_path.resolve()
    elsewhere = tmp_path / "moved" / "a" / "b" / "c" / "d"
    elsewhere.mkdir(parents=True)
    assert model_folder(results(manifest(), elsewhere), own) == tmp_path.resolve()


# --------------------------------------------------------------------------- what changed


def _compare(before: Any, after: Any, **more: Any) -> Any:
    first = results(before, more.pop("folder", Path("none")))
    return compare(first, results(after), units=ShownUnits(before), **more)


def test_a_small_change_never_says_that_the_result_is_right() -> None:
    found = _compare(
        manifest(fields=[field(1e6, 2e6)]), manifest(4000, fields=[field(1e6, 2.01e6)])
    )
    top = found.rows[0]
    assert (top.what, top.unit, top.size) == ("Largest stress", "MPa", Size.LITTLE)
    assert (top.before, top.after, top.change) == pytest.approx((2.0, 2.01, 0.005))
    title, notes = verdict(found)
    assert title == "The numbers hardly changed: 0.5 % at most."
    assert "probably not the main source of error" in notes[0]
    assert "does not say that the result is right" in notes[-1]


@pytest.mark.parametrize(("change", "words"), [(0.03, "changed by up to 3"), (0.2, "depend")])
def test_a_larger_change_asks_for_a_finer_mesh(change: float, words: str) -> None:
    flow = [quantity(100.0, "a")], [quantity(100.0 * (1 - change), "a")]
    title, notes = verdict(
        _compare(
            manifest(boundary_quantities=flow[0]), manifest(4000, boundary_quantities=flow[1])
        )
    )
    assert words in title and "finer mesh" in notes[0]


def test_a_value_near_zero_is_compared_with_the_largest_of_its_kind() -> None:
    before = [quantity(1000.0, "hot"), quantity(3e-9, "insulated"), quantity(2.0, "leak")]
    after = [quantity(1001.0, "hot"), quantity(-9e-9, "insulated"), quantity(3.0, "leak")]
    found = _compare(
        manifest(boundary_quantities=before), manifest(4000, boundary_quantities=after)
    )
    rows = {row.what: row for row in found.rows}
    assert not rows["Flow at hot"].zero
    for name in ("Flow at insulated", "Flow at leak"):
        assert rows[name].zero and rows[name].size is Size.LITTLE
    assert found.largest == pytest.approx(0.001)
    # Nothing but what the arithmetic leaves of a zero: there is no percentage to give.
    noise = _compare(
        manifest(boundary_quantities=[quantity(1e-17, "a")]),
        manifest(4000, boundary_quantities=[quantity(-4e-17, "a")]),
    )
    assert noise.rows[0].zero and noise.rows[0].change == 0


def test_the_smallest_stress_is_compared_with_the_largest() -> None:
    found = _compare(
        manifest(fields=[field(1.23, 84.46)]), manifest(4000, fields=[field(0.085, 84.43)])
    )
    assert found.largest == pytest.approx(1.145 / 84.46)  # and not 93 %
    assert not found.growing


def test_a_temperature_is_compared_with_the_range_of_the_model() -> None:
    physics = {"p": {"type": "heat", "bc": [{"external_temperature": "20 degC"}]}}
    before = manifest(
        physics=physics,
        fields=[field(300.0, 303.15, "temperature", "K")],
        probes=[probe(302.0)],
    )
    after = copy.deepcopy(before)
    after["mesh"]["cells"] = 4000
    after["probes"][0]["value"] = 303.0
    found = _compare(before, after)
    assert found.temperatures and found.rows[0].what == "Temperature at a"
    assert found.rows[0].change == pytest.approx(0.1)  # 1 K of the 10 K, not of 302 K
    assert "range of temperatures" in " ".join(verdict(found)[1])


def test_a_peak_that_grows_at_a_corner_is_told_apart(tmp_path: Path) -> None:
    before = manifest(fields=[field(0.0, 100.0)], boundary_quantities=[quantity(5.0, "a")])
    after = manifest(4000, fields=[field(0.0, 126.0)], boundary_quantities=[quantity(5.001, "a")])
    found = _compare(before, after)
    assert [row.what for row in found.growing] == ["Largest stress"]
    title, notes = verdict(found)
    assert title.startswith("Only the extreme values depend on the mesh") and "26 %" in title
    text = " ".join(notes)
    assert "sharp inner corner" in text and "0.02 % at most" in text

    # Checked again from the finer mesh: it grows as much again, and does not settle.
    prepare(tmp_path / "f", "model.yaml")
    keep(tmp_path / "f", found)
    last = manifest(16000, fields=[field(0.0, 126.0 * 1.26)])
    last["boundary_quantities"] = after["boundary_quantities"]
    again = _compare(after, last, folder=tmp_path / "f")
    assert not again.growing[0].settles
    assert "does not settle" in " ".join(verdict(again)[1])
    # Of two peaks, only the one that does not settle is named.
    two = _compare(
        manifest(fields=[field(0.0, 100.0), field(0.0, 100.0, "swirl")]),
        manifest(4000, fields=[field(0.0, 126.0), field(0.0, 140.0, "swirl")]),
    )
    prepare(tmp_path / "g", "model.yaml")
    keep(tmp_path / "g", two)
    both = _compare(
        manifest(4000, fields=[field(0.0, 126.0), field(0.0, 140.0, "swirl")]),
        manifest(16000, fields=[field(0.0, 159.0), field(0.0, 154.0, "swirl")]),
        folder=tmp_path / "g",
    )
    note = next(note for note in verdict(both)[1] if "does not settle" in note)
    assert len(both.growing) == 2 and "stress" in note and "swirl" not in note.lower()
    settled = _compare(after, manifest(16000, fields=[field(0.0, 137.0)]), folder=tmp_path / "f")
    assert settled.growing[0].settles  # a third of the change before: it converges


def test_a_peak_that_falls_with_the_finer_mesh_is_no_corner() -> None:
    falls = [field(100.0, 5000.0)], [field(50.0, 5000.0)]  # the smallest, towards zero
    assert not _compare(manifest(fields=falls[0]), manifest(4000, fields=falls[1])).growing
    found = _compare(
        manifest(fields=[field(0.0, 100.0)]), manifest(4000, fields=[field(0.0, 80.0)])
    )
    assert not found.growing
    # From the finest level down: smaller on the coarser mesh, so it grows with the finer one.
    down = _compare(
        manifest(4000, fields=[field(0.0, 100.0)]),
        manifest(1000, fields=[field(0.0, 80.0)]),
        finer=False,
    )
    assert down.meshes_differ and down.growing


def test_a_mesh_that_is_not_finer_says_nothing() -> None:
    same = [field(1.0, 2.0)]
    title, _ = verdict(_compare(manifest(fields=same), manifest(1100, fields=same)))
    assert title.startswith("This check says nothing")


def test_a_file_that_changed_between_the_runs_is_noticed() -> None:
    before = manifest(fields=[field(1.0, 2.0)], geometry={"files": [{"sha256": "aa"}]})
    after = copy.deepcopy(before)
    after["mesh"]["cells"] = 4000
    assert _compare(before, after).same
    after["geometry"]["files"][0]["sha256"] = "bb"
    found = _compare(before, after)
    assert not found.same and "cannot be compared" in verdict(found)[0]


def _series(folder: Path, times: list[float], y: list[float]) -> None:
    folder.mkdir()
    rows = [f"{t},a,0,0.0,{v}" for t, v in zip(times, y, strict=True)]
    text = "\n".join(["time [s],probe,index,x [m],temperature [K]", *rows]) + "\n"
    (folder / "probes.csv").write_text(text, encoding="utf-8")


def test_a_transient_is_compared_in_the_instant_that_changed_most(tmp_path: Path) -> None:
    _series(tmp_path / "a", [0.0, 1.0, 2.0], [300.0, 350.0, 400.0])
    _series(tmp_path / "b", [0.0, 0.5, 1.0, 2.0], [300.0, 0.0, 360.0, 400.0])
    entry = probe(400.0, time=2.0, file="x/probes.csv")
    before, after = manifest(probes=[entry]), manifest(4000, probes=[entry])
    found = compare(results(before, tmp_path / "a"), results(after, tmp_path / "b"))
    row = found.rows[0]
    assert row.what == "Temperature at a, at 1 s"
    assert (row.before, row.after) == (350.0, 360.0)  # and not 0 K, at an instant of one alone
    assert found.transient and "time step was not checked" in " ".join(verdict(found)[1])


def test_the_frequencies_of_modes_without_the_rigid_ones() -> None:
    def mode(number: int, frequency: float, flag: str = "") -> Any:
        place = {"study": "s", "step": 1, "physics": "p", "mode": number, "flag": flag}
        return {**place, "eigenvalue": 1.0, "frequency": frequency}

    before = manifest(modes=[mode(1, 1e-4, "rigid"), mode(2, 50.0)])
    after = manifest(4000, modes=[mode(1, 3e-4, "rigid"), mode(2, 49.0)])
    (row,) = _compare(before, after).rows
    assert row.what == "Frequency of mode 2" and row.change == pytest.approx(0.02)


def test_each_number_has_the_unit_of_the_tables_of_the_results() -> None:
    before = manifest(
        boundary_quantities=[quantity(2.0e6, "a"), quantity(30.0, "b")],
        modes=[{"physics": "p", "mode": 1, "frequency": 40.0},
               {"physics": "p", "mode": 2, "frequency": 9000.0}],
    )  # fmt: skip
    after = {**before, "mesh": {"cells": 4000}}
    units = ShownUnits(before)
    shown = {row.what: (row.before, row.unit) for row in _compare(before, after).rows}
    assert shown["Flow at a"] == (pytest.approx(2000.0), "kW")  # one unit for all the flows
    assert shown["Flow at b"] == (pytest.approx(0.03), "kW")
    assert shown["Frequency of mode 2"] == (pytest.approx(9000.0), "Hz")  # by the first mode
    units.choose(Measured("p", "flow", "W", 2.0e6), "mW")
    rows = compare(results(before), results(after), units=units).rows
    assert {r.unit for r in rows if r.what.startswith("Flow")} == {"mW"}


def test_nothing_to_compare_asks_for_a_probe() -> None:
    assert "probe" in verdict(_compare(manifest(), manifest(4000)))[1][0]


# --------------------------------------------------------------------------- in words


def test_the_estimate_grows_with_the_mesh() -> None:
    small, large = cost(manifest(), 2, 4.0), cost(manifest(100_000), 3, 4.096)
    assert small.cells == 4000 and small.seconds == pytest.approx((50.0, 90.0))
    assert large.memory is not None and small.memory is not None
    assert large.memory > 3 * small.memory
    assert cost(manifest(elapsed_s=None), 2, 4.0).seconds is None
    assert [lasting(s) for s in (5, 70, 600, 9000)] == [
        "less than a minute", "1 minute", "10 minutes", "2.5 hours"
    ]  # fmt: skip


def test_two_values_have_the_digits_to_tell_them_apart() -> None:
    found = _compare(
        manifest(fields=[field(1.0, 12.3456)]), manifest(4000, fields=[field(1.0, 12.3489)])
    )
    assert values(found.rows[0]) == ("12.346", "12.349")
    assert percent(found.rows[0].change) == "0.027 %"


def test_the_words_in_portuguese() -> None:
    language.use("pt_BR")
    try:
        found = _compare(
            manifest(fields=[field(0.0, 100.0)]), manifest(4000, fields=[field(0.0, 126.0)])
        )
        title, notes = verdict(found)
        assert title.startswith("Os números ainda dependem da malha")
        assert "não diz que o resultado está certo" in notes[-1]
    finally:
        language.use(language.ENGLISH)
