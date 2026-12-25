"""The ``co_simulation`` block with interfaces of regions, read from a model file (ADR 0065)."""

from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from omphys.domain.cosimulation import CoSimulationType
from omphys.interfaces.api import validate

pytest.importorskip("omphys_heat")

MODEL = """\
schema_version: 1
name: cell
geometry:
  space: 2d_axisymmetric
  regions: [jelly_roll, can]
  boundaries: [surface]
materials:
  m:
    regions: [jelly_roll, can]
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 2000 kg/m^3
      heat_capacity: 500 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - type: convection
        boundaries: surface
        heat_transfer_coefficient: 10 W/(m^2*K)
        external_temperature: 300 K
    sources:
      - {type: heat_source, regions: jelly_roll, power_density: {expression: "q_cell"}}
    initial: {temperature: 300 K}
studies:
  main: {steps: [{type: transient, span: {end: 10 s, step: 1 s}}]}
co_simulation:
  type: stand_in
  study: main
  interfaces:
    cell:
      regions: jelly_roll
      physics: heat
      read:
        heat: {name: q_cell, unit: W/m^3}
"""


@pytest.fixture(autouse=True)
def stand_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Install a co-simulation type that accepts any settings, for this test only."""
    info = tmp_path / "site" / "omphys_stand_in-1.0.0.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: omphys-stand-in\nVersion: 1.0.0\n"
    )
    (info / "entry_points.txt").write_text(
        "[omphys.cosimulation]\nstand_in = omphys_stand_in:TYPE\n"
    )
    monkeypatch.syspath_prepend(str(info.parent))
    module = ModuleType("omphys_stand_in")
    module.TYPE = CoSimulationType("stand_in", lambda raw: raw)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "omphys_stand_in", module)


def _validate(folder: Path, *changes: tuple[str, str]) -> Any:
    text = MODEL
    for old, new in changes:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    path = folder / "model.yaml"
    path.write_text(text, encoding="utf-8")
    return validate(path)


def _found(report: Any) -> dict[tuple[str | int, ...], str]:
    return {tuple(p.location): p.message for p in report.problems}


def test_a_source_reads_the_heat_of_a_region_on_an_axisymmetric_model(tmp_path: Path) -> None:
    report = _validate(tmp_path)
    assert not report.problems
    [interface] = report.model.co_simulation.interfaces
    assert [str(r) for r in interface.regions] == ["jelly_roll"]
    assert interface.boundaries == ()
    assert interface.on_regions
    assert [(str(f.name), f.unit) for f in interface.reads] == [("q_cell", "W/m^3")]


def test_the_short_form_of_read_is_the_long_one(tmp_path: Path) -> None:
    long = "      read:\n        heat: {name: q_cell, unit: W/m^3}\n"
    short = _validate(tmp_path, (long, "      read: {q_cell: W/m^3}\n"))
    assert not short.problems
    [interface] = short.model.co_simulation.interfaces
    assert interface == _validate(tmp_path).model.co_simulation.interfaces[0]


def test_the_short_form_of_read_is_refused_on_boundaries(tmp_path: Path) -> None:
    found = _found(
        _validate(
            tmp_path,
            (
                "      regions: jelly_roll\n      physics",
                "      boundaries: surface\n      physics",
            ),
            ("        heat: {name: q_cell, unit: W/m^3}\n", "        q_cell: W/m^3\n"),
        )
    )
    where = ("co_simulation", "interfaces", "cell", "read", "q_cell")
    assert "write {name: ..., unit: ...}" in found[where]


def test_a_wrong_entry_of_read_is_reported_once_at_its_key(tmp_path: Path) -> None:
    report = _validate(tmp_path, ("{name: q_cell, unit: W/m^3}", "{name: q_cell}"))
    [problem] = report.problems
    assert problem.location == ("co_simulation", "interfaces", "cell", "read", "heat", "unit")


def test_boundaries_are_the_name_of_the_interface_only_without_regions(tmp_path: Path) -> None:
    report = _validate(
        tmp_path,
        ("      regions: jelly_roll\n      physics: heat\n", "      physics: heat\n"),
    )
    found = _found(report)
    assert any("unknown boundary cell" in m for m in found.values())


@pytest.mark.parametrize(
    ("change", "where", "message"),
    [
        (
            (
                "      regions: jelly_roll\n      physics",
                "      regions: jelly_roll\n      boundaries: surface\n      physics",
            ),
            ("co_simulation", "interfaces", "cell"),
            "names boundaries and regions",
        ),
        (
            ("{name: q_cell, unit: W/m^3}", "{name: q_cell, unit: W/m^3, vector: true}"),
            ("co_simulation", "interfaces", "cell"),
            "reads scalars, not vectors",
        ),
        (
            ("      regions: jelly_roll\n      physics", "      regions: lid\n      physics"),
            ("co_simulation", "interfaces", "cell", "regions"),
            "unknown region lid",
        ),
        (
            ("heat_source, regions: jelly_roll", "heat_source, regions: [jelly_roll, can]"),
            ("physics", "heat", "sources", 0, "power_density"),
            "given only on jelly_roll of physics heat",
        ),
        (
            (
                "external_temperature: 300 K",
                'external_temperature: {expression: "q_cell*1[K*m^3/W]"}',
            ),
            ("physics", "heat", "boundary_conditions", 0, "external_temperature"),
            "only a source may",
        ),
        (
            ("unit: W/m^3", "unit: W"),
            ("physics", "heat", "sources", 0, "power_density"),
            "power_density",
        ),
    ],
    ids=["both", "vector", "unknown-region", "outside", "condition", "unit"],
)
def test_what_is_not_supported_is_refused_where_it_is_written(
    change: tuple[str, str], where: tuple[str | int, ...], message: str, tmp_path: Path
) -> None:
    found = _found(_validate(tmp_path, change))
    assert where in found, found
    assert message in found[where]
