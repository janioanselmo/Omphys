"""What changed in a model between two runs, in words."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from omphys_gui.model import language
from omphys_gui.model.run_changes import changes_between
from omphys_gui.model.run_folders import Record, State, _write
from omphys_gui.model.schema import SchemaIndex

ARROW = "\N{RIGHTWARDS ARROW}"
INSIDE = "\N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK}"
SINK = """\
schema_version: 2
name: sink
parameters:
  height: 25 mm   # of a fin
geometry:
  space: 3d
  regions: [sink]
  boundaries: [chip, cooled]
  source:
    shapes:
      fin1: {primitive: box, size: [2 mm, 60 mm, $height]}
      fin2: {primitive: box, size: [2 mm, 60 mm, $height], origin: [10 mm, 0 mm, 0 mm]}
mesh: {max_size: 2 mm}
materials:
  aluminium: {regions: sink, properties: {thermal_conductivity: 200 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: chip, temperature: 60 degC}
      - {type: convection, boundaries: cooled, coefficient: 25 W/(m^2*K), ambient: 20 degC}
studies:
  steady: {steps: [{type: stationary}]}
"""
CONVECTION = "      - {type: convection, boundaries: cooled"


@pytest.fixture(scope="module")
def index(complete_schema: dict[str, Any]) -> SchemaIndex:
    return SchemaIndex(complete_schema)


def write(folder: Path, text: str, content: Any = None, **manifest: Any) -> Path:
    folder.mkdir()
    if text:
        _write(folder, Record("sink", State.NOW, text, started="1"))
    model = {"name": "sink"} | ({"content": content} if content is not None else {})
    told = {"started": "1", "model": model, "omphys_version": "1.8.0", **manifest}
    (folder / "manifest.json").write_text(json.dumps(told), encoding="utf-8")
    return folder


@pytest.fixture
def changed(tmp_path: Path, index: SchemaIndex) -> Any:
    before = write(tmp_path / "before", SINK)
    made: list[Path] = []

    def compare(*pairs: tuple[str, str]) -> Any:
        text = SINK
        for old, new in pairs:
            assert old in text
            text = text.replace(old, new)
        made.append(write(tmp_path / f"now{len(made)}", text))
        return changes_between(before, made[-1], index)

    return compare


def test_a_parameter_used_in_many_places_is_one_change(changed: Any) -> None:
    found = changed(("height: 25 mm", "height: 40 mm"))
    assert [one.text for one in found.all] == [f"height 25 mm {ARROW} 40 mm"]
    assert found.sentence == f"Changed since the previous run: height 25 mm {ARROW} 40 mm."
    assert found.heads == ("height 25 mm", "height 40 mm")
    assert found.tip == ""


def test_a_value_says_where_it_is_and_a_long_unit_once(changed: Any) -> None:
    (one,) = changed(("25 W/(m^2*K)", "50 W/(m^2*K)")).all
    assert one.text.startswith(f"Physics {INSIDE} Convection {INSIDE} ")
    assert one.text.endswith(f" 25 {ARROW} 50 W/(m\u00b2\u00b7K)")
    assert one.before.endswith("25 W/(m\u00b2\u00b7K)")


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("height: 25 mm", "height: 2.5 cm"),
        ("height: 25 mm   # of a fin", "height: 25 mm  # another note"),
        ("60 degC", "333.15 K"),
        ("thermal_conductivity: 200 W/(m*K)", "thermal_conductivity: {value: 200 W/(m*K)}"),
        ("name: sink\n", "name: sink\ndescription: of the chip\n"),
        ("studies:\n", "probes:\n  tip: {point: [0 mm, 0 mm, 5 mm]}\nstudies:\n"),
    ],
)
def test_the_same_in_other_words_is_no_change(changed: Any, old: str, new: str) -> None:
    assert changed((old, new)).all == ()


def test_a_condition_put_in_or_taken_out_does_not_change_the_others(changed: Any) -> None:
    flux = "      - {type: heat_flux, boundaries: chip, heat_flux: 5 W/m^2}\n"
    (one,) = changed((CONVECTION, flux + CONVECTION)).all
    assert one.text == "added: Heat flux" and not one.before
    line = next(line for line in SINK.splitlines(keepends=True) if line.startswith(CONVECTION))
    (one,) = changed((line, "")).all
    assert one.text == "removed: Convection"


def test_three_or_more_are_counted_and_all_are_in_the_tip(changed: Any) -> None:
    found = changed(
        ("height: 25 mm", "height: 40 mm"),
        ("max_size: 2 mm", "max_size: 1 mm"),
        ("60 degC", "70 degC"),
    )
    assert len(found.all) == 3 and found.sentence.endswith(" and 1 more change.")
    assert found.tip.count("\n") == 2 and "70 \N{DEGREE SIGN}C" in found.tip
    assert found.heads == ("", "")
    found = changed(
        ("height: 25 mm", "height: 40 mm"),
        ("max_size: 2 mm", "max_size: 1 mm"),
        ("60 degC", "70 degC"),
        ("200 W/(m*K)", "210 W/(m*K)"),
    )
    assert found.sentence.endswith(" and 2 more changes.")


def test_without_the_texts_the_models_of_the_manifests_are_compared(
    tmp_path: Path, index: SchemaIndex
) -> None:
    kept = [{"name": "sink", "mesh": {"max_size": size}} for size in ("2 mm", "1 mm")]
    runs = [write(tmp_path / str(n), "", content) for n, content in enumerate(kept)]
    (one,) = changes_between(*runs, index).all
    assert one.text.endswith(f"2 mm {ARROW} 1 mm")
    bare = write(tmp_path / "bare", "")
    found = changes_between(bare, runs[1], index)
    assert not found.known
    assert found.sentence == "It is not known what changed since the previous run."


def test_the_text_of_an_older_run_in_the_folder_is_not_used(
    tmp_path: Path, index: SchemaIndex
) -> None:
    before = write(tmp_path / "a", SINK)
    now = write(tmp_path / "b", SINK.replace("25 mm", "40 mm"), started="2")  # the command line
    assert not changes_between(before, now, index).known


def test_files_materials_and_versions_are_told_by_the_manifests(
    tmp_path: Path, index: SchemaIndex
) -> None:
    def run(name: str, mark: str, version: str) -> Path:
        return write(
            tmp_path / name,
            SINK,
            omphys_version=version,
            geometry={"file": "C:\\parts\\arm.step", "sha256": mark},
            library_materials={"arm": {"library": "steel", "sha256": mark}},
        )

    found = changes_between(run("a", "1", "1.7.0"), run("b", "2", "1.8.0"), index)
    assert [one.text for one in found.all] == [
        "the file arm.step has other contents",
        "the material steel of the library has other values",
        f"Omphys 1.7.0 {ARROW} 1.8.0",
    ]
    assert changes_between(run("c", "1", "1.8.0"), run("d", "1", "1.8.0"), index).all == ()


def test_it_is_told_in_portuguese(tmp_path: Path, index: SchemaIndex) -> None:
    before = write(tmp_path / "a", SINK)
    now = write(tmp_path / "b", SINK.replace("height: 25 mm", "height: 40 mm"))
    language.use("pt_BR")
    try:
        sentence = changes_between(before, now, index).sentence
    finally:
        language.use("en")
    assert sentence == f"Mudou desde a rodada anterior: height 25 mm {ARROW} 40 mm."


def test_a_text_that_is_not_a_model_any_more_is_not_an_error(
    tmp_path: Path, index: SchemaIndex
) -> None:
    before = write(tmp_path / "a", "- a list\n- : [")
    now = write(tmp_path / "b", SINK)
    assert not changes_between(before, now, index).known


def test_a_run_of_an_earlier_version_is_read_as_the_present_one(
    tmp_path: Path, index: SchemaIndex
) -> None:
    """The degree that the format now writes in a solid is no change of the model."""
    old = (
        "schema_version: 1\nname: sink\nparameters: {load: 1 kN}\n"
        "physics: {beam: {type: solid_mechanics}}\n"
    )
    new = old.replace("version: 1", "version: 2").replace(
        "solid_mechanics", "solid_mechanics, discretization: {degree: 1}"
    )
    runs = [write(tmp_path / "old", old), write(tmp_path / "new", new.replace("1 kN", "2 kN"))]
    [change] = changes_between(*runs, index).all
    assert "load" in change.text


@pytest.mark.parametrize(
    ("old", "new", "same"),
    [("0.5", "0.5", True), ("'30 deg'", "pi/6", True), ("0.5", "0.6", False)],
)
def test_an_angle_of_an_earlier_version_is_the_expression_of_now(
    tmp_path: Path, index: SchemaIndex, old: str, new: str, same: bool
) -> None:
    text = "schema_version: {0}\nname: ply\nmaterials: {{a: {{orientation: {{angle: {1}}}}}}}\n"
    runs = [
        write(tmp_path / "old", text.format(1, old)),
        write(tmp_path / "new", text.format(2, f"{{expression: {new}}}")),
    ]
    assert (changes_between(*runs, index).all == ()) is same
