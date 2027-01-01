"""A stiff body that only something far softer holds (ADR 0089, addendum of 2027-01-01).

Everything holds under ``mpirun -n 2``.

- **Three layers in series**, the middle one stiff: the closed form, at every contrast, also
  with periodic sides.
- **A block at the end of a slender soft arm**, which is statically determinate: the stress of the
  arm and the displacement do not depend on the stiffness of the block. Without the correction the
  displacement is off by 1.4 % at a contrast of 1e7 (steel on a soft gel has 1e8 and more).
- **A disk inside a softer one**, turned and moved with it: right as it was, to the last bit.
- **Never in silence** where it is not corrected: Newton's method and coupled groups.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.infrastructure.fenicsx import refinement
from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")

LAYERS = """schema_version: 1
name: layers
geometry:
  space: 2d
  regions: [a, core, b]
  boundaries: [left, right, top, bottom]
  source:
    shapes:
      ra: {primitive: rectangle, size: [1 mm, 1 mm]}
      rc: {primitive: rectangle, size: [1 mm, 1 mm], origin: [1 mm, 0 mm]}
      rb: {primitive: rectangle, size: [2 mm, 1 mm], origin: [2 mm, 0 mm]}
    regions: {a: ra, core: rc, b: rb}
    boundaries:
      left: ra.xmin
      right: rb.xmax
      top: [ra.ymax, rc.ymax, rb.ymax]
      bottom: [ra.ymin, rc.ymin, rb.ymin]
mesh: {max_size: 0.1 mm}
CONSTRAINTSmaterials:
  hard: {regions: core, properties: {youngs_modulus: HARD Pa, poissons_ratio: 0}}
  soft: {regions: [a, b], properties: {youngs_modulus: 1 kPa, poissons_ratio: 0}}
physics:
  s:
    type: solid_mechanics
    options: {stress_field: discontinuous}
    boundary_conditions:
      - type: prescribed_displacement
        boundaries: left
        displacement_x: 1 um
        displacement_y: 0 m
      - {type: fixed, boundaries: right}
SIDESstudies: {main: {steps: [{type: stationary}]}}
probes: {core: {point: [1.5 mm, 0.5 mm]}, soft: {point: [3 mm, 0.5 mm]}}
"""
ARM = """schema_version: 1
name: arm
geometry:
  space: 2d
  regions: [arm, core]
  boundaries: [left]
  INTERFACES
  source:
    shapes:
      a: {primitive: rectangle, size: [20 mm, 2 mm]}
      c: {primitive: rectangle, size: [1 cm, 1 cm], origin: [20 mm, -4 mm]}
    regions: {arm: a, core: c}
    boundaries: {left: a.xmin}
mesh: {max_size: 0.5 mm}
materials:
  hard:
    regions: core
    properties: {youngs_modulus: HARD Pa, poissons_ratio: 0.3THERMAL}
  soft:
    regions: arm
    properties: {youngs_modulus: 1 kPa, poissons_ratio: 0.3THERMAL}
physics:
  s:
    type: solid_mechanics_plane_stress
    discretization: {degree: 2}
    options: {stress_field: discontinuous, material_model: LAW}
    boundary_conditions:
      - {type: fixed, boundaries: left}
JOINT    sources:
      - {type: body_force, regions: core, force_density_y: LOAD}
MOREstudies: {main: {steps: [STEP]}}
probes: {core: {point: [25 mm, 1 mm]}, soft: {point: [10 mm, 0.5 mm]}}
"""
NOTE = "was lost in the round-off of the matrix"
STEADY = "{type: stationary}"

Solve = Callable[[str], tuple[Any, dict[tuple[str, str], Any]]]


@pytest.fixture
def solve(tmp_path: Path) -> Solve:
    """Run a model; return the report and the values of the probes by field and name."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    folder = Path(comm.bcast(str(tmp_path) if comm.rank == 0 else None, root=0))
    count = [0]

    def solved(text: str) -> tuple[Any, dict[tuple[str, str], Any]]:
        count[0] += 1
        file = folder / f"m{count[0]}.yaml"
        if comm.rank == 0:
            file.write_text(text, encoding="utf-8")
        comm.barrier()
        report = run(file, folder / file.stem)
        print(report.problems)
        values: dict[tuple[str, str], Any] = {}
        if report.ok:
            values = {
                (p.field, p.probe): [low for _, low, _ in p.components] or p.minimum
                for p in report.result.probes
            }
        return report, values

    return solved


def _layers(contrast: float, periodic: bool = False) -> str:
    roller = (
        "      - {type: prescribed_displacement, boundaries: [top, bottom], displacement_y: 0 m}\n"
    )
    sides = (
        "constraints:\n  up: {type: periodic, source: bottom, target: top, "
        "translation: [0 mm, 1 mm]}\n"
    )
    return (
        LAYERS.replace("HARD", repr(1e3 * contrast))
        .replace("CONSTRAINTS", sides if periodic else "")
        .replace("SIDES", "" if periodic else roller)
    )


def _arm(contrast: float, step: str = STEADY, **given: str) -> str:
    """Return the block of ``contrast`` times the stiffness of the arm that holds it."""
    words = {
        "LOAD": "1 N/m^3",
        "LAW": "linear_elastic",
        "INTERFACES\n  ": "",
        "JOINT": "",
        "THERMAL": "",
        "MORE": "",
        **given,
        "STEP": step,
        "HARD": repr(1e3 * contrast),
    }
    text = ARM
    for word, value in words.items():
        text = text.replace(word, value)
    return text


def _notes(report: Any) -> str:
    return "\n".join(str(note) for note in report.result.info.get("notes", []))


@pytest.mark.parametrize("periodic", [False, True])
@pytest.mark.parametrize("contrast", [1e9, 1e12, 1e15])
def test_a_stiff_layer_between_two_soft_ones(
    solve: Solve, contrast: float, periodic: bool
) -> None:
    """Two thirds of 1 um, and 1/3 um over 1 mm of strain: 1 kPa / 3000. Off by 1e-3 at 1e12."""
    report, found = solve(_layers(contrast, periodic))
    assert report.ok, report.problems
    assert found["displacement", "core"][0] == pytest.approx(2e-6 / 3, rel=5e-6)
    assert found["von_mises_stress", "soft"] == pytest.approx(1 / 3, rel=1e-5)


@pytest.mark.parametrize("contrast", [1e6, 1e9, 1e12])
def test_a_block_at_the_end_of_a_soft_arm(solve: Solve, contrast: float) -> None:
    """The arm of Euler and Bernoulli, and the same as with a contrast that loses little."""
    _, right = solve(_arm(1e4))
    report, found = solve(_arm(contrast))
    assert report.ok, report.problems
    force, length, beyond = 1e-4, 20e-3, 5e-3
    inertia = (2e-3) ** 3 / 12
    sag = length**3 / 3 + beyond * length**2 + beyond**2 * length
    tip = found["displacement", "core"][1]
    assert tip == pytest.approx(force * sag / (1e3 * inertia), rel=5e-3)
    assert tip == pytest.approx(right["displacement", "core"][1], rel=2e-6)
    stress = "von_mises_stress", "soft"  # statically determinate: no contrast in it
    assert found[stress] == pytest.approx(right[stress], rel=1e-8)
    if contrast > 1e7:  # how much is lost below it depends on the machine
        assert NOTE in _notes(report) and "of core" in _notes(report)


def test_the_iterative_solver_too(solve: Solve) -> None:
    _, right = solve(_arm(1e4))
    step = "{type: stationary, solver: {linear_solver: iterative}}"
    report, found = solve(_arm(1e6, step))
    assert report.ok, report.problems
    at = "displacement", "core"
    assert found[at][1] == pytest.approx(right[at][1], rel=1e-5)


def test_a_block_on_a_joint(solve: Solve) -> None:
    """The displacement is broken there, and the system has a block for each side."""
    given = {
        "INTERFACES\n  ": "interfaces: {j: {between: [arm, core]}}\n  ",
        "JOINT": "      - {type: elastic_interface, boundaries: j, normal_stiffness: 1e8 N/m^3, "
        "tangential_stiffness: 1e8 N/m^3}\n",
    }
    _, right = solve(_arm(1e4, **given))
    report, found = solve(_arm(1e9, **given))
    assert report.ok, report.problems
    at = "displacement", "core"
    assert found[at][1] == pytest.approx(right[at][1], rel=2e-6)
    assert NOTE in _notes(report)


def test_at_each_instant(solve: Solve) -> None:
    step = "{type: transient, span: {end: 2 s, step: 1 s}}"
    load = '{expression: "1[N/m^3]*t/1[s]"}'
    _, right = solve(_arm(1e4, LOAD="2 N/m^3"))
    report, found = solve(_arm(1e9, step, LOAD=load))
    assert report.ok, report.problems
    at = "displacement", "core"
    assert found[at][1] == pytest.approx(right[at][1], rel=2e-6)


def test_six_motions_in_3d(solve: Solve) -> None:
    """Pulled, bent in both planes and twisted: against the block of 1e4 times the arm."""
    text = (
        _arm(1.0)
        .replace("space: 2d", "space: 3d")
        .replace("rectangle, size: [20 mm, 2 mm]", "box, size: [20 mm, 2 mm, 2 mm]")
        .replace("rectangle, size: [1 cm, 1 cm]", "box, size: [6 mm, 6 mm, 6 mm]")
        .replace("origin: [20 mm, -4 mm]", "origin: [20 mm, -2 mm, -2 mm]")
        .replace("max_size: 0.5 mm", "max_size: 2 mm")
        .replace("solid_mechanics_plane_stress", "solid_mechanics")
        .replace(
            "force_density_y: 1 N/m^3",
            "force_density_x: 1 N/m^3, force_density_y: 1 N/m^3, "
            'force_density_z: {expression: "1[N/m^3] + 1e3[N/m^4]*y"}',
        )
        .replace("[25 mm, 1 mm]", "[24 mm, 3 mm, 1 mm]")
        .replace("[10 mm, 0.5 mm]", "[10 mm, 0.5 mm, 1 mm]")
    )
    hard = "youngs_modulus: 1000.0 Pa"
    assert hard in text
    _, right = solve(text.replace(hard, "youngs_modulus: 1e7 Pa"))
    report, found = solve(text.replace(hard, "youngs_modulus: 1e12 Pa"))
    assert report.ok, report.problems
    at = "displacement", "core"
    assert list(found[at]) == pytest.approx(list(right[at]), rel=1e-4)
    assert NOTE in _notes(report)


DISK = """schema_version: 1
name: disk
geometry:
  space: 2d
  regions: [core, soft]
  boundaries: [outer]
  source: {primitive: disk, layers: {core: 1 cm, soft: 2 cm}, sides: {outer: outer}}
mesh: {max_size: 2 mm}
materials:
  hard: {regions: core, properties: {youngs_modulus: 200 GPa, poissons_ratio: 0.3}}
  soft: {regions: soft, properties: {youngs_modulus: SOFT, poissons_ratio: 0.45}}
physics:
  s:
    type: solid_mechanics
    boundary_conditions:
      - type: prescribed_displacement
        boundaries: outer
        displacement_x: {expression: "1e-4[m] - 0.02*y"}
        displacement_y: {expression: "2e-4[m] + 0.02*x"}
studies: {main: {steps: [{type: stationary}]}}
probes: {core: {point: [0 mm, 0 mm]}, edge: {point: [5 mm, 0 mm]}}
"""


@pytest.mark.parametrize("soft", ["1 MPa", "200 Pa"])
def test_steel_inside_something_soft_is_right_as_it_is(
    solve: Solve, soft: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Moved and turned as its outer side: silicone rubber and the softest gel, up to 1e9."""
    report, found = solve(DISK.replace("SOFT", soft))
    assert report.ok, report.problems
    assert list(found["displacement", "core"]) == pytest.approx([1e-4, 2e-4], rel=1e-5)
    assert list(found["displacement", "edge"]) == pytest.approx([1e-4, 3e-4], rel=1e-5)
    assert NOTE not in _notes(report)
    monkeypatch.setattr(refinement, "CONTRAST", float("inf"))  # not even measured
    _, plain = solve(DISK.replace("SOFT", soft))
    assert {k: str(v) for k, v in plain.items()} == {k: str(v) for k, v in found.items()}


def test_one_solid_is_not_measured(solve: Solve, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a contrast nothing is assembled nor solved again."""

    def never(*_: Any) -> Any:
        raise AssertionError

    monkeypatch.setattr(refinement.RefinedSolution, "_rows", never)
    report, _ = solve(_arm(1.0))
    assert report.ok, report.problems


HEAT = """  h:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: left, temperature: 320 K}
couplings:
  e: {type: thermal_expansion, physics: {heat: h, solid: s}, reference_temperature: 300 K}
"""


@pytest.mark.parametrize(
    ("contrast", "said"), [(5e6, "is off by about"), (1e9, "the displacement of core is wrong")]
)
def test_a_coupled_solid_says_it(solve: Solve, contrast: float, said: str) -> None:
    """A group is not corrected: a note, and from 1 % on the run stops."""
    heat = ", thermal_expansion_coefficient: 1e-5 1/K, thermal_conductivity: 1 W/(m*K)"
    report, _ = solve(_arm(contrast, THERMAL=heat, MORE=HEAT))
    text = _notes(report) if report.ok else "\n".join(str(p) for p in report.problems)
    assert report.ok == (contrast < 1e8)
    assert said in text and "1e4 times" in text
