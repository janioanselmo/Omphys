"""Tests of the material page generator: the page in the docs matches the library."""

import importlib.util
import sys
from pathlib import Path

_PATH = Path(__file__).resolve().parent.parent / "materials_doc.py"
_SPEC = importlib.util.spec_from_file_location("omphys_materials_doc_tool", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
materials_doc = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = materials_doc
_SPEC.loader.exec_module(materials_doc)


def test_page_is_up_to_date() -> None:
    assert materials_doc.main(["--check"]) == 0


def test_page_lists_every_material_and_reference() -> None:
    materials = materials_doc.load_all()
    page = materials_doc.render(materials)
    for material in materials:
        assert f"`{material.id}`" in page
        for reference in material.references:
            assert f"`{reference.key}`" in page
