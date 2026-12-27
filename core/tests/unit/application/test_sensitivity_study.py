"""Sensitivity studies with exact indices, through the sweep pipeline without FEM (ADR 0058).

The "engine" writes a closed-form function of the parameters as a probe value;
everything else (study file, design, sweep, resuming, tables, SALib) is the real one.

1. Ishigami's function, f = sin a + 7 sin^2 b + 0.1 c^4 sin a on [-pi, pi]^3, whose Sobol
   indices are known (Saltelli et al., Global Sensitivity Analysis: The Primer, 2008).
2. A linear function of uniform variables: S1 = ST = (slope range)^2 / sum of them; the
   elementary effects of Morris are the slopes themselves, with no spread.
"""

from __future__ import annotations

import csv
import json
import math
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("SALib")

from omphys.application.ports.sensitivity import SensitivityUnavailableError
from omphys.application.ports.sweep import PointOutcome, PointTask
from omphys.application.use_cases.sensitivity_study import (
    UQ_CSV,
    UQ_JSON,
    SensitivityReport,
    sensitivity_study,
)
from omphys.application.use_cases.sweep_model import SerialPointRunner, SweepReport, sweep_model
from omphys.domain.shared import Quantity
from omphys.domain.sweep import Method, SensitivityStudy, Sweep, UncertainParameter, Uniform
from omphys.infrastructure.io.geometry_files import HashedGeometryFiles
from omphys.infrastructure.io.manifest import (
    CsvTableWriter,
    JsonManifestReader,
    JsonManifestWriter,
)
from omphys.infrastructure.io.yaml_reader import YamlDocumentReader
from omphys.infrastructure.material_db.yaml_library import YamlMaterialLibrary
from omphys.infrastructure.plugins.physics_catalog import EntryPointPhysicsCatalog
from omphys.infrastructure.uq.salib_engine import SalibSensitivityEngine

MODEL = """\
schema_version: 1
name: closed_form
parameters: {a: 0, b: 0, c: 0, T: 20 degC}
geometry:
  space: 1d
  regions: [rod]
  boundaries: [left, right]
  source: {primitive: interval, size: [1 m], sides: {left: xmin, right: xmax}}
materials:
  steel: {regions: rod, properties: {thermal_conductivity: 1 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [left], temperature: $T}
studies:
  main: {steps: [{type: stationary}]}
"""

ISHIGAMI = """\
uq_version: 1
model: model.yaml
method: sobol
samples: 128
second_order: true
parameters:
  a: {type: uniform, min: $(-pi), max: $(pi)}
  b: {type: uniform, min: $(-pi), max: $(pi)}
  c: {type: uniform, min: $(-pi), max: $(pi)}
results: [probe.f.*]
"""

LINEAR = """\
uq_version: 1
model: model.yaml
method: METHOD
samples: 128
parameters:
  a: {type: uniform, min: 0, max: 1}
  b: {type: uniform, min: 0, max: 2}
  c: {type: uniform, min: 5, max: 6}
"""


Function = Callable[[float, float, float], float | None]
"""The result at (a, b, c); ``None`` makes the run fail."""


def ishigami(a: float, b: float, c: float) -> float:
    return math.sin(a) + 7 * math.sin(b) ** 2 + 0.1 * c**4 * math.sin(a)


def linear(a: float, b: float, c: float) -> float:
    return 1.0 + 4 * a + b - c


def ishigami_exact() -> dict[tuple[str, str, str], float]:
    v_a = 0.5 * (1 + 0.1 * math.pi**4 / 5) ** 2
    v_b = 7**2 / 8
    v_ac = 0.1**2 * math.pi**8 * (1 / 18 - 1 / 50)
    total = v_a + v_b + v_ac
    return {
        ("S1", "a", ""): v_a / total,
        ("S1", "b", ""): v_b / total,
        ("S1", "c", ""): 0.0,
        ("ST", "a", ""): (v_a + v_ac) / total,
        ("ST", "b", ""): v_b / total,
        ("ST", "c", ""): v_ac / total,
        ("S2", "a", "b"): 0.0,
        ("S2", "a", "c"): v_ac / total,
        ("S2", "b", "c"): 0.0,
    }


class Bench:
    """A study file and a model in a folder, solved by a closed-form function."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.path = folder / "study.yaml"
        self.solves = 0
        self.version = "0.0.0"
        self.events: list[tuple[str, Mapping[str, Any]]] = []
        (folder / "model.yaml").write_text(MODEL, encoding="utf-8")

    def emit(self, event: str, data: Mapping[str, Any]) -> None:
        self.events.append((event, data))

    def run(
        self, text: str, function: Function, out: str = "out", engine: Any = None
    ) -> SensitivityReport:
        self.path.write_text(text, encoding="utf-8")
        reader = YamlDocumentReader()
        catalog = EntryPointPhysicsCatalog()

        def solve(model: Path, folder: Path, design: Sweep, events: Any) -> SweepReport:
            def point(task: PointTask) -> PointOutcome:
                self.solves += 1
                values = task.point.overrides
                value = function(*(values[n].si_value for n in "abc"))
                if value is None:
                    return PointOutcome(task, None, ("no convergence",))
                manifest = {
                    "omphys_version": self.version,
                    "model": {"source_sha256": sources[0]},
                    "parameters": {
                        n: {"value": v.si_value, "unit": ""} for n, v in values.items()
                    },
                    "probes": [
                        {"probe": "f", "physics": "p", "field": "y", "unit": "m", "value": value},
                        {"probe": "k", "physics": "p", "field": "y", "unit": "m", "value": 3.0},
                    ],
                }
                JsonManifestWriter().write(task.folder / "manifest.json", manifest)
                return PointOutcome(task, manifest)

            from omphys.application.use_cases.run_model import source_fingerprint

            sources = [source_fingerprint(reader.read(model).data)]
            return sweep_model(
                model,
                folder,
                reader=reader,
                catalog=catalog,
                materials=YamlMaterialLibrary({}),
                runner=SerialPointRunner(point, events),
                manifests=JsonManifestReader(),
                geometry_files=HashedGeometryFiles(),
                manifest_writer=JsonManifestWriter(),
                table_writer=CsvTableWriter(),
                core_version=self.version,
                progress=events,
                design=design,
            )

        return sensitivity_study(
            self.path,
            self.folder / out,
            reader=reader,
            engine=engine or SalibSensitivityEngine(),
            solve=solve,
            manifest_writer=JsonManifestWriter(),
            table_writer=CsvTableWriter(),
            core_version="0.0.0",
            progress=self,
        )


@pytest.fixture
def bench(tmp_path: Path) -> Bench:
    return Bench(tmp_path)


def by_key(report: SensitivityReport) -> dict[tuple[str, str, str], tuple[float, float]]:
    found = report.indices["probe.f.p.y"]
    return {(i.name, i.parameter, i.other): (i.value, i.half_width or 0.0) for i in found}


def test_ishigami_through_the_pipeline(bench: Bench) -> None:
    report = bench.run(ISHIGAMI, ishigami)
    assert report.ok, report.problems
    assert bench.solves == 128 * 8
    found = by_key(report)
    exact = ishigami_exact()
    assert found.keys() == exact.keys()
    for key, value in exact.items():
        estimate, half_width = found[key]
        # Twice the 95 % half width: nine intervals are checked at once.
        assert abs(estimate - value) <= 2 * half_width + 1e-12, key
        if key[0] != "S2":
            assert estimate == pytest.approx(value, abs=0.08), key


def test_ishigami_converges() -> None:
    """The estimator alone, with many more samples than the pipeline needs."""
    interval = Uniform(Quantity.dimensionless(-math.pi), Quantity.dimensionless(math.pi))
    inputs = tuple(UncertainParameter(n, interval) for n in "abc")
    exact = ishigami_exact()
    errors = []
    for samples in (64, 1024):
        study = SensitivityStudy(inputs, Method.SOBOL, samples, second_order=True, resamples=10)
        engine = SalibSensitivityEngine()
        design = engine.design(study)
        points = study.sweep(design).points()
        values = [ishigami(*(v.si_value for v in p.overrides.values())) for p in points]
        indices = engine.analyse(study, design, values)
        errors.append(max(abs(i.value - exact[i.name, i.parameter, i.other]) for i in indices))
    assert errors[1] < 0.03
    assert errors[1] < errors[0] / 4


def test_linear_model_sobol(bench: Bench) -> None:
    report = bench.run(LINEAR.replace("METHOD", "sobol").replace("128", "64"), linear)
    assert report.ok, report.problems
    found = by_key(report)
    for name, slope in (("a", 4.0), ("b", 2.0), ("c", 1.0)):  # slope times the range
        for index in ("S1", "ST"):
            assert found[index, name, ""][0] == pytest.approx(slope**2 / 21, abs=0.02)


def test_linear_model_morris_is_exact(bench: Bench) -> None:
    text = LINEAR.replace("METHOD", "morris").replace("128", "5")
    report = bench.run(text, linear)
    assert report.ok, report.problems
    assert bench.solves == 5 * 4
    found = by_key(report)
    for name, slope in (("a", 4.0), ("b", 2.0), ("c", -1.0)):
        assert found["mu", name, ""][0] == pytest.approx(slope, rel=1e-12)
        assert found["mu_star", name, ""][0] == pytest.approx(abs(slope), rel=1e-12)
        assert found["sigma", name, ""][0] == pytest.approx(0.0, abs=1e-12)


def test_files_and_events(bench: Bench) -> None:
    text = LINEAR.replace("METHOD", "sobol").replace("128", "4") + "results: ['probe.*', none]\n"
    report = bench.run(text, linear)
    out = bench.folder / "out"
    summary = json.loads((out / UQ_JSON).read_text(encoding="utf-8"))
    assert summary["library"].startswith("SALib ")
    assert summary["study"]["seed"] == 1
    assert summary["study"]["parameters"]["b"] == {
        "type": "uniform",
        "min": {"value": 0.0, "unit": ""},
        "max": {"value": 2.0, "unit": ""},
    }
    assert summary["runs"]["counts"] == {"done": 20, "skipped": 0, "failed": 0}
    assert summary["results"]["probe.k.p.y"] == {
        "unit": "m",
        "samples_used": 4,
        "status": "constant",
    }
    assert summary["results"]["probe.f.p.y"]["status"] == "ok"
    assert report.warnings == ("results pattern 'none' matched no result",)
    with (out / UQ_CSV).open(encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 6
    assert rows[0]["result"] == "probe.f.p.y"
    assert rows[0]["index"] == "S1"
    assert float(rows[0]["value"]) == by_key(report)["S1", "a", ""][0]
    assert float(rows[0]["half_width"]) == by_key(report)["S1", "a", ""][1]
    assert (out / "sweep.csv").is_file()
    names = [name for name, _ in bench.events]
    assert names[0] == "start"
    assert names.count("done") == 1
    assert names[-1] == "done"
    assert bench.events[-1][1] == {
        "ok": True,
        "output_dir": str(out),
        "summary": str(out / UQ_JSON),
    }


@pytest.mark.parametrize("method", ["sobol", "morris"])
@pytest.mark.parametrize("seed", [0, 7])
def test_same_seed_same_study(bench: Bench, method: str, seed: int) -> None:
    text = LINEAR.replace("METHOD", method).replace("128", "8") + f"seed: {seed}\n"
    first = bench.run(text, ishigami, "first")
    second = bench.run(text, ishigami, "second")
    assert first.indices == second.indices
    for name in (UQ_CSV, "sweep.csv"):
        a, b = ((bench.folder / d / name).read_bytes() for d in ("first", "second"))
        assert a == b
    other = bench.run(text.replace(f"seed: {seed}", "seed: 3"), ishigami, "other")
    assert other.indices != first.indices


def test_more_samples_solve_only_the_new_ones(bench: Bench) -> None:
    text = LINEAR.replace("METHOD", "sobol").replace("128", "8")
    bench.run(text, linear)
    assert bench.solves == 40
    report = bench.run(text.replace("samples: 8", "samples: 16"), linear)
    assert report.ok
    assert bench.solves == 80


def test_samples_kept_from_another_version_are_said(bench: Bench) -> None:
    text = LINEAR.replace("METHOD", "morris").replace("128", "2")
    assert bench.run(text, linear).warnings == ()
    assert bench.run(text, linear).warnings == ()
    bench.version = "0.1.0"
    report = bench.run(text, linear)
    assert bench.solves == 8
    note = (
        "point(s) 0, 1, 2, 3, 4, 5 and 2 more kept from omphys 0.0.0; "
        "this is omphys 0.1.0 (--restart solves them again)"
    )
    assert report.warnings == (note,)
    assert ("warning", {"message": note}) in bench.events


def test_a_failed_sample_stops_the_analysis(bench: Bench) -> None:
    text = LINEAR.replace("METHOD", "sobol").replace("128", "16")
    report = bench.run(text, lambda a, b, c: None if a > 0.95 else linear(a, b, c))
    assert not report.ok
    assert not report.indices
    assert "samples failed" in report.problems[0].message
    assert "failed_samples: drop" in report.problems[0].message
    assert report.summary["results"] == {}
    solved = bench.solves
    failed = report.summary["runs"]["counts"]["failed"]
    assert bench.run(text, linear).ok
    assert bench.solves == solved + failed  # only the failed ones are tried again


def test_blocks_of_failed_samples_can_be_dropped(bench: Bench) -> None:
    text = LINEAR.replace("METHOD", "morris").replace("128", "12") + "failed_samples: drop\n"
    report = bench.run(text, lambda a, b, c: None if a + b > 2.9 else linear(a, b, c))
    assert report.ok, report.problems
    used = report.summary["results"]["probe.f.p.y"]["samples_used"]
    assert 2 <= used < 12
    assert by_key(report)["mu", "a", ""][0] == pytest.approx(4.0, rel=1e-12)
    assert any("blocks left out" in w for w in report.warnings)


def test_a_result_that_is_not_finite_has_no_indices(bench: Bench) -> None:
    text = LINEAR.replace("METHOD", "sobol").replace("128", "16")
    report = bench.run(text, lambda a, b, c: math.nan if a > 0.9 else linear(a, b, c))
    assert not report.ok
    assert report.summary["results"]["probe.f.p.y"]["status"] == "incomplete"


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("samples: 128", "samples: 100", "power of 2"),
        ("  a: {", "  d: {", "parameters.d: sweep of d: no such parameter"),
        ("max: 1}", "max: 1 m}", "study.yaml:6: parameters.a: 0"),
        ("type: uniform, min: 0, max: 1", "type: normal, mean: 0", "parameters.a.std"),
        ("samples: 128", "sample: 128", "did you mean samples"),
        ("model: model.yaml", "model: other.yaml", "cannot read file"),
        ("uq_version: 1", "uq_version: 2", "uq_version"),
    ],
)
def test_problems_are_located(bench: Bench, old: str, new: str, expected: str) -> None:
    text = LINEAR.replace("METHOD", "sobol")
    assert old in text
    report = bench.run(text.replace(old, new, 1), linear)
    assert not report.ok
    assert bench.solves == 0
    assert expected in "\n".join(map(str, report.problems))
    assert [name for name, _ in bench.events][-2:] == ["error", "done"]


def test_references_and_differences(bench: Bench) -> None:
    text = """\
uq_version: 1
model: model.yaml
method: sobol
samples: 2
parameters:
  a: {type: uniform, min: 0, max: 1}
  b: {type: uniform, min: 0, max: 1}
  c: {type: uniform, min: 0, max: 1}
  T: {type: normal, mean: $T, std: 5 K, min: 0 degC}
"""
    report = bench.run(text, linear)
    assert report.ok, report.problems
    recorded = report.summary["study"]["parameters"]["T"]
    assert recorded["mean"] == {"value": 293.15, "unit": "K"}
    assert recorded["std"] == {"value": 5.0, "unit": "K"}


def test_without_salib_nothing_is_solved(bench: Bench) -> None:
    class Missing:
        def version(self) -> str:
            raise SensitivityUnavailableError('pip install "omphys[uq]"')

    report = bench.run(LINEAR.replace("METHOD", "sobol"), linear, engine=Missing())
    assert bench.solves == 0
    assert "omphys[uq]" in report.problems[0].message
