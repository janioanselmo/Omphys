"""Stage 3 of the PEF benchmark: the model builder and the comparison, on synthetic data.

The benchmark's scripts (``benchmarks/validation/pef_flow_chamber_reference``) are not a
package: they are loaded from their files under private names. Every value here is
made up (the reference's values are private and never in the repository); nothing
is solved.
"""

from __future__ import annotations

import csv
import importlib.util
import json
import math
import sys
from itertools import pairwise
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest
import yaml

CASE = Path(__file__).parents[3] / "benchmarks" / "validation" / "pef_flow_chamber_reference"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"pef_{name}", CASE / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


build = _load("build_models")
ep = _load("compare_ep")
Series = ep.Series

# Made-up pulse train: 3 pulses of 2 us every 50 us from 1 us, edges of 0.1 us.
STARTS = (1e-6, 51e-6, 101e-6)
WIDTH, EDGE, END = 2e-6, 0.1e-6, 151e-6
PULSES = ep.Pulses(STARTS, WIDTH, EDGE, END)


def gate(t: np.ndarray) -> np.ndarray:
    """The smoothed gate of the made-up train (the same polynomial as the model's)."""

    def step(x: np.ndarray) -> np.ndarray:
        y = np.clip(x / EDGE, -1, 1)
        return 0.5 + y * (15 / 16 - y**2 * (5 / 8 - 3 / 16 * y**2))

    return sum(step(t - t0) - step(t - t0 - WIDTH) for t0 in STARTS)


def times() -> np.ndarray:
    """Fine instants inside the pulses, coarse between (as the schedule makes them)."""
    parts = [np.linspace(t0 - 0.3e-6, t0 + WIDTH + 1e-6, 331) for t0 in STARTS]
    return np.unique(np.concatenate([*parts, np.linspace(0, END, 31)]))


def charging(t: np.ndarray, peak: float = 1.5, tau: float = 0.1e-6) -> np.ndarray:
    """A voltage that follows the gate with a lag (a membrane charging)."""
    out = np.zeros_like(t)
    g = gate(t)
    for i in range(1, t.size):
        a = math.exp(-(t[i] - t[i - 1]) / tau)
        out[i] = a * out[i - 1] + (1 - a) * peak * g[i]
    return out


def pores(t: np.ndarray) -> np.ndarray:
    """A density that grows by a decade in each pulse."""
    return 1e9 * 10 ** (np.clip((t[:, None] - np.array(STARTS)) / WIDTH, 0, 1).sum(axis=1))


# --------------------------------------------------------------------------- series


def test_series_sorts_drops_nan_and_keeps_the_last_repeated_instant() -> None:
    s = Series.of([2.0, 1.0, 2.0, 3.0, math.nan], [20.0, 10.0, 21.0, math.nan, 5.0])
    assert s.time.tolist() == [1.0, 2.0]
    assert s.value.tolist() == [10.0, 21.0]
    assert math.isnan(s.at(5.0)[0])
    assert s.at(1.5)[0] == pytest.approx(15.5)


def test_plateau_error_is_relative_and_ignores_the_edges() -> None:
    t = times()
    reference = Series.of(t, charging(t))
    assert ep.plateau_error(reference, reference, PULSES) == 0.0
    scaled = reference.map(lambda v: 1.004 * v)
    assert ep.plateau_error(scaled, reference, PULSES) == pytest.approx(0.004)
    # A slower charging (time constant 10 % longer) is over before the plateau.
    slower = Series.of(t, charging(t, tau=0.11e-6))
    assert abs(ep.plateau_error(slower, reference, PULSES)) < 2e-3
    assert ep.verdict(ep.plateau_error(scaled, reference, PULSES), ep.TOL_VOLTAGE) == "pass"
    worse = reference.map(lambda v: 0.98 * v)
    assert ep.verdict(ep.plateau_error(worse, reference, PULSES), ep.TOL_VOLTAGE) == "FAIL"


def test_log_differences_at_the_ends_of_the_pulses() -> None:
    t = times()
    reference = Series.of(t, pores(t))
    found = reference.map(lambda n: n * 10**0.03)
    diffs = ep.log_differences(found, reference, [*PULSES.ends(), END])
    assert diffs == pytest.approx([0.03] * 4)
    assert ep.log_differences(found, reference, []) == []


def test_time_integral_and_its_relative_error() -> None:
    t = np.linspace(0.0, 2.0, 5)
    ramp = Series.of(t, t)  # integral over [0.25, 1.75] = (1.75^2 - 0.25^2)/2 = 1.5
    assert ep.time_integral(ramp, 0.25, 1.75) == pytest.approx(1.5)
    assert ep.integral_error(ramp.map(lambda v: 1.02 * v), ramp) == pytest.approx(0.02)
    zero = Series.of(t, 0 * t)
    assert ep.integral_error(ramp, zero) == pytest.approx(2.0)  # absolute when 0


def test_crossings_up_and_down_in_each_window() -> None:
    t = times()
    reference = Series.of(t, charging(t))
    late = Series.of(t + 10e-9, charging(t))  # the same curve, 10 ns later
    pairs = ep.crossings(reference, 1.0, PULSES.windows())
    assert len(pairs) == 3
    for (up, down), t0 in zip(pairs, STARTS, strict=True):
        assert t0 - EDGE < up < t0 + WIDTH / 2 < down < t0 + WIDTH + 1e-6
    error, unpaired = ep.crossing_error(late, reference, 1.0, PULSES.windows())
    assert unpaired == 0
    assert error == pytest.approx(10e-9, rel=1e-6)
    # A level the found series never reaches leaves the reference's crossings unpaired.
    low = reference.map(lambda v: 0.5 * v)
    assert ep.crossing_error(low, reference, 1.0, PULSES.windows())[1] == 6


def test_reset_differences_read_the_reference_after_the_instant() -> None:
    memory = Series.of([0.0, 1.0, 1.0 + 1e-9, 2.0, 2.0 + 1e-9, 3.0], [1, 1, 10, 10, 1e3, 1e3])
    resets = Series.of([1.0, 2.0], [10 * 10**0.01, 1e3])
    assert ep.reset_differences(resets, memory) == pytest.approx([0.01, 0.0])
    after_the_end = Series.of([5.0], [1.0])
    assert ep.reset_differences(after_the_end, memory) == []


def test_compare_series_passes_itself_and_flags_each_kind_of_error() -> None:
    t = times()
    vm = Series.of(t, charging(t))
    nt = Series.of(t, pores(t))
    fraction = Series.of(t, np.clip(gate(t), 0, 1) * 0.3)
    reference = {
        "vm_pole": vm,
        "vm_max": vm.map(lambda v: 1.1 * v),
        "nt_pole": nt,
        "membrane_frac_D2": fraction,
        "membrane_mean_logNt": nt.map(lambda n: np.log10(1 + n / 1e9)),
    }
    rows = ep.compare_series(reference, reference, PULSES, (0.5, 1.0))
    assert {row.quantity for row in rows} >= set(reference)
    assert all(ep.verdict(row.error, row.tolerance) in ("pass", "-") for row in rows)
    found = dict(reference)
    found["nt_pole"] = nt.map(lambda n: 2 * n)  # log10 2 = 0.3
    found["membrane_frac_D2"] = fraction.map(lambda f: f + 0.03)
    failed = {
        (row.quantity, row.measure.split(",")[0])
        for row in ep.compare_series(found, reference, PULSES, (0.5, 1.0))
        if ep.verdict(row.error, row.tolerance) == "FAIL"
    }
    assert ("nt_pole", "log10 at pulse ends and end") in failed
    assert ("membrane_frac_D2", "every instant") in failed
    assert ("membrane_frac_D2", "integral in time") in failed
    assert not any(name.startswith("vm") for name, _ in failed)


# --------------------------------------------------------------------------- files


def _write(path: Path, header: list[str], rows: list[list[object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(header)
        writer.writerows(rows)


def _fake_run(folder: Path) -> None:
    """Two transient steps of a run with two angles (0 and 90 degrees)."""
    folder.mkdir(parents=True)
    probes = ["time [s]", "probe", "index", "r [m]", "z [m]"]
    for step, instants in ((1, (0.0, 1e-6)), (2, (1e-6, 2e-6))):
        stem = f"pulses_step{step}_electric"
        rows, pore_rows, region_rows, aggregate_rows = [], [], [], []
        for t in instants:
            s = t / 1e-6  # 0, 1, 2
            for angle, scale in ((0, 1.0), (90, 0.0)):
                vm, vw = 1.5 * s * scale, 0.01 * s * scale
                rows.append([t, f"membrane_out_{angle:03d}", 0, 0, 0, vm + vw / 2])
                rows.append([t, f"membrane_in_{angle:03d}", 0, 0, 0, vw / 2])
                rows.append([t, f"wall_out_{angle:03d}", 0, 0, 0, vm + 3 * vw / 2])
                pore_rows.append([t, f"membrane_mid_{angle:03d}", 0, 0, 0, 1e9 * (1 + scale * s)])
                pore_rows.append([t, f"wall_mid_{angle:03d}", 0, 0, 0, ""])
            pore_rows.append([t, "pole_membrane", 0, 0, 0, 1e9 * (1 + s)])
            for name, region in ep.REGIONS:
                region_rows.append([t, name, region, "1", 0.1 * s])
                region_rows.append([t, name, "", "1", 0.1 * s])
            for which, value in (("max", 1e9 * (1 + s)), ("mean", 1e9 * (1 + s / 2))):
                aggregate_rows.append([t, f"Nt_{which}", "membrane", "1/m^2", value])
        _write(folder / f"{stem}_probes.csv", [*probes, "electric_potential [V]"], rows)
        _write(folder / f"{stem}_Nt_probes.csv", [*probes, "Nt [1/m^2]"], pore_rows)
        regions = ["time [s]", "quantity", "region", "unit", "value"]
        _write(folder / f"{stem}_regions.csv", regions, region_rows)
        _write(folder / f"{stem}_Nt_regions.csv", regions, aggregate_rows)
    events = [
        {
            "study": "pulses",
            "event": "memory",
            "variable": "N_eq",
            "time_s": 1.5e-6,
            "value": 2.5e9,
        }
    ]
    (folder / "manifest.json").write_text(
        json.dumps({"engine": {"events": events}}), encoding="utf-8"
    )


def test_read_run_joins_the_steps_and_builds_every_series(tmp_path: Path) -> None:
    _fake_run(tmp_path / "point_000")
    run = ep.read_run(tmp_path / "point_000")
    assert run.theta.tolist() == [0.0, 90.0]
    assert run.vm_pole.time.tolist() == [0.0, 1e-6, 2e-6]  # the shared instant once
    assert run.vm_pole.value == pytest.approx([0.0, 1.5, 3.0])
    assert run.vw_pole.value == pytest.approx([0.0, 0.01, 0.02])
    assert run.vm_max.value == pytest.approx([0.0, 1.5, 3.0])
    assert run.nt_pole.value == pytest.approx([1e9, 2e9, 3e9])
    assert run.nt_max.value == pytest.approx([1e9, 2e9, 3e9])
    assert run.regions["wall_frac_vw_high"].value == pytest.approx([0.0, 0.1, 0.2])
    assert run.resets.time.tolist() == [1.5e-6]
    profile = run.profile_at("vm", 1.5e-6)
    assert profile is not None
    assert profile == pytest.approx([2.25, 0.0])
    assert run.profile_at("nt", 5e-6) is None
    quantities = ep.run_quantities(run, 1e9)
    assert quantities["logNt_max"].value == pytest.approx(np.log10([2, 3, 4]))


def test_read_run_takes_the_pointwise_largest_values_when_written(tmp_path: Path) -> None:
    folder = tmp_path / "point_000"
    _fake_run(folder)
    regions = folder / "pulses_step2_electric_regions.csv"
    with regions.open("a", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        for t, value in ((1e-6, 0.012), (2e-6, 0.024)):
            writer.writerow([t, "wall_max_vw", "wall", "V", value])
            writer.writerow([t, "membrane_max_vm", "membrane", "V", 1.6 * t / 1e-6])
    run = ep.read_run(folder)
    assert run.vw_max.value == pytest.approx([0.012, 0.024])
    assert run.vm_max.value == pytest.approx([1.6, 3.2])
    assert run.vw_max_jump.value == pytest.approx([0.0, 0.01, 0.02])
    quantities = ep.run_quantities(run, 1e9)
    assert quantities["vm_max_jump"].value == pytest.approx([0.0, 1.5, 3.0])


@pytest.mark.parametrize("sigma_membrane", [3e-7, 0.6])
def test_layered_sphere_shell_max_is_the_largest_field_over_the_shell(
    sigma_membrane: float,
) -> None:
    micro = _load("compare_micro")
    radii = (4e-6, 3.78e-6, 3.772e-6)
    sphere = micro.LayeredSphere(radii, (0.7, 0.02, sigma_membrane, 0.6), 3e5)
    theta = np.linspace(0, np.pi / 2, 181)
    for shell in (1, 2):
        outer, inner = radii[shell - 1], radii[shell]
        rho = np.linspace(inner * (1 + 1e-12), outer * (1 - 1e-12), 201)
        brute = max(float(np.max(sphere.field_norm(r, theta))) for r in rho)
        assert sphere.shell_max(shell) == pytest.approx(brute * (outer - inner), rel=1e-6)
    if sigma_membrane > 0.1:  # porated: the current crosses the wall, radial, ~1/r^2
        _, middle = sphere.shell_voltages(1, np.array([0.0]))
        assert sphere.shell_max(1) > 1.04 * middle[0]


def test_e5_tables_columns_by_prefix_and_profiles(tmp_path: Path) -> None:
    header = [
        "t (s)",
        "t (us)",
        "Vm_pole=ec.normE*d_m at (0,1um) (V) [pdom1]",
        "Nt_pole at (0,1um) (1/m^2) [pdom3=ppb3]",
        "N_eq (1/m^2)",
        "aveop_mem(H_D2)",
        "maxop_mem(logNt)",
        "Nt_pole probe ppb3 (1/m^2)",  # the grid's copy of the model's probe: not matched
    ]
    rows = [[0, 0, "nan", 1e9, 1e9, 0, 0.3, 1e9], [1e-6, 1, 1.5, 2e9, 1e9, 0.1, 0.5, 2e9]]
    _write(tmp_path / "e5_case01_base_steps.csv", header, rows)
    _write(tmp_path / "e5_case01_base_grid.csv", header, rows)
    _write(tmp_path / "e5_case01_fine_steps.csv", header, rows)
    found = ep.e5_tables(tmp_path, "case01")
    assert found == {
        "base": tmp_path / "e5_case01_base_grid.csv",
        "fine": tmp_path / "e5_case01_fine_steps.csv",
    }
    quantities = ep.e5_quantities(ep.read_table(found["base"]))
    assert set(quantities) == {"vm_pole", "nt_pole", "membrane_frac_D2", "logNt_max"}
    assert quantities["vm_pole"].time.tolist() == [1e-6]  # the nan row skipped
    profile_header = [
        "time label",
        "t (s)",
        "t (us)",
        "theta from top pole (deg)",
        "r (um)",
        "z (um)",
        "Vm=|E|*d_m (V)",
        "Nt (1/m^2)",
        "log10(Nt)",
    ]
    profile_rows = [
        ["mid", 1.5e-6, 1.5, theta, 0, 0, 2.25 * math.cos(math.radians(theta)), 2.5e9, 9.4]
        for theta in np.arange(0.0, 90.5, 0.5)
    ]
    _write(tmp_path / "e5_case01_base_profiles.csv", profile_header, profile_rows)
    profiles = ep.read_e5_profiles(tmp_path / "e5_case01_base_profiles.csv")
    assert list(profiles) == [1.5e-6]
    _fake_run(tmp_path / "run")
    rows_out = ep.compare_profiles(ep.read_run(tmp_path / "run"), profiles)
    vm_row, nt_row = rows_out
    assert vm_row.error == pytest.approx(0.0, abs=1e-12)
    # Nt at 1.5 us: 2.5e9 at the pole, 1e9 at 90 degrees, against 2.5e9 everywhere.
    assert nt_row.error == pytest.approx(math.log10(2.5))


def test_column_refuses_an_ambiguous_prefix() -> None:
    with pytest.raises(ValueError, match="more than one column"):
        ep.column({"Vm_a": np.zeros(1), "Vm_b": np.zeros(1)}, "Vm_")


def test_main_skips_without_the_private_parameters(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ep, "LOCAL", tmp_path / "parameters.local.yaml")
    ep.main([])
    assert "skipped" in capsys.readouterr().out


# --------------------------------------------------------------------------- the model


def test_schedule_is_contiguous_fine_in_the_windows_and_ends_on_the_events() -> None:
    events = [48e-6, 98e-6, 148e-6]
    segments = build.ep_schedule(list(STARTS), WIDTH, END, events, 10e-9, 5e-6)
    assert segments[0].start == 0.0
    assert segments[-1].end == END
    for a, b in pairwise(segments):
        assert a.end == b.start
    ends = {s.end for s in segments}
    assert all(any(abs(e - x) < 1e-18 for x in ends) for e in events)
    for s in segments:
        dt = 10e-9 if s.fine else 5e-6
        count = round((s.end - s.start) / s.step)
        assert s.step <= dt * (1 + 1e-9)
        assert count * s.step >= (s.end - s.start)  # the last step is not a sliver
        assert (count - 1) * s.step < (s.end - s.start)
    fine = [x for s in segments if s.fine for x in (s.start, s.end)]
    windows = [x for t0 in STARTS for x in (t0 - 0.3e-6, t0 + WIDTH + 1e-6)]
    assert fine == pytest.approx(windows, abs=1e-15)


def test_schedule_takes_the_edge_step_on_the_rising_edges() -> None:
    events = [48e-6, 98e-6, 148e-6]
    segments = build.ep_schedule(list(STARTS), WIDTH, END, events, 10e-9, 5e-6, dt_edge=1e-9)
    for a, b in pairwise(segments):
        assert a.end == b.start
    edges = [s for s in segments if s.edge]
    assert [x for s in edges for x in (s.start, s.end)] == pytest.approx(
        [x for t0 in STARTS for x in (t0 - build.EP_EDGE[0], t0 + build.EP_EDGE[1])], abs=1e-15
    )
    assert all(s.fine and s.step <= 1e-9 * (1 + 1e-9) for s in edges)
    assert all(s.step > 1e-9 for s in segments if not s.edge)


def test_heaviside_expands_to_the_smoothed_step() -> None:
    from omphys.domain.expressions import Expression, constant_value

    text = build.expand_heaviside("2*HEAVISIDE(log(1 + 3)/log(10) - 0.5, max(0.1, 0.05))")
    assert "HEAVISIDE" not in text
    y = (math.log10(4) - 0.5) / 0.1
    y = min(1.0, max(-1.0, y))
    step = 0.5 + y * (15 / 16 - y**2 * (5 / 8 - 3 / 16 * y**2))
    assert constant_value(Expression.parse(text)) == pytest.approx(2 * step, rel=1e-14)
    with pytest.raises(ValueError, match="two arguments"):
        build.expand_heaviside("HEAVISIDE(1)")


MADE_UP = {
    "parameters": {
        "H_channel": "2 mm",
        "sigma": "1 S/m",
        "t_start": "1 us",
        "w_pulse": "2 us",
        "edge_smoothing": "0.1 us",
        "n_pulses": 3,
    },
    "micro": {
        "R_cell": "5 um",
        "d_wall": "0.1 um",
        "d_membrane": "5 nm",
        "r_micro": "25 um",
        "sigma_wall": "0.05 S/m",
        "sigma_membrane": "1e-6 S/m",
        "sigma_cytoplasm": "0.5 S/m",
        "eps_medium": 80,
        "eps_wall": 40,
        "eps_membrane": 5,
        "eps_cytoplasm": 60,
    },
    "electroporation": {
        "r_pore": "1 nm",
        "w0_pore": 3.0,
        "n_pore": 0.2,
        "q_elementary": "1.6e-19 C",
        "k_boltzmann": "1.4e-23 J/K",
        "alpha_ep": "2e9 1/(m^2*s)",
        "V_ep": "0.2 V",
        "q_ep": 2.0,
        "N0": "1e9 1/m^2",
        "N_eq0": "1e9 1/m^2",
        "memory_lead": "2 us",
        "Nt0": "1e9 1/m^2",
        "logNt_D2": 2,
        "logNt_D4": 4,
        "logNt_D6": 6,
        "smooth_D": 0.1,
        "Vm_low": "0.4 V",
        "Vm_high": "0.8 V",
        "Vw_low": "0.4 V",
        "Vw_high": "0.8 V",
        "smooth_V": 0.01,
    },
    "cases": {
        "case01": {"V_applied": "100 V", "f_rep": "20 kHz", "T_cell": "300 K"},
        "case03": {"V_applied": "200 V", "f_rep": "20 kHz", "T_cell": "310 K"},
    },
}


def test_model_text_expands_every_placeholder_into_parseable_expressions() -> None:
    from omphys.domain.expressions import Expression

    lengths = {"R_cell": 5.0, "d_wall": 0.1, "d_membrane": 0.005, "micro_distance": 50.0}
    text = build.ep_model_text("ep_L1", MADE_UP, lengths, "ep_L1.msh")
    for placeholder in ("MESH_FILE", "PULSE_GATE", "VM_REDUCED", "HEAVISIDE", "TIME_SCHEDULE"):
        assert placeholder not in text
    model = yaml.safe_load(text)
    assert model["name"] == "ep_L1"
    assert model["geometry"]["source"]["mesh"] == "ep_L1.msh"
    assert model["physics"]["electric"]["options"] == {"formulation": "electroquasistatic"}
    sigma = model["materials"]["membrane"]["properties"]["electrical_conductivity"]["expression"]
    integrals = model["output"]["region_integrals"]
    assert integrals["membrane_mean_sigma"]["expression"] == sigma
    potential = model["physics"]["electric"]["boundary_conditions"][0]["electric_potential"]
    texts = [sigma, potential["expression"], model["state_variables"]["Nt"]["rate"]]
    texts += [item["expression"] for item in integrals.values()]
    for expression in texts:
        Expression.parse(expression)  # syntax only: names stay names
    steps = model["studies"]["pulses"]["steps"]
    # 20 kHz: period 50 us, run to 151 us; events at 48, 98 and 148 us split the gaps.
    assert len(steps) == 3 + 4 + 3  # 3 windows, 4 gaps, one more step per event
    assert {s["scheme"] for s in steps} == {"crank_nicolson", "backward_euler"}
    assert model["events"]["memory"]["probe"] == "pole_membrane"
    assert model["sweep"] == {
        "parameters": {"V_applied": ["100 V", "200 V"], "T_cell": ["300 K", "310 K"]},
        "combine": "zip",
    }
    assert "membrane_out_090" in model["probes"]
    assert model["parameters"]["Sigma_p"].startswith("$(")
