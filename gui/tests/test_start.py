"""What the start page needs without Qt: the examples, the last models, an untouched model."""

from __future__ import annotations

from pathlib import Path

from omphys_gui.model import recent
from omphys_gui.model.document import ModelDocument
from omphys_gui.model.examples import EXAMPLES, example_file, open_example


def test_the_examples_are_there_and_can_be_checked() -> None:
    for name in EXAMPLES:
        assert example_file(name).is_file()
        document = open_example(name)
        assert document.title == name and document.untouched and document.path is None


def test_an_edit_makes_a_new_model_worth_saving() -> None:
    document = ModelDocument.new("2d")
    assert document.untouched and document.value(("geometry", "space")) == "2d"
    document.set_value(("name",), "plate")
    assert not document.untouched
    assert not ModelDocument("name: pasted\n").untouched


def test_the_name_of_a_model_is_read_from_its_file(tmp_path: Path) -> None:
    file = tmp_path / "model.yaml"
    for text, name in (
        ("# a plate\nname: 'hot plate'  # mine\n", "hot plate"),
        ("geometry:\n  name: inside\n", "model.yaml"),
        ("name:\nmesh: {}\n", "model.yaml"),
    ):
        file.write_text(text, encoding="utf-8")
        assert recent.name_in(file) == name
    assert recent.name_in(tmp_path / "gone.yaml") == "gone.yaml"


def test_the_last_models(tmp_path: Path) -> None:
    files: tuple[recent.Recent, ...] = ()
    for n in (*range(recent.KEPT + 2), 4):
        files = recent.with_file(files, tmp_path / f"{n}.yaml")
    assert len(files) == recent.KEPT
    assert [(file.stem, name) for file, name in files[:2]] == [("4", "4.yaml"), ("7", "7.yaml")]
    assert recent.from_text(recent.to_text(files)) == files
    assert recent.from_text("") == recent.from_text("{}") == recent.from_text("[1]") == ()
