"""The official pages of Omphys: home, features, gallery, validation, download and about.

They are Jinja templates (``docs/_templates/site``) that Sphinx renders in the same build as
the documentation, each one twice: in English at the root and in Portuguese under ``pt/``.
Both texts of a sentence sit side by side in the template, ``{{ t("English", "Português") }}``,
so that one cannot change without the other in sight. The pictures come from
``docs/showcase/render.py``, and what is drawn from numbers from ``docs/showcase/data``.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from markupsafe import Markup
from sphinx.application import Sphinx
from sphinx.util import logging

logger = logging.getLogger(__name__)

PAGES = {
    "index": ("Home", "Início"),
    "features": ("Features", "Recursos"),
    "gallery": ("Gallery", "Galeria"),
    "validation": ("Validation", "Validação"),
    "download": ("Download", "Download"),
    "documentation": ("Documentation", "Documentação"),
    "about": ("About & contact", "Sobre e contato"),
}
"""Tabs, in order: page name to its label in English and in Portuguese."""

DOCUMENTATION = "documentation"
"""The tab that is a page of the documentation itself (English only)."""

LANGUAGES = {"en": "", "pt": "pt/"}
"""Language to the folder of its pages."""

PUBLISHED = "1.6.1"
"""The version that the page of downloads links to. Change it after the release is published, not
with the number of the version: the site goes out at each merge, before the files exist."""

DATA = Path(__file__).resolve().parent.parent / "showcase" / "data"


def _translator(language: str) -> Callable[[str, str], Markup]:
    def translate(english: str, portuguese: str) -> Markup:
        return Markup(english if language == "en" else portuguese)

    return translate


def _number_format(language: str) -> Callable[[str | float], str]:
    def number(value: str | float) -> str:
        return str(value) if language == "en" else str(value).replace(".", ",")

    return number


def _tabs(language: str) -> list[tuple[str, str]]:
    index = 0 if language == "en" else 1
    folder = LANGUAGES[language]
    return [
        (name if name == DOCUMENTATION else folder + name, labels[index])
        for name, labels in PAGES.items()
    ]


def cavity_chart(data: dict[str, Any]) -> dict[str, Any]:
    """Return the curve and the table of the lid-driven cavity in the units of the drawing."""

    def place(x: float, v: float) -> tuple[float, float]:
        return round(56 + 568 * x, 1), round(164 - 720 * v, 1)

    curve = [place(x, v) for x, v in data["cavity_curve"]["points"]]
    table = data["cavity_table"]
    return {
        "path": "M" + "L".join(f"{x} {y}" for x, y in curve),
        "points": [place(x, v) for x, v in zip(table["x"], table["v"], strict=True)],
        "ticks_x": [(place(x, 0)[0], label) for x, label in ((0, "0"), (0.5, "0.5"), (1, "1"))],
        "ticks_y": [
            (place(0, v)[1], label)
            for v, label in (
                (0.2, "0.2"),
                (0.1, "0.1"),
                (0, "0"),
                (-0.1, "\u22120.1"),
                (-0.2, "\u22120.2"),
            )
        ],
    }


def pages(app: Sphinx) -> Iterator[tuple[str, dict[str, Any], str]]:
    """Yield every official page: its name, its context and its template."""
    data = {path.stem: json.loads(path.read_text("utf-8")) for path in sorted(DATA.glob("*.json"))}
    chart = cavity_chart(data)
    for language, folder in LANGUAGES.items():
        for name in PAGES:
            if name == DOCUMENTATION:
                continue
            context = {
                "lang": language,
                "address": app.config.html_baseurl,
                "here": folder + name,
                "other": LANGUAGES["pt" if language == "en" else "en"] + name,
                "home": folder,
                "tabs": _tabs(language),
                "t": _translator(language),
                "n": _number_format(language),
                "cavity": chart,
                "gallery": data["gallery"]["plates"],
                "published": PUBLISHED,
            }
            yield folder + name, context, f"site/{'home' if name == 'index' else name}.html"


def _checked(app: Sphinx, pathto: Callable[..., str]) -> Callable[..., str]:
    """Return ``pathto`` with a warning (an error of the build) for a target that is missing."""

    def checked(target: str, resource: bool = False) -> str:
        if resource:
            known = target.startswith("_images/") or (Path(app.srcdir) / target).is_file()
        else:
            known = target.removeprefix("pt/") in PAGES or target in app.env.found_docs
        if not known:
            logger.warning("official pages: %s does not exist", target)
        return pathto(target, 1) if resource else pathto(target)

    return checked


def complete(
    app: Sphinx, pagename: str, templatename: str, context: dict[str, Any], doctree: object
) -> None:
    """Give the tabs to the pages of the documentation, and check the links of the others."""
    if templatename.startswith("site/"):
        context["pathto"] = _checked(app, context["pathto"])
    else:
        context["tabs"] = _tabs("en")


def setup(app: Sphinx) -> dict[str, Any]:
    """Register the pages and the tabs."""
    app.connect("html-collect-pages", pages)
    app.connect("html-page-context", complete)
    return {"version": "1", "parallel_read_safe": True, "parallel_write_safe": True}
