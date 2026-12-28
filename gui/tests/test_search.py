"""The search of what can be added: what it finds, in which order, and what does not fit."""

from __future__ import annotations

from typing import Any

import pytest

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.nodes import Catalog, Offer
from omphys_gui.model.schema import SchemaIndex
from omphys_gui.model.search import Entry, everything, search

MODEL = """\
schema_version: 1
name: plate
geometry: {space: 2d, regions: [a], boundaries: [hot, cold]}
physics:
  heat_transfer: {type: heat_transfer}
  plate: {type: solid_mechanics_plane_stress}
studies:
  heating: {steps: [{type: stationary}]}
"""


@pytest.fixture(scope="module")
def catalog(complete_schema: dict[str, Any]) -> Catalog:
    return Catalog(SchemaIndex(complete_schema))


@pytest.fixture(scope="module")
def entries(catalog: Catalog) -> tuple[Entry, ...]:
    return everything(catalog, ModelDocument(MODEL).data)


def _named(entries: tuple[Entry, ...], title: str, kind: str = "") -> Entry:
    (found,) = [e for e in entries if e.title == title and e.kind.startswith(kind)]
    return found


def test_it_has_what_the_menus_have(catalog: Catalog, entries: tuple[Entry, ...]) -> None:
    data = ModelDocument(MODEL).data
    offered = {
        *((offer.name, ()) for offer in catalog.physics(data)),
        *(
            (o.name, ("physics", p))
            for p in data["physics"]
            for b in ("boundary_conditions", "sources")
            for o in catalog.items(data, p, b)
        ),
        *((offer.name, ("studies", "heating")) for offer in catalog.steps(data)),
        *((offer.name, ()) for offer in catalog.steps(data)),
        *(
            (o.name, ())
            for s in ("couplings", "probes", "events")
            for o in catalog.entries(data, s)
        ),
        *((o.name, ()) for b in ("output", "verification") for o in catalog.parts(data, b)),
    }
    able = {(e.offer.name, e.owner) for e in entries if e.available and e.offer is not None}
    assert offered <= able
    assert {"library", "materials", "parameters"} <= {e.block for e in entries if e.offer is None}


def test_the_title_comes_before_the_area_and_the_description(entries: tuple[Entry, ...]) -> None:
    first = search(entries, "heat")[0]
    assert (first.title, first.block) == ("Heat transfer", "physics")
    found = search(entries, "convection")
    assert (found[0].title, found[0].owner) == ("Convection", ("physics", "heat_transfer"))
    assert "Heat transfer" in [e.title for e in found[1:]]  # only its description says so
    kinds = {e.offer.name for e in search(entries, "ELECTROMAGNETICS") if e.offer}
    assert {"electric_currents", "electrostatics"} <= kinds
    assert _named(entries, "Fixed support", "Boundary condition of plate").owner == (
        "physics",
        "plate",
    )


def test_the_name_in_the_file_and_several_words_find(entries: tuple[Entry, ...]) -> None:
    assert search(entries, "heat_flux")[0].title == "Heat flux"
    assert search(entries, "flux heat")[0].title == "Heat flux"
    assert search(entries, "plane stress")[0].title == "Solid mechanics, plane stress"
    assert search(entries, "heat zzz") == ()
    assert search(entries, "  ") == entries


def test_what_fits_comes_before_what_does_not(entries: tuple[Entry, ...]) -> None:
    fits = [entry.available for entry in search(entries, "heat")]
    assert True in fits and False in fits
    assert fits == sorted(fits, reverse=True)


def test_what_does_not_fit_stays_with_the_reason(
    catalog: Catalog, entries: tuple[Entry, ...]
) -> None:
    contact = _named(entries, "Thermal contact", "Boundary condition of Heat transfer")
    assert contact.refusal == "needs an interface between two regions, in Geometry"
    assert contact.about.startswith("Not available: needs an interface")
    flow = _named(entries, "Pressure", "Boundary condition of Laminar flow")
    assert flow.refusal == "needs Laminar flow in the model"
    joule = _named(entries, "Joule heating")
    assert joule.refusal == "needs physics that go together for its parts: Electric, Heat"
    buckling = _named(entries, "Linear buckling", "Study")
    assert buckling.available  # the plate
    space = everything(catalog, ModelDocument(MODEL.replace("2d", "3d")).data)
    assert _named(space, "Solid mechanics, plane stress").refusal == "only in 2D"


def test_what_is_already_there_says_so(catalog: Catalog) -> None:
    text = MODEL + "output: {boundary_series: true}\nverification: {}\n"
    entries = everything(catalog, ModelDocument(text).data)
    assert _named(entries, "Boundary series").refusal == "it is already in the model"
    empty = everything(catalog, ModelDocument("schema_version: 1\nname: x\n").data)
    assert _named(empty, "Verification").refusal == "needs a physics in the model"
    assert _named(empty, "Heat transfer").available


def test_equals_that_fit_come_first_and_marks_go() -> None:
    offer = Offer("a_b", "``x`` is one (ADR 0043): y.")
    no = Entry("events", "Same", "Event", offer, offer.description, refusal="no")
    yes = Entry("events", "Same", "Event", offer)
    assert search((no, yes), "same") == (yes, no)
    assert no.about == "Not available: no \N{EN DASH} Event \N{EN DASH} x is one: y."
