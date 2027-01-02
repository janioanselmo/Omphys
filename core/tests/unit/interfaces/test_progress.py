"""``omphys run|sweep --progress jsonl`` with a fake engine (ADR 0036 §5, M0 PR 4)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from omphys.application.ports.progress import (
    EVENT_NAMES,
    EVENTS,
    PROGRESS_VERSION,
    progress_schema,
)
from omphys.application.ports.simulation import (
    FieldSummary,
    MeshedGeometry,
    RangeWarning,
    SimulationError,
    SolveResult,
)
from omphys.domain.model import SimulationModel
from omphys.infrastructure.fenicsx import progress as events
from omphys.interfaces import api
from omphys.interfaces.cli.main import app

runner = CliRunner()
SCHEMA_FILE = Path(__file__).resolve().parents[4] / "docs" / "reference" / "progress.schema.json"
REGENERATE = "uv run omphys schema --progress -o docs/reference/progress.schema.json"

MODEL = """\
schema_version: 2
name: slab
parameters:
  k: 16 W/(m*K)
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {primitive: interval, size: [1 m], sides: {left: xmin, right: xmax}}
materials:
  steel: {regions: bar, properties: {thermal_conductivity: $k}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [left], temperature: 100 degC}
      - {type: temperature, boundaries: [right], temperature: 0 degC}
studies:
  main: {steps: [{type: stationary}]}
"""

SWEEP = "sweep:\n  parameters:\n    k: [10 W/(m*K), 20 W/(m*K)]\n"


class FakeMesher:
    def __init__(self, progress: object = None) -> None:
        self.progress = progress

    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        return MeshedGeometry(None, {"bar": 1}, {"left": 1, "right": 2}, cells=10, vertices=11)


class FakeBackend:
    """Sends the events of one transient step of two time steps, as the FEniCSx backend does."""

    warn = False
    fail: Exception | None = None

    def __init__(self, progress: Any = None) -> None:
        self.progress = progress

    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        output_dir.mkdir(parents=True, exist_ok=True)
        xdmf = output_dir / "main_heat.xdmf"
        xdmf.write_text("", encoding="utf-8")
        with events.reporting(self.progress):
            events.update(study="main", step=1)
            events.emit(
                "step_start",
                steps=1,
                kind="transient",
                physics=["heat"],
                t_start=0.0,
                t_end=2.0,
                time_steps=2,
            )
            events.update(physics=["heat"])
            for index in (1, 2):
                events.emit("newton_iteration", iteration=0, residual=1.0)
                events.emit("newton_iteration", iteration=1, residual=1e-10)
                events.time_step(index, 2, float(index), 1.0, 2.0)
            if self.fail is not None:
                raise self.fail
            events.update(physics=None)
            events.emit("step_end", files=[str(xdmf)])
        field = FieldSummary("heat", "temperature", "K", 273.15, 373.15, 2.0)
        warnings = ()
        if self.warn:
            warnings = (
                RangeWarning(
                    "main", 1, "heat", "steel", "thermal_conductivity", ("bar",),
                    "temperature", "K", "extrapolated", (300.0, 350.0), 273.15, 373.15,
                ),
            )  # fmt: skip
        return SolveResult((xdmf,), (field,), {"engine": "fake"}, (), (), warnings)


@pytest.fixture
def model_file(tmp_path: Path) -> Path:
    path = tmp_path / "slab.yaml"
    path.write_text(MODEL, encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def fake_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api, "GmshMesher", FakeMesher)
    monkeypatch.setattr(api, "FenicsxSolverBackend", FakeBackend)
    monkeypatch.setattr(FakeBackend, "warn", False)
    monkeypatch.setattr(FakeBackend, "fail", None)


def stream(text: str) -> list[dict[str, Any]]:
    """Parse every line of a progress stream; each must be an event of the schema."""
    lines = [json.loads(line) for line in text.splitlines()]
    validator = _validator()
    for line in lines:
        assert line["progress"] == PROGRESS_VERSION
        assert line["event"] in EVENT_NAMES
        if validator is not None:
            validator.validate(line)
    return lines


def _validator() -> Any:
    try:
        import jsonschema
    except ImportError:
        return None
    return jsonschema.Draft202012Validator(progress_schema())


def names(lines: list[dict[str, Any]]) -> list[str]:
    return [line["event"] for line in lines]


def test_run_progress_jsonl_streams_the_events_in_order(model_file: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    result = runner.invoke(app, ["run", str(model_file), "-o", str(out), "--progress", "jsonl"])
    assert result.exit_code == 0, result.output
    lines = stream(result.stderr)
    assert names(lines) == [
        "start",
        "validated",
        "mesh_start",
        "mesh_end",
        "step_start",
        *["newton_iteration", "newton_iteration", "time_step"] * 2,
        "step_end",
        "done",
    ]
    start, validated, _, meshed, step, *_, step_end, done = lines
    assert start["file"] == str(model_file)
    assert validated["model"] == "slab"
    assert validated["physics"] == ["heat"]
    assert validated["studies"] == [{"name": "main", "steps": 1}]
    assert meshed["cells"] == 10
    assert step["kind"] == "transient"
    assert step["time_steps"] == 2
    steps = [line for line in lines if line["event"] == "time_step"]
    assert [(s["index"], s["count"], s["t"]) for s in steps] == [(1, 2, 1.0), (2, 2, 2.0)]
    assert all(s["study"] == "main" and s["physics"] == ["heat"] for s in steps)
    assert "physics" not in step_end
    assert step_end["files"] == [str(out / "main_heat.xdmf")]
    assert done["ok"] is True
    assert done["manifest"] == str(out / "manifest.json")
    assert Path(done["manifest"]).is_file()
    assert [line["elapsed_s"] for line in lines] == sorted(line["elapsed_s"] for line in lines)
    assert "ok  " in result.stdout  # the human report is still there, on stdout


def test_without_the_flag_nothing_changes(model_file: Path, tmp_path: Path) -> None:
    result = runner.invoke(app, ["run", str(model_file), "-o", str(tmp_path / "out")])
    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    assert "10 cells, 11 vertices" in result.stdout


def test_a_validation_problem_is_an_error_event(model_file: Path) -> None:
    model_file.write_text(MODEL.replace("[left]", "[lft]"), encoding="utf-8")
    events_seen: list[tuple[str, dict[str, Any]]] = []

    class Recorder:
        def emit(self, event: str, data: Mapping[str, Any]) -> None:
            events_seen.append((event, dict(data)))

    report = api.run(model_file, progress=Recorder())
    assert not report.ok
    assert [e for e, _ in events_seen] == ["start", "error", "done"]
    error = events_seen[1][1]
    assert "unknown boundary lft" in error["message"]
    assert error["location"][:2] == ["physics", "heat"]
    assert isinstance(error["line"], int)
    assert events_seen[2][1] == {"ok": False, "output_dir": None, "manifest": None}


def test_a_solver_failure_is_an_error_event(model_file: Path, tmp_path: Path) -> None:
    FakeBackend.fail = SimulationError("Newton's method did not converge")
    result = runner.invoke(
        app, ["run", str(model_file), "-o", str(tmp_path / "o"), "--progress", "jsonl"]
    )
    assert result.exit_code == 1
    json_lines = [line for line in result.stderr.splitlines() if line.startswith("{")]
    lines = stream("\n".join(json_lines))
    assert names(lines)[-2:] == ["error", "done"]
    assert lines[-2]["message"] == "solving: Newton's method did not converge"
    assert lines[-1]["ok"] is False
    assert lines[-1]["manifest"] is None
    assert "ERR" in result.stderr  # the human lines stay, and are not JSON


def test_an_unexpected_exception_still_ends_the_stream(model_file: Path) -> None:
    FakeBackend.fail = RuntimeError("PETSc error 76")
    seen: list[str] = []

    class Recorder:
        def emit(self, event: str, data: Mapping[str, Any]) -> None:
            seen.append(event if event != "error" else f"error: {data['message']}")

    with pytest.raises(RuntimeError):
        api.run(model_file, progress=Recorder())
    assert seen[-2:] == ["error: RuntimeError: PETSc error 76", "done"]


def test_warnings_are_events(model_file: Path, tmp_path: Path) -> None:
    FakeBackend.warn = True
    result = runner.invoke(
        app, ["run", str(model_file), "-o", str(tmp_path / "o"), "--progress", "jsonl"]
    )
    assert result.exit_code == 0, result.output
    [warning] = [line for line in stream(result.stderr) if line["event"] == "warning"]
    assert warning["message"] == (
        "heat.temperature 273.15 to 373.15 K in material steel (regions bar) left the table "
        "of thermal_conductivity (300 to 350 K); end values held (main, step 1)"
    )


def test_python_warnings_during_a_run_are_events(
    model_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import warnings

    class WarningBackend(FakeBackend):
        def solve(self, *args: Any) -> SolveResult:
            warnings.warn("loose tolerance", RuntimeWarning, stacklevel=1)
            return super().solve(*args)

    monkeypatch.setattr(api, "FenicsxSolverBackend", WarningBackend)
    seen: list[tuple[str, dict[str, Any]]] = []

    class Recorder:
        def emit(self, event: str, data: Mapping[str, Any]) -> None:
            seen.append((event, dict(data)))

    with pytest.warns(RuntimeWarning):
        api.run(model_file, progress=Recorder())
    assert ("warning", {"message": "RuntimeWarning: loose tolerance"}) in seen


def test_sweep_progress_jsonl(model_file: Path, tmp_path: Path) -> None:
    model_file.write_text(MODEL.replace("geometry:", SWEEP + "geometry:", 1), encoding="utf-8")
    out = tmp_path / "sweep"
    result = runner.invoke(app, ["sweep", str(model_file), "-o", str(out), "--progress", "jsonl"])
    assert result.exit_code == 0, result.output
    lines = stream(result.stderr)
    outer = [line for line in lines if "point" not in line or line["event"].startswith("point")]
    assert names(outer) == [
        "start",
        "sweep_start",
        "point_start",
        "point_end",
        "point_start",
        "point_end",
        "done",
    ]
    assert outer[1] == {**outer[1], "points": 2, "pending": 2, "output_dir": str(out)}
    first = outer[2]
    assert first["point"] == 0
    assert first["points"] == 2
    assert first["parameters"] == {"k": {"value": 10.0, "unit": "W/(m*K)"}}
    assert outer[3]["status"] == "done"
    assert outer[-1]["ok"] is True
    assert outer[-1]["summary"] == str(out / "sweep.json")
    inner = [line for line in lines if "point" in line and not line["event"].startswith("point")]
    assert {line["point"] for line in inner} == {0, 1}
    for point in (0, 1):
        run = [line["event"] for line in inner if line["point"] == point]
        assert run[0] == "start"
        assert run[-1] == "done"
        assert run.count("time_step") == 2
    # A second sweep finds both points finished: skipped, without runs.
    again = runner.invoke(app, ["sweep", str(model_file), "-o", str(out), "--progress", "jsonl"])
    assert again.exit_code == 0, again.output
    lines = stream(again.stderr)
    assert names(lines) == ["start", "sweep_start", "point_end", "point_end", "done"]
    assert {line.get("status") for line in lines[2:4]} == {"skipped"}


def test_every_event_has_a_schema_branch_and_a_reference_entry() -> None:
    schema = progress_schema()
    assert [b["title"] for b in schema["oneOf"]] == [spec.name for spec in EVENTS]
    reference = (SCHEMA_FILE.parent / "progress.md").read_text(encoding="utf-8")
    for spec in EVENTS:
        assert f"`{spec.name}`" in reference, spec.name


def test_the_schema_is_valid_json_schema() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.Draft202012Validator.check_schema(progress_schema())


def test_published_schema_is_up_to_date() -> None:
    published = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
    assert published == progress_schema(), f"stale; regenerate with: {REGENERATE}"


def test_schema_command_prints_the_progress_schema() -> None:
    result = runner.invoke(app, ["schema", "--progress"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == progress_schema()
