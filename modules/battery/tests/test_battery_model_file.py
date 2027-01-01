"""The ``co_simulation`` block of type ``battery_cell``, read from a model file (ADR 0065)."""

from __future__ import annotations

from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys.interfaces.api import model_schema, validate
from omphys_battery.domain import KEYS, BatterySettings, CellSettings, Current, Exchange

Build = Callable[..., str]
CELL = ("co_simulation", "interfaces", "cell")


def _validate(folder: Path, text: str) -> Any:
    path = folder / "model.yaml"
    path.write_text(text, encoding="utf-8")
    return validate(path)


def test_the_settings_of_a_cell(cell_model: Build, tmp_path: Path) -> None:
    report = _validate(tmp_path, cell_model())
    assert not report.problems
    settings = report.model.co_simulation.settings
    assert settings == BatterySettings(
        (CellSettings("cell", "SPMe", "Chen2020", Current.constant(5.0), 0.9),), Exchange()
    )
    assert not settings.exchange.implicit


def test_defaults_units_and_the_long_form_of_read(cell_model: Build, tmp_path: Path) -> None:
    report = _validate(
        tmp_path,
        cell_model(
            ("      initial_soc: 0.9\n", ""),
            ("current: 5 A", "current: -250 mA"),
            ("read: {q_cell: W/m^3}", "read: {heat: {name: q_cell, unit: mW/cm^3}}"),
            ("SPMe", "DFN"),
        ),
    )
    assert not report.problems
    [cell] = report.model.co_simulation.settings.cells
    assert (cell.model, cell.initial_soc) == ("DFN", 1.0)
    assert cell.current.value == pytest.approx(-0.25)


@pytest.mark.parametrize(
    ("name", "hint"), [("Chen2002", "did you mean Chen2020"), ("mine", ""), ("ORegan2022", None)]
)
def test_a_parameter_set_that_pybamm_does_not_have(
    name: str, hint: str | None, cell_model: Build, tmp_path: Path
) -> None:
    """Only the run asks PyBaMM, which may be missing here: a warning, as the user may add sets."""
    report = _validate(tmp_path, cell_model(("Chen2020", name)))
    assert not report.problems
    found = [n for n in report.warnings if tuple(n.location) == (*CELL, "parameters")]
    if hint is None:
        assert not found
        return
    [warning] = found
    assert repr(name) in warning.message
    assert hint in warning.message
    assert ("did you mean" in warning.message) == bool(hint)


TABLE = "current: {table: {time: [0 s, 1 min, 100 s], value: [5 A, 0 A, 2500 mA]}%s}"


def test_a_current_in_a_table(cell_model: Build, tmp_path: Path) -> None:
    text = cell_model(("current: 5 A", TABLE % ", interpolation: previous"))
    report = _validate(tmp_path, text)
    assert not report.problems
    assert not report.notes
    [cell] = report.model.co_simulation.settings.cells
    assert cell.current.times == (0.0, 60.0, 100.0)
    assert cell.current.values == (5.0, 0.0, 2.5)
    assert cell.current.stepwise


def test_a_table_shorter_than_the_step(cell_model: Build, tmp_path: Path) -> None:
    longer = ("end: 100 s", "end: 200 s")
    report = _validate(tmp_path, cell_model(longer, ("current: 5 A", TABLE % "")))
    assert not report.problems
    assert any("the end values are held" in n.message for n in report.notes), report.notes
    refused = TABLE % ", extrapolation: error"
    report = _validate(tmp_path, cell_model(longer, ("current: 5 A", refused)))
    found = {tuple(p.location): p.message for p in report.problems}
    assert "covers 0 s to 100 s" in found[(*CELL, "current")]


def test_what_a_limit_does(cell_model: Build, tmp_path: Path) -> None:
    block = "  type: battery_cell\n"
    for value, stops in (("stop", True), ("error", False)):
        text = cell_model((block, f"{block}  at_limit: {value}\n"))
        report = _validate(tmp_path, text)
        assert not report.problems
        assert report.model.co_simulation.settings.stop_at_limit is stops
    report = _validate(tmp_path, cell_model((block, f"{block}  at_limit: warn\n")))
    found = {tuple(p.location): p.message for p in report.problems}
    assert "expected error or stop" in found["co_simulation", "at_limit"]


def test_only_the_last_step_of_a_study_may_end_early(cell_model: Build, tmp_path: Path) -> None:
    step = "{type: transient, span: {end: 100 s, step: 20 s}}"
    first, second = (step.replace("{", f"{{physics: [{n}], ", 1) for n in ("heat", "air"))
    text = cell_model(
        ("  type: battery_cell\n", "  type: battery_cell\n  at_limit: stop\n"),
        ("studies:\n", "  air: {type: heat_transfer, initial: {temperature: 300 K}}\nstudies:\n"),
        (step, f"{first}, {second}"),
    )
    found = {tuple(p.location): p.message for p in _validate(tmp_path, text).problems}
    assert "needs the last step of the study" in found["co_simulation", "at_limit"]


def test_an_implicit_exchange(cell_model: Build, tmp_path: Path) -> None:
    block = "  type: battery_cell\n"
    text = cell_model((block, block + "  exchange: implicit\n"))
    settings = _validate(tmp_path, text).model.co_simulation.settings
    assert settings.exchange == Exchange(implicit=True)
    full = "  exchange: {scheme: implicit, tolerance: 0.01 mK, max_iterations: 7}\n"
    settings = _validate(tmp_path, cell_model((block, block + full))).model.co_simulation.settings
    assert settings.exchange == Exchange(True, pytest.approx(1e-5), 7)


@pytest.mark.parametrize(
    ("exchange", "key", "message"),
    [
        ("later", (), "explicit or implicit"),
        ("{tolerance: 1 K}", (), "explicit or implicit"),
        ("{scheme: explicit, tolerance: 1 K}", ("tolerance",), "of an explicit exchange: scheme"),
        ("{scheme: implicit, tolerance: 1 W}", ("tolerance",), "tolerance"),
        ("{scheme: implicit, tolerance: 0 K}", ("tolerance",), "above zero"),
        ("{scheme: implicit, max_iterations: 1}", ("max_iterations",), "from 2"),
    ],
)
def test_what_is_wrong_in_the_exchange(
    exchange: str, key: tuple[str, ...], message: str, cell_model: Build, tmp_path: Path
) -> None:
    block = "  type: battery_cell\n"
    report = _validate(tmp_path, cell_model((block, f"{block}  exchange: {exchange}\n")))
    found = {tuple(p.location): p.message for p in report.problems}
    assert message in found[("co_simulation", "exchange", *key)], found


@pytest.mark.parametrize(
    ("change", "where", "message"),
    [
        (("model: SPMe", "model: ECM"), (*CELL, "model"), "unknown model 'ECM'; models: SPM"),
        (("      model: SPMe\n", ""), CELL, "needs 'model'"),
        (("      parameters: Chen2020\n", ""), CELL, "needs 'parameters'"),
        (("      current: 5 A\n", ""), CELL, "needs 'current'"),
        (("current: 5 A", "current: 5 V"), (*CELL, "current"), "current"),
        (("current: 5 A", "current: {expression: t}"), (*CELL, "current"), "or a table in time"),
        (("current: 5 A", "current: {table: {temperature: [0 K, 1 K], value: [1 A, 2 A]}}"),
         (*CELL, "current"), "or a table in time"),
        (("current: 5 A", "current: {table: {time: [0 s, 1 s], value: [1 A, 2 V]}}"),
         (*CELL, "current"), "current, value"),
        (("current: 5 A", "current: {table: {time: [1 s, 0 s], value: [1 A, 2 A]}}"),
         (*CELL, "current"), "strictly increasing"),
        (("current: 5 A",
          "current: {table: {time: [0 s, 1 s], value: [1 A, 2 A]}, interpolation: cubic}"),
         (*CELL, "current"), "linear or previous"),
        (("initial_soc: 0.9", "initial_soc: 90"), (*CELL, "initial_soc"), "from 0 (empty)"),
        (("initial_soc: 0.9", "initial_soc: full"), (*CELL, "initial_soc"), "from 0 (empty)"),
        (("initial_soc: 0.9", "soc: 0.9"), (*CELL, "soc"), "unknown key 'soc'"),
        (("  type: battery_cell\n", "  type: battery_cell\n  cells: 2\n"),
         ("co_simulation", "cells"), "unknown key 'cells'"),
        (("read: {q_cell: W/m^3}", "read: {}"), (*CELL, "read"), "gives one quantity"),
        (("read: {q_cell: W/m^3}", "read: {q_cell: W}"), (*CELL, "read", "q_cell"),
         "power density"),
        (("read: {q_cell: W/m^3}", "read: {q_cell: W/m^3}\n      write: {T: {field: T}}"),
         (*CELL, "write"), "nothing else is written"),
        (("      regions: jelly_roll\n      physics", "      boundaries: side\n      physics"),
         (*CELL, "read", "q_cell"), "interfaces of regions"),
        (("span: {end: 100 s, step: 20 s}",
          "span: {end: 100 s, step: 20 s}, scheme: crank_nicolson"),
         ("co_simulation", "study"), "needs scheme: backward_euler"),
        (("space: 2d_axisymmetric", "space: 2d"), CELL, "is in W"),
        (("expression: q_cell", "expression: '1[W/m^3]'"), (*CELL, "read"),
         "no source reads q_cell in jelly_roll"),
    ],
)  # fmt: skip
def test_what_is_wrong_is_reported_where_it_is_written(
    cell_model: Build,
    change: tuple[str, str],
    where: tuple[str, ...],
    message: str,
    tmp_path: Path,
) -> None:
    report = _validate(tmp_path, cell_model(change))
    found = {tuple(p.location): p.message for p in report.problems}
    assert where in found, found
    assert message in found[where]


TWO = (
    ("regions: [jelly_roll]\n", "regions: [jelly_roll, other]\n"),
    (
        "    regions: jelly_roll\n    properties",
        "    regions: [jelly_roll, other]\n    properties",
    ),
    (
        "{primitive: rectangle, size: [10 mm, 70 mm], sides: {side: xmax}}",
        "{shapes: {a: {primitive: rectangle, size: [10 mm, 35 mm]}, "
        "b: {primitive: rectangle, size: [10 mm, 35 mm], origin: [0 mm, 35 mm]}}, "
        "regions: {jelly_roll: a, other: b}, boundaries: {side: [a.xmax, b.xmax]}}",
    ),
)
SECOND = """\
    second:
      regions: other
      physics: heat
      read: {q_other: W/m^3}
      model: DFN
      parameters: Marquis2019
      current: 1 A
"""


def _source(regions: str, value: str) -> str:
    """Another source of the physics, to add to the one of the file."""
    where = f"regions: {regions}, " if regions else ""
    return f"      - {{type: heat_source, {where}power_density: {{expression: '{value}'}}}}\n"


def _with(*sources: str) -> tuple[str, str]:
    return ("    initial: {temperature", "".join(sources) + "    initial: {temperature")


def test_several_cells(cell_model: Build, tmp_path: Path) -> None:
    text = cell_model(*TWO, _with(_source("other", "q_other"))) + SECOND
    report = _validate(tmp_path, text)
    assert not report.problems
    cells = report.model.co_simulation.settings.cells
    assert [(c.name, c.model, c.current.value) for c in cells] == [
        ("cell", "SPMe", 5.0),
        ("second", "DFN", 1.0),
    ]


def test_each_cell_is_checked_at_its_own_key(cell_model: Build, tmp_path: Path) -> None:
    text = cell_model(*TWO) + SECOND
    found = {tuple(p.location): p.message for p in _validate(tmp_path, text).problems}
    where = ("co_simulation", "interfaces", "second")
    assert "no source reads q_other in other" in found[(*where, "read")]
    wrong = SECOND.replace("DFN", "ECM")
    text = cell_model(*TWO, _with(_source("other", "q_other"))) + wrong
    found = {tuple(p.location): p.message for p in _validate(tmp_path, text).problems}
    assert "unknown model 'ECM'" in found[(*where, "model")]


@pytest.mark.parametrize("value", ["q_cell", "0.5*q_cell"])
def test_the_heat_of_a_cell_enters_a_region_once(
    value: str, cell_model: Build, tmp_path: Path
) -> None:
    text = cell_model(_with(_source("jelly_roll", value)))
    found = {tuple(p.location): p.message for p in _validate(tmp_path, text).problems}
    assert "sources 1, 2 of physics heat all read q_cell in jelly_roll" in found[(*CELL, "read")]


def test_sources_of_one_cell_in_different_regions(cell_model: Build, tmp_path: Path) -> None:
    both = ("      regions: jelly_roll\n", "      regions: [jelly_roll, other]\n")
    text = cell_model(*TWO, both, _with(_source("other", "q_cell"), _source("other", "1[W/m^3]")))
    assert not _validate(tmp_path, text).problems
    everywhere = cell_model(*TWO, both, _with(_source("", "q_cell")))
    found = {tuple(p.location): p.message for p in _validate(tmp_path, everywhere).problems}
    assert "read q_cell in jelly_roll, so" in found[(*CELL, "read")]


def test_only_heat_transfer_is_heated(cell_model: Build, tmp_path: Path) -> None:
    pytest.importorskip("omphys_species")
    text = cell_model(
        ("    type: heat_transfer\n", "    type: species_transport\n"),
        ("type: heat_source", "type: species_source"),
        (
            "power_density: {expression: q_cell}",
            'production_rate: {expression: "q_cell*1[mol/J]"}',
        ),
        ("temperature: 298.15 K", "concentration: 1 mol/m^3"),
        ("      thermal_conductivity: 1 W/(m*K)\n", "      diffusivity: 1 m^2/s\n"),
    )
    found = {tuple(p.location): p.message for p in _validate(tmp_path, text).problems}
    assert "heats a heat_transfer physics" in found[(*CELL, "physics")], found


def _to_the_schema(text: str) -> bool:
    """Whether the complete schema, made from what the type declares, takes a model."""
    jsonschema = pytest.importorskip("jsonschema")
    return not list(jsonschema.Draft202012Validator(_schema()).iter_errors(yaml.safe_load(text)))


@cache
def _schema() -> dict[str, object]:
    return model_schema(modules=True)


BLOCK = "  type: battery_cell\n"
SOC = "initial_soc: 0.9"


@pytest.mark.parametrize(
    ("change", "taken"),
    [
        *((("model: SPMe", f"model: {name}"), True) for name in ("SPM", "SPMe", "DFN")),
        (("model: SPMe", "model: ECM"), False),
        *(((f"      {line}\n", ""), False) for line in ("model: SPMe", "current: 5 A")),
        (("      parameters: Chen2020\n", ""), False),
        (("      regions: jelly_roll\n      physics", "      physics"), False),
        ((f"      {SOC}\n", ""), True),
        *(((SOC, f"initial_soc: {value}"), 0 <= value <= 1) for value in (-0.1, 0, 1, 1.1)),
        (("current: 5 A", TABLE % ""), True),
        (("current: 5 A", "current: {expression: t}"), False),
        ((SOC, f"{SOC}\n      colour: red"), False),
        ((SOC, f"{SOC}\n      write: {{T: {{field: temperature}}}}"), False),
        ((SOC, f"{SOC}\n      boundaries: side"), False),
        ((SOC, f"{SOC}\n      boundaries: []"), True),
        *(
            ((BLOCK, f"{BLOCK}  {line}\n"), taken)
            for line, taken in (
                ("at_limit: stop", True),
                ("at_limit: error", True),
                ("at_limit: warn", False),
                ("exchange: explicit", True),
                ("exchange: implicit", True),
                ("exchange: later", False),
                ("exchange: {scheme: implicit, tolerance: 1 mK, max_iterations: 2}", True),
                ("exchange: {scheme: implicit, max_iterations: 1}", False),
                ("exchange: {tolerance: 1 K}", False),
                ("exchange: {scheme: implicit, colour: red}", False),
                ("colour: red", False),
            )
        ),
    ],
)
def test_what_is_declared_is_what_is_read(
    change: tuple[str, str], taken: bool, cell_model: Build, tmp_path: Path
) -> None:
    """The declaration (forms, schema) and the reader take and refuse the same."""
    text = cell_model(change)
    assert (not _validate(tmp_path, text).problems) is taken
    assert _to_the_schema(text) is taken


def test_the_defaults_declared_are_those_used() -> None:
    declared = {
        str(key.name): getattr(key, "default", None) for key in KEYS.interface + KEYS.block
    }
    cell = CellSettings("cell", "SPM", "Chen2020", Current.constant(1.0))
    assert declared["initial_soc"] == cell.initial_soc
    settings = BatterySettings((cell,))
    assert (declared["exchange"] == "implicit") is settings.exchange.implicit
    assert (declared["at_limit"] == "stop") is settings.stop_at_limit
    [exchange] = [key for key in KEYS.block if str(key.name) == "exchange"]
    most = {str(key.name): key for key in exchange.settings}["max_iterations"].default
    assert most == Exchange().max_iterations


def test_events_need_an_explicit_exchange(cell_model: Build, tmp_path: Path) -> None:
    event = """global_variables: {peak: {unit: K, initial: 300 K}}
events:
  sample:
    physics: heat
    at: {times: [40 s]}
    set: peak
    value: temperature
    region: jelly_roll
    aggregate: max
co_simulation:
"""
    implicit = ("  study: discharge\n", "  study: discharge\n  exchange: {scheme: implicit}\n")
    sampled = ("co_simulation:\n", event)
    assert _validate(tmp_path, cell_model(sampled)).ok
    assert _validate(tmp_path, cell_model(implicit)).ok
    [problem] = _validate(tmp_path, cell_model(sampled, implicit)).problems
    assert problem.field == "co_simulation.exchange"
    assert "events (ADR 0043) are not available with an implicit" in problem.message
