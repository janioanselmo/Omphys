r"""The note about a state variable that is negative between its nodes (ADR 0042).

A slab of 10 mm held at 37 degC and at a hot temperature accumulates an Arrhenius dose, which
rises by orders of magnitude over a coarse cell; heat is removed in proportion to
:math:`e^{-\Omega}`, so where the quadratic interpolant of the dose is negative the slab is
falsely cooled. The run must say so on four cells and not on a mesh that resolves the dose, nor
with elements of degree 1, nor where the variable is read at its nodes only or may be negative.

Each check holds under ``mpirun -n 2``, with the same note.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [slab]
  boundaries: [cool, hot]
  source: {{primitive: interval, size: [10 mm], sides: {{cool: xmin, hot: xmax}}}}
mesh: {{max_size: {size} mm}}
parameters:
  body: 310.15 K
  slope: {slope!r} K/m
  perfusion: {perfusion} W/(m^3*K)
  frequency: 7.39e39 1/s
  activation: 30995 K
materials:
  tissue:
    regions: slab
    properties:
      thermal_conductivity: 0.469 W/(m*K)
      density: 1079 kg/m^3
      heat_capacity: 3540 J/(kg*K)
state_variables:
  dose:
    physics: heat
    initial: {initial}
    rate: "frequency*exp(-activation/temperature)"
{more}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    sources:
      - type: heat_source
        regions: slab
        power_density: {{expression: "-perfusion*exp(-{read})*(temperature - body)"}}
    boundary_conditions:
      - {{type: temperature, boundaries: cool, temperature: 310.15 K}}
      - {{type: temperature, boundaries: hot, temperature: {hot} K}}
    initial: {{temperature: {{expression: "body + slope*x"}}}}
studies:
  main:
    steps:
      - {{type: transient, span: {{end: {end} s, step: 5 s}}, scheme: crank_nicolson}}
output:
  region_integrals:
    warmth: {{expression: temperature, operation: mean, physics: heat}}
"""

Solve = Callable[..., tuple[list[str], float]]


@pytest.fixture
def solve(write_model: Callable[[str, str], Path], shared_dir: Path) -> Solve:
    """Run the slab; return the notes about values between the nodes and the mean temperature.

    The notes are the same on every process.
    """

    def slab(name: str, **given: object) -> tuple[list[str], float]:
        hot = given.get("hot", 363.15)
        assert isinstance(hot, float)
        values: dict[str, object] = {
            "hot": hot,
            "slope": (hot - 310.15) / 0.01,
            "end": 10,
            "size": 2.5,
            "perfusion": 100,  # weak, so that the coarse mesh does not stop Newton's method
            "initial": 0,
            "more": "",
            "read": "dose",
        }
        path = write_model(name, MODEL.format(name=name, **{**values, **given}))
        report = run(path, shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        found = [n for n in report.manifest["engine"].get("notes", []) if "between them" in n]
        from mpi4py import MPI

        assert MPI.COMM_WORLD.bcast(found, root=0) == found
        means = {q["value"] for q in report.manifest["region_quantities"] if q["name"] == "warmth"}
        [mean] = means  # of the only region and of the whole domain
        return found, float(mean)

    return slab


def test_a_steep_dose_on_a_coarse_mesh_is_noted(solve: Solve) -> None:
    [note], _ = solve("coarse")
    print(note)
    assert note.startswith("WARNING: state variable dose (physics heat)")
    found = re.search(r"down to (\S+) at t = (\S+) s, when .* \(first at t = (\S+) s\)", note)
    assert found is not None
    lowest, time, since = map(float, found.groups())
    assert lowest == pytest.approx(-0.065, rel=0.05)
    assert (time, since) == (10, 5)


def test_the_note_comes_where_the_result_is_wrong(solve: Solve) -> None:
    """With strong cooling the coarse mesh is several kelvin off, and the run says so."""
    strong = {"hot": 361.65, "perfusion": 58730, "end": 60}
    [note], coarse = solve("cooled", **strong)
    none, fine = solve("cooled_fine", size=0.3125, **strong)
    print(note, f"mean temperature {coarse} K, on a fine mesh {fine} K")
    assert none == []
    assert abs(coarse - fine) > 0.5


@pytest.mark.parametrize(
    ("name", "given"),
    [
        ("fine", {"size": 0.3125}),
        ("degree_1", {"more": "    degree: 1"}),
        ("read_at_nodes", {"more": "    coupling: implicit"}),
        ("may_be_negative", {"initial": -1}),
        ("not_read", {"read": "1"}),
    ],
)
def test_no_note_where_nothing_is_wrong(name: str, given: dict[str, object], solve: Solve) -> None:
    assert solve(name, **given)[0] == []
