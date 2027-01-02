"""The sweep_model use case with a fake mesher and solver (ADR 0031)."""

from __future__ import annotations

import csv
import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from omphys.application.ports.eigen import ModalMass
from omphys.application.ports.simulation import (
    FieldSummary,
    MeshedGeometry,
    ModeSummary,
    ProbeSummary,
    SimulationError,
    SolveResult,
)
from omphys.application.ports.sweep import GeometryInputs, PointOutcome, PointTask
from omphys.application.use_cases.input_files import file_changes
from omphys.application.use_cases.run_model import run_model
from omphys.application.use_cases.sweep_model import (
    SUMMARY_CSV,
    SUMMARY_JSON,
    SerialPointRunner,
    SweepReport,
    scalar_results,
    sweep_model,
)
from omphys.domain.model import SimulationModel
from omphys.domain.shared import Quantity
from omphys.infrastructure.io.geometry_files import HashedGeometryFiles
from omphys.infrastructure.io.manifest import (
    CsvTableWriter,
    JsonManifestReader,
    JsonManifestWriter,
)
from omphys.infrastructure.io.yaml_reader import YamlDocumentReader
from omphys.infrastructure.material_db.yaml_library import YamlMaterialLibrary
from omphys.infrastructure.plugins.physics_catalog import EntryPointPhysicsCatalog

MODEL = """\
schema_version: 2
name: bar
parameters:
  k: 16 W/(m*K)
  L: 1 m
sweep:
  parameters:
    k: [10 W/(m*K), 20 W/(m*K)]
    L: [1 m, 2 m]
  results: [{results}]
geometry:
  space: 1d
  regions: [rod]
  boundaries: [left, right]
  source: {{primitive: interval, size: [$L], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: $(L/10)}}
materials:
  steel: {{regions: rod, properties: {{thermal_conductivity: $k}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [left], temperature: 100 degC}}
      - {{type: temperature, boundaries: [right], temperature: 0 degC}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  end: {{point: [$L]}}
"""


class LengthSolver:
    """Meshes and 'solves' by reporting the bar's length (from the source) on the probe."""

    def __init__(self, fail_above: float | None = None) -> None:
        self.fail_above = fail_above
        self.length = 0.0
        self.solves = 0

    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        assert source is not None
        self.length = Quantity.parse(source["size"][0]).si_value
        if self.fail_above is not None and self.length > self.fail_above:
            raise SimulationError("too long")
        return MeshedGeometry("handle", {"rod": 1}, {"left": 1, "right": 2}, 10, 11)

    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        self.solves += 1
        probe = ProbeSummary(
            "main", 1, "heat", "temperature", "end", "point", "K", self.length, self.length, 1
        )
        field = FieldSummary("heat", "temperature", "K", 273.15, 373.15)
        return SolveResult((), (field,), {}, probes=(probe,))


EVENTS: list[tuple[str, Mapping[str, Any]]] = []
"""Progress events of the last sweep."""


class Recorder:
    def emit(self, event: str, data: Mapping[str, Any]) -> None:
        EVENTS.append((event, data))


class Packages:
    """The packages installed: versions and, from a checkout, the commit."""

    def __init__(self, heat: str = "1.0.0", **commit: Any) -> None:
        self.heat = heat
        self.commit = commit

    def describe(
        self, physics: Sequence[str], couplings: Sequence[str], cosimulation: Sequence[str] = ()
    ) -> Mapping[str, Any]:
        assert list(physics) == ["heat_transfer"]
        heat = {"distribution": "omphys-heat", "version": self.heat, **self.commit}
        return {"core": {"distribution": "omphys", "version": "?"}, "modules": [heat]}


def _sweep(
    path: Path,
    out: Path,
    engine: LengthSolver,
    *,
    restart: bool = False,
    version: str = "0.0.0",
    packages: Packages | None = None,
) -> tuple[SweepReport, list[PointOutcome]]:
    reader = YamlDocumentReader()
    catalog = EntryPointPhysicsCatalog()
    materials = YamlMaterialLibrary([path.parent / "materials"])
    EVENTS.clear()
    seen: list[PointOutcome] = []

    def solve(task: PointTask) -> PointOutcome:
        report = run_model(
            path,
            task.folder,
            reader=reader,
            catalog=catalog,
            materials=materials,
            mesher=engine,
            solver=engine,
            manifest_writer=JsonManifestWriter(),
            core_version=version,
            overrides=task.point.overrides,
            provenance=packages,
        )
        if report.ok:
            return PointOutcome(task, report.manifest)
        return PointOutcome(task, None, tuple(str(p) for p in report.problems))

    report = sweep_model(
        path,
        out,
        reader=reader,
        catalog=catalog,
        materials=materials,
        runner=SerialPointRunner(solve),
        manifests=JsonManifestReader(),
        geometry_files=HashedGeometryFiles(),
        manifest_writer=JsonManifestWriter(),
        table_writer=CsvTableWriter(),
        core_version=version,
        restart=restart,
        provenance=packages,
        on_point=seen.append,
        progress=Recorder(),
    )
    return report, seen


@pytest.fixture
def model(tmp_path: Path) -> Path:
    path = tmp_path / "bar.yaml"
    path.write_text(MODEL.format(results='"probe.*", "boundary.*"'), encoding="utf-8")
    return path


def test_every_point_is_solved_and_tabulated(model: Path, tmp_path: Path) -> None:
    engine = LengthSolver()
    out = tmp_path / "out"
    report, seen = _sweep(model, out, engine)
    assert report.ok, report.problems
    assert engine.solves == 4
    assert [o.task.folder.name for o in seen] == [f"point_00{i}" for i in range(4)]
    manifest = json.loads((out / "point_003" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["parameters"]["k"] == {"value": 20.0, "unit": "W/(m*K)"}
    assert manifest["parameters"]["L"] == {"value": 2.0, "unit": "m"}
    assert manifest["model"]["source_sha256"] == report.summary["model"]["source_sha256"]
    summary = json.loads((out / SUMMARY_JSON).read_text(encoding="utf-8"))
    assert summary["sweep"] == {
        "combine": "product",
        "size": 4,
        "parameters": {
            "k": {"unit": "W/(m*K)", "values": [10.0, 20.0]},
            "L": {"unit": "m", "values": [1.0, 2.0]},
        },
        "results": ["probe.*", "boundary.*"],
    }
    assert summary["counts"] == {"done": 4, "skipped": 0, "failed": 0}
    assert summary["columns"] == {"probe.end.heat.temperature": "K"}
    assert summary["unmatched_results"] == ["boundary.*"]
    assert report.unmatched == ("boundary.*",)
    point = summary["points"][1]
    assert point["parameters"]["L"]["value"] == 2.0
    assert point["results"] == {"probe.end.heat.temperature": {"value": 2.0, "unit": "K"}}
    with (out / SUMMARY_CSV).open(encoding="utf-8") as stream:
        rows = list(csv.reader(stream))
    assert rows[0] == [
        "point",
        "folder",
        "status",
        "k [W/(m*K)]",
        "L [m]",
        "probe.end.heat.temperature [K]",
    ]
    assert rows[2] == ["1", "point_001", "done", "10.0", "2.0", "2.0"]


def test_finished_points_are_skipped(model: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    _sweep(model, out, LengthSolver())
    engine = LengthSolver()
    report, _ = _sweep(model, out, engine)
    assert report.ok
    assert engine.solves == 0
    assert [p.status for p in report.points] == ["skipped"] * 4
    assert report.summary["points"][3]["results"]["probe.end.heat.temperature"]["value"] == 2.0
    report, _ = _sweep(model, out, engine, restart=True)
    assert engine.solves == 4
    assert [p.status for p in report.points] == ["done"] * 4


def test_a_changed_data_file_of_a_coupling_solves_the_point_again() -> None:
    def changes(old: str | None, new: str) -> list[str]:
        coupling = SimpleNamespace(label="kinetics", data=SimpleNamespace(sha256=new))
        entry = {"coupling_data": {"kinetics": {"file": "data.yml", "sha256": old}}}
        model: Any = SimpleNamespace(couplings=(coupling, SimpleNamespace(label="b", data=None)))
        return file_changes(entry if old else {}, GeometryInputs(), {}, model)

    assert changes("old", "old") == []
    assert changes("old", "new") == ["the data file of coupling kinetics has changed"]
    assert changes(None, "new") == [
        "the earlier run did not record the content of the data file of coupling kinetics"
    ]


def test_new_values_solve_only_the_new_points(model: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    _sweep(model, out, LengthSolver())
    model.write_text(
        model.read_text(encoding="utf-8").replace(
            "k: [10 W/(m*K), 20 W/(m*K)]", "k: [10 W/(m*K), 20 W/(m*K), 30 W/(m*K)]"
        ),
        encoding="utf-8",
    )
    engine = LengthSolver()
    report, _ = _sweep(model, out, engine)
    assert engine.solves == 2
    assert [p.status for p in report.points] == ["skipped"] * 4 + ["done"] * 2


def test_a_changed_model_solves_every_point_again(model: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    _sweep(model, out, LengthSolver())
    model.write_text(
        model.read_text(encoding="utf-8").replace("100 degC", "90 degC"), encoding="utf-8"
    )
    engine = LengthSolver()
    _sweep(model, out, engine)
    assert engine.solves == 4


class FileSolver(LengthSolver):
    """Records the files of the geometry in the manifest as the meshers do."""

    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        assert source is not None
        [name] = (source[key] for key in ("cad", "freecad", "mesh") if key in source)
        names = name if isinstance(name, list) else [name]
        files = [self._entry(base_dir / n) for n in names]
        report: dict[str, Any] = {**files[0]} if len(files) == 1 else {"files": files}
        data = sorted((base_dir / names[0]).parent.glob("*.h5"))
        if data and names[0].endswith(".xdmf"):
            report["data_files"] = [self._entry(path.resolve()) for path in data]
        self.length = 1.0
        return MeshedGeometry("handle", {"rod": 1}, {"left": 1, "right": 2}, 10, 11, report)

    @staticmethod
    def _entry(path: Path) -> dict[str, Any]:
        return {"file": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def _with_source(model: Path, source: str) -> Path:
    text = model.read_text(encoding="utf-8")
    old = "{primitive: interval, size: [$L], sides: {left: xmin, right: xmax}}"
    assert old in text
    model.write_text(text.replace(old, source), encoding="utf-8")
    return model


def _swept(model: Path, out: Path, **installed: Any) -> tuple[int, list[str]]:
    """Sweep once more; return how many points were solved and the notes."""
    engine = FileSolver()
    report, _ = _sweep(model, out, engine, **installed)
    assert report.ok, report.problems
    warned = [str(d["message"]) for e, d in EVENTS if e == "warning"]
    notes = list(report.summary.get("notes", ()))
    assert warned == notes
    return engine.solves, notes


@pytest.mark.parametrize(
    ("source", "files"),
    [
        ("{cad: part.step}", ["part.step"]),
        ("{cad: [a.stl, sub/b.stl], unit: mm}", ["a.stl", "sub/b.stl"]),
        ("{freecad: part.FCStd, cells: {length: $L}}", ["part.FCStd"]),
        ("{mesh: part.msh}", ["part.msh"]),
    ],
)
def test_a_changed_geometry_file_solves_the_points_again(
    model: Path, tmp_path: Path, source: str, files: list[str]
) -> None:
    for name in files:
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_bytes(b"old")
    out = tmp_path / "out"
    _with_source(model, source)
    assert _swept(model, out) == (4, [])
    assert _swept(model, out) == (0, [])
    (tmp_path / files[-1]).write_bytes(b"new")
    note = f"point(s) 0, 1, 2, 3 solved again: the geometry file {files[-1]} has changed"
    assert _swept(model, out) == (4, [note])
    assert _swept(model, out) == (0, [])


XDMF = """<Xdmf Version="3.0"><Domain><Grid><Geometry>
<DataItem Format="HDF">part.h5:/geometry</DataItem></Geometry>
<Topology><DataItem Format="XML">0 1</DataItem></Topology>
</Grid></Domain></Xdmf>"""


def test_a_changed_data_file_of_an_xdmf_mesh_solves_the_points_again(
    model: Path, tmp_path: Path
) -> None:
    (tmp_path / "part.xdmf").write_text(XDMF, encoding="utf-8")
    (tmp_path / "part.h5").write_bytes(b"old")
    out = tmp_path / "out"
    _with_source(model, "{mesh: part.xdmf, unit: m}")
    assert _swept(model, out)[0] == 4
    assert _swept(model, out) == (0, [])
    (tmp_path / "part.h5").write_bytes(b"new")
    solved, [note] = _swept(model, out)
    assert solved == 4
    assert note.endswith("solved again: the data file part.h5 of the mesh has changed")
    # results of a run that did not record it
    path = out / "point_002" / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    del manifest["geometry"]["data_files"]
    path.write_text(json.dumps(manifest), encoding="utf-8")
    assert _swept(model, out) == (
        1,
        [
            "point(s) 2 solved again: the earlier run did not record the content of "
            "the data file part.h5 of the mesh"
        ],
    )


def test_a_manifest_without_the_hash_is_solved_again(model: Path, tmp_path: Path) -> None:
    (tmp_path / "part.step").write_bytes(b"old")
    out = tmp_path / "out"
    _with_source(model, "{cad: part.step}")
    _swept(model, out)
    path = out / "point_001" / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    del manifest["geometry"]
    path.write_text(json.dumps(manifest), encoding="utf-8")
    assert _swept(model, out) == (
        1,
        [
            "point(s) 1 solved again: the earlier run did not record the content of "
            "the geometry file part.step"
        ],
    )


def test_results_moved_with_the_model_still_hold(model: Path, tmp_path: Path) -> None:
    for name in ("part.xdmf", "part.h5"):
        (tmp_path / name).write_text(XDMF, encoding="utf-8")
    _with_source(model, "{mesh: part.xdmf, unit: m}")
    _swept(model, tmp_path / "out")
    moved = tmp_path / "moved"
    moved.mkdir()
    for name in ("bar.yaml", "part.xdmf", "part.h5", "out"):
        (tmp_path / name).rename(moved / name)
    assert _swept(moved / "bar.yaml", moved / "out") == (0, [])


def test_a_geometry_file_is_read_once_for_all_the_points(
    model: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "part.step").write_bytes(b"big")
    _with_source(model, "{cad: part.step}")
    _swept(model, tmp_path / "out")
    read: list[Path] = []
    opened = Path.open

    def spy(self: Path, *args: Any, **kw: Any) -> Any:
        if self.suffix == ".step":
            read.append(self)
        return opened(self, *args, **kw)

    monkeypatch.setattr(Path, "open", spy)
    assert _swept(model, tmp_path / "out")[0] == 0
    assert len(read) == 1


STEEL = """\
schema_version: 1
id: metals/steel
name: Steel
properties:
  thermal_conductivity:
    value: {k} W/(m*K)
    reference: book
    valid_for: {{temperature: [250 K, 400 K]}}
references: {{book: {{citation: A book.}}}}
"""


def test_a_changed_library_material_solves_the_points_again(model: Path, tmp_path: Path) -> None:
    (tmp_path / "part.step").write_bytes(b"part")
    _with_source(model, "{cad: part.step}")
    text = model.read_text(encoding="utf-8")
    inline = "{regions: rod, properties: {thermal_conductivity: $k}}"
    assert inline in text
    model.write_text(text.replace(inline, "{regions: rod, library: metals/steel}"), "utf-8")
    steel = tmp_path / "materials" / "metals" / "steel.yaml"
    steel.parent.mkdir(parents=True)
    steel.write_text(STEEL.format(k=16), encoding="utf-8")
    out = tmp_path / "out"
    assert _swept(model, out) == (4, [])
    assert _swept(model, out) == (0, [])
    steel.write_text(STEEL.format(k=17), encoding="utf-8")
    solved, [note] = _swept(model, out)
    assert solved == 4
    assert note.endswith("solved again: the library material metals/steel has changed")
    # results of a version that recorded the file without its hash
    path = out / "point_003" / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    del manifest["library_materials"]["steel"]["sha256"]
    path.write_text(json.dumps(manifest), encoding="utf-8")
    solved, [note] = _swept(model, out)
    assert solved == 1
    assert note.endswith("did not record the content of the library material metals/steel")


RESTART = " (--restart solves them again)"


def _part(model: Path, tmp_path: Path) -> Path:
    (tmp_path / "part.step").write_bytes(b"part")
    _with_source(model, "{cad: part.step}")
    return tmp_path / "out"


def test_points_kept_from_another_version_are_said(model: Path, tmp_path: Path) -> None:
    out = _part(model, tmp_path)
    old, new = Packages("1.1.0"), Packages("1.2.0")
    assert _swept(model, out, version="1.1.0", packages=old) == (4, [])
    assert _swept(model, out, version="1.1.0", packages=old) == (0, [])
    where = "point(s) 0, 1, 2, 3 kept from "
    assert _swept(model, out, version="1.2.0", packages=old) == (
        0,
        [f"{where}omphys 1.1.0; this is omphys 1.2.0{RESTART}"],
    )
    assert _swept(model, out, version="1.1.0", packages=new) == (
        0,
        [f"{where}omphys-heat 1.1.0; this is omphys-heat 1.2.0{RESTART}"],
    )
    assert _swept(model, out, version="1.2.0", packages=new) == (
        0,
        [
            f"{where}omphys 1.1.0, omphys-heat 1.1.0; "
            f"this is omphys 1.2.0, omphys-heat 1.2.0{RESTART}"
        ],
    )
    # only the points still of the other version
    (out / "point_002" / "manifest.json").unlink()
    assert _swept(model, out, version="1.2.0", packages=old)[0] == 1
    assert _swept(model, out, version="1.2.0", packages=old) == (
        0,
        [f"point(s) 0, 1, 3 kept from omphys 1.1.0; this is omphys 1.2.0{RESTART}"],
    )
    _sweep(model, out, FileSolver(), restart=True, version="1.2.0", packages=new)
    assert not [e for e, _ in EVENTS if e == "warning"]
    assert _swept(model, out, version="1.2.0", packages=new) == (0, [])


def test_points_kept_from_another_commit_are_said(model: Path, tmp_path: Path) -> None:
    out = _part(model, tmp_path)
    first = Packages(commit="a" * 40, dirty=False)
    assert _swept(model, out, packages=first) == (4, [])
    assert _swept(model, out, packages=first) == (0, [])
    _, [note] = _swept(model, out, packages=Packages(commit="b" * 40, dirty=True))
    assert note == (
        "point(s) 0, 1, 2, 3 kept from omphys-heat 1.0.0 (commit aaaaaaaaaaaa); "
        f"this is omphys-heat 1.0.0 (commit bbbbbbbbbbbb, dirty){RESTART}"
    )


def test_a_manifest_that_does_not_tell_the_versions(model: Path, tmp_path: Path) -> None:
    out = _part(model, tmp_path)
    now = Packages()
    assert _swept(model, out) == (4, [])  # no provenance: the core's version is compared
    assert _swept(model, out, packages=now) == (0, [])
    path = out / "point_001" / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["provenance"] = {"modules": []}
    path.write_text(json.dumps(manifest), encoding="utf-8")
    assert _swept(model, out, packages=now) == (
        0,
        [
            "point(s) 1 kept from omphys-heat (version not recorded); "
            f"this is omphys-heat 1.0.0{RESTART}"
        ],
    )
    del manifest["omphys_version"], manifest["provenance"]
    path.write_text(json.dumps(manifest), encoding="utf-8")
    assert _swept(model, out, packages=now) == (
        0,
        [f"point(s) 1 kept from omphys (version not recorded); this is omphys 0.0.0{RESTART}"],
    )


def test_failed_points_are_listed(model: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    report, _ = _sweep(model, out, LengthSolver(fail_above=1.5))
    assert not report.ok
    assert [p.status for p in report.points] == ["done", "failed", "done", "failed"]
    assert "meshing: too long" in report.points[1].problems[0]
    summary = report.summary
    assert summary["counts"] == {"done": 2, "skipped": 0, "failed": 2}
    assert summary["points"][1]["problems"]
    with (out / SUMMARY_CSV).open(encoding="utf-8") as stream:
        rows = list(csv.reader(stream))
    assert rows[2][-1] == ""
    # A failed point is solved again next time; finished ones are not.
    engine = LengthSolver()
    _sweep(model, out, engine)
    assert engine.solves == 2


def test_every_result_without_patterns(tmp_path: Path) -> None:
    path = tmp_path / "bar.yaml"
    path.write_text(MODEL.format(results="").replace("  results: []\n", ""), encoding="utf-8")
    report, _ = _sweep(path, tmp_path / "out", LengthSolver())
    assert list(report.summary["columns"]) == [
        "probe.end.heat.temperature",
        "field.heat.temperature.min",
        "field.heat.temperature.max",
        "mesh.cells",
        "mesh.vertices",
    ]


class MasslessSolver(LengthSolver):
    """One natural mode, with no effective masses on the longer bars."""

    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        where = ("main", 1, "bar", "displacement", "eigenfrequency")
        mass = ModalMass(("x",), (3.0,), (9.0,), (9.5,), 10.0, "kg")
        if self.length > 1.5:
            mode = ModeSummary(*where, 1, 4.0, 1e-12, modal_mass_note="turned")
        else:
            mode = ModeSummary(*where, 1, 4.0, 1e-12, modal_mass=mass)
        return SolveResult((), (), {}, modes=(mode,))


def test_masses_not_available_are_empty_and_noted(tmp_path: Path) -> None:
    path = tmp_path / "bar.yaml"
    path.write_text(MODEL.format(results='"mode.*.effective_mass_*"'), encoding="utf-8")
    report, _ = _sweep(path, tmp_path / "out", MasslessSolver())
    assert report.ok, report.problems
    assert report.summary["columns"] == {"mode.bar.1.effective_mass_x": "kg"}
    assert report.summary["notes"] == [
        "effective masses of bar not available at point(s) 1, 3: turned"
    ]
    with (tmp_path / "out" / SUMMARY_CSV).open(encoding="utf-8") as stream:
        rows = list(csv.reader(stream))
    assert [row[-1] for row in rows[1:]] == ["9.0", "", "9.0", ""]
    # nobody asked for the masses: nothing to say
    path.write_text(MODEL.format(results='"mode.*.frequency"'), encoding="utf-8")
    report, _ = _sweep(path, tmp_path / "other", MasslessSolver())
    assert "notes" not in report.summary


def test_results_of_several_steps_say_which_step() -> None:
    def mode(step: int, **values: Any) -> dict[str, Any]:
        return {"study": "s", "step": step, "physics": "bar", "mode": 1, **values}

    def ranges(step: int, name: str, low: float) -> dict[str, Any]:
        place = {"study": "s", "step": step, "physics": "bar"}
        return {**place, "name": name, "unit": "m", "min": low, "max": 9.0}

    free = mode(2, frequency=40.0, effective_mass_x=3.0, mass_unit="kg")
    # one step gives modes: the name as before, whatever the other steps are
    assert scalar_results({"fields": [ranges(1, "u", 0.0)], "modes": [free]}) == {
        "field.bar.u.min": (0.0, "m"),
        "field.bar.u.max": (9.0, "m"),
        "mode.bar.1.frequency": (40.0, "Hz"),
        "mode.bar.1.effective_mass_x": (3.0, "kg"),
    }
    loaded = mode(3, frequency=30.0, effective_mass_x=2.0, mass_unit="kg")
    fields = [ranges(1, "u", 0.0), ranges(4, "u", 1.0), ranges(4, "v", 2.0)]
    modes = [free, loaded, mode(4, load_factor=5.0)]
    assert scalar_results({"fields": fields, "modes": modes}) == {
        "field.bar.u.min@s.1": (0.0, "m"),
        "field.bar.u.max@s.1": (9.0, "m"),
        "field.bar.u.min@s.4": (1.0, "m"),
        "field.bar.u.max@s.4": (9.0, "m"),
        "field.bar.v.min": (2.0, "m"),
        "field.bar.v.max": (9.0, "m"),
        "mode.bar.1.frequency@s.2": (40.0, "Hz"),
        "mode.bar.1.effective_mass_x@s.2": (3.0, "kg"),
        "mode.bar.1.frequency@s.3": (30.0, "Hz"),
        "mode.bar.1.effective_mass_x@s.3": (2.0, "kg"),
        "mode.bar.1.load_factor@s.4": (5.0, ""),
    }


class TwoStepSolver(LengthSolver):
    """A natural mode, without masses, and a load factor that only the shorter bars have."""

    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        place = ("bar", "displacement")
        natural = ModeSummary(
            "main", 1, *place, "eigenfrequency", 1, 4.0, 1e-12, modal_mass_note="turned"
        )
        buckling = ModeSummary("main", 2, *place, "buckling", 1, 5.0, 1e-12)
        return SolveResult((), (), {}, modes=(natural, buckling)[: 1 if self.length > 1.5 else 2])


def test_region_quantities_are_results_too() -> None:
    def entry(step: int, region: str | None, value: float) -> dict[str, Any]:
        where = {"study": "main", "step": step, "physics": "it", "region": region}
        return {**where, "name": "energy", "unit": "J", "value": value}

    one = [entry(1, "air", 1.0), entry(1, None, 3.0)]
    assert scalar_results({"region_quantities": one}) == {
        "region.it.energy.air": (1.0, "J"),
        "total.it.energy": (3.0, "J"),
    }
    assert scalar_results({"region_quantities": [entry(1, None, 1.0), entry(2, None, 2.0)]}) == {
        "total.it.energy@main.1": (1.0, "J"),
        "total.it.energy@main.2": (2.0, "J"),
    }


def test_a_pattern_without_the_step_names_the_results_it_leaves_out(tmp_path: Path) -> None:
    path = tmp_path / "bar.yaml"
    path.write_text(
        MODEL.format(results='"mode.*.load_factor", "mode.*.effective_mass_x"'), encoding="utf-8"
    )
    report, _ = _sweep(path, tmp_path / "out", TwoStepSolver())
    assert report.unmatched == ("mode.*.load_factor", "mode.*.effective_mass_x")
    assert report.summary["notes"] == [
        "results pattern 'mode.*.load_factor' leaves out results that several steps give: name "
        "the step, or end it with '@*' for all of them (mode.bar.1.load_factor@main.2)",
        "effective masses of bar@main.1 not available at point(s) 0, 1, 2, 3: turned",
    ]


def test_the_names_are_the_same_at_every_point(tmp_path: Path) -> None:
    path = tmp_path / "bar.yaml"
    path.write_text(MODEL.format(results='"mode.*"'), encoding="utf-8")
    report, _ = _sweep(path, tmp_path / "out", TwoStepSolver())
    # the longer bars have modes in one step only, and still name it
    assert list(report.summary["columns"]) == [
        "mode.bar.1.frequency@main.1",
        "mode.bar.1.load_factor@main.2",
    ]
    counts = [len(p["results"]) for p in report.summary["points"]]
    assert counts == [2, 1, 2, 1]


def test_a_model_without_sweep_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "bar.yaml"
    text = MODEL.split("sweep:")[0] + "geometry:" + MODEL.split("geometry:")[1]
    path.write_text(text.format(), encoding="utf-8")
    report, _ = _sweep(path, tmp_path / "out", LengthSolver())
    assert not report.ok
    assert "no sweep block" in report.problems[0].message


def test_points_are_validated_before_any_is_solved(tmp_path: Path) -> None:
    path = tmp_path / "bar.yaml"
    text = MODEL.format(results="").replace("L: [1 m, 2 m]", "L: [1 m, -2 m]")
    text = text.replace("max_size: $(L/10)", "max_size: $(L/10), min_size: 1 cm")
    path.write_text(text, encoding="utf-8")
    engine = LengthSolver()
    report, _ = _sweep(path, tmp_path / "out", engine)
    assert engine.solves == 0
    assert report.problems
    assert report.problems[0].message.startswith("point 1 (k = 10 W/(m*K), L = -2 m): ")


def test_a_result_that_is_not_finite_is_left_out_as_when_it_is_read_back() -> None:
    def manifest(high: float | None) -> dict[str, Any]:
        field = {"physics": "heat", "name": "temperature", "unit": "K", "min": 300.0, "max": high}
        return {"fields": [field]}

    expected = {"field.heat.temperature.min": (300.0, "K")}
    for high in (math.inf, math.nan, None):  # null in the file
        assert scalar_results(manifest(high)) == expected


def test_scalar_results_names() -> None:
    manifest = {
        "probes": [
            {
                "study": "s",
                "step": 1,
                "physics": "solid",
                "field": "displacement",
                "probe": "tip",
                "kind": "point",
                "unit": "m",
                "components": ["x", "y"],
                "value": [0.1, -0.2],
            },
            {
                "study": "s",
                "step": 2,
                "physics": "heat",
                "field": "temperature",
                "probe": "across",
                "kind": "line",
                "unit": "K",
                "min": 300.0,
                "max": 400.0,
            },
        ],
        "boundary_quantities": [
            {
                "study": "s",
                "step": 2,
                "physics": "heat",
                "name": "heat_flow",
                "boundary": "top",
                "unit": "W",
                "value": 5.0,
            },
            {
                "study": "s",
                "step": 2,
                "physics": "heat",
                "name": "level",
                "boundary": None,
                "unit": "K",
                "value": 310.0,
            },
        ],
        "modes": [
            {
                "physics": "solid",
                "mode": 1,
                "frequency": 40.8,
                "effective_mass_x": 0.0,
                "effective_mass_y": 9.5,
                "mass_unit": "kg/m",
            },
            {"physics": "solid", "mode": 2, "frequency": 50.0, "modal_mass_note": "turned"},
            {"physics": "heat", "mode": 1, "decay_rate": 0.5, "oscillation_frequency": 0.2},
        ],
        "mesh": {"cells": 8, "vertices": 9},
    }
    assert scalar_results(manifest) == {
        "probe.tip.solid.displacement.x@s.1": (0.1, "m"),
        "probe.tip.solid.displacement.y@s.1": (-0.2, "m"),
        "probe.across.heat.temperature.min@s.2": (300.0, "K"),
        "probe.across.heat.temperature.max@s.2": (400.0, "K"),
        "boundary.heat.heat_flow.top@s.2": (5.0, "W"),
        "total.heat.level@s.2": (310.0, "K"),
        "mode.solid.1.frequency": (40.8, "Hz"),
        "mode.solid.1.effective_mass_x": (0.0, "kg/m"),
        "mode.solid.1.effective_mass_y": (9.5, "kg/m"),
        "mode.solid.2.frequency": (50.0, "Hz"),
        "mode.heat.1.decay_rate": (0.5, "1/s"),
        "mode.heat.1.oscillation_frequency": (0.2, "Hz"),
        "mesh.cells": (8.0, ""),
        "mesh.vertices": (9.0, ""),
    }
