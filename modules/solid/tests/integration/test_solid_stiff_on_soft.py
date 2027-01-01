"""A stiff body that only something far softer holds (ADR 0089, addendum of 2027-01-01).

Everything holds under ``mpirun -n 2``.

- **Three layers in series**, the middle one stiff: the closed form, at every contrast, also
  with periodic sides.
- **A block at the end of a slender soft arm**, which is statically determinate: the stress of the
  arm and the displacement do not depend on the stiffness of the block. Without the correction the
  displacement is off by 1.4 % at a contrast of 1e7 (steel on a soft gel has 1e8 and more).
- **A disk inside a softer one**, turned and moved with it: right as it was, to the last bit.
- **The displacement and the pressure together** (``formulation: mixed``), and the block **with
  inertia**, where what each step loses adds up: as with a contrast that loses little.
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
    properties: {youngs_modulus: HARD Pa, poissons_ratio: 0.3, density: 1000 kg/m^3THERMAL}
  soft:
    regions: arm
    properties: {youngs_modulus: 1 kPa, poissons_ratio: NU, density: 1000 kg/m^3THERMAL}
physics:
  s:
    type: TYPE
    discretization: {degree: 2}
    options: {stress_field: discontinuous, material_model: LAWFORM}
DYNAMIC    boundary_conditions:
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
        "NU": "0.3",
        "TYPE": "solid_mechanics_plane_stress",
        "FORM": "",
        "DYNAMIC": "",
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


MIXED = {"TYPE": "solid_mechanics", "FORM": ", formulation: mixed"}
ABSOLUTE = "{tolerance: 1e-3, absolute_tolerance: 1e-5 m}"  # it starts from no displacement
INERTIA = {"DYNAMIC": "    dynamics: dynamic\n"}


@pytest.mark.parametrize("nu", ["0.3", "0.5"])
@pytest.mark.parametrize("contrast", [1e6, 1e9])
def test_displacement_and_pressure_together(solve: Solve, contrast: float, nu: str) -> None:
    """The arm compressible and not. Without the correction 11 % at 1e9, and the stress too."""
    _, right = solve(_arm(1e4, **MIXED, NU=nu))
    report, found = solve(_arm(contrast, **MIXED, NU=nu))
    assert report.ok, report.problems
    at = "displacement", "core"
    assert found[at][1] == pytest.approx(right[at][1], rel=5e-6)
    for field in ("von_mises_stress", "pressure"):
        assert found[field, "soft"] == pytest.approx(right[field, "soft"], rel=5e-6)
    if contrast > 1e7:
        assert NOTE in _notes(report) and "of core" in _notes(report)


def test_a_mixed_solid_at_each_instant(solve: Solve) -> None:
    step = "{type: transient, span: {end: 2 s, step: 1 s}}"
    load = '{expression: "1[N/m^3]*t/1[s]"}'
    _, right = solve(_arm(1e4, **MIXED, LOAD="2 N/m^3"))
    report, found = solve(_arm(1e9, step, **MIXED, LOAD=load))
    assert report.ok, report.problems
    at = "displacement", "core"
    assert found[at][1] == pytest.approx(right[at][1], rel=5e-6)


def _motion(steps: int, length: float, more: str = "") -> str:
    return f"{{type: transient, span: {{end: {steps * length:g} s, step: {length:g} s}}{more}}}"


@pytest.mark.parametrize(
    ("step", "given"),
    [
        (_motion(5, 10), {}),  # the steps do not resolve the motion
        (_motion(60, 0.1), {}),  # they do: 4 % at 1e7, added up over 100 steps
        (_motion(4, 2, f", adaptive: {ABSOLUTE}"), {}),
        (_motion(60, 0.05), {**MIXED, "NU": "0.5"}),
        (_motion(60, 0.05), MIXED),
    ],
    ids=["long", "short", "adaptive", "mixed", "mixed compressible"],
)
def test_a_block_with_inertia(solve: Solve, step: str, given: dict[str, str]) -> None:
    """It swings; 30 % and more is lost at 1e9 without the correction."""
    _, right = solve(_arm(1e4, step, **INERTIA, **given))
    report, found = solve(_arm(1e9, step, **INERTIA, **given))
    assert report.ok, report.problems
    at = "displacement", "core"
    assert found[at][1] == pytest.approx(right[at][1], rel=3e-5)
    stress = "von_mises_stress", "soft"
    assert found[stress] == pytest.approx(right[stress], rel=3e-5)
    assert "being lost in the round-off of the matrix" in _notes(report)
    last = report.result.info["dynamics"][0]["energies"][-1]
    assert last["kinetic_J"] > 0


@pytest.mark.parametrize(
    ("arm", "contrast", "length", "nu"),
    [
        (1, 1e2, 5, "0.3"),
        (1, 1e4, 0.05, "0.3"),
        (1, 1e4, 5, "0.3"),
        (1, 1e9, 5, "0.3"),
        (100, 1, 5, "0.3"),  # one material
        (1, 1e9, 5, "0.47"),
        (1, 1e4, 5, "0.4999"),
    ],
)
def test_both_forms_start_a_motion_the_same(
    solve: Solve, arm: float, contrast: float, length: float, nu: str
) -> None:
    """The start of the mixed form moved the block by more the stiffer it was (ADR 0037).

    With ``nu = 0.3``, by 1.6 % of the motion at 1e4; at 1e9 the result was 1e6 times the right one.
    """
    limit = {"0.3": 5e-4, "0.47": 3e-3, "0.4999": 1e-2}[nu]  # the two forms on this mesh
    found = []
    for form in ({**MIXED}, {"TYPE": MIXED["TYPE"]}):
        text = _arm(arm * contrast, _motion(4, length), **INERTIA, **form, NU=nu)
        text = text.replace("poissons_ratio: 0.3", f"poissons_ratio: {nu}")
        report, values = solve(text.replace("1 kPa", f"{arm} kPa"))
        assert report.ok, report.problems
        found.append(values)
    at = "displacement", "core"
    print(contrast, length, nu, found[0][at], found[1][at])
    assert found[0][at][1] == pytest.approx(found[1][at][1], rel=limit)


def test_motion_that_loses_nothing_is_the_same(
    solve: Solve, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Measured at each step and left as it is, to the last bit."""
    from mpi4py import MPI

    step = _motion(20, 0.001)
    report, found = solve(_arm(1e5, step, **INERTIA))
    assert report.ok, report.problems
    assert "lost" not in _notes(report)
    monkeypatch.setattr(refinement, "CONTRAST", float("inf"))  # not even measured
    _, plain = solve(_arm(1e5, step, **INERTIA))
    if MPI.COMM_WORLD.size == 1:
        assert {k: str(v) for k, v in plain.items()} == {k: str(v) for k, v in found.items()}
        return
    at = "displacement", "core"  # the direct solver in parallel: two equal runs differ by 1e-14
    assert found[at][1] == pytest.approx(plain[at][1], rel=1e-10)


def test_the_error_followed_is_that_of_the_run(
    solve: Solve, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Of the displacement and the velocity, added up over steps that are left as they are."""
    import numpy as np
    from mpi4py import MPI

    measured: list[refinement.RefinedMotion] = []
    follow = refinement.RefinedMotion.follow

    def watched(self: refinement.RefinedMotion, *given: Any) -> Any:
        measured[:] = [self]
        return follow(self, *given)

    monkeypatch.setattr(refinement.RefinedMotion, "follow", watched)
    model = _arm(1e7, _motion(20, 0.1), **INERTIA)
    solve(model)
    right = measured[0]._motion.x.array.copy()
    monkeypatch.setattr(refinement, "CORRECTED", 1.0)
    solve(model)
    off = right - measured[0]._motion.x.array
    error = measured[0]._error
    assert error is not None

    def largest(values: Any) -> float:
        return float(MPI.COMM_WORLD.allreduce(float(np.abs(values).max(initial=0.0)), op=MPI.MAX))

    assert largest(off) > 1e-4 * largest(right)
    assert largest(error[0] - off) < 0.05 * largest(off)


def test_newton_with_inertia_says_it(solve: Solve) -> None:
    """Not corrected: here what a loose tolerance leaves, added up over the steps."""
    solver = ", solver: {relative_tolerance: 1e-2, line_search: basic}"
    given = {**INERTIA, "LAW": "saint_venant_kirchhoff", "LOAD": "3 N/m^3"}
    report, _ = solve(_arm(1e5, _motion(20, 0.05, solver), **given))
    assert report.ok, report.problems
    assert "the displacement of core" in _notes(report)
    assert "is off by about" in _notes(report) and "1e4 times" in _notes(report)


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
