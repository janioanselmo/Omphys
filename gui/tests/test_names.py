"""Renaming what expressions read by name, and probes: every reference, and nothing else."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from omphys_gui.model import names
from omphys_gui.model.document import DocumentError, ModelDocument
from omphys_gui.model.names import SECTIONS, names_in, names_it, rename, replace_name
from omphys_gui.model.validation import validate

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"

MODEL = """\
schema_version: 1
name: k
description: $k is not read here, k neither   # k
parameters:
  k: 2 W/(m*K)          # k, of the wall
  L: 5 mm
  half: $( L / 2 )
  m: 3
sweep:
  parameters:
    k: [1 W/(m*K), $k, "$(2*k)"]
  results: ["probe.tip.*", probe.tip.end.heat.temperature, probe.ti*, field.heat.dose.max,
    probe.*.heat.dose, boundary.heat.heat_flow.tip]
geometry: {space: 1d, regions: [wall], boundaries: [tip, back]}
materials:
  wall:
    regions: wall
    properties:
      thermal_conductivity: &law
        expression: >-   # k and dose
          k*(1 + 0.1*dose/peak)
          + 0*m*k_2[m]

      density: 1 kg/m^3
      specific_heat_capacity:
        table: {dose: [0, 1], value: [1 J/(kg*K), 2 J/(kg*K)]}
        valid_for: {dose: [0, 1]}
physics:
  heat:
    type: heat_transfer
    sources:
      - {type: heat_source, power_density: {expression: '1[k]*k + 5 [m]*m'}}
state_variables:
  dose: {physics: heat, initial: 0, rate: "dose*0[1/s] + peak/1[s]"}
global_variables:
  peak: {initial: 0}
events:
  keep:
    physics: heat
    at: {start: 0 s, period: 1 s}
    set: peak
    value: max(peak, dose)
    probe: tip
probes:
  tip: {point: [$L]}
  tip.end: {point: ["$(L)"]}
output: {region_aggregates: [dose, temperature]}
"""


def _renamed(section: str, old: str, new: str, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Rename in the model above and return the lines that changed, as they are now."""
    monkeypatch.setattr(names, "_errors", lambda _document: ())  # the text is no real model
    document = ModelDocument(MODEL.replace("description: $k", "description: k"))
    before = document.text.splitlines()
    assert rename(document, (section, old), new) == (section, new)
    after = document.text.splitlines()
    assert len(after) == len(before)
    return [b.strip() for a, b in zip(before, after, strict=True) if a != b]


def test_a_parameter_changes_in_values_expressions_and_the_sweep(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _renamed("parameters", "k", "kappa", monkeypatch) == [
        "kappa: 2 W/(m*K)          # k, of the wall",
        'kappa: [1 W/(m*K), $kappa, "$(2*kappa)"]',
        "kappa*(1 + 0.1*dose/peak)",
        "- {type: heat_source, power_density: {expression: '1[k]*kappa + 5 [m]*m'}}",
    ]


def test_a_unit_is_not_a_parameter(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _renamed("parameters", "m", "mass", monkeypatch) == [
        "mass: 3",
        "+ 0*mass*k_2[m]",
        "- {type: heat_source, power_density: {expression: '1[k]*k + 5 [m]*mass'}}",
    ]
    assert _renamed("parameters", "L", "length", monkeypatch) == [
        "length: 5 mm",
        "half: $( length / 2 )",
        "tip: {point: [$length]}",
        'tip.end: {point: ["$(length)"]}',
    ]


def test_a_state_variable_changes_in_tables_and_results(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _renamed("state_variables", "dose", "damage", monkeypatch) == [
        'results: ["probe.tip.*", probe.tip.end.heat.temperature, probe.ti*, '
        "field.heat.damage.max,",
        "probe.*.heat.damage, boundary.heat.heat_flow.tip]",
        "k*(1 + 0.1*damage/peak)",
        "table: {damage: [0, 1], value: [1 J/(kg*K), 2 J/(kg*K)]}",
        "valid_for: {damage: [0, 1]}",
        'damage: {physics: heat, initial: 0, rate: "damage*0[1/s] + peak/1[s]"}',
        "value: max(peak, damage)",
        "output: {region_aggregates: [damage, temperature]}",
    ]


def test_a_global_variable_changes_in_the_events(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _renamed("global_variables", "peak", "top", monkeypatch) == [
        "k*(1 + 0.1*dose/top)",
        'dose: {physics: heat, initial: 0, rate: "dose*0[1/s] + top/1[s]"}',
        "top: {initial: 0}",
        "set: top",
        "value: max(top, dose)",
    ]


def test_a_probe_changes_in_events_and_results(monkeypatch: pytest.MonkeyPatch) -> None:
    """``probe.tip.end...`` is of the probe ``tip.end``; ``tip`` is a boundary too."""
    assert _renamed("probes", "tip", "far-end", monkeypatch) == [
        'results: ["probe.far-end.*", probe.tip.end.heat.temperature, probe.ti*, '
        "field.heat.dose.max,",
        "probe: far-end",
        "far-end: {point: [$L]}",
    ]


def test_a_law_reads_expressions_beside_values() -> None:
    document = ModelDocument.open(EXAMPLES / "bio/electroporation_needles/model.yaml")
    rename(document, ("state_variables", "peak_field"), "highest")
    law = ("materials", "banana", "properties", "electrical_conductivity")
    assert document.value((*law, "field")) == "highest"
    document.set_value(("parameters", "S"), 1)
    document.set_value((*law, "field"), "highest*S")
    rename(document, ("parameters", "S"), "scale")
    assert document.value((*law, "field")) == "highest*scale"
    assert document.value((*law, "initial")) == "0.03 S/m"


def test_a_parameter_hides_a_variable_of_the_same_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(names, "_errors", lambda _document: ())
    document = ModelDocument(MODEL + "extra: {expression: dose}\n")
    document.set_value(("parameters", "dose"), 1)
    rename(document, ("state_variables", "dose"), "damage")
    assert document.value(("extra", "expression")) == "dose"
    assert document.value(("output", "region_aggregates", 0)) == "damage"


@pytest.mark.parametrize(
    ("section", "old", "new", "message"),
    [
        ("parameters", "k", "L", "is taken"),
        ("parameters", "k", "dose", "is taken"),
        ("state_variables", "dose", "peak", "is taken"),
        ("probes", "tip", "tip.end", "is taken"),
        ("parameters", "k", "k_2", "reads another value"),
        ("parameters", "k", "t", "the expression language uses it"),
        ("parameters", "k", "sin", "the expression language uses it"),
        ("parameters", "k", "x", "the expression language uses it"),
        ("parameters", "k", "2k", "invalid parameter name"),
        ("state_variables", "dose", "pi", "cannot name a variable"),
        ("global_variables", "peak", "a-b", "cannot name a variable"),
        ("state_variables", "dose", "_a", "starts with a letter"),
        ("probes", "tip", "a b", "starts with a letter"),
        ("probes", "tip", "on", "YAML"),
    ],
)
def test_a_name_that_cannot_be_is_refused(section: str, old: str, new: str, message: str) -> None:
    document = ModelDocument(MODEL)
    with pytest.raises(DocumentError, match=message):
        rename(document, (section, old), new)
    assert document.text == MODEL


def test_a_name_the_check_refuses_leaves_the_model_as_it_was() -> None:
    document = ModelDocument.open(EXAMPLES / "bio/electroporation_needles/model.yaml")
    del document.data["physics"]["electric"]["boundary_conditions"][:]
    document.set_value(("state_variables", "peak_field", "maximum"), "1[V/m]")  # nothing reads V
    before = document.text
    with pytest.raises(DocumentError, match="electric_potential cannot be the name: "):
        rename(document, ("state_variables", "peak_field"), "electric_potential")
    assert document.text == before


def test_line_ends_anchors_and_quotes_stay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(names, "_errors", lambda _document: ())
    text = (
        "# ação de k\r\nparameters: {'k': 1, \"L\": 2}\r\n"
        "a: {expression: &e k +\r\n    L}\r\nb: {expression: *e}\r\n"
        "base: &b {expression: 'k'}\r\nc: {<<: *b}   # k\r\n"
    )
    document = ModelDocument(text)
    rename(document, ("parameters", "k"), "q")
    assert document.text == text.replace("'k'", "'q'").replace("&e k", "&e q")


def test_a_place_that_cannot_be_changed_in_the_text_changes_nothing() -> None:
    text = 'parameters: {n: 1}\nnote: &a n\na: {expression: *a}\nb: {expression: "1\\n+n"}\n'
    document = ModelDocument(text)
    with pytest.raises(DocumentError, match="YAML tab"):
        rename(document, ("parameters", "n"), "q")
    assert document.text == text


def test_a_study_that_names_it() -> None:
    model = ModelDocument(MODEL)
    study = ModelDocument(
        "uq_version: 1\nparameters:\n  k: {type: uniform, min: $(L*1), max: 2}\n"
        "results: [probe.tip.*]\n"
    )
    assert names_it(study, model, "parameters", "k") and names_it(study, model, "parameters", "L")
    assert not names_it(study, model, "parameters", "half")
    assert names_it(study, model, "probes", "tip")
    assert not names_it(study, model, "probes", "tip.end")


# ---------------------------------------------------------------------- the examples
def _models() -> Iterator[Any]:
    for path in sorted(EXAMPLES.rglob("*.yaml")):
        if re.search(rf"^({'|'.join(SECTIONS)}):", path.read_text(encoding="utf-8"), re.M):
            yield pytest.param(path, id=path.relative_to(EXAMPLES).as_posix())


@pytest.mark.parametrize("path", list(_models()))
def test_the_check_finds_the_same_in_every_example(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With every name changed, the findings are those of the file, but for the names."""
    monkeypatch.setattr(names, "_errors", lambda _document: ())  # one check of all, below
    document = ModelDocument.open(path)
    text = document.text
    given: dict[str, tuple[str, str]] = {}
    for section in SECTIONS:
        for old in tuple(document.value((section,)) or ()):
            new = f"new{len(given)}name"
            rename(document, (section, old), new)
            given[new] = (section, old)
    assert given

    def back(value: Any) -> str:
        return re.sub(r"new\d+name", lambda m: given[m.group()][1], str(value))

    def findings(model: str) -> list[tuple[Any, ...]]:
        result = validate(model, path.parent)
        assert not result.failure
        return [(f.severity, back(f.message), back(f.path), f.line) for f in result.findings]

    assert findings(document.text) == findings(text)
    for new, (section, old) in given.items():
        rename(document, (section, new), old)
    assert document.text == text


def test_the_names_are_those_the_language_of_omphys_finds() -> None:
    from omphys.domain.expressions.parser import tokenize

    texts = [
        "1e3*e3 + .5[m]*m^2.e1 - 2 [k*L]*k",
        "if(a<=b and not c, 1.5e-3[1/s], a_b(c))",
        "2.*x1 + 1.e5e",
    ]
    for path in EXAMPLES.rglob("*.yaml"):
        texts += [
            value
            for where, parent, value in names._strings(ModelDocument.open(path).data, (), None)
            if names._is_expression(where, parent, value) and not names._is_reference(value)
        ]
    assert len(texts) > 20
    for text in texts:
        found = [token.text for token in tokenize(text) if token.kind == "name"]
        assert list(names_in(text)) == found, text
        for name in found:
            again = [t.text for t in tokenize(replace_name(text, name, "q_")) if t.kind == "name"]
            assert again == ["q_" if n == name else n for n in found]
