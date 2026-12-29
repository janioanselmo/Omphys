"""The pages of the guide on the site that the menu *Help* opens, one per step, without Qt.

The addresses are of the site as it is now, whatever the version installed: a page or a place in it
that changes its name must keep the old one too. The tests look for each in ``docs/``.
"""

from __future__ import annotations

from collections.abc import Mapping

from omphys_gui.model.steps import Step

SITE = "https://janioanselmo.github.io/Omphys/"
"""The site of the documentation; the capital letter counts."""

FIRST_MODEL = "tutorials/first-model-in-the-gui.html"
"""The page for who has no model yet: the start page leads to it."""

ENGINE = "how-to/use-on-windows.html#if-the-engine-does-not-install"
"""What to check when the engine does not install on Windows, and the other ways to have one."""

PAGES: Mapping[Step, str] = {step: f"how-to/use-the-gui.html#guide-{step.value}" for step in Step}
"""The page of each step: a file of the site, and the place in it."""


def address(step: Step | None) -> str:
    """Return the address of the guide of a step; without one, of the first model.

    Examples
    --------
    >>> address(Step.MESH)
    'https://janioanselmo.github.io/Omphys/how-to/use-the-gui.html#guide-mesh'
    """
    return SITE + (FIRST_MODEL if step is None else PAGES[step])
