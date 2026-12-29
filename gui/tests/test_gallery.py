"""What the gallery says of the examples, and what it finds, without Qt."""

from __future__ import annotations

import struct
from collections.abc import Iterator

import pytest

from omphys_gui.model import language
from omphys_gui.model.examples import EXAMPLES, open_example
from omphys_gui.model.gallery import GALLERY, Level, Subject, found, picture

BESIDE = {"cad", "freecad", "stl", "mesh", "file", "voxels"}
"""Keys of a geometry or a coupling that name a file."""


@pytest.fixture
def portuguese() -> Iterator[None]:
    language.use("pt_BR")
    yield
    language.use(language.ENGLISH)


def test_every_example_has_a_card_and_a_picture() -> None:
    assert set(GALLERY) == set(EXAMPLES)
    for name, example in GALLERY.items():
        assert example.subjects and example.seconds > 0
        data = picture(name).read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
        assert struct.unpack(">2I", data[16:24]) == (512, 320)


def test_the_pictures_are_light() -> None:
    assert sum(picture(name).stat().st_size for name in GALLERY) < 2_000_000


def test_the_simplest_come_first_and_every_subject_and_level_is_there() -> None:
    levels = [list(Level).index(example.level) for example in GALLERY.values()]
    assert levels == sorted(levels) and set(levels) == {0, 1, 2}
    assert {s for example in GALLERY.values() for s in example.subjects} == set(Subject)


@pytest.mark.parametrize("name", EXAMPLES)
def test_an_example_needs_no_file_beside_it(name: str) -> None:
    """It opens as a new model, which has no folder."""
    document = open_example(name)
    source = document.value(("geometry", "source"))
    assert not BESIDE & set(source)
    assert not any("file" in c for c in (document.value(("couplings",)) or {}).values())


def test_found_by_subject_and_by_words() -> None:
    assert list(found()) == list(GALLERY)
    assert "joule_wire" in found(Subject.HEAT) and "joule_wire" in found(Subject.ELECTRICITY)
    assert list(found(text="  PIPE insulation ")) == ["pipe_insulation"]
    assert not list(found(Subject.CHEMISTRY, "beam"))


@pytest.mark.usefixtures("portuguese")
def test_found_in_both_languages_without_accents() -> None:
    assert "cantilever" in found(text="balanco")
    assert "cantilever" in found(text="beam")
    assert GALLERY["cantilever"].details.startswith("Estruturas")


@pytest.mark.usefixtures("portuguese")
def test_every_card_is_in_portuguese() -> None:
    for example in GALLERY.values():
        for text in (example.title, example.sentence, example.level, *example.subjects):
            assert language.translation(text), text
