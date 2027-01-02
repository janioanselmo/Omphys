"""A group whose fields settle far from any solution fails, and a right one never does (ADR 0029).

A slab whose sink, ``exp((T - 310 K)/0.1 K)``, meets a side raised to 320 K. On elements of degree
2 the temperature overshoots between the nodes, and the Jacobian, integrated at other points than
the residual, is huge at one of them. Every step of Newton's method is then tiny, and the round-off
of the Jacobian's terms above any residual: runs ended "ok" at -2.5e9 K.

The opposite is an exchange so strong that its round-off is hundreds of times the residual of the
zero field: the temperature is right, and nothing may stop it.

A Jacobian of 1e62 is also singular for MUMPS, and the solves after it must go on: PETSc broke off
the run there, with an error about its own state. What the run says is of the physics that failed.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.infrastructure.fenicsx import coupled, nonlinear
from omphys.interfaces.api import RunReport, run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: slab
geometry:
  space: 1d
  boundaries: [cool, hot]
{pieces}    primitive: interval
    sides: {{cool: xmin, hot: xmax}}
mesh: {{max_size: {size} mm}}
materials:
  plastic:
    regions: {regions}
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 1000 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    sources:
      - {{type: heat_source, power_density: {{expression: "{source}"}}}}
    boundary_conditions:
      - {{type: temperature, boundaries: cool, temperature: {cool} K}}
      - {{type: temperature, boundaries: hot, temperature: {{expression: "{hot}"}}}}
{contact}    initial: {{temperature: {start} K}}
{second}studies:
  main:
    steps:
      - type: transient
        span: {{end: {end} s, step: 2000 s}}
        scheme: backward_euler
        {more}
output:
  region_integrals:
    mean_temperature: {{expression: temperature, operation: mean}}
"""
SECOND = """\
  c:
    type: pde
    equation:
      form: coefficient
      field: c
      unit: 1
      source_unit: 1/m^2
      coefficients:
        damping: 1e6 s/m^2
        diffusion: {expression: "1 + 0.001*(temperature - 300[K])/1[K]"}
        source: 1 1/m^2
    initial: {c: 0.5}
"""
CONTACT = "      - {type: thermal_contact, boundaries: joint, contact_resistance: 1e-3 m^2*K/W}\n"
WHOLE = {"regions": "slab", "pieces": "  regions: [slab]\n  source:\n    size: [10 mm]\n"}
HALVES = {
    "regions": "[left, right]",
    "pieces": """\
  regions: [left, right]
  interfaces:
    joint: {between: [left, right]}
  source:
    layers: {left: 5 mm, right: 5 mm}
""",
}
LATE = "300[K] + 20[K]*(1 + tanh((t - 5000[s])/1[s]))/2"
SEGREGATED, MONOLITHIC = "coupling_strategy: segregated", "coupling_strategy: monolithic"
ADAPTIVE = f"{SEGREGATED}\n        adaptive: {{tolerance: 0.1}}"

Slab = Callable[..., RunReport]


@pytest.fixture
def steep(write_model: Callable[[str, str], Path], shared_dir: Path) -> Slab:
    """Run the slab with the steep sink, on its own (``more`` empty) or with the second field."""

    def slab(name: str, more: str, size: float, width: str) -> RunReport:
        factor = "*(1 + 1e-3*c)" if more else ""
        text = MODEL.format(
            **WHOLE,
            size=size,
            degree=2,
            source=f"-1e3[W/m^3]*exp((temperature - 310[K])/{width}[K]){factor}",
            cool=300,
            hot=LATE,
            contact="",
            start=300,
            second=SECOND if more else "",
            end=6000,
            more=more,
        )
        return run(write_model(name, text), shared_dir / name)

    return slab


@pytest.fixture
def exchange(write_model: Callable[[str, str], Path], shared_dir: Path) -> Slab:
    """Run the slab held at 310 K by a strong exchange, and return its report."""

    def slab(name: str, more: str, degree: int, contact: str = "", end: int = 6000) -> RunReport:
        factor = "*(1 + 1e-3*c)" if more else ""
        rate = "1e-3[W/(m^3*K)]*exp(temperature/5[K])"
        text = MODEL.format(
            **(HALVES if contact else WHOLE),
            size=2.5,
            degree=degree,
            source=f"-{rate}*(temperature - 310[K]){factor}",
            cool=310,
            hot="310[K]",
            contact=contact,
            start=310.5,
            second=SECOND if more else "",
            end=end,
            more=more,
        )
        return run(write_model(name, text), shared_dir / name)

    return slab


@pytest.fixture
def judged(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """Say, for each residual above its data, whether its own round-off was looked at."""
    asked: list[bool] = []
    look = nonlinear.changes_of_last_digit

    def watched(problem: object, sizes: object, fixed: object = ()) -> list[float]:
        asked.append(len(fixed) > 0)  # type: ignore[arg-type]
        return look(problem, sizes, fixed)  # type: ignore[arg-type]

    monkeypatch.setattr(nonlinear, "changes_of_last_digit", watched)
    return asked


def _mean(report: RunReport) -> float:
    """Mean temperature at the end, as the first process wrote it."""
    from mpi4py import MPI

    found = None
    if MPI.COMM_WORLD.rank == 0:
        found = [
            q["value"]
            for q in report.manifest["region_quantities"]
            if q["name"] == "mean_temperature"
        ][-1]
    return float(MPI.COMM_WORLD.bcast(found, root=0))


@pytest.mark.parametrize(
    ("name", "more", "size", "width"),
    [
        ("group", SEGREGATED, 2.5, "0.1"),  # was -2.5e9 K
        ("group_steeper", SEGREGATED, 5, "0.05"),  # was -4.6e3 K
        ("one", "", 5, "0.1"),  # one physics: was -2.5e9 K
        ("block", MONOLITHIC, 2.5, "0.1"),
        ("block_singular", MONOLITHIC, 2.5, "0.05"),  # was PETSc's error 101
        ("block_coarse", MONOLITHIC, 5, "0.05"),  # the same
    ],
)
def test_fields_far_from_a_solution_are_an_error(
    name: str, more: str, size: float, width: str, steep: Slab
) -> None:
    from mpi4py import MPI

    report = steep(name, more, size, width)
    assert not report.ok
    said = " ".join(str(p) for p in report.problems)
    assert MPI.COMM_WORLD.bcast(said, root=0) == said
    print(said)
    assert "at t = 6000 s" in said
    assert "physics heat" in said
    assert "Newton's method" in said
    assert "surroundings hold the c" not in said  # it is the temperature that is not solved
    if name == "group_steeper" and MPI.COMM_WORLD.size == 1:  # the others may stop before
        assert "the field found is no solution" in said
        assert "try a smaller time step, a finer mesh" in said


@pytest.mark.parametrize(
    ("name", "more", "degree", "contact"),
    [
        ("group_1", SEGREGATED, 1, ""),
        ("group_2", SEGREGATED, 2, ""),
        ("group_contact", SEGREGATED, 1, CONTACT),
        ("group_adaptive", ADAPTIVE, 1, ""),
        ("block_1", MONOLITHIC, 1, ""),
        ("block_2", MONOLITHIC, 2, ""),
        ("one_2", "", 2, ""),
    ],
)
def test_a_right_field_whose_residual_is_round_off_goes_on(
    name: str, more: str, degree: int, contact: str, exchange: Slab, judged: list[bool]
) -> None:
    from mpi4py import MPI

    report = exchange(name, more, degree, contact)
    assert report.ok, report.problems
    assert _mean(report) == pytest.approx(310, abs=1e-6)
    if degree == 1 and MPI.COMM_WORLD.size == 1:  # which solves get there depends on the round-off
        assert any(judged)


def test_an_adaptive_step_left_unsolved_is_retried(
    exchange: Slab, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mpi4py import MPI

    plain = exchange("plain", ADAPTIVE, 2)
    look = coupled._refuse_unsolved
    refused: list[bool] = []

    def once(*given: object) -> None:
        look(*given)  # type: ignore[arg-type]
        refused.append(not refused)
        if refused[-1]:
            raise coupled._unsolved("heat", 2.0, 1.0)

    monkeypatch.setattr(coupled, "_refuse_unsolved", once)
    retried = exchange("retried", ADAPTIVE, 2)
    assert plain.ok and retried.ok, retried.problems
    assert _mean(retried) == pytest.approx(_mean(plain), rel=1e-6)
    if MPI.COMM_WORLD.rank == 0:
        failed = [r.manifest["engine"]["time_steps_failed"] for r in (plain, retried)]
        assert failed[1] > failed[0]
