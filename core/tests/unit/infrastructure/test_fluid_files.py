"""Bibliography, material file and missing CoolProp: what needs no CoolProp (ADR 0059)."""

from __future__ import annotations

import sys

import pytest
import yaml

from omphys.application.dto.convert import to_library_material
from omphys.application.dto.schema import MaterialFileDoc
from omphys.application.ports.fluids import FluidPropertyError
from omphys.domain.materials import (
    ConstantModel,
    Material,
    MaterialId,
    Property,
    Reference,
    TabulatedModel,
    ValidityRange,
)
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity
from omphys.infrastructure.fluids.bibliography import reference
from omphys.infrastructure.fluids.coolprop_source import CoolPropSource
from omphys.infrastructure.material_db.yaml_writer import material_yaml

BIB = r"""
@Article{One-2001,
  Title                    = {{A \& B of {H$_2$O}: $\rho$}},
  Author                   = {W. Wagner and A. Pru\ss and R. Span and C. K\"{u}hn and Mare\v{s}},
  Journal                  = {J. Data},
  Year                     = {2001},
  Number                   = {3},
  Pages                    = {1--9},
  Volume                   = {30},
  Doi                      = {10.1000/one}
}

@book{Two-1990,
	title = {{Tables}},
	publisher = {Press},
	year = {1990},
	doi = {not a doi}
}
"""


def test_bibtex_entries_become_references() -> None:
    one = reference(BIB, "One-2001", "Evaluated.", "https://example.org")
    assert (str(one.key), one.doi, one.url) == ("One-2001", "10.1000/one", None)
    assert one.citation == (
        'W. Wagner, A. Pruß, R. Span, C. Kühn, Mareš, "A & B of H_2O: rho", '
        "J. Data 30(3), 1-9, 2001. Evaluated."
    )
    both = reference(BIB, "Two-1990,One-2001", "Evaluated.", "https://example.org")
    assert str(both.key) == "Two-1990_One-2001"
    assert (both.doi, both.url) == (None, "https://example.org")  # its DOI is malformed
    assert both.citation.startswith('"Tables", Press, 1990; W. Wagner')
    assert "doi:10.1000/one" in both.citation
    missing = reference("", "Lost-1999", "Evaluated.", "https://example.org")
    assert missing.citation == "CoolProp bibliography key Lost-1999. Evaluated."


def _material(model: TabulatedModel | ConstantModel) -> Material:
    kelvin = (Quantity(300.0, "K"), Quantity(400.0, "K"))
    return Material(
        MaterialId("fluids/x"),
        'A "quoted": name',
        (
            Property(
                Identifier("dynamic_viscosity"),
                model,
                Identifier("ref"),
                (ValidityRange(Identifier("temperature"), *kelvin),),
            ),
        ),
        (Reference(Identifier("ref"), "Müller: a # title, " * 9 + "2000.", url="https://a.b/c"),),
        "One line: with a colon.",
    )


def test_the_file_reads_back_as_the_same_material() -> None:
    unit = Quantity.of(1, "Pa*s").si_unit
    points = tuple(Quantity(300.0 + 1.5625 * i, "K") for i in range(20))
    values = tuple(Quantity(1.2345678e-5 * (i + 1), unit) for i in range(20))
    material = _material(TabulatedModel(Identifier("temperature"), points, values))
    text = material_yaml(material, {"dynamic_viscosity": "Pa*s"}, ("a comment", ""))
    assert text.startswith("# a comment\n#\nschema_version: 1\n")
    assert max(map(len, text.splitlines())) <= 99
    back = to_library_material(MaterialFileDoc.model_validate(yaml.safe_load(text)))
    model = back.get_property("dynamic_viscosity").model
    assert isinstance(model, TabulatedModel)
    assert model.points == points
    assert model.values == tuple(Quantity(float(f"{v.si_value:.10g}"), unit) for v in values)
    assert (back.name, back.description) == (material.name, material.description)
    assert back.references[0].citation == " ".join(material.references[0].citation.split())


def test_only_tables_are_written() -> None:
    material = _material(ConstantModel(Quantity.of(1, "Pa*s")))
    with pytest.raises(InvariantViolationError, match="only tabulated"):
        material_yaml(material, {"dynamic_viscosity": "Pa*s"}, ())


def test_without_coolprop_the_message_says_what_to_install(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "CoolProp", None)
    with pytest.raises(FluidPropertyError, match=r'pip install "omphys\[fluids\]"'):
        CoolPropSource().fluid("Water", Quantity.of(1, "atm"))
