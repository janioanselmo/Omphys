"""What the validation says of the time steps and of the data that change in time.

None of these tests needs the solver package; the runs are in the integration tests of the
modules (``test_*_pulse*_in_time.py``).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.domain.study import Transient
from omphys.domain.time_data import MOST_STOPS, with_stops
from omphys.interfaces.api import validate

MODEL = """\
schema_version: 1
name: timed
geometry:
  space: 2d
  regions: [body]
  boundaries: [left, right]
materials:
  m:
    regions: body
    properties:
      density: 1000 kg/m^3
      thermal_conductivity: 1 W/(m*K)
      heat_capacity: 1000 J/(kg*K)
      electrical_conductivity: CONDUCTIVITY
physics:
  heat:
    type: heat_transfer
    initial: {temperature: 300 K}
    boundary_conditions: [{type: heat_flux, boundaries: left, heat_flux: FLUX}]
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: ground, boundaries: left}
      - {type: electric_potential, boundaries: right, electric_potential: VOLTAGE}
COUPLINGSstudies:
  main:
    steps:
STEPS"""
JOULE = """\
couplings:
  joule: {type: joule_heating, physics: {electric: electric, heat: heat}}
"""
FIXED = "      - {type: transient, span: {end: 100 s, step: 10 s}}\n"
ADAPTIVE = "      - {type: transient, span: {end: 100 s, step: 10 s}, adaptive: {}}\n"


def _pulse(unit: str) -> str:
    return (
        "{table: {time: [0 s, 14 s, 15 s], "
        f"value: [0 {unit}, 1 {unit}, 0 {unit}]}}, interpolation: previous}}"
    )


def _said(
    folder: Path,
    *,
    flux: str = "0 W/m^2",
    voltage: str = "1 V",
    conductivity: str = "1 S/m",
    steps: str = FIXED,
    couplings: str = "",
) -> tuple[list[str], list[str], Path]:
    text = MODEL.replace("FLUX", flux).replace("VOLTAGE", voltage).replace("STEPS", steps)
    text = text.replace("CONDUCTIVITY", conductivity).replace("COUPLINGS", couplings)
    path = folder / "model.yaml"
    path.write_text(text, encoding="utf-8")
    report = validate(path)
    assert report.ok, [str(p) for p in report.problems]
    return (
        [str(w) for w in report.warnings if " step" in str(w)],
        [str(n) for n in report.notes if "its time starts" in str(n)],
        path,
    )


def test_a_table_that_the_fixed_step_misses(tmp_path: Path) -> None:
    warnings, notes, _ = _said(tmp_path, flux=_pulse("W/m^2"))
    [warning] = warnings
    assert "physics.heat.boundary_conditions[0].heat_flux" in warning
    assert "study main, step 1: physics heat, boundary condition heat_flux: heat_flux" in warning
    assert "the time step of 10 s is too long for what the table does between 14 s and 15 s" in (
        warning
    )
    assert "the run does not see it" in warning
    assert "or adaptive, whose steps end where the table bends" in warning
    assert not notes
    assert not _said(tmp_path, flux=_pulse("W/m^2"), steps=ADAPTIVE)[0]
    assert not _said(tmp_path, flux=_pulse("W/m^2"), steps=FIXED.replace("10 s", "500 ms"))[0]


def test_a_physics_without_a_time_derivative(tmp_path: Path) -> None:
    """Alone, each instant of the potential is right by itself; what it heats is not."""
    assert not _said(tmp_path, voltage=_pulse("V"))[0]
    [warning] = _said(tmp_path, voltage=_pulse("V"), couplings=JOULE)[0]
    assert "physics electric, boundary condition electric_potential" in warning


def test_a_material_that_changes_in_time(tmp_path: Path) -> None:
    switched = '{expression: "if(t > 14[s] and t < 15[s], 1[S/m], 1e-9[S/m])"}'
    [warning] = _said(tmp_path, conductivity=switched, couplings=JOULE)[0]
    assert "electrical_conductivity: the time step of 10 s" in warning
    assert "what the expression does between 14 s and 15 s" in warning


def test_more_pulses_than_the_adaptive_steps_follow(tmp_path: Path) -> None:
    times = [f"{0.1 * i!r} s" for i in range(1000)]
    values = [f"{i % 2} W/m^2" for i in range(1000)]
    flux = f"{{table: {{time: {times}, value: {values}}}}}"
    [warning] = _said(tmp_path, flux=flux, steps=ADAPTIVE)[0]
    assert f"bends more than {MOST_STOPS} times" in warning
    assert "adaptive.max_step" in warning


def test_the_time_that_starts_again(tmp_path: Path) -> None:
    again = FIXED + FIXED
    _, [note], _ = _said(tmp_path, flux='{expression: "1[W/(m^2*s)]*t"}', steps=again)
    assert "study main, step 2: its time starts at 0 s, although step 1 ended at 100 s" in note
    assert "write span: start 100 s, end 200 s" in note
    follows = FIXED + "      - {type: transient, span: {start: 100 s, end: 200 s, step: 10 s}}\n"
    ramp = '{expression: "1[W/(m^2*s)]*t"}'
    assert not _said(tmp_path, flux=ramp, steps=follows)[1]
    assert not _said(tmp_path, steps=again)[1]
    between = FIXED + "      - {type: stationary, physics: [electric]}\n" + FIXED
    assert (
        "step 3: its time starts at 0 s, although step 1"
        in (_said(tmp_path, flux=ramp, steps=between)[1][0])
    )
    other = (
        "      - {type: transient, physics: [heat], span: {end: 100 s, step: 10 s}}\n"
        "      - {type: transient, physics: [electric], span: {end: 100 s, step: 10 s}}\n"
    )
    assert not _said(tmp_path, flux=ramp, steps=other)[1]


@pytest.mark.parametrize("couplings", ["", JOULE])
def test_the_stops_are_those_of_the_physics_solved_together(
    tmp_path: Path, couplings: str
) -> None:
    *_, path = _said(tmp_path, voltage=_pulse("V"), steps=ADAPTIVE, couplings=couplings)
    model = validate(path).model
    assert model is not None
    step = model.studies[0].steps[0]
    assert isinstance(step, Transient)
    assert with_stops(model, step, ["heat"]) is step
    stopped = with_stops(model, step, ["electric", "heat"])
    assert stopped == step
    assert isinstance(stopped, Transient)
    assert stopped.adaptive is not None
    assert stopped.adaptive.land_on == (14, 15)
