"""What is kept of a released version, and the comparison with it (test C2). No engine runs."""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str) -> ModuleType:
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


baseline = _load("result_baseline")

SLAB = "examples/thermal/slab/model.yaml"
PLATE = "benchmarks/validation/plate/model.yaml"


def _model(**more: Any) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "physics": {"heat": {"type": "heat_transfer"}},
        "studies": {},
    } | more


def _case(**more: Any) -> Any:
    given = {"id": "a@1.0.0", "path": SLAB, "first": "v1.0.0", "last": "v1.0.0", "key": "k"}
    return baseline.Case(**(given | more))


# ------------------------------------------------------------------------------ the models
def test_a_model_of_several_tags_counts_once_until_it_or_a_file_changes() -> None:
    plate = _model(geometry={"source": {"cad": "../shared/plate.step"}})
    step = "benchmarks/validation/shared/plate.step"
    versions = [
        ("v1.0.0", {SLAB: "text 1", PLATE: "p", step: "old"}, {SLAB: _model(), PLATE: plate}),
        ("v1.1.0", {SLAB: "text 2", PLATE: "p", step: "old"}, {SLAB: _model(), PLATE: plate}),
        ("v1.2.0", {SLAB: "text 2", PLATE: "p", step: "new"}, {SLAB: _model(), PLATE: plate}),
    ]

    cases = baseline.cases_of(versions)

    assert [(c.id, c.first, c.last) for c in cases] == [
        ("plate@1.0.0", "v1.0.0", "v1.1.0"),
        ("plate@1.2.0", "v1.2.0", "v1.2.0"),
        ("thermal.slab@1.0.0", "v1.0.0", "v1.2.0"),
    ]


def test_the_files_of_a_file_count_too() -> None:
    model = _model(couplings={"r": {"file": "reactions.yml"}})
    folder = "examples/thermal/slab"
    data = {SLAB: model, f"{folder}/reactions.yml": {"mechanism": "gas.yml"}}
    tree = {SLAB: "m", f"{folder}/reactions.yml": "r", f"{folder}/gas.yml": "g"}

    assert baseline.files_read(SLAB, tree, data) == {"gas.yml": "g", "reactions.yml": "r"}


def test_a_sweep_is_a_model_of_its_own_and_other_yaml_files_are_none() -> None:
    data = {
        SLAB: _model(sweep={"parameters": {}}),
        "examples/thermal/slab/reactions.yml": {"schema_version": 1, "reactions": []},
        "benchmarks/validation/pef_flow_chamber_reference/model.template.yaml": _model(),
    }

    cases = baseline.cases_of([("v1.0.0", dict.fromkeys(data, "x"), data)])

    assert [(c.id, c.sweep) for c in cases] == [
        ("thermal.slab@1.0.0", False),
        ("thermal.slab@1.0.0.sweep", True),
    ]


@pytest.mark.parametrize(
    ("more", "needs"),
    [
        ({}, ""),
        (
            {"co_simulation": {"type": "precice"}},
            baseline.PRECICE,
        ),
        ({"co_simulation": {"type": "battery_cell"}}, "PyBaMM"),
        ({"physics": {"w": {"type": "electromagnetic_waves"}}}, "omphys-rf"),
    ],
)
def test_what_the_released_engine_does_not_bring(more: dict[str, Any], needs: str) -> None:
    [case] = baseline.cases_of([("v1.0.0", {SLAB: "x"}, {SLAB: _model(**more)})])

    assert case.needs == needs


def test_every_recipe_is_of_a_file_that_is_there() -> None:
    for path, commands in baseline.RECIPES.items():
        assert (ROOT / path).is_file()
        for script, *_ in commands:
            assert (ROOT / path).with_name(script).is_file()


def test_parts_cover_the_list_once() -> None:
    cases = [_case(id=f"m{i}") for i in range(7)]

    parts = [baseline.chosen(cases, [], ["m3"], (i, 3)) for i in (1, 2, 3)]

    assert sorted(c.id for part in parts for c in part) == ["m0", "m1", "m2", "m4", "m5", "m6"]
    assert [c.id for c in baseline.chosen(cases, ["m1", "m2"], [], (1, 1))] == ["m1", "m2"]


# ------------------------------------------------------------------------------ the numbers
def test_the_numbers_of_a_manifest() -> None:
    step = {"study": "main", "step": 1, "physics": "solid"}
    manifest = {
        "fields": [step | {"name": "displacement", "unit": "m", "min": 0.0, "max": 1 / 3}],
        "boundary_quantities": [
            step
            | {"name": "flow", "boundary": "gap", "unit": "W", "value": 2, "from": "a", "to": "b"}
        ],
        "region_quantities": [step | {"name": "mean", "region": None, "unit": "K", "value": 5.0}],
        "probes": [
            step
            | {"field": "displacement", "probe": "tip", "unit": "m", "kind": "point"}
            | {"components": ["x", "y"], "value": [1.0, None]},
            step | {"field": "t", "probe": "cut", "unit": "K", "min": 1.0, "max": 2.0},
        ],
        "modes": [
            step
            | {"mode": 1, "eigenvalue": 4.0, "eigenvalue_unit": "1/s^2", "rigid": False}
            | {"frequency": 0.3, "frequency_unit": "Hz", "residual": 1e-9, "flag": ""}
            | {"participation_factor_x": -1.0, "effective_mass_x": 2.0, "mass_unit": "kg"},
            step
            | {"mode": 2, "eigenvalue": 0.0, "eigenvalue_unit": "1/s^2", "rigid": True}
            # the motions of a free body are any six: only their number means something
            | {"effective_mass_x": 1.0, "mass_unit": "kg"},
        ],
        "engine": {
            "matrices": [
                step
                | {"name": "c", "unit": "F", "rows": ["p"], "columns": ["p", "q"]}
                | {"values": [[1.0, -1.0]]}
            ]
        },
    }

    assert baseline.manifest_numbers(manifest) == {
        "field.main.1.solid.displacement [min]": [0.0, "m"],
        "field.main.1.solid.displacement [max]": [0.333333333333, "m"],
        "boundary.main.1.solid.flow [gap, a to b]": [2.0, "W"],
        "region.main.1.solid.mean [all]": [5.0, "K"],
        "probe.main.1.solid.displacement [tip, x]": [1.0, "m"],
        "probe.main.1.solid.displacement [tip, y]": [None, "m"],
        "probe.main.1.solid.t [cut, min]": [1.0, "K"],
        "probe.main.1.solid.t [cut, max]": [2.0, "K"],
        "mode.main.1.solid.eigenvalue [1]": [4.0, "1/s^2"],
        "mode.main.1.solid.eigenvalue [2]": [0.0, "1/s^2"],
        "mode.main.1.solid.frequency [1]": [0.3, "Hz"],
        "mode.main.1.solid.effective_mass_x [1]": [2.0, "kg"],
        "matrix.main.1.solid.c [p, p]": [1.0, "F"],
        "matrix.main.1.solid.c [p, q]": [-1.0, "F"],
    }


def test_the_series_of_a_run(tmp_path: Path) -> None:
    (tmp_path / "main_heat_probes.csv").write_text(
        "time [s],probe,index,x [m],temperature [K],flux[0] [W/m^2]\n"
        "0.0,tip,0,0.5,300.0,1.0\n1.0,tip,0,0.5,310.0,\n2.0,tip,0,0.5,302.0,3.0\n",
        encoding="utf-8",
    )
    (tmp_path / "main_heat_regions.csv").write_text(
        "time [s],quantity,region,unit,value\n"
        "0.0,mean,,K,1.0\n1.0,mean,,K,2.0\n0.0,once,a,K,1.0\n",
        encoding="utf-8",
    )
    (tmp_path / "slab_eigenvalues.csv").write_text("mode\n1\n", encoding="utf-8")

    numbers = baseline.history_numbers(tmp_path)

    assert numbers["history.main_heat.temperature [tip, mean]"] == [304.0, "K"]
    assert numbers["history.main_heat.temperature.rows [tip]"] == [3.0, "1"]
    assert numbers["history.main_heat.flux [tip, 0, max]"] == [3.0, "W/m^2"]
    assert numbers["history.main_heat.mean [all, max]"] == [2.0, "K"]
    assert not any("once" in name or "eigen" in name for name in numbers)


def test_a_sweep_keeps_its_table_and_its_failed_points() -> None:
    summary = {
        "columns": {"probe.tip": "K"},
        "points": [
            {
                "index": 0,
                "status": "done",
                "results": {
                    "probe.tip": {"value": 1.0, "unit": "K"},
                    "mesh.cells": {"value": 3, "unit": "1"},
                },
            },
            {"index": 1, "status": "failed"},
        ],
    }

    assert baseline.sweep_numbers(summary) == {
        "sweep.solved [0]": [1.0, "1"],
        "probe.tip [point 0]": [1.0, "K"],
        "sweep.solved [1]": [0.0, "1"],
    }


def test_the_noise_is_the_largest_difference_between_runs() -> None:
    runs = [{"a": [1.0, "K"], "b": [2.0, "K"]}, {"a": [1.5, "K"], "b": [2.0, "K"]}]

    assert baseline.with_noise(runs) == {"a": [1.0, "K", 0.5], "b": [2.0, "K"]}


# ------------------------------------------------------------------------------ a run
class _Engine:
    """In the place of the engine: writes a manifest, or fails as it is told."""

    image = ""

    def __init__(self, work: Path, codes: dict[str, int] | None = None) -> None:
        self.work = work
        self.codes = codes or {}
        self.solved: list[str] = []

    def python(self, arguments: list[str], folder: str, limit: int) -> Any:
        if arguments[0] == "-c":
            told = {"parts": {"omphys": "1.6.1"}, "stack": {"gmsh": "4"}, "processor": "p"}
            return baseline.Outcome(0, 0.1, json.dumps(told), "")
        out = Path(arguments[-1])
        self.solved.append(out.name)
        code = self.codes.get(out.name, 0)
        if code:
            return baseline.Outcome(code, 1.0, "", f"ERR {self.work}/model.yaml: no such thing")
        manifest = {
            "mesh": {"cells": 2, "vertices": 3, "quality": {}},
            "engine": {"unknowns": 3, "solve_s": 0.1},
            "region_quantities": [
                {"study": "s", "step": 1, "physics": "h", "name": "q", "unit": "W", "value": 1.0}
            ],
        }
        (out / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        return baseline.Outcome(0, 1.0, "warning: look here\n", "")


def test_a_run_keeps_the_numbers_and_the_message_of_a_failure(tmp_path: Path) -> None:
    engine = _Engine(tmp_path / "work", {"bad@1.0.0": 1})
    out = tmp_path / "1.6.1"

    baseline.run_all(engine, "1.6.1", [_case(id="good@1.0.0"), _case(id="bad@1.0.0")], out)

    good = json.loads((out / "good@1.0.0.json").read_text(encoding="utf-8"))
    assert good["status"] == "done"
    assert good["numbers"] == {"region.s.1.h.q [all]": [1.0, "W"]}
    assert good["mesh"] == {"cells": 2, "vertices": 3}
    assert good["warnings"] == ["warning: look here"]
    assert good["engine"]["gmsh"] == "4"
    bad = json.loads((out / "bad@1.0.0.json").read_text(encoding="utf-8"))
    assert (bad["status"], bad["numbers"]) == ("failed", {})
    assert bad["message"] == "ERR model.yaml: no such thing"  # not the folder of the computer
    assert not any((tmp_path / "work" / "out").iterdir())


def test_a_run_goes_on_where_it_stopped(tmp_path: Path) -> None:
    out = tmp_path / "1.6.1"
    cases = [_case(id=name) for name in ("done", "refused", "late", "killed")]
    codes = {"refused": 1, "late": 124, "killed": 137}
    first = _Engine(tmp_path / "work", codes)
    baseline.run_all(first, "1.6.1", cases, out)

    second = _Engine(tmp_path / "work")
    changed = [_case(id="done", key="another"), *cases[1:]]
    baseline.run_all(second, "1.6.1", changed, out)

    states = {f.stem: json.loads(f.read_text(encoding="utf-8"))["status"] for f in out.iterdir()}
    assert first.solved == ["done", "refused", "late", "killed"]
    assert second.solved == ["done", "late", "killed"]
    assert states == {"done": "done", "refused": "failed", "late": "done", "killed": "done"}


def test_each_model_is_solved_as_many_times_as_asked(tmp_path: Path) -> None:
    engine = _Engine(tmp_path / "work", {"bad": 1})

    baseline.run_all(engine, "1.6.1", [_case(id="a"), _case(id="bad")], tmp_path / "o", repeat=2)

    assert engine.solved == ["a", "a", "bad"]
    kept = json.loads((tmp_path / "o" / "a.json").read_text(encoding="utf-8"))
    assert kept["run"]["seconds"] == [1.0, 1.0]
    assert kept["run"]["same_mesh"] is True


def test_a_model_that_is_not_solved_has_the_reason_in_its_record(tmp_path: Path) -> None:
    [(name, reason)] = baseline.NOT_SOLVED.items()
    engine = _Engine(tmp_path / "work")

    for _ in range(2):
        baseline.run_all(engine, "1.6.1", [_case(id=name)], tmp_path / "o", repeat=2)

    kept = json.loads((tmp_path / "o" / f"{name}.json").read_text(encoding="utf-8"))
    assert (kept["status"], kept["message"]) == ("skipped", reason)
    assert engine.solved == []


def test_an_engine_of_another_version_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match=r"not Omphys 1\.6\.0"):
        baseline.run_all(_Engine(tmp_path / "work"), "1.6.0", [_case()], tmp_path / "out")


def test_the_command_in_the_image_has_a_limit_and_one_thread(tmp_path: Path) -> None:
    engine = baseline.Engine(tmp_path, "image:1.6.1")

    command = engine.command(["-m", "omphys"], "v1.0.0/examples", 60)

    assert command[-7:] == ["timeout", "-k", "30", "60", "python", "-m", "omphys"]
    assert "OMP_NUM_THREADS=1" in command
    assert command[command.index("-w") + 1] == "/work/v1.0.0/examples"


# ------------------------------------------------------------------------------ comparison
def _record(numbers: dict[str, list[Any]], cells: int = 5, status: str = "done") -> dict[str, Any]:
    return {"status": status, "mesh": {"cells": cells}, "numbers": numbers, "message": "why"}


def _differences(old: dict[str, Any], new: dict[str, Any], **more: Any) -> list[Any]:
    found: list[Any] = baseline.compare_records("m@1.0.0", old, new, **more)
    return found


def test_a_value_near_zero_is_judged_by_the_size_of_its_quantity() -> None:
    old = _record({"flow [hot]": [100.0, "W"], "flow [side]": [1e-14, "W"]})
    new = _record({"flow [hot]": [100.00001, "W"], "flow [side]": [-3e-9, "W"]})

    assert _differences(old, new) == []
    [found] = _differences(old, _record(old["numbers"] | {"flow [side]": [1.0, "W"]}))
    assert found.what.startswith("flow [side]:")


REACTION = "boundary.main.1.solid.reaction_force"


def test_the_rounding_of_a_zero_is_judged_by_the_other_axes_boundaries_and_the_field() -> None:
    old = {
        f"{REACTION}_y [clamped]": [1000.0, "N/m"],
        f"{REACTION}_x [clamped]": [6e-8, "N/m"],
        "field.main.1.flow.velocity [max]": [2.0, "m/s"],
        "probe.main.1.flow.velocity [wall, x]": [8e-16, "m/s"],
        "history.main_flow.velocity [wall, 0, max]": [3e-15, "m/s"],
        "mode.main.2.solid.effective_mass_x [1]": [0.2, "kg"],
        "mode.main.2.solid.effective_mass_y [2]": [1e-25, "kg"],
    }
    new = old | {
        f"{REACTION}_x [clamped]": [-1e-7, "N/m"],
        "probe.main.1.flow.velocity [wall, x]": [3e-16, "m/s"],
        "history.main_flow.velocity [wall, 0, max]": [1e-15, "m/s"],
        "mode.main.2.solid.effective_mass_y [2]": [6e-25, "kg"],
    }

    assert _differences(_record(old), _record(new)) == []


@pytest.mark.parametrize(("before", "now"), [(1e-3, 1.1e-3), (1e-7, 1e-3), (1e-3, 1e-7)])
def test_a_small_force_that_is_real_is_seen_next_to_a_large_one(before: float, now: float) -> None:
    load = {f"{REACTION}_y [clamped]": [1000.0, "N/m"]}
    old = _record(load | {f"{REACTION}_x [clamped]": [before, "N/m"]})
    new = _record(load | {f"{REACTION}_x [clamped]": [now, "N/m"]})

    [found] = _differences(old, new)
    assert found.what.startswith(f"{REACTION}_x [clamped]:")


@pytest.mark.parametrize(
    "large",
    [
        f"{REACTION}_z [other]",  # in N, not in N/m
        "boundary.main.2.solid.reaction_force_y [clamped]",
        "boundary.main.1.fluid.reaction_force_y [clamped]",
        "boundary.main.1.solid.heat_flow [clamped]",
        "history.main_solid.reaction_force_y [clamped, max]",
    ],
)
def test_the_size_is_of_the_same_quantity_unit_step_and_physics(large: str) -> None:
    unit = "N" if large.startswith(REACTION) else "N/m"
    old = {large: [1000.0, unit], f"{REACTION}_x [clamped]": [6e-8, "N/m"]}
    new = old | {f"{REACTION}_x [clamped]": [-1e-7, "N/m"]}

    assert len(_differences(_record(old), _record(new))) == 1


def test_a_result_that_does_not_say_the_size_has_no_zeros() -> None:
    old = {f"{REACTION}_x [middle]": [5e-6, "N/m"], f"{REACTION}_y [end]": [3e-5, "N/m"]}
    new = {f"{REACTION}_x [middle]": [8e-6, "N/m"], f"{REACTION}_y [end]": [-2e-6, "N/m"]}

    assert len(_differences(_record(old), _record(new))) == 2


def test_the_size_that_a_record_keeps_says_which_forces_are_zeros() -> None:
    old = {f"{REACTION}_x [middle]": [5e-6, "N/m"], f"{REACTION}_y [end]": [3e-5, "N/m"]}
    new = {f"{REACTION}_x [middle]": [8e-6, "N/m"], f"{REACTION}_y [end]": [-2e-6, "N/m"]}
    loaded = new | {f"{REACTION}_y [end]": [5.0, "N/m"]}
    size = {"scales": {"main.1.solid.reaction_force": [7e6, "N/m"]}}

    assert _differences(_record(old) | size, _record(new) | size) == []
    assert len(_differences(_record(old) | size, _record(new))) == 2  # both have to say it
    [found] = _differences(_record(old) | size, _record(loaded) | size)
    assert "_y [end]" in found.what


def test_a_record_keeps_the_mass_of_a_body_and_the_force_of_a_held_one() -> None:
    mode = {"study": "notes", "step": 1, "physics": "solid", "mode": 7, "eigenvalue": 3e7}
    manifest = {"modes": [mode | {"total_mass": 0.168, "mass_unit": "kg"}]}
    mass = baseline.manifest_scales(manifest)
    assert mass == {"notes.1.solid.effective_mass": [0.168, "kg"]}

    path = "benchmarks/validation/thermal_stress_reference/strip.yaml"
    run = baseline._Solved("done", 1.0, scales=mass)
    kept = baseline.record(_case(path=path), [run], {})["scales"]

    assert kept["notes.1.solid.effective_mass"] == [0.168, "kg"]
    # 210 GPa x 1.248e-5 1/K x 280 K over 10 mm
    assert kept["main.1.solid.reaction_force"] == pytest.approx([7.33824e6, "N/m"])
    assert "scales" not in baseline.record(_case(), [baseline._Solved("done", 1.0)], {})


def test_a_series_of_one_step_has_the_size_of_that_step() -> None:
    def record(value: float) -> dict[str, Any]:
        across = {"history.shedding_step2_flow.velocity [back, 1, max]": [value, "m/s"]}
        return _record(across | {"field.shedding.2.flow.velocity [max]": [2.0, "m/s"]})

    assert _differences(record(4e-15), record(1e-17)) == []
    assert len(_differences(record(4e-3), record(1e-17))) == 1


@pytest.mark.parametrize(
    ("model", "what", "size"),
    [
        ("cylinder_vortex_shedding@1.6.0", "history.shedding_step1_flow.velocity", 2.15),
        ("cylinder_vortex_shedding@1.6.0", "history.shedding_step2_flow.velocity", 2.15),
        ("solid.glockenspiel_bar@1.6.0", "mode.notes.1.solid.effective_mass", None),
        ("thermal_stress_reference.joint@1.6.0", "boundary.main.1.solid.reaction_force", None),
        ("thermal_stress_reference.pad@1.6.0", "boundary.main.1.solid.reaction_force", None),
        ("thermal_stress_reference.strip@1.6.0", "boundary.main.1.solid.reaction_force", None),
        ("multiphysics.thermal_stress_bar@1.0.0", "boundary.steady.1.heat.heat_flow", None),
    ],
)
def test_a_real_change_of_a_millionth_is_seen_where_the_saved_numbers_are_zeros(
    model: str, what: str, size: float | None
) -> None:
    file = baseline.STORE / "1.6.1" / f"{model}.json"
    old = json.loads(file.read_text(encoding="utf-8"))
    size = size or next(iter(old["scales"].values()))[0]
    zeros = [n for n in baseline.zeros(old["numbers"], old.get("scales")) if n.startswith(what)]
    assert zeros

    def found(before: float, now: float) -> list[bool]:
        """Whether each zero is seen to go from one value to another, one at a time."""
        seen = []
        for name in zeros:
            unit = old["numbers"][name][1]
            records = [
                old | {"numbers": old["numbers"] | {name: [v, unit]}} for v in (before, now)
            ]
            seen.append(any(d.what.startswith(name) for d in _differences(*records)))
        return seen

    assert not any(found(0.0, 1e-10 * size))  # rounding
    assert all(found(0.0, 1.5e-6 * size))  # a force, a mass or a flow appears
    assert all(found(1.5e-6 * size, 0.0))  # or goes
    assert all(found(size, size * (1 + 1.5e-6)))  # one as large as the size changes


def test_the_largest_difference_is_a_part_of_the_size_of_its_quantity() -> None:
    old = _record({"flow [hot]": [100.0, "W"], "flow [side]": [0.0, "W"], "zero": [0.0, "K"]})
    new = _record({"flow [hot]": [101.0, "W"], "flow [side]": [2.0, "W"], "zero": [0.0, "K"]})

    assert baseline.largest_difference(old, new) == (0.02, "flow [side]")
    assert baseline.largest_difference(old, old)[0] == 0.0


def test_the_measured_noise_widens_what_is_accepted() -> None:
    new = _record({"a": [1.009, "K"]})

    assert _differences(_record({"a": [1.0, "K", 0.001]}), new) == []
    assert len(_differences(_record({"a": [1.0, "K", 0.0001]}), new)) == 1


def test_another_mesh_status_unit_or_a_lost_number_is_said() -> None:
    old = _record({"a": [1.0, "K"], "b": [None, "K"]})

    assert "another mesh, 5 and 6 cells" in _differences(old, _record({}, cells=6))[0].what
    failed = _differences(old, _record({}, status="failed"))
    assert (failed[0].what, failed[0].reason) == ("done before, failed now: why", "")
    assert _differences(_record({}, status="failed"), old)[0].reason == "it is solved now"
    found = _differences(old, _record({"a": [1.0, "degC"], "c": [1.0, "K"]}))
    assert sorted(d.what for d in found) == [
        "a: [1.0, 'K'] before, [1.0, 'degC'] now",
        "b is gone",
    ]


def test_an_intended_change_explains_only_what_it_names() -> None:
    changes = [{"id": "von_mises", "affects": {"numbers": ["*stress*"]}}]
    old = _record({"stress [max]": [1.0, "Pa"], "force [x]": [1.0, "N"]})
    new = _record({"stress [max]": [2.0, "Pa"], "force [x]": [2.0, "N"]})

    reasons = {d.what.split()[0]: d.reason for d in _differences(old, new, changes=changes)}

    assert reasons == {"stress": "von_mises", "force": ""}


def test_the_changes_between_two_versions() -> None:
    entries = [{"version": v} for v in ("1.5.0", "1.6.0", "1.6.1", "next")]

    def between(old: str, new: str) -> list[str]:
        return [e["version"] for e in baseline.changes_between(entries, old, new)]

    assert between("1.5.0", "1.6.1") == ["1.6.0", "1.6.1"]
    assert between("1.6.1", "2.0.0") == ["next"]
    assert between("1.6.0", "candidate") == ["1.6.1", "next"]


def test_the_list_of_intended_changes_is_well_formed() -> None:
    entries = yaml.safe_load(baseline.CHANGES.read_text(encoding="utf-8"))["changes"]

    ids = [entry["id"] for entry in entries]
    assert len(set(ids)) == len(ids)
    for entry in entries:
        assert set(entry) <= {"id", "version", "change", "source", "affects"}
        assert entry["change"] and entry["source"]
        assert entry["version"] == "next" or len(baseline.number(entry["version"])) == 3
        assert set(entry.get("affects", {})) <= {"models", "numbers"}


def test_the_command_compares_two_folders(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for name, value in (("1.6.0", 1.0), ("1.6.1", 1.1)):
        (tmp_path / name).mkdir()
        for case in ("same", "moved"):
            numbers = {"a": [1.0 if case == "same" else value, "K"]}
            text = baseline.text_of(_record(numbers))
            (tmp_path / name / f"{case}.json").write_text(text, encoding="utf-8")

    assert baseline.main(["compare", str(tmp_path / "1.6.0"), str(tmp_path / "1.6.1")]) == 1

    said = capsys.readouterr().out
    assert "moved: a: 1 before, 1.1 now (0.1 K)" in said
    assert "1 of 2 models are the same; 1 differences to explain" in said


# ------------------------------------------------------------------------------ the migration
BEAM = """\
schema_version: 1
name: beam
geometry: {space: 3d, regions: [a], boundaries: [wall]}
materials:
  steel: {regions: a, properties: {youngs_modulus: 200 GPa, poissons_ratio: 0.3}}
physics:
  beam:
    type: solid_mechanics
    boundary_conditions:
      - {type: fixed, boundaries: wall}
studies:
  main: {steps: [{type: stationary}]}
"""


def test_a_model_of_1_x_opens_as_it_is_and_once_migrated(tmp_path: Path) -> None:
    assert baseline.not_opened(BEAM, tmp_path) == []


def test_why_a_model_does_not_open(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from omphys.interfaces import api

    [refused] = baseline.not_opened(BEAM.replace("boundaries: wall", "boundaries: top"), tmp_path)
    assert refused.startswith("refused: ") and "top" in refused
    new = BEAM.replace("schema_version: 1", "schema_version: 2")
    assert baseline.not_opened(new, tmp_path) == ["it is not a file of an older version"]

    real = api.migrate_text

    def degree_2(text: str) -> Any:  # the default of 2.0 in place of that of 1.x
        report = real(text)
        return dataclasses.replace(report, after=report.after.replace("degree: 1", "degree: 2"))

    monkeypatch.setattr(api, "migrate_text", degree_2)
    assert baseline.not_opened(BEAM, tmp_path) == ["another model once migrated"]


def test_a_refusal_counts_unless_it_is_meant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    case = _case()
    folder = tmp_path / case.folder
    folder.mkdir(parents=True)
    (folder / case.model).write_text(BEAM.replace("fixed", "glued"), encoding="utf-8")
    assert baseline.open_all([case], {"guide": BEAM}, tmp_path, "1.6.1", "2.0.0") == 1
    assert "a@1.0.0: refused: " in capsys.readouterr().out

    meant = {"id": "no_glue", "version": "2.0.0", "affects": {"numbers": ["status"]}}
    file = tmp_path / "changes.yaml"
    file.write_text(yaml.safe_dump({"changes": [meant]}), encoding="utf-8")
    monkeypatch.setattr(baseline, "CHANGES", file)
    assert baseline.open_all([case], {}, tmp_path, "1.6.1", "2.0.0") == 0
    assert "[no_glue]" in capsys.readouterr().out


def test_the_complete_models_of_the_guides_count_once() -> None:
    listed = "1. Write:\n\n   ```yaml\n" + "".join(f"   {x}\n" for x in BEAM.splitlines())
    page = f"```yaml\nphysics: {{}}\n```\n{listed}   ```\n"
    pages = [("v1.0.0", "docs/a.md", page), ("v1.1.0", "docs/a.md", page)]
    assert baseline.guide_models(pages) == {"docs/a.md#1@1.0.0": BEAM}
    assert baseline.guide_models([("v1.1.0", "docs/explanation/architecture.md", page)]) == {}
    same = [(tag, "docs/reference/model-file.md", page) for tag in ("v1.1.0", "v1.2.0")]
    assert baseline.guide_models(same) == {}
