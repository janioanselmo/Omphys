"""The search of what can be added to a model, without Qt.

All that the menus of *Add* offer is in one list, with the physics of each condition and what the
model lacks to take the rest: what does not fit stays in the list, with the reason.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from omphys_gui.model.document import KeyPath
from omphys_gui.model.language import later, tr
from omphys_gui.model.nodes import (
    BLOCKS,
    CO_SIMULATION,
    CONDITIONS,
    ENTRIES,
    OUTPUT,
    PARAMETERS,
    PHYSICS,
    SOURCES,
    STEPS,
    STUDIES,
    VERIFICATION,
    Catalog,
    Offer,
    names_in,
)
from omphys_gui.model.titles import in_words, plain

_KINDS = {
    CONDITIONS: later("Boundary condition"),
    SOURCES: later("Source"),
    "couplings": later("Coupling"),
    "constraints": later("Constraint"),
    "probes": later("Probe"),
    "state_variables": later("State variable"),
    "global_variables": later("Global variable"),
    "events": later("Event of the run"),
    OUTPUT: later("Output"),
    VERIFICATION: later("Verification"),
    CO_SIMULATION: later("Co-simulation"),
}

AREAS = (
    later("Chemistry"),
    later("Electromagnetics"),
    later("Fluid"),
    later("Heat"),
    later("Mathematics"),
    later("Solid"),
)
"""The areas of science of the modules made here, in words; one of another module is shown as it
is written there."""

_IN_TITLE, _INSIDE_TITLE, _IN_NAME, _IN_SYNONYM, _IN_AREA, _IN_KIND, _IN_TEXT = range(7)
_APART = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True, slots=True)
class Entry:
    """Something that can be added, or that the model cannot take as it is.

    Parameters
    ----------
    block : str
        Where it goes, as :meth:`~omphys_gui.qt.main_window.MainWindow.add_node` takes it.
    title : str
        What it is called.
    kind : str
        What it is (``Physics``, ``Boundary condition of Heat transfer``).
    offer : Offer, optional
        Its type; none for a material or a parameter.
    description : str, optional
        What it is for, in one line.
    area : str, optional
        The area of science of its physics.
    owner : KeyPath, optional
        The physics or the study of the model that gets it.
    refusal : str, optional
        Why the model cannot take it; empty if it can.
    """

    block: str
    title: str
    kind: str
    offer: Offer | None = None
    description: str = ""
    area: str = ""
    owner: KeyPath = ()
    refusal: str = ""

    @property
    def available(self) -> bool:
        """Whether the model can take it."""
        return not self.refusal

    @property
    def about(self) -> str:
        """What it is, in one line, with the reason first if the model cannot take it."""
        area = tr(in_words(self.area)) if self.block == "physics" else ""  # else its owner says it
        place = ", ".join(filter(None, (self.kind, area)))
        reason = tr("Not available: {0}").format(self.refusal) if self.refusal else ""
        return " \N{EN DASH} ".join(filter(None, (reason, place, plain(self.description))))

    def rank(self, word: str) -> int | None:
        """Return how well a word of the search matches, 0 the best, or ``None``."""
        title = plain_letters(self.title)
        name = self.offer.name if self.offer is not None and self.offer.written else ""
        if any(part.startswith(word) for part in _APART.split(title)):
            return _IN_TITLE
        for place, text in (
            (_INSIDE_TITLE, title),
            (_IN_NAME, name.lower()),
            (_IN_SYNONYM, self._synonym(word)),
            (_IN_AREA, f"{self.area} {plain_letters(tr(in_words(self.area)))}"),
            (_IN_KIND, plain_letters(self.kind)),
            (_IN_TEXT, plain_letters(self.description)),
        ):
            if word in text:
                return place
        return None

    def _synonym(self, start: str) -> str:
        """Return the synonym with a word that starts so, if there is one."""
        synonyms = self.offer.synonyms if self.offer is not None else ()
        for synonym in map(plain_letters, synonyms):
            if any(part.startswith(start) for part in (synonym, *_APART.split(synonym))):
                return synonym
        return ""


def plain_letters(text: str) -> str:
    """Return a text in lowercase and without accents: ``condução`` is found by ``conducao``."""
    apart = unicodedata.normalize("NFKD", text.lower())
    return "".join(letter for letter in apart if not unicodedata.combining(letter))


def matches(text: str, typed: str) -> bool:
    """Whether every word typed starts a word of a text; capitals and accents do not count."""
    parts = _APART.split(plain_letters(text))
    words = filter(None, _APART.split(plain_letters(typed)))
    return all(any(part.startswith(word) for part in parts) for word in words)


def everything(catalog: Catalog, data: Any) -> tuple[Entry, ...]:
    """Return all that can be added to a model, and what it cannot take, with the reason.

    What belongs to a physics or a study is there for each one of the model, whatever is
    selected. The conditions and sources of the physics that the model does not have come last.
    """
    return tuple(_everything(catalog, data))


def search(entries: Sequence[Entry], text: str) -> tuple[Entry, ...]:
    """Return the entries with every word of a text: what the model can take, then the rest.

    A word is looked for in the title, in the name of the model file, in the synonyms, in the
    area, in the kind and in the description, and the best matches come first. Capitals and
    accents make no difference.
    """
    words = plain_letters(text).split()
    if not words:
        return tuple(entries)
    found: list[tuple[bool, int, int]] = []
    for place, entry in enumerate(entries):
        ranks = [entry.rank(word) for word in words]
        if None not in ranks:
            rank = sum(r for r in ranks if r is not None)
            found.append((not entry.available, rank, place))
    return tuple(entries[place] for *_, place in sorted(found))


def _everything(catalog: Catalog, data: Any) -> Iterator[Entry]:
    areas = catalog.areas()
    refused = catalog.refused(data, "physics")
    for offer, why in _both(catalog.physics(data), refused):
        area = areas.get(offer.name, "")
        yield _entry("physics", offer, tr("Physics"), refusal=why, area=area)
    present = set()
    for name in names_in(data, PHYSICS):
        kind = catalog.type_of(data, name)
        present.add(kind)
        label = catalog.entry_label(data, (*PHYSICS, name))
        for block in (CONDITIONS, SOURCES):
            offers = catalog.items(data, name, block)
            for offer, why in _both(offers, catalog.refused(data, block, name)):
                yield _entry(
                    block,
                    offer,
                    _of(block, label),
                    refusal=why,
                    area=areas.get(kind, ""),
                    owner=(*PHYSICS, name),
                )
    yield Entry("library", tr("Material from the library"), tr("Material"))
    yield Entry("materials", tr("Material with its own properties"), tr("Material"))
    steps = tuple(_both(catalog.steps(data), catalog.refused(data, STEPS)))
    for offer, why in steps:
        yield _entry("studies", offer, tr("Study"), refusal=why)
    for study in names_in(data, STUDIES):
        for offer, why in steps:
            kind = tr("Step of {0}").format(study)
            yield _entry(STEPS, offer, kind, refusal=why, owner=(*STUDIES, study))
    for section in ENTRIES:
        offers = catalog.entries(data, section)
        for offer, why in _both(offers, catalog.refused(data, section)):
            yield _entry(section, offer, tr(_KINDS[section]), refusal=why)
    for block in BLOCKS:
        for offer, why in _both(catalog.parts(data, block), catalog.refused(data, block)):
            yield _entry(block, offer, tr(_KINDS[block]), refusal=why)
    yield Entry(PARAMETERS, tr("Parameter"), tr("Parameter"))
    for each in catalog.physics({}):  # without a space, all of them
        if each.name in present:
            continue
        lacks = tr("needs {0} in the model").format(each.title)
        for block in (CONDITIONS, SOURCES):
            for offer in catalog.items_of(each.name, block):
                kind = _of(block, each.title)
                area = areas.get(each.name, "")
                yield _entry(block, offer, kind, refusal=lacks, area=area)


def _both(
    offers: Iterable[Offer], refused: Iterable[tuple[Offer, str]]
) -> Iterator[tuple[Offer, str]]:
    yield from ((offer, "") for offer in offers)
    yield from refused


def _of(block: str, physics: str) -> str:
    """Say what a condition or a source is, with its physics."""
    text = tr("Source of {0}") if block == SOURCES else tr("Boundary condition of {0}")
    return text.format(physics)


def _entry(
    block: str, offer: Offer, kind: str, *, refusal: str, area: str = "", owner: KeyPath = ()
) -> Entry:
    title = offer.title
    if len(offer.place) > 1:
        title = tr("{0} of {1}").format(title, offer.place[-1])
    return Entry(block, title, kind, offer, offer.description, area, owner, refusal)
