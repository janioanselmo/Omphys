"""The guide that the menu *Help* opens: every address leads to a page of ``docs/``."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from omphys_gui.model import guide
from omphys_gui.model.steps import Step

REPOSITORY = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("step", [None, *Step])
def test_every_address_leads_to_a_place_of_the_docs(step: Step | None) -> None:
    address = guide.address(step)
    assert address.startswith(guide.SITE)
    page, _, place = address.removeprefix(guide.SITE).partition("#")
    source = (REPOSITORY / "docs" / page).with_suffix(".md")
    assert source.is_file(), f"{address}: the versions installed open it, so keep {source.name}"
    if place:  # a target of its own: a heading may be written in other words
        text = source.read_text(encoding="utf-8")
        assert re.search(rf"^\({re.escape(place)}\)=\n+#", text, re.M), f"no place for {address}"


def test_the_site_is_that_of_the_documentation() -> None:
    settings = (REPOSITORY / "docs" / "conf.py").read_text(encoding="utf-8")
    assert f'html_baseurl = "{guide.SITE}"' in settings
