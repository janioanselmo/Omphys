"""The ``co_simulation`` block of type ``battery_cell``, read from a model file (ADR 0065)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import validate
from omphys_battery.domain import CellSettings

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
    assert settings == CellSettings("cell", "SPMe", "Chen2020", 5.0, 0.9)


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
    assert report.model.co_simulation.settings == CellSettings(
        "cell", "DFN", "Chen2020", pytest.approx(-0.25), 1.0
    )


@pytest.mark.parametrize(
    ("change", "where", "message"),
    [
        (("model: SPMe", "model: ECM"), (*CELL, "model"), "unknown model 'ECM'; models: SPM"),
        (("      model: SPMe\n", ""), CELL, "needs 'model'"),
        (("      parameters: Chen2020\n", ""), CELL, "needs 'parameters'"),
        (("      current: 5 A\n", ""), CELL, "needs 'current'"),
        (("current: 5 A", "current: 5 V"), (*CELL, "current"), "current"),
        (("current: 5 A", "current: {expression: t}"), (*CELL, "current"), "only a constant"),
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


def test_several_cells_are_refused(cell_model: Build, tmp_path: Path) -> None:
    second = "    other: {regions: jelly_roll, physics: heat}\n"
    report = _validate(tmp_path, cell_model() + second)
    found = {tuple(p.location): p.message for p in report.problems}
    assert "several cells are not available yet" in found["co_simulation", "interfaces"]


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
