"""The run_model use case with fake mesher, solver and manifest writer."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar

import pytest

from omphys.application.ports.progress import ProgressReporter
from omphys.application.ports.simulation import (
    FieldSummary,
    MeshedGeometry,
    ModeSummary,
    ProbeSummary,
    PropertyWarning,
    RangeWarning,
    SimulationError,
    SolveResult,
)
from omphys.application.use_cases.run_model import (
    MANIFEST_NAME,
    RunReport,
    model_fingerprint,
    run_model,
)
from omphys.application.use_cases.sweep_model import scalar_results
from omphys.domain.model import SimulationModel
from omphys.infrastructure.io.manifest import JsonManifestWriter
from omphys.infrastructure.io.yaml_reader import YamlDocumentReader
from omphys.infrastructure.material_db.yaml_library import YamlMaterialLibrary
from omphys.infrastructure.plugins.physics_catalog import EntryPointPhysicsCatalog

MODEL = """\
schema_version: 2
name: bar
geometry:
  space: 1d
  regions: [rod]
  boundaries: [left, right]
  source: {primitive: interval, size: [1 m], sides: {left: xmin, right: xmax}}
materials:
  steel: {regions: rod, properties: {thermal_conductivity: 16 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [left], temperature: 100 degC}
      - {type: temperature, boundaries: [right], temperature: 0 degC}
studies:
  main: {steps: [{type: stationary}]}
"""

STEEL = "{regions: rod, properties: {thermal_conductivity: 16 W/(m*K)}}"

LAYERED = """\
schema_version: 2
name: joined_bar
geometry:
  space: 1d
  regions: [rod, wire]
  boundaries: [left, right]
  interfaces:
    joint: {between: [rod, wire]}
materials:
  steel: {regions: [rod, wire], properties: {thermal_conductivity: 16 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [left], temperature: 100 degC}
      - {type: temperature, boundaries: [right], temperature: 0 degC}
      - {type: surface_heat_source, boundaries: joint, heat_flux: 500 W/m^2}
studies:
  main: {steps: [{type: stationary}]}
"""

START = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
MESH = MeshedGeometry("handle", {"rod": 1}, {"left": 1, "right": 2}, cells=8, vertices=9)


class Mesher:
    def __init__(self, error: str | None = None) -> None:
        self.error = error
        self.calls: list[tuple[Mapping[str, Any] | None, Path]] = []

    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        self.calls.append((source, base_dir))
        if self.error:
            raise SimulationError(self.error)
        return MESH


class Solver:
    def __init__(self, error: str | None = None, *, transient: bool = False) -> None:
        self.error = error
        self.transient = transient
        self.calls: list[tuple[MeshedGeometry, Path]] = []

    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        self.calls.append((mesh, output_dir))
        if self.error:
            raise SimulationError(self.error)
        fields = [FieldSummary("heat", "temperature", "K", 273.15, 373.15)]
        if self.transient:
            fields.append(FieldSummary("heat", "temperature", "K", 280.0, 300.0, 600.0))
        return SolveResult((output_dir / "heat.xdmf",), tuple(fields), {"processes": 1})


class Writer:
    def __init__(self) -> None:
        self.written: list[tuple[Path, Mapping[str, Any]]] = []
        self.aside: list[Path] = []

    def write(self, path: Path, manifest: Mapping[str, Any]) -> None:
        self.written.append((path, manifest))

    def set_aside(self, path: Path) -> bool:
        self.aside.append(path)
        return True


class Clock:
    """Returns START, then START + 2.5 s, ..."""

    def __init__(self) -> None:
        self.ticks = 0

    def __call__(self) -> datetime:
        now = START + timedelta(seconds=2.5 * self.ticks)
        self.ticks += 1
        return now


@pytest.fixture
def model_file(tmp_path: Path) -> Path:
    path = tmp_path / "case.yaml"
    path.write_text(MODEL, encoding="utf-8")
    return path


def _run(
    path: Path,
    output_dir: Path | None = None,
    mesher: Mesher | None = None,
    solver: Solver | None = None,
    writer: Writer | None = None,
    library: Iterable[Path] = (),
    progress: ProgressReporter | None = None,
) -> RunReport:
    return run_model(
        path,
        output_dir,
        reader=YamlDocumentReader(),
        catalog=EntryPointPhysicsCatalog(),
        materials=YamlMaterialLibrary(library),
        mesher=mesher or Mesher(),
        solver=solver or Solver(),
        manifest_writer=writer or Writer(),
        progress=progress,
        core_version="9.9.9",
        clock=Clock(),
    )


def test_a_field_says_its_study_step_and_files(model_file: Path, tmp_path: Path) -> None:
    class Placed(Solver):
        def solve(
            self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path
        ) -> SolveResult:
            opened = (output_dir / "main_step2_heat.xdmf",)
            field = FieldSummary("heat", "temperature", "K", 1.0, 2.0, 60.0, "main", 2, opened)
            return SolveResult((*opened, output_dir / "main_step2_heat.h5"), (field,))

    manifest = _run(model_file, tmp_path / "out", solver=Placed()).manifest
    assert manifest["fields"] == [
        {
            "study": "main",
            "step": 2,
            "physics": "heat",
            "name": "temperature",
            "unit": "K",
            "min": 1.0,
            "max": 2.0,
            "time": 60.0,
            "files": [str(tmp_path / "out" / "main_step2_heat.xdmf")],
        }
    ]
    # The names of a sweep's results do not change (ADR 0031).
    assert "field.heat.temperature.max" in scalar_results(manifest)


def test_success_writes_the_manifest(model_file: Path, tmp_path: Path) -> None:
    mesher, solver, writer = Mesher(), Solver(), Writer()
    out = tmp_path / "out"
    report = _run(model_file, out, mesher, solver, writer)
    assert report.ok
    assert report.output_dir == out
    assert report.mesh is MESH
    assert mesher.calls == [
        (
            {"primitive": "interval", "size": ["1 m"], "sides": {"left": "xmin", "right": "xmax"}},
            model_file.parent,
        )
    ]
    assert solver.calls == [(MESH, out)]
    [(path, manifest)] = writer.written
    assert path == out / MANIFEST_NAME
    assert manifest is report.manifest
    assert manifest["omphys_version"] == "9.9.9"
    assert manifest["model"]["name"] == "bar"
    assert manifest["model"]["file"] == str(model_file)
    assert manifest["model"]["space"] == "1d"
    assert len(manifest["model"]["sha256"]) == 64
    assert manifest["started"] == START.isoformat()
    assert manifest["elapsed_s"] == 2.5
    assert manifest["mesh"] == {"cells": 8, "vertices": 9}
    assert manifest["physics"] == {
        "heat": {"type": "heat_transfer", "discretization": {"degree": 1}}
    }
    assert manifest["engine"] == {"processes": 1}
    assert manifest["fields"] == [
        {"physics": "heat", "name": "temperature", "unit": "K", "min": 273.15, "max": 373.15}
    ]
    assert manifest["files"] == [str(out / "heat.xdmf")]
    assert "boundary_quantities" not in manifest and "names" not in manifest


def test_manifest_says_where_a_library_material_came_from(tmp_path: Path) -> None:
    file = tmp_path / "own" / "metals" / "steel.yaml"
    file.parent.mkdir(parents=True)
    file.write_text(
        "schema_version: 1\nid: metals/steel\nname: Steel\nproperties:\n"
        "  thermal_conductivity:\n    value: 16 W/(m*K)\n    reference: book\n"
        "    valid_for: {temperature: [250 K, 400 K]}\n"
        "references: {book: {citation: A handbook.}}\n",
        encoding="utf-8",
    )
    path = tmp_path / "case.yaml"
    path.write_text(MODEL.replace(STEEL, "{regions: rod, library: metals/steel}"), "utf-8")
    manifest = _run(path, tmp_path / "out", library=[file.parents[1]]).manifest
    assert manifest["library_materials"] == {
        "steel": {
            "library": "metals/steel",
            "file": str(file),
            "sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
        }
    }
    path.write_text(MODEL, encoding="utf-8")
    assert "library_materials" not in _run(path, tmp_path / "out").manifest


def test_transient_fields_record_their_time(model_file: Path, tmp_path: Path) -> None:
    report = _run(model_file, tmp_path, solver=Solver(transient=True))
    steady, transient = report.manifest["fields"]
    assert "time" not in steady
    assert transient == {
        "physics": "heat",
        "name": "temperature",
        "unit": "K",
        "min": 280.0,
        "max": 300.0,
        "time": 600.0,
    }


def test_default_output_is_named_after_the_model(model_file: Path) -> None:
    report = _run(model_file)
    assert report.output_dir == model_file.parent / "results" / "bar"


def test_invalid_model_stops_before_meshing(model_file: Path) -> None:
    model_file.write_text(MODEL.replace("[left]", "[lft]"), encoding="utf-8")
    mesher, writer = Mesher(), Writer()
    report = _run(model_file, mesher=mesher, writer=writer)
    assert not report.ok
    assert report.output_dir is None
    assert any("unknown boundary lft" in str(p) for p in report.problems)
    assert mesher.calls == []
    assert writer.written == []


def test_meshing_error_stops_before_solving(model_file: Path, tmp_path: Path) -> None:
    solver, writer = Solver(), Writer()
    report = _run(model_file, tmp_path, Mesher("bad side"), solver, writer)
    assert not report.ok
    assert report.mesh is None
    assert [p.message for p in report.problems] == ["meshing: bad side"]
    assert solver.calls == []
    assert writer.written == []
    assert writer.aside == []  # the results of the run before are whole


def test_a_run_that_fails_leaves_no_manifest_beside_its_fields(
    model_file: Path, tmp_path: Path
) -> None:
    folder = tmp_path / "out"
    assert _run(model_file, folder, writer=JsonManifestWriter()).ok
    first = (folder / "manifest.json").read_bytes()

    assert not _run(model_file, folder, solver=Solver("diverged"), writer=JsonManifestWriter()).ok
    assert [p.name for p in folder.iterdir()] == ["manifest_old.json"]
    assert (folder / "manifest_old.json").read_bytes() == first

    assert _run(model_file, folder, writer=JsonManifestWriter()).ok
    assert [p.name for p in folder.iterdir()] == ["manifest.json"]


def test_a_run_says_that_the_manifest_before_could_not_be_renamed(
    model_file: Path, tmp_path: Path
) -> None:
    class Held(Writer):
        def set_aside(self, path: Path) -> bool:
            return False

    class Events:
        said: ClassVar[list[str]] = []

        def emit(self, event: str, data: Mapping[str, Any]) -> None:
            if event == "warning":
                self.said.append(data["message"])

    report = _run(model_file, tmp_path, writer=Held(), progress=Events())
    assert report.ok
    assert [m for m in Events.said if m.startswith("manifest.json of the run before")]


def test_solving_error_is_reported_without_manifest(model_file: Path, tmp_path: Path) -> None:
    writer = Writer()
    report = _run(model_file, tmp_path, solver=Solver("diverged"), writer=writer)
    assert not report.ok
    assert report.mesh is MESH
    assert report.result is None
    assert [p.message for p in report.problems] == ["solving: diverged"]
    assert writer.written == []


def test_fingerprint_ignores_key_order_and_sees_values() -> None:
    a = model_fingerprint({"name": "x", "mesh": {"max_size": "1 mm", "min_size": "1 um"}})
    b = model_fingerprint({"mesh": {"min_size": "1 um", "max_size": "1 mm"}, "name": "x"})
    c = model_fingerprint({"name": "x", "mesh": {"max_size": "2 mm", "min_size": "1 um"}})
    assert a == b
    assert a != c


def test_fingerprint_ignores_comments(model_file: Path, tmp_path: Path) -> None:
    other = tmp_path / "commented.yaml"
    other.write_text("# a comment\n" + MODEL, encoding="utf-8")
    first = _run(model_file, tmp_path / "a").manifest["model"]["sha256"]
    second = _run(other, tmp_path / "b").manifest["model"]["sha256"]
    assert first == second


def test_manifest_records_the_element_degree(tmp_path: Path) -> None:
    path = tmp_path / "p2.yaml"
    text = MODEL.replace(
        "    type: heat_transfer\n", "    type: heat_transfer\n    discretization: {degree: 2}\n"
    )
    path.write_text(text, encoding="utf-8")
    report = _run(path, tmp_path / "out")
    assert report.ok, [str(p) for p in report.problems]
    assert report.manifest["physics"]["heat"]["discretization"] == {"degree": 2}


def test_manifest_records_a_fixed_quadrature_degree(tmp_path: Path) -> None:
    path = tmp_path / "q.yaml"
    text = MODEL.replace(
        "    type: heat_transfer\n",
        "    type: heat_transfer\n    discretization: {degree: 2, quadrature_degree: 5}\n",
    )
    path.write_text(text, encoding="utf-8")
    report = _run(path, tmp_path / "out")
    assert report.ok, [str(p) for p in report.problems]
    assert report.manifest["physics"]["heat"]["discretization"] == {
        "degree": 2,
        "quadrature_degree": 5,
    }


def test_a_quadrature_degree_below_one_is_reported(tmp_path: Path) -> None:
    path = tmp_path / "q0.yaml"
    text = MODEL.replace(
        "    type: heat_transfer\n",
        "    type: heat_transfer\n    discretization: {degree: 2, quadrature_degree: 0}\n",
    )
    path.write_text(text, encoding="utf-8")
    report = _run(path, tmp_path / "out")
    assert not report.ok
    assert any("quadrature_degree" in str(p) for p in report.problems), report.problems


class ProbingSolver(Solver):
    """Reports a stationary point probe and a transient line probe."""

    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        result = super().solve(model, mesh, output_dir)
        csv = output_dir / "main_heat_probes.csv"
        where = ("main", 1, "heat", "temperature")
        probes = (
            ProbeSummary(*where, "middle", "point", "K", 323.0, 323.0, 1),
            ProbeSummary(*where, "along", "line", "K", 273.15, 373.15, 11, 60.0, csv),
        )
        return replace(result, probes=probes)


def test_manifest_summarises_the_probes(tmp_path: Path) -> None:
    path = tmp_path / "probes.yaml"
    probes = (
        "probes:\n"
        "  middle: {point: [50 cm]}\n"
        "  along: {line: {from: [0 m], to: [1 m], points: 11}}\n"
    )
    path.write_text(MODEL + probes, encoding="utf-8")
    report = _run(path, tmp_path / "out", solver=ProbingSolver())
    assert report.ok, [str(p) for p in report.problems]
    middle, along = report.manifest["probes"]
    assert middle == {
        "study": "main",
        "step": 1,
        "physics": "heat",
        "field": "temperature",
        "probe": "middle",
        "kind": "point",
        "unit": "K",
        "point": [0.5],
        "value": 323.0,
    }
    assert along == {
        "study": "main",
        "step": 1,
        "physics": "heat",
        "field": "temperature",
        "probe": "along",
        "kind": "line",
        "unit": "K",
        "from": [0.0],
        "to": [1.0],
        "points": 11,
        "min": 273.15,
        "max": 373.15,
        "time": 60.0,
        "file": str(tmp_path / "out" / "main_heat_probes.csv"),
    }


def test_manifest_lists_each_component_of_a_vector_field_on_a_probe() -> None:
    from omphys.application.use_cases.run_model import _probe_entry

    where = ("main", 1, "solid", "displacement")
    xy = (("x", 1e-4, 2e-4), ("y", -2e-3, 0.0))
    at_tip = (("x", 1e-4, 1e-4), ("y", -2e-3, -2e-3))
    point = ProbeSummary(*where, "tip", "point", "m", -2e-3, 1e-4, 1, components=at_tip)
    line = ProbeSummary(*where, "top", "line", "m", -2e-3, 2e-4, 11, components=xy)
    tip = _probe_entry(point, {})
    assert tip["components"] == ["x", "y"]
    assert tip["value"] == [1e-4, -2e-3]
    top = _probe_entry(line, {})
    assert top["components"] == ["x", "y"]
    assert top["min"] == [1e-4, -2e-3]
    assert top["max"] == [2e-4, 0.0]


def test_manifest_entries_of_modes() -> None:
    import math

    from omphys.application.use_cases.run_model import _mode_entry
    from omphys.interfaces.cli.main import _mode_lines

    omega = 2 * math.pi * 40.0
    where = ("modes", 1, "solid", "displacement", "eigenfrequency")
    rigid = ModeSummary(*where, 1, -3e-9, 1e-12, zero=True)
    bending = ModeSummary(*where, 2, omega**2, 1e-11, file=Path("modes_solid.xdmf"))
    assert _mode_entry(rigid)["eigenvalue"] == 0.0 and _mode_entry(rigid)["rigid"] is True
    assert _mode_entry(rigid)["flag"] == "rigid" and _mode_entry(bending)["flag"] == ""
    entry = _mode_entry(bending)
    assert entry["frequency"] == pytest.approx(40.0)
    assert (entry["mode"], entry["frequency_unit"], entry["eigenvalue_unit"]) == (2, "Hz", "1/s^2")
    assert entry["file"] == "modes_solid.xdmf" and entry["rigid"] is False
    decay = ModeSummary("decay", 2, "heat", "temperature", "eigenvalue", 1, 0.5, 1e-12)
    assert decay.frequency is None and bending.time_constant is None
    entry = _mode_entry(decay)
    assert (entry["decay_rate"], entry["time_constant"], entry["eigenvalue_unit"]) == (
        0.5,
        2.0,
        "1/s",
    )
    buckled = ("column", 2, "solid", "displacement", "buckling")
    first, pulled = ModeSummary(*buckled, 1, 16.4, 1e-9), ModeSummary(*buckled, 2, -20.0, 1e-9)
    assert (first.load_factor, first.flag, pulled.flag) == (16.4, "", "reversed")
    assert decay.load_factor is None and first.frequency is None and first.time_constant is None
    entry = _mode_entry(pulled)
    assert (entry["eigenvalue_unit"], entry["load_factor"], entry["flag"]) == (
        "1",
        -20.0,
        "reversed",
    )
    assert "frequency" not in entry and "decay_rate" not in entry
    unstable = ModeSummary(*where, 3, -(omega**2), 1e-11)  # prestress beyond buckling
    assert (unstable.frequency, unstable.flag) == (None, "unstable")
    entry = _mode_entry(unstable)
    assert (entry["frequency"], entry["flag"], entry["rigid"]) == (None, "unstable", False)
    assert _mode_lines([rigid, bending, unstable, decay, first, pulled]) == [
        "solid: natural frequencies (study modes, step 1): 0 (rigid), 40, unstable Hz",
        "heat: decay rates (study decay, step 2): 0.5 1/s",
        "solid: buckling load factors (study column, step 2): 16.4, -20 (reversed)",
    ]


def test_quantities_that_a_physics_reports_of_its_modes() -> None:
    from omphys.application.ports import ModeQuantity
    from omphys.application.use_cases.run_model import (
        EIGENVALUE_COLUMNS,
        _mode_entry,
        eigenvalue_columns,
        eigenvalue_rows,
    )
    from omphys.application.use_cases.sweep_model import scalar_results
    from omphys.interfaces.cli.main import _mode_lines

    where = ("main", 1, "box", "electric_field", "eigenfrequency")
    static = ModeSummary(*where, 1, 0.0, 1e-12, zero=True, zero_flag="static")
    wave = ModeSummary(
        *where, 2, 25.0, 1e-12, zero_flag="static",
        quantities=(ModeQuantity("cells", "", 8.0), ModeQuantity("lost", "W", 0.5)),
    )  # fmt: skip
    plain, entry = _mode_entry(static), _mode_entry(wave)
    assert (static.flag, plain["flag"], plain["rigid"], plain["frequency"]) == (
        "static",
        "static",
        False,
        0.0,
    )
    assert "quantities" not in plain
    assert (entry["cells"], entry["lost"], entry["lost_unit"]) == (8.0, 0.5, "W")
    assert entry["quantities"] == ["cells", "lost"] and "cells_unit" not in entry
    columns = eigenvalue_columns((static, wave))
    assert columns == (*EIGENVALUE_COLUMNS, "cells", "lost", "lost_unit")
    rows = eigenvalue_rows((static, wave))
    assert [row[len(EIGENVALUE_COLUMNS) :] for row in rows] == [["", "", ""], [8.0, 0.5, "W"]]
    assert _mode_lines([static, wave]) == [
        "box: natural frequencies (study main, step 1): 0 (static), 0.795775 Hz",
        "box: cells (study main, step 1): -, 8",
        "box: lost (study main, step 1): -, 0.5 W",
    ]
    found = scalar_results({"modes": [plain, entry]})
    assert found["mode.box.2.cells"] == (8.0, "") and found["mode.box.2.lost"] == (0.5, "W")
    assert "mode.box.1.cells" not in found
    taken = ModeSummary(*where, 1, 25.0, 1e-12, quantities=(ModeQuantity("frequency", "Hz", 1),))
    with pytest.raises(ValueError, match="already has a value named frequency"):
        _mode_entry(taken)


def test_damped_modes() -> None:
    import math

    from omphys.application.use_cases.run_model import (
        EIGENVALUE_COLUMNS,
        _mode_entry,
        eigenvalue_columns,
        eigenvalue_rows,
    )
    from omphys.interfaces.cli.main import _mode_lines

    def mode(number: int, root: complex, error: float | None = 1e-9) -> ModeSummary:
        size = abs(root) ** 2
        return ModeSummary(
            "damped", 1, "string", "u", "eigenfrequency", number, size, 1e-12,
            error=error, root=root,
            file=Path("m.xdmf"), imaginary_file=Path("m_imaginary.xdmf"),
        )  # fmt: skip

    slow, fast = mode(1, complex(-3, 4)), mode(2, complex(-20, 0))
    grows, doubtful = mode(3, complex(30, 0)), mode(4, complex(-40, 1), None)
    still = mode(5, complex(1e-12, 50))  # rounding is no growth
    modes = (slow, fast, grows, doubtful, still)
    assert [m.flag for m in modes] == ["", "overdamped", "unstable", "sensitive", ""]
    assert (slow.frequency, slow.damped_frequency, slow.damping_ratio) == pytest.approx(
        (5 / (2 * math.pi), 4 / (2 * math.pi), 0.6)
    )
    assert (fast.frequency, fast.damped_frequency, fast.damping_ratio) == (None, 0.0, 1.0)
    assert grows.damping_ratio == -1.0
    entry = _mode_entry(slow)
    assert (entry["eigenvalue_real"], entry["eigenvalue_imaginary"]) == (-3.0, 4.0)
    assert (entry["eigenvalue"], entry["imaginary_file"]) == (25.0, "m_imaginary.xdmf")
    columns = eigenvalue_columns(modes)
    assert columns[: len(EIGENVALUE_COLUMNS)] == EIGENVALUE_COLUMNS
    cells = dict(zip(columns, eigenvalue_rows(modes)[0], strict=True))
    assert (cells["damping_ratio"], cells["eigenvalue_real_1_s"]) == (0.6, -3.0)
    plain = ModeSummary("modes", 1, "string", "u", "eigenfrequency", 1, 25.0, 1e-12)
    assert eigenvalue_columns((plain,)) == EIGENVALUE_COLUMNS
    assert plain.damping_ratio is None and "damping_ratio" not in _mode_entry(plain)
    assert _mode_lines([slow, fast, grows]) == [
        "string: damped modes (study damped, step 1): 0.63662 Hz (damping ratio 0.6), "
        "no oscillation (-20 1/s, overdamped), no oscillation (30 1/s, unstable)"
    ]


def test_modes_with_rayleigh_damping() -> None:
    import math

    from omphys.application.use_cases.run_model import _mode_entry
    from omphys.infrastructure.fenicsx.eigen import rayleigh_root
    from omphys.interfaces.cli.main import _mode_lines

    def mode(number: int, square: float, mass: float, stiffness: float = 0.0) -> ModeSummary:
        root = rayleigh_root(square, mass, stiffness)
        return ModeSummary(
            "s", 1, "solid", "displacement", "eigenfrequency", number, square, 1e-12,
            zero=square == 0, root=root, proportional=True,
        )  # fmt: skip

    rigid, under, over = mode(1, 0.0, 6.0), mode(2, 25.0, 6.0), mode(3, 25.0, 1.0, 1.0)
    assert (rigid.root, rigid.flag, rigid.frequency, rigid.damping_ratio) == (0, "rigid", 0, None)
    assert under.root == pytest.approx(complex(-3, 4))
    assert (under.damping_ratio, under.flag) == (pytest.approx(0.6), "")
    assert over.root is not None and over.root**2 + 26 * over.root + 25 == pytest.approx(0)
    assert over.root.real == pytest.approx(-1)  # the slower; the other is -25
    assert (over.damping_ratio, over.flag) == (pytest.approx(2.6), "overdamped")
    assert under.frequency == over.frequency == pytest.approx(5 / (2 * math.pi))
    grows = mode(4, -4.0, 3.0)  # a stiffness that is not positive
    assert grows.root == pytest.approx(1) and grows.flag == "unstable"
    assert rayleigh_root(0.0, 0.0, 0.0) == 0 and rayleigh_root(9.0, 0.0, 0.0) == 3j
    entry = _mode_entry(under)
    assert "eigenvalue_error" not in entry and "imaginary_file" not in entry
    assert _mode_lines([rigid, under, over]) == [
        "solid: damped modes (study s, step 1): 0 (rigid), 0.63662 Hz (damping ratio 0.6), "
        "no oscillation (-1 1/s, overdamped)"
    ]


def test_modes_of_a_field_carried_by_a_flow() -> None:
    import math

    from omphys.application.use_cases.run_model import (
        EIGENVALUE_COLUMNS,
        _mode_entry,
        eigenvalue_columns,
        eigenvalue_rows,
    )
    from omphys.interfaces.cli.main import _mode_lines

    where = ("decay", 1, "heat", "temperature", "eigenvalue")
    still = ModeSummary(*where, 1, 0.5, 1e-12)
    real = ModeSummary(*where, 1, 1.0, 1e-12, imaginary=0.0, error=1e-9)
    first = ModeSummary(*where, 2, 2.0, 1e-12, imaginary=math.pi, error=1e-9)
    second = ModeSummary(*where, 3, 2.0, 1e-12, imaginary=-math.pi, error=1e-9)
    lost = ModeSummary(*where, 4, 3.0, 1e-12, imaginary=0.0, error=None)
    off = ModeSummary(*where, 5, 4.0, 1e-12, imaginary=1.0, error=0.1)
    modes = (real, first, second, lost, off)
    assert [m.flag for m in modes] == ["", "oscillating", "oscillating", *["sensitive"] * 2]
    entry = _mode_entry(second)
    assert (entry["eigenvalue_imaginary"], entry["eigenvalue_error"]) == (-math.pi, 1e-9)
    assert (entry["decay_rate"], entry["oscillation_frequency"]) == (2.0, 0.5)
    assert "eigenvalue_imaginary" not in _mode_entry(still)
    assert _mode_lines(modes) == [
        "heat: decay rates (study decay, step 1): 1, 2 (oscillates at 0.5 Hz), "
        "2 (oscillates at 0.5 Hz), 3 (sensitive), 4 (oscillates at 0.1592 Hz, sensitive) 1/s"
    ]
    columns = eigenvalue_columns((still,))
    assert tuple(columns) == tuple(EIGENVALUE_COLUMNS)  # as before, without a flow
    assert len(eigenvalue_rows((still,))[0]) == len(columns)
    columns = eigenvalue_columns((still, second))
    rows = [dict(zip(columns, row, strict=True)) for row in eigenvalue_rows((still, second))]
    new = ("eigenvalue_imaginary_1_s", "oscillation_frequency_Hz", "eigenvalue_error_1_s")
    assert tuple(columns)[-3:] == new
    assert [rows[0][name] for name in new] == ["", "", ""]
    assert [rows[1][name] for name in new] == [-math.pi, 0.5, 1e-9]


def test_modal_mass_in_the_manifest_and_the_table() -> None:
    from omphys.application.ports import ModalMass
    from omphys.application.use_cases.run_model import (
        EIGENVALUE_COLUMNS,
        MODAL_MASS_COLUMNS,
        _mode_entry,
        eigenvalue_rows,
    )

    where = ("modes", 1, "solid", "displacement", "eigenfrequency")
    plane = ModalMass(("x", "y"), (0.5, -3.0), (0.25, 9.0), (14.0, 14.5), 15.7, "kg/m")
    mode = ModeSummary(*where, 1, 4.0, 1e-12, modal_mass=plane)
    entry = _mode_entry(mode)
    assert [entry[k] for k in MODAL_MASS_COLUMNS if k in entry] == [
        0.5, -3.0, 0.25, 9.0, 14.0, 14.5, 15.7, "kg/m", "(kg/m)^0.5"
    ]  # fmt: skip
    [row] = eigenvalue_rows((mode,))
    assert len(row) == len(EIGENVALUE_COLUMNS)
    cells = dict(zip(EIGENVALUE_COLUMNS, row, strict=True))
    assert (cells["effective_mass_y"], cells["effective_mass_z"]) == (9.0, "")
    assert (cells["flag"], cells["total_mass"], cells["mass_unit"]) == ("", 15.7, "kg/m")
    assert ModalMass(("z",), (1.0,), (1.0,), (1.0,), 1.0, "kg").participation_unit == "kg^0.5"
    assert not any(
        k in _mode_entry(ModeSummary(*where, 1, 4.0, 1e-12)) for k in MODAL_MASS_COLUMNS
    )
    missing = ModeSummary(*where, 1, 4.0, 1e-12, modal_mass_note="turned")
    assert _mode_entry(missing)["modal_mass_note"] == "turned"
    assert "modal_mass_note" not in entry
    [row] = eigenvalue_rows((missing,))
    assert row[-len(MODAL_MASS_COLUMNS) :] == [""] * len(MODAL_MASS_COLUMNS)


def test_modal_mass_in_the_run_summary() -> None:
    from omphys.application.ports import ModalMass
    from omphys.interfaces.cli.main import _mode_lines

    where = ("modes", 1, "solid", "displacement", "eigenfrequency")

    def mode(number: int, x: float, y: float) -> ModeSummary:
        mass = ModalMass(("x", "y"), (x**0.5, y**0.5), (x, y), (24.0, 24.0), 25.0, "kg")
        return ModeSummary(*where, number, 4.0 * number, 1e-12, modal_mass=mass)

    assert _mode_lines((mode(1, 0.0, 15.0), mode(2, 5.0, 1e-20)))[1:] == [
        "solid: effective mass along x (study modes, step 1): 0.00, 20.00 % of 25 kg; "
        "together 20.00 %",
        "solid: effective mass along y (study modes, step 1): 60.00, 0.00 % of 25 kg; "
        "together 60.00 %",
    ]
    missing = ModeSummary(*where, 1, 4.0, 1e-12, modal_mass_note="turned")
    assert _mode_lines((missing,))[1:] == [
        "solid: effective mass (study modes, step 1): not available (see the note)"
    ]


class Table:
    def __init__(self) -> None:
        self.written: list[tuple[Path, list[str], list[list[Any]]]] = []

    def write(self, path: Path, header: Any, rows: Any) -> None:
        self.written.append((path, list(header), [list(r) for r in rows]))


class ModeSolver(Solver):
    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        where = ("main", 1, "heat", "temperature", "eigenvalue")
        modes = (ModeSummary(*where, 1, 0.0, 1e-13, zero=True), ModeSummary(*where, 2, 4.0, 1e-12))
        return SolveResult((output_dir / "main_heat.xdmf",), (), {"processes": 1}, modes=modes)


def test_eigenvalue_table_is_written_with_the_modes(model_file: Path, tmp_path: Path) -> None:
    from omphys.application.use_cases.run_model import EIGENVALUE_COLUMNS

    table, out = Table(), tmp_path / "out"
    report = run_model(
        model_file,
        out,
        reader=YamlDocumentReader(),
        catalog=EntryPointPhysicsCatalog(),
        materials=YamlMaterialLibrary(()),
        mesher=Mesher(),
        solver=ModeSolver(),
        manifest_writer=Writer(),
        core_version="9.9.9",
        clock=Clock(),
        table_writer=table,
    )
    assert report.ok
    [(path, header, rows)] = table.written
    assert path == out / "bar_eigenvalues.csv" and header == list(EIGENVALUE_COLUMNS)
    assert str(path) in report.manifest["files"]
    assert rows[1] == [
        "main", 1, "heat", "temperature", "eigenvalue", 2, 4.0, "1/s", "", 4.0, 0.25, "", 1e-12,
        "", *[""] * 12,
    ]  # fmt: skip
    assert rows[0][9:11] == [0.0, ""]  # a zero rate: no time constant
    assert [m["flag"] for m in report.manifest["modes"]] == ["", ""]
    _run(model_file, tmp_path / "plain")  # no modes, no table writer: nothing written


class Provenance:
    def __init__(self) -> None:
        self.calls: list[tuple[list[str], list[str]]] = []

    def describe(self, physics: Sequence[str], couplings: Sequence[str]) -> Mapping[str, Any]:
        self.calls.append((list(physics), list(couplings)))
        return {
            "core": {"distribution": "omphys", "version": "9.9.9", "commit": "c" * 40},
            "modules": [{"distribution": "omphys-heat", "version": "1.0.0"}],
        }


def test_manifest_records_the_provenance_of_core_and_modules(
    model_file: Path, tmp_path: Path
) -> None:
    source = Provenance()
    report = run_model(
        model_file,
        tmp_path,
        reader=YamlDocumentReader(),
        catalog=EntryPointPhysicsCatalog(),
        materials=YamlMaterialLibrary(()),
        mesher=Mesher(),
        solver=Solver(),
        manifest_writer=Writer(),
        core_version="9.9.9",
        clock=Clock(),
        provenance=source,
    )
    assert source.calls == [(["heat_transfer"], [])]
    provenance = report.manifest["provenance"]
    assert provenance["core"]["commit"] == "c" * 40
    assert provenance["modules"][0]["distribution"] == "omphys-heat"


def test_manifest_without_provenance_source_has_no_entry(model_file: Path, tmp_path: Path) -> None:
    assert "provenance" not in _run(model_file, tmp_path).manifest


def test_manifest_without_probes_has_no_probe_section(model_file: Path, tmp_path: Path) -> None:
    assert "probes" not in _run(model_file, tmp_path).manifest


def test_models_with_interfaces_are_meshed_and_solved(tmp_path: Path) -> None:
    path = tmp_path / "layered.yaml"
    path.write_text(LAYERED, encoding="utf-8")
    mesher, solver = Mesher(), Solver()
    report = _run(path, tmp_path / "out", mesher, solver)
    assert report.ok, report.problems
    assert len(mesher.calls) == len(solver.calls) == 1


class WarningSolver(Solver):
    """Reports a table left (extrapolated) and a validity range left."""

    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        result = super().solve(model, mesh, output_dir)
        where = ("main", 1, "heat", "steel", "thermal_conductivity", ("rod",), "temperature", "K")
        warnings = (
            RangeWarning(*where, "extrapolated", (300.0, 350.0), 273.15, 373.15),
            RangeWarning(*where, "outside_valid_for", (280.0, 600.0), 273.15, 373.15),
            RangeWarning(
                *("main", 1, "heat", "", "rate_constants", ("rod",), "temperature", "K"),
                *("extrapolated", (300.0, 350.0), 273.15, 373.15, "kinetics"),
            ),
        )
        return replace(result, warnings=warnings)


def test_manifest_records_the_tables_left(model_file: Path, tmp_path: Path) -> None:
    report = _run(model_file, tmp_path / "out", solver=WarningSolver())
    assert report.ok, [str(p) for p in report.problems]
    table, valid, coupled = report.manifest["warnings"]
    common = {
        "study": "main",
        "step": 1,
        "physics": "heat",
        "material": "steel",
        "property": "thermal_conductivity",
        "regions": ["rod"],
        "field": "temperature",
        "unit": "K",
        "range_of_field": [273.15, 373.15],
    }
    assert table == {**common, "kind": "extrapolated", "range_of_table": [300.0, 350.0]}
    assert valid == {**common, "kind": "outside_valid_for", "valid_for": [280.0, 600.0]}
    # A table of a coupling: the same entry, with the coupling in place of the material.
    del common["material"]
    common |= {"coupling": "kinetics", "property": "rate_constants"}
    assert coupled == {**common, "kind": "extrapolated", "range_of_table": [300.0, 350.0]}


def test_manifest_records_a_property_below_its_least_value(
    model_file: Path, tmp_path: Path
) -> None:
    what = ("conductivity", ("rod",), "W/(m*K)", 0.0, -1.5, (("x", 0.0), ("y", 2.0)))

    class Below(Solver):
        def solve(
            self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path
        ) -> SolveResult:
            warnings = (
                PropertyWarning("main", 1, "heat", "steel", *what),
                PropertyWarning("main", 1, "heat", "", *what, 5.0, 2.0, "diffusion"),
                PropertyWarning("main", 1, "heat", "", *what, condition="radiation", above=True),
            )
            return replace(super().solve(model, mesh, output_dir), warnings=warnings)

    steady, timed, above = _run(model_file, tmp_path / "out", solver=Below()).manifest["warnings"]
    common = {
        "study": "main",
        "step": 1,
        "physics": "heat",
        "property": "conductivity",
        "regions": ["rod"],
        "unit": "W/(m*K)",
        "kind": "below_minimum",
        "least_allowed": 0.0,
        "lowest": -1.5,
        "at_m": {"x": 0.0, "y": 2.0},
    }
    assert steady == {**common, "material": "steel"}
    assert timed == {**common, "source": "diffusion", "time_s": 5.0, "since_s": 2.0}
    for key in ("regions", "kind", "least_allowed", "lowest"):
        del common[key]
    limit = {"kind": "above_maximum", "greatest_allowed": 0.0, "highest": -1.5}
    assert above == {**common, **limit, "condition": "radiation", "boundaries": ["rod"]}


def test_manifest_without_warnings_has_no_warning_section(
    model_file: Path, tmp_path: Path
) -> None:
    assert "warnings" not in _run(model_file, tmp_path).manifest


def test_a_configurable_physics_records_its_equation_in_the_manifest() -> None:
    from omphys.application.use_cases.run_model import _physics_entry
    from omphys.domain.physics import FieldVariable, PhysicsInterface, PhysicsSetup
    from omphys.domain.shared import Identifier

    class Recorded:
        def record(self, setup: PhysicsSetup) -> dict[str, object]:
            return {"form": "toy", "label": str(setup.label)}

    interface = PhysicsInterface(Identifier("toy"), (FieldVariable(Identifier("u"), "K"),))
    setup = PhysicsSetup(Identifier("p"), interface, specification=Recorded())
    assert _physics_entry(setup) == {
        "type": "toy",
        "discretization": {"degree": 1},
        "equation": {"form": "toy", "label": "p"},
    }
    plain = PhysicsSetup(Identifier("p"), interface, specification={"opaque": 1})
    assert "equation" not in _physics_entry(plain)


def test_the_manifest_has_the_mesh_the_solver_refined(model_file: Path, tmp_path: Path) -> None:
    """ADR 0062: the results are on the last mesh, not on the one the mesher built."""

    class RefiningSolver(Solver):
        def solve(
            self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path
        ) -> SolveResult:
            result = super().solve(model, mesh, output_dir)
            return replace(result, mesh=replace(mesh, cells=4321, vertices=1234))

    report = _run(model_file, tmp_path, solver=RefiningSolver())
    assert report.ok, report.problems
    assert report.manifest["mesh"] == {"cells": 4321, "vertices": 1234}
    assert report.mesh is not None and report.mesh.cells == 4321


def test_the_manifest_keeps_the_model_as_it_was_run(model_file: Path, tmp_path: Path) -> None:
    text = MODEL + "\nviews:\n  Hot: {type: picture, field: temperature}\n"
    model_file.write_text(text, encoding="utf-8")
    model = _run(model_file, tmp_path / "a").manifest["model"]
    assert model["content"]["name"] == "bar" and "views" not in model["content"]
    assert model["content"] == json.loads(json.dumps(model["content"]))
    assert model_fingerprint(model["content"]) == model["sha256"]
