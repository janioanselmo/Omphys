"""A monolithic group with equations far smaller than its prescribed values (ADR 0029).

Each physics' rows were judged on a scale with the prescribed values in it, in volts: below
about 1e-10 S/m the equations of the potential, in amperes, passed unsolved as soon as Newton's
method stopped by those of the heat. The run said "ok" with a wrong potential. So did a
permittivity, always that small, and the diffusivity of a liquid.

A plate between two electrodes is heated by ``Q``, so that ``T - 300 K = Q x (L - x) / (2 k)``,
and its conductivity ``S (1 + (T - 300 K) / (50 K))`` is ``S (2 - w^2)`` with ``w = 2 x/L - 1``.
The current is uniform, and the potential ``U (1 - atanh(w/sqrt(2)) / atanh(1/sqrt(2))) / 2``,
whatever ``S`` is. ``U`` keeps the Joule heat negligible.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Rows = Callable[[Path], list[dict[str, str]]]
Write = Callable[[str, str], Path]

HEAD = """\
schema_version: 1
name: small_rows
geometry:
  space: 2d
  regions: [body]
  boundaries: [left, right]
  source: {primitive: rectangle, size: [10 mm, 2 mm], sides: {left: xmin, right: xmax}}
mesh: {max_size: 0.5 mm}
materials:
  m:
    regions: body
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 1000 J/(kg*K)
      PROPERTY: {expression: "SIZE*(1 + (temperature - 300[K])/50[K])"}
physics:
  a:
    type: TYPE
    discretization: {degree: 2}
    initial: {KIND: 0 UNIT}
    boundary_conditions:
      - {type: KIND, boundaries: left, KIND: VALUE}
      - {type: KIND, boundaries: right, KIND: 0 UNIT}
  heat:
    type: heat_transfer
    discretization: {degree: 2}
    initial: {temperature: 300 K}
    boundary_conditions:
      - {type: temperature, boundaries: [left, right], temperature: 300 K}
    sources: [{type: heat_source, power_density: {expression: "POWER"}}]
"""
TAIL = """\
studies: {main: {steps: [STEP]}}
probes: {quarter: {point: [2.5 mm, 1 mm]}}
"""
JOULE = "couplings: {j: {type: joule_heating, physics: {electric: a, heat: heat}}}\n"
MONOLITHIC = "coupling_strategy: monolithic, solver: {linear_solver: SOLVER}"
SEGREGATED = (
    "coupling: {tolerance: 1e-10, max_iterations: 100}, solver: {relative_tolerance: 1e-10}"
)
STATIONARY = "{type: stationary, HOW}"
TRANSIENT = "{type: transient, span: {end: 2000 s, step: 500 s}, HOW}"
ADAPTIVE = "{type: transient, span: {end: 20 s, step: 5 s}, adaptive: {tolerance: 1e-2}, HOW}"

W, ROOT = -0.5, math.sqrt(2)
EXACT = 0.5 * (1 - math.atanh(W / ROOT) / math.atanh(1 / ROOT))

# type, property, its size, prescribed quantity, its unit
ELECTRIC = ("electric_currents", "electrical_conductivity", "S/m", "electric_potential", "V")
PHYSICS = {
    "electrostatics": ("electrostatics", "relative_permittivity", "", "electric_potential", "V"),
    "species": ("species_transport", "diffusivity", "m^2/s", "concentration", "mol/m^3"),
}


def _model(physics: tuple[str, ...], size: float, value: float, power: str, step: str) -> str:
    kind, name, unit, quantity, field_unit = physics
    text = HEAD + (JOULE if kind == "electric_currents" else "") + TAIL
    if kind != "species_transport":  # only what is stored has a start
        text = text.replace("    initial: {KIND: 0 UNIT}\n", "")
    return (
        text.replace("PROPERTY", name)
        .replace("SIZE", f"{size!r}[{unit}]" if unit else repr(size))
        .replace("TYPE", kind)
        .replace("KIND", quantity)
        .replace("VALUE", f"{value!r} {field_unit}")
        .replace("UNIT", field_unit)
        .replace("POWER", power)
        .replace("STEP", step)
    )


@pytest.fixture
def solve(write_model: Write, shared_dir: Path, probe_rows: Rows) -> Callable[..., list[float]]:
    """Run a model and return the field of ``a`` at the probe, at every instant."""

    def solved(name: str, text: str) -> list[float]:
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        rows = probe_rows(shared_dir / name / "main_a_probes.csv")
        return [float(list(row.values())[-1]) for row in rows]

    return solved


@pytest.mark.parametrize(
    "size", [1e-14, 1e-12, 1e-11, 1e-10, 1e-9, 1e-8, 1e-6, 1e-4, 1e-2, 1.0, 1e4, 1e8]
)
def test_the_potential_does_not_depend_on_the_size_of_the_conductivity(
    size: float, solve: Callable[..., list[float]]
) -> None:
    value = min(1.0, math.sqrt(1e-6 / size))
    step = STATIONARY.replace("HOW", MONOLITHIC).replace("SOLVER", "direct")
    text = _model(ELECTRIC, size, value, "4e6[W/m^3]", step)
    [potential] = solve(f"size_{size:g}", text)
    assert potential / value == pytest.approx(EXACT, rel=2e-6)


@pytest.mark.parametrize("name", sorted(PHYSICS))
@pytest.mark.parametrize(
    ("step", "solver"),
    [(STATIONARY, "direct"), (STATIONARY, "iterative"), (TRANSIENT, "direct")],
    ids=["direct", "iterative", "transient"],
)
def test_a_small_row_agrees_with_the_segregated_group(
    name: str, step: str, solver: str, solve: Callable[..., list[float]]
) -> None:
    """Each physics reads the other: the heat source follows the field of the first."""
    physics, size = PHYSICS[name], {"electrostatics": 80.0, "species": 1e-9}[name]
    power = f"4e6[W/m^3]*{physics[3]}/1[{physics[4]}]"
    found = {}
    for strategy, how in (("mono", MONOLITHIC.replace("SOLVER", solver)), ("seg", SEGREGATED)):
        label = f"{name}_{strategy}_{solver}_{step[7:12]}"
        found[strategy] = solve(label, _model(physics, size, 1.0, power, step.replace("HOW", how)))
    assert found["mono"] == pytest.approx(found["seg"], rel=1e-6, abs=1e-9)


def test_a_small_row_with_adaptive_steps(solve: Callable[..., list[float]]) -> None:
    """The accepted steps are those of a conductivity of ordinary size."""
    step = ADAPTIVE.replace("HOW", MONOLITHIC).replace("SOLVER", "direct")
    ends = []
    for size in (1e-13, 1e-6):
        values = solve(f"adaptive_{size:g}", _model(ELECTRIC, size, 1.0, "4e6[W/m^3]", step))
        ends.append(values[-1])
    assert ends[0] == pytest.approx(ends[1], rel=1e-7)
    assert abs(ends[0] - 0.75) > 1e-2  # not the potential of a cold plate


def test_a_linear_solver_that_leaves_a_small_row_unsolved_warns(
    solve: Callable[..., list[float]], recwarn: pytest.WarningsRecorder
) -> None:
    """The field split stops by the residual of all the rows, whose size is that of the heat."""
    physics, power = PHYSICS["electrostatics"], "4e6[W/m^3]*electric_potential/1[V]"
    found = {}
    for solver in ("direct", "fieldsplit"):
        step = STATIONARY.replace("HOW", MONOLITHIC).replace("SOLVER", solver)
        [found[solver]] = solve(f"with_{solver}", _model(physics, 80.0, 1.0, power, step))
    from mpi4py import MPI

    assert abs(found["fieldsplit"] - found["direct"]) > 1e-3
    said = [str(w.message) for w in recwarn if "the equations of some physics" in str(w.message)]
    assert len(said) == (1 if MPI.COMM_WORLD.rank == 0 else 0)
    assert all("physics a, heat (monolithic)" in message for message in said)
