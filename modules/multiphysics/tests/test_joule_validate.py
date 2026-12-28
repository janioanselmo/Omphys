"""Joule heating through ``omphys validate`` (ADR 0018): plan notes and located problems."""

from __future__ import annotations

from importlib.metadata import entry_points
from pathlib import Path

import pytest
from typer.testing import CliRunner

from omphys.domain.modules import ModuleKind
from omphys.interfaces.api import installed_modules, validate
from omphys.interfaces.cli.main import app
from omphys_multiphysics import MANIFEST
from omphys_multiphysics.domain import JOULE_HEATING

MODEL = """\
schema_version: 1
name: wire
geometry:
  space: 1d
  regions: [wire, air]
  boundaries: [terminal, ground_end]
  source:
    primitive: interval
    layers: {{wire: 5 cm, air: 5 cm}}
    sides: {{terminal: xmin, ground_end: xmax}}
materials:
  m:
    regions: [wire, air]
    properties:
      thermal_conductivity: 50 W/(m*K)
      electrical_conductivity: {sigma}
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {{type: electric_potential, boundaries: terminal, electric_potential: 1 V}}
      - {{type: ground, boundaries: ground_end}}
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [terminal, ground_end], temperature: 300 K}}
couplings:
{couplings}
studies:
  main:
    steps:
{steps}
"""

JOULE = "  joule: {type: joule_heating, physics: {electric: electric, heat: heat}}"
SIGMA_T = "{table: {temperature: [300 K, 400 K], value: [1e6 S/m, 6e5 S/m]}}"
CAPACITY = "\n      density: 8900 kg/m^3\n      heat_capacity: 385 J/(kg*K)"


def _validate(tmp_path: Path, **values: str) -> tuple[bool, list[str], list[str]]:
    fields = {"sigma": "1e6 S/m", "couplings": JOULE, "steps": "      - {type: stationary}"}
    fields.update(values)
    path = tmp_path / "model.yaml"
    path.write_text(MODEL.format(**fields), encoding="utf-8")
    report = validate(path)
    return (
        report.ok,
        [str(p) for p in report.problems],
        [n.message for n in report.notes],
    )


def test_manifest_and_entry_points() -> None:
    assert MANIFEST.kind is ModuleKind.COUPLING
    assert set(MANIFEST.depends_on) == {"electric", "heat", "solid"}
    assert MANIFEST.couplings == ("electromagnetic_heating", "joule_heating", "thermal_expansion")
    names = {ep.name for ep in entry_points(group="omphys.couplings")}
    assert "joule_heating" in names
    assert "joule_heating" in {ep.name for ep in entry_points(group="omphys.fenicsx.couplings")}
    statuses = {s.manifest.name: s for s in installed_modules().statuses if s.manifest}
    assert statuses["multiphysics"].ok, statuses["multiphysics"].problems


def test_interface_reads_the_potential_and_writes_heat() -> None:
    assert [str(r) for r in JOULE_HEATING.writes] == ["heat"]
    assert [str(r) for r in JOULE_HEATING.reads] == ["electric.electric_potential"]
    assert JOULE_HEATING.role("heat").residual_unit == "W/m^3"


def test_one_way_plan_is_noted(tmp_path: Path) -> None:
    ok, problems, notes = _validate(tmp_path)
    assert ok, problems
    text = "\n".join(notes)
    assert "solves electric, then heat" in text
    assert "heat reads electric_potential from electric (coupling joule)" in text


def test_two_way_group_is_noted_with_its_settings(tmp_path: Path) -> None:
    steps = (
        "      - type: stationary\n"
        "        coupling: {tolerance: 1e-8, max_iterations: 12, relaxation: 0.8}"
    )
    ok, problems, notes = _validate(tmp_path, sigma=SIGMA_T, steps=steps)
    assert ok, problems
    text = "\n".join(notes)
    assert "coupled: electric + heat" in text
    assert "segregated (tolerance 1e-08, at most 12 iterations, relaxation 0.8)" in text


def test_monolithic_is_accepted_and_reported(tmp_path: Path) -> None:
    steps = "      - {type: stationary, coupling_strategy: monolithic}"
    ok, problems, notes = _validate(tmp_path, sigma=SIGMA_T, steps=steps)
    assert ok, problems
    text = "\n".join(notes)
    assert "coupled: electric + heat, monolithic (one Newton's method" in text, text


@pytest.mark.parametrize("sigma", ["1e6 S/m", SIGMA_T])
@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
def test_adaptive_steps_are_accepted_for_coupled_physics(
    tmp_path: Path, sigma: str, strategy: str
) -> None:
    steps = (
        "      - {type: stationary}\n"
        "      - type: transient\n"
        f"        coupling_strategy: {strategy}\n"
        "        span: {end: 1 s, step: 0.1 s}\n"
        "        adaptive: {tolerance: 1e-3}"
    )
    ok, problems, _ = _validate(tmp_path, sigma=sigma + CAPACITY, steps=steps)
    assert ok, problems


@pytest.mark.parametrize(("bound", "accepted"), [("1 mK", True), ("1 m", False)])
def test_an_absolute_tolerance_must_fit_a_coupled_field(
    tmp_path: Path, bound: str, accepted: bool
) -> None:
    # It bounds the fields of its unit (the temperature here) and leaves the others
    # relative (ADR 0028 note: a displacement and a temperature in one group).
    steps = (
        "      - {type: stationary}\n"
        "      - type: transient\n"
        "        span: {end: 1 s, step: 0.1 s}\n"
        f"        adaptive: {{tolerance: 1e-3, absolute_tolerance: {bound}}}"
    )
    ok, problems, _ = _validate(tmp_path, sigma=SIGMA_T + CAPACITY, steps=steps)
    assert ok is accepted, problems
    if not accepted:
        assert len(problems) == 1, problems
        assert "electric.electric_potential" in problems[0], problems


@pytest.mark.parametrize("acceleration", ["aitken", "anderson"])
def test_an_acceleration_is_noted(tmp_path: Path, acceleration: str) -> None:
    steps = (
        "      - type: stationary\n"
        f"        coupling: {{acceleration: {acceleration}, history: 3, relaxation: 0.5}}"
    )
    ok, problems, notes = _validate(tmp_path, sigma=SIGMA_T, steps=steps)
    assert ok, problems
    text = "\n".join(notes)
    expected = {
        "anderson": "anderson acceleration over 3 sweeps",
        "aitken": "aitken acceleration",
    }[acceleration]
    assert expected in text, text


@pytest.mark.parametrize(
    ("coupling", "message"),
    [
        ("{acceleration: broyden}", "acceleration"),
        ("{history: 0}", "history"),
    ],
)
def test_a_wrong_acceleration_is_refused(tmp_path: Path, coupling: str, message: str) -> None:
    steps = f"      - type: stationary\n        coupling: {coupling}"
    ok, problems, _ = _validate(tmp_path, sigma=SIGMA_T, steps=steps)
    assert not ok
    assert any(message in p for p in problems), problems


@pytest.mark.parametrize(
    ("couplings", "message"),
    [
        (
            "  joule: {type: joule_heating, physics: {electric: heat, heat: electric}}",
            "role electric needs a physics that solves electric_potential",
        ),
        (
            "  joule: {type: joule_heating, physics: {electric: electric, heat: flow}}",
            "role heat is bound to unknown physics flow",
        ),
        (
            "  joule: {type: joule_heating, physics: {electric: electric, heat: heat}, "
            "regions: [void]}",
            "unknown region void",
        ),
        (
            "  joule: {type: magnetism, physics: {electric: electric}}",
            "magnetism",
        ),
    ],
)
def test_coupling_problems_are_located(tmp_path: Path, couplings: str, message: str) -> None:
    ok, problems, _ = _validate(tmp_path, couplings=couplings)
    assert not ok
    assert any(message in p for p in problems), problems
    assert any("couplings" in p for p in problems), problems


def test_step_without_the_upstream_physics_is_refused(tmp_path: Path) -> None:
    steps = "      - {type: stationary, physics: [heat]}"
    ok, problems, _ = _validate(tmp_path, steps=steps)
    assert not ok
    assert any("add electric to this step or to an earlier one" in p for p in problems)


def test_cli_validate_prints_the_groups(tmp_path: Path) -> None:
    path = tmp_path / "model.yaml"
    path.write_text(
        MODEL.format(sigma=SIGMA_T, couplings=JOULE, steps="      - {type: stationary}"),
        encoding="utf-8",
    )
    result = CliRunner().invoke(app, ["validate", str(path)])
    assert result.exit_code == 0, result.output
    assert "coupled: electric + heat" in result.output


def test_cli_warns_about_coupling_settings_with_the_monolithic_strategy(tmp_path: Path) -> None:
    entry = "        coupling: {tolerance: 1e-8, max_iterations: 12}"
    steps = f"      - type: stationary\n        coupling_strategy: monolithic\n{entry}"
    text = MODEL.format(sigma=SIGMA_T, couplings=JOULE, steps=steps)
    line = text.splitlines().index(entry) + 1
    path = tmp_path / "model.yaml"
    path.write_text(text, encoding="utf-8")
    result = CliRunner().invoke(app, ["validate", str(path)])
    assert result.exit_code == 0, result.output  # a warning, not an error
    assert (
        f"model.yaml:{line}: studies.main.steps[0].coupling: coupling settings "
        "(tolerance, max_iterations) are those of the segregated loop; the monolithic "
        "strategy (set by the step) ignores them"
    ) in result.output, result.output


@pytest.mark.parametrize(
    ("duty", "problem"),
    [
        ("0.1", None),
        ("100 us * 1 kHz", None),  # pulse width times repetition rate: 0.1
        ('{expression: "0.5 + 0.5*sin(t/1[s])"}', None),
        ('{expression: "exp(-x/1[cm])"}', None),
        ("1.5", "duty_factor"),
        ("-0.1", "duty_factor"),
        ("1 s", "duty_factor"),
        ('{expression: "temperature/300[K]"}', "duty_factor"),
    ],
)
def test_duty_factor_is_a_fraction_in_space_and_time(
    tmp_path: Path, duty: str, problem: str | None
) -> None:
    couplings = JOULE.replace("heat: heat}}", f"heat: heat}}, duty_factor: {duty}}}")
    steps = "      - {type: transient, span: {end: 1 s, step: 0.5 s}}"
    capacity = MODEL.replace("50 W/(m*K)", "50 W/(m*K)" + CAPACITY)
    path = tmp_path / "model.yaml"
    text = capacity.format(sigma="1e6 S/m", couplings=couplings, steps=steps)
    text = text.replace(
        "  heat:\n    type: heat_transfer\n",
        "  heat:\n    type: heat_transfer\n    initial: {temperature: 300 K}\n",
    )
    path.write_text(text, encoding="utf-8")
    report = validate(path)
    problems = [str(p) for p in report.problems]
    if problem is None:
        assert report.ok, problems
    else:
        assert any(problem in p for p in problems), problems
