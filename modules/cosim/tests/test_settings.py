"""Unit tests of the ``co_simulation`` block of type ``precice`` and of its configuration."""

from __future__ import annotations

import sys
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from omphys.application.ports.simulation import SimulationError
from omphys.domain.modules.manifest import ModuleKind
from omphys.interfaces.api import model_schema, validate
from omphys_cosim.domain import InterfaceSettings, PreciceSettings, ReadData, WrittenData
from omphys_cosim.infrastructure.configuration import read_configuration
from omphys_cosim.infrastructure.fenicsx.participant import (
    PreciceParticipant,
    library_version,
    load_precice,
)
from omphys_cosim.manifest import MANIFEST

MODEL = """\
schema_version: 2
name: half
geometry:
  space: 1d
  regions: [a]
  boundaries: [hot, joint]
  source: {primitive: interval, size: [10 mm], sides: {hot: xmin, joint: xmax}}
materials:
  m:
    regions: a
    properties:
      thermal_conductivity: 15 W/(m*K)
      density: 8000 kg/m^3
      heat_capacity: 500 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: 380 K}
      - {type: temperature, boundaries: joint, temperature: {expression: T_in}}
    initial: {temperature: 300 K}
studies:
  main: {steps: [{type: transient, span: {end: 40 s, step: 2 s}}]}
co_simulation:
  type: precice
  participant: Left
  configuration: precice-config.xml
  study: main
  interfaces:
    joint:
      mesh: Left-Mesh
      physics: heat
      read:
        Temperature: {name: T_in, unit: K}
      write:
        Heat-Flux: {flux: heat_flow, density: true}
"""


def _validate(folder: Path, *changes: tuple[str, str]) -> Any:
    text = MODEL
    for old, new in changes:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    path = folder / "model.yaml"
    path.write_text(text, encoding="utf-8")
    return validate(path)


def test_the_module_is_a_coupling_without_dependencies() -> None:
    assert MANIFEST.kind is ModuleKind.COUPLING
    assert MANIFEST.depends_on == ()


def test_reads_the_block_without_the_coupling_library(tmp_path: Path) -> None:
    report = _validate(tmp_path)
    assert not report.problems
    shared = report.model.co_simulation
    assert (shared.type, str(shared.study), shared.step) == ("precice", "main", 1)
    [interface] = shared.interfaces
    assert [str(b) for b in interface.boundaries] == ["joint"]  # the interface's own name
    assert [str(f.name) for f in interface.reads] == ["T_in"]
    assert shared.settings == PreciceSettings(
        "Left",
        "precice-config.xml",
        (
            InterfaceSettings(
                "joint",
                "Left-Mesh",
                (ReadData("Temperature", "T_in"),),
                (WrittenData("Heat-Flux", "heat_flow", flow=True),),
            ),
        ),
    )


FLUX = "Heat-Flux: {flux: heat_flow, density: true}"


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("  type: precice\n", "  type: other\n", "other"),
        ("  participant: Left\n", "", "needs 'participant'"),
        ("  configuration: precice-config.xml\n", "", "needs 'configuration'"),
        ("      mesh: Left-Mesh\n", "", "needs 'mesh'"),
        ("  participant: Left\n", "  participant: Left\n  colour: red\n", "unknown key 'colour'"),
        ("      mesh: Left-Mesh\n", "      mesh: M\n      size: 1\n", "unknown key 'size'"),
        (FLUX, "Heat-Flux: {flux: heat_flow}", "needs 'density: true'"),
        (FLUX, "Heat-Flux: {flux: heat_flow, density: true, nodal: true}", "needs 'density"),
        (FLUX, "Heat-Flux: {flux: heat_flow, density: 1}", "expected true or false"),
        (FLUX, "Heat-Flux: {density: true}", "give 'field'"),
        (FLUX, "T: {field: temperature, density: true}", "are for a flux"),
        (FLUX, "T: {field: pressure}", "solves temperature, not pressure"),
        ("unit: K}", "unit: Pa}", "must have the dimension of"),
        ("unit: K}", "unit: parsec/x}", "parsec"),
        ("unit: K}", "unit: K, nodal: 1}", "nodal: expected true or false"),
        ("unit: K}", "unit: K, colour: red}", "unknown key 'colour'"),
        ("temperature: {expression: T_in}}", "temperature: {expression: T_out}}", "T_out"),
        ("  study: main\n", "  study: other\n", "unknown study other"),
        ("      physics: heat\n", "      physics: flow\n", "unknown physics flow"),
    ],
)
def test_refuses(old: str, new: str, message: str, tmp_path: Path) -> None:
    report = _validate(tmp_path, (old, new))
    assert report.problems
    assert message in " | ".join(p.message for p in report.problems)


MORE = """\
    more:
      mesh: {mesh}
      physics: heat
      boundaries: hot
"""


@pytest.mark.parametrize(
    ("more", "message"),
    [
        (MORE.format(mesh="Other"), "reads and writes nothing"),
        (
            MORE.format(mesh="Left-Mesh") + "      write: {T: {field: temperature}}\n",
            "already used by interface joint",
        ),
    ],
)
def test_refuses_a_second_interface(more: str, message: str, tmp_path: Path) -> None:
    path = tmp_path / "model.yaml"
    path.write_text(MODEL + more, encoding="utf-8")
    assert message in " | ".join(p.message for p in validate(path).problems)


VECTOR = MODEL.replace("space: 1d", "space: 2d").replace(
    "primitive: interval, size: [10 mm]", "primitive: rectangle, size: [10 mm, 10 mm]"
)


def test_a_vector_is_one_field_per_axis(tmp_path: Path) -> None:
    old, new = "name: T_in, unit: K}", "name: q, unit: W/m^2, vector: true, nodal: true}"
    path = tmp_path / "model.yaml"
    flux = "{type: heat_flux, boundaries: joint, heat_flux: {expression: q_x + q_y}}"
    text = VECTOR.replace(old, new).replace(
        "{type: temperature, boundaries: joint, temperature: {expression: T_in}}", flux
    )
    path.write_text(text, encoding="utf-8")
    report = validate(path)
    assert not report.problems
    assert report.model is not None and report.model.co_simulation is not None
    shared = report.model.co_simulation
    assert [str(f.name) for f in shared.interfaces[0].reads] == ["q_x", "q_y"]
    assert isinstance(shared.settings, PreciceSettings)
    [read] = shared.settings.interfaces[0].reads
    assert read == ReadData("Temperature", "q", vector=True, nodal=True)
    assert read.names(("x", "y")) == ("q_x", "q_y")
    path.write_text(MODEL.replace(old, new), encoding="utf-8")
    assert "a 1d model has no vectors" in " | ".join(p.message for p in validate(path).problems)


def test_refuses_a_sweep(tmp_path: Path) -> None:
    text = MODEL.replace("10 mm", "$length") + (
        "parameters: {length: 10 mm}\nsweep: {parameters: {length: [10 mm, 20 mm]}}\n"
    )
    path = tmp_path / "model.yaml"
    path.write_text(text, encoding="utf-8")
    assert "sweep" in " | ".join(p.message for p in validate(path).problems)


CONFIGURATION = """\
<?xml version="1.0"?>
<precice-configuration>
  <data:scalar name="Temperature" /><data:scalar name="Heat-Flux" />
  <mesh name="Left-Mesh" dimensions="2" /><mesh name="Right-Mesh" dimensions="2" />
  <participant name="Left">
    <provide-mesh name="Left-Mesh" /><receive-mesh name="Right-Mesh" from="Right" />
    <write-data name="Heat-Flux" mesh="Left-Mesh" />
    <read-data name="Temperature" mesh="Left-Mesh" />
  </participant>
  <participant name="Right"><provide-mesh name="Right-Mesh" /></participant>
  <coupling-scheme:serial-explicit>
    <participants first="Left" second="Right" />
    <max-time value="40" /><time-window-size value="2" />
    <exchange data="Temperature" mesh="Right-Mesh" from="Right" to="Left" />
    <exchange data="Heat-Flux" mesh="Left-Mesh" from="Left" to="Right" />
  </coupling-scheme:serial-explicit>
</precice-configuration>
"""


def _settings(**changes: Any) -> PreciceSettings:
    interface: dict[str, Any] = {
        "name": "joint",
        "mesh": "Left-Mesh",
        "reads": (ReadData("Temperature", "T_in"),),
        "writes": (WrittenData("Heat-Flux", "heat_flow", flow=True),),
    }
    participant = changes.pop("participant", "Left")
    return PreciceSettings(
        participant, "precice-config.xml", (InterfaceSettings(**{**interface, **changes}),)
    )


def test_reads_the_configuration(tmp_path: Path) -> None:
    path = tmp_path / "precice-config.xml"
    path.write_text(CONFIGURATION, encoding="utf-8")
    found = read_configuration(path, _settings())
    assert found.problems == ()
    assert found.max_time == 40
    assert found.unset == ("Temperature",)  # explicit, without initialize
    assert len(found.sha256) == 64
    given = CONFIGURATION.replace(
        'from="Right" to="Left"', 'from="Right" to="Left" initialize="1"'
    )
    path.write_text(given, encoding="utf-8")
    assert read_configuration(path, _settings()).unset == ()


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"participant": "Solid"}, "no participant 'Solid'; participants: Left, Right"),
        ({"mesh": "Solid-Mesh"}, "provides no mesh 'Solid-Mesh'"),
        ({"reads": (ReadData("T", "T_in"),)}, "does not read 'T' on mesh Left-Mesh"),
        ({"writes": ()}, "must write 'Heat-Flux'"),
    ],
)
def test_says_what_the_configuration_lacks(
    changes: dict[str, Any], message: str, tmp_path: Path
) -> None:
    path = tmp_path / "precice-config.xml"
    path.write_text(CONFIGURATION, encoding="utf-8")
    assert message in "; ".join(read_configuration(path, _settings(**changes)).problems)


def test_refuses_a_missing_or_broken_configuration(tmp_path: Path) -> None:
    path = tmp_path / "precice-config.xml"
    with pytest.raises(SimulationError, match="cannot read"):
        read_configuration(path, _settings())
    path.write_text("<a><b></a>", encoding="utf-8")
    with pytest.raises(SimulationError, match="not valid XML"):
        read_configuration(path, _settings())


def test_the_validation_reads_the_configuration_without_the_library(tmp_path: Path) -> None:
    [warning] = _validate(tmp_path).warnings
    assert warning.field == "co_simulation.configuration"
    assert "is not there" in warning.message
    path = tmp_path / "precice-config.xml"
    path.write_text(CONFIGURATION, encoding="utf-8")
    good = _validate(tmp_path)
    assert good.ok and not good.warnings
    for old, new, message in (
        ('"Left-Mesh" />', '"Solid-Mesh" />', "provides no mesh 'Left-Mesh'"),
        ('max-time value="40"', 'max-time value="60"', "the co-simulated step lasts 40 s"),
        ('max-time value="40"', 'max-time value="forty"', "is not a number"),
        ("</precice-configuration>", "", "not valid XML"),
    ):
        path.write_text(CONFIGURATION.replace(old, new, 1), encoding="utf-8")
        [problem] = _validate(tmp_path).problems
        assert problem.field == "co_simulation.configuration"
        assert message in problem.message
        assert problem.line == warning.line


def test_the_run_refuses_a_configuration_with_the_words_of_the_validation(tmp_path: Path) -> None:
    path = tmp_path / "precice-config.xml"
    path.write_text(CONFIGURATION, encoding="utf-8")
    model = _validate(tmp_path).model
    path.write_text(CONFIGURATION.replace('value="40"', 'value="60"'), encoding="utf-8")
    [problem] = _validate(tmp_path).problems
    participant = PreciceParticipant(model, library=lambda: None)
    context: Any = SimpleNamespace(base_dir=tmp_path, step=model.studies[0].steps[0], notes=[])
    with pytest.raises(SimulationError) as refused:
        participant._configuration(context, 0.0)
    assert str(refused.value) == problem.message


def test_events_need_an_explicit_scheme(tmp_path: Path) -> None:
    path = tmp_path / "precice-config.xml"
    event = """global_variables: {peak: {unit: K, initial: 300 K}}
events:
  sample:
    {physics: heat, at: {times: [10 s]}, set: peak, value: temperature, region: a, aggregate: max}
co_simulation:
"""
    path.write_text(CONFIGURATION, encoding="utf-8")
    report = _validate(tmp_path, ("co_simulation:\n", event))
    assert report.ok, report.problems
    path.write_text(CONFIGURATION.replace("serial-explicit", "serial-implicit"), encoding="utf-8")
    assert _validate(tmp_path).ok
    [problem] = _validate(tmp_path, ("co_simulation:\n", event)).problems
    assert "events (ADR 0043) are not available with an implicit" in problem.message


def test_says_how_to_install_the_library(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "precice", None)
    with pytest.raises(SimulationError, match=r"micromamba install .*conda-forge.*precice=3"):
        load_precice()


def test_refuses_another_major_version(monkeypatch: pytest.MonkeyPatch) -> None:
    old = SimpleNamespace(get_version_information=lambda: b"2.5.0;no-info")
    monkeypatch.setitem(sys.modules, "precice", old)
    assert library_version(old) == "2.5.0"
    with pytest.raises(SimulationError, match=r"needs preCICE 3, but 2\.5\.0"):
        load_precice()


def test_an_interface_of_regions_is_refused_where_it_is_written(tmp_path: Path) -> None:
    """ADR 0065: one number per region is for programs without space, not for preCICE."""
    physics = "      physics: heat\n"
    report = _validate(tmp_path, (physics, physics + "      regions: a\n"))
    found = {p.location: p.message for p in report.problems}
    assert "not on regions" in found[("co_simulation", "interfaces", "joint", "regions")]


def _to_the_schema(text: str) -> bool:
    """Whether the complete schema, made from what the type declares, takes a model."""
    jsonschema = pytest.importorskip("jsonschema")
    return not list(jsonschema.Draft202012Validator(_schema()).iter_errors(yaml.safe_load(text)))


@cache
def _schema() -> dict[str, object]:
    return model_schema(modules=True)


@pytest.mark.parametrize(
    ("old", "new", "taken"),
    [
        ("  study: main\n", "  study: main\n", True),
        ("  participant: Left\n", "", False),
        ("  configuration: precice-config.xml\n", "", False),
        ("      mesh: Left-Mesh\n", "", False),
        ("  participant: Left\n", "  participant: 1\n", False),
        ("  participant: Left\n", "  participant: Left\n  colour: red\n", False),
        ("      mesh: Left-Mesh\n", "      mesh: M\n      size: 1\n", False),
        ("      mesh: Left-Mesh\n", "      mesh: M\n      regions: a\n", False),
        ("      mesh: Left-Mesh\n", "      mesh: M\n      boundaries: joint\n", True),
    ],
)
def test_what_is_declared_is_what_is_read(old: str, new: str, taken: bool, tmp_path: Path) -> None:
    """The declaration (forms, schema) and the reader take and refuse the same."""
    assert (not _validate(tmp_path, (old, new)).problems) is taken
    assert _to_the_schema((tmp_path / "model.yaml").read_text(encoding="utf-8")) is taken
