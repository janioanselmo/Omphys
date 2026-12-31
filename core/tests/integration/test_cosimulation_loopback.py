"""Co-simulation without another program: a loopback participant (ADR 0053, decision 12.2).

The double below imposes time windows, fills the external fields from a known history
and may ask for windows to be solved again, with wrong data in the iterations that are
thrown away. It is published through a temporary distribution, as a module would.

- Fed the values of a built-in time-dependent condition, the run is the one with that
  condition to round-off: Neumann, Dirichlet and Robin data, both schemes, fixed and
  adaptive steps, and a quasi-static physics (a stationary problem at each instant).
- Repeated windows change nothing, bit for bit on one process: the checkpoint is
  complete, for a linear and a nonlinear physics, adaptive steps and state variables; the
  outputs, the boundary series included, see only the accepted iterations.

Also run under ``mpirun -n 2``.
"""

from __future__ import annotations

import gc
import math
import re
import sys
import weakref
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.domain.cosimulation import CoSimulation, CoSimulationInterface, ExternalField
from omphys.domain.expressions import Expression
from omphys.domain.model import SimulationModel
from omphys.domain.physics import Parameters
from omphys.domain.shared import Identifier
from omphys.interfaces.api import validate

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")
pytest.importorskip("omphys_heat")

ROUND_OFF = 1e-12
"""Relative difference allowed between a loopback run and the built-in condition."""

PLATE = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [plate]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [10 mm, 10 mm]
    sides: {{left: xmin, right: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: 2 mm}}
materials:
  m:
    regions: plate
    properties:
      thermal_conductivity: 15 W/(m*K)
      density: 8000 kg/m^3
      heat_capacity: 500 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - {condition}
      - {{type: {other}}}
    initial: {{temperature: 300 K}}
{extra}
studies:
  main:
    steps:
      - {{type: transient, span: {{end: 2 s, step: 0.25 s}}, scheme: {scheme}{adaptive}}}
"""

COOLED = "convection, boundaries: right, heat_transfer_coefficient: 50 W/(m^2*K), external_temperature: 290 K"  # noqa: E501
RADIATES = "radiation, boundaries: right, emissivity: 0.8, ambient_temperature: 290 K"
CURE = """\
state_variables:
  cure:
    physics: heat
    rate: "0.5[1/s]*(temperature/300[K])^4*(1 - cure)"
    initial: 0
"""


def _flux(t: float, y: Any) -> Any:
    return 5e4 * math.sin(3 * t) * (1 + y / 0.01)


def _temperature(t: float, y: Any) -> Any:
    return 300 + 20 * t * (1 + y / 0.01)


def _coefficient(t: float, y: Any) -> Any:
    return (400 + 200 * t) * (1 + 0 * y)


History = Callable[[float, Any], Any]

RECORDED = (
    "temperature", "electric_potential", "cure", "displacement", "velocity", "acceleration",
)  # fmt: skip

CONDITIONS: dict[str, tuple[str, dict[str, tuple[str, History]]]] = {
    "neumann": (
        "{type: heat_flux, boundaries: left, heat_flux: "
        '{expression: "5e4[W/m^2]*sin(3*t/1[s])*(1 + y/10[mm])"}}',
        {"heat_flux": ("W/m^2", _flux)},
    ),
    "dirichlet": (
        "{type: temperature, boundaries: left, temperature: "
        '{expression: "300[K] + 20[K/s]*t*(1 + y/10[mm])"}}',
        {"temperature": ("K", _temperature)},
    ),
    "robin": (
        "{type: convection, boundaries: left, "
        'heat_transfer_coefficient: {expression: "400[W/(m^2*K)] + 200[W/(m^2*K*s)]*t"}, '
        'external_temperature: {expression: "300[K] + 20[K/s]*t*(1 + y/10[mm])"}}',
        {
            "heat_transfer_coefficient": ("W/(m^2*K)", _coefficient),
            "external_temperature": ("K", _temperature),
        },
    ),
}


@dataclass
class Loopback:
    """A participant that replays known histories, in windows of a given length."""

    histories: dict[str, History]
    window: float
    end: float
    repeats: int = 0
    """Times each window is solved again."""
    implicit: bool = False
    drop_end: bool = False
    """Never say that the last window is over."""
    label: str = "heat"
    steps: list[tuple[float, float]] = field(default_factory=list)
    solves: list[tuple[float, float]] = field(default_factory=list)
    closed: int = 0

    def start(self, contexts: Mapping[str, Any], states: Mapping[str, Any], t0: float) -> float:
        [context] = contexts.values()
        assert list(states) == list(contexts) == [self.label]
        self.external = context.external
        self.dofs = {
            name: context.boundary_dofs(e.function.function_space, [Identifier("left")])
            for name, e in self.external.items()
        }
        self.begin, self.iteration = t0, 0
        self._fill(t0)
        return self.window

    def bind(self, residuals: Mapping[str, Any], fixed: Mapping[str, Any]) -> None:
        assert list(residuals) == list(fixed) == [self.label]

    def close(self) -> None:
        self.closed += 1

    def _fill(self, t: float) -> None:
        for name, external in self.external.items():
            dofs = self.dofs[name]
            y = external.function.function_space.tabulate_dof_coordinates()[dofs, 1]
            # Right in the last iteration; before it, wrong by an error that grows from the
            # start of the window: what was accepted there does not jump.
            passed = (t - self.begin) / self.window if self.window else 0.0
            wrong = 1.0 + 0.1 * (self.repeats - self.iteration) * passed
            external.function.x.array[dofs] = self.histories[name](t, y) * wrong

    def max_step(self, now: float) -> float:
        return self.begin + self.window - now

    def before_step(self, now: float, dt: float) -> None:
        self._fill(now + dt)

    def after_solve(self, now: float, dt: float) -> None:
        self.solves.append((now, dt))

    def after_step(self, now: float, dt: float) -> Any:
        from omphys.infrastructure.fenicsx import WindowOutcome

        end = now  # the last solves, one after the other, make the step
        while end > now - dt + 1e-9:
            at, length = self.solves.pop()
            assert at == pytest.approx(end)
            end -= length
        assert end == pytest.approx(now - dt)
        self.solves.clear()
        self.steps.append((now, dt))
        if now < self.begin + self.window - 1e-9:
            return WindowOutcome.ACCEPT
        if self.iteration < self.repeats:
            self.iteration += 1
            return WindowOutcome.REPEAT_WINDOW
        self.begin, self.iteration = now, 0
        ended = now >= self.end - 1e-9 and not self.drop_end
        return WindowOutcome.FINISHED if ended else WindowOutcome.ACCEPT

    def report(self) -> dict[str, Any]:
        return {"participant": "loopback"}


@pytest.fixture
def shared_dir(tmp_path: Path) -> Path:
    """A folder seen by every MPI process (rank 0's ``tmp_path``)."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    return Path(comm.bcast(str(tmp_path) if comm.rank == 0 else None, root=0))


@pytest.fixture
def publish(shared_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[Loopback], None]:
    """Install the loopback as the co-simulation type ``loopback``, for this test only."""
    from mpi4py import MPI

    info = shared_dir / "site" / "omphys_loopback-1.0.0.dist-info"
    if MPI.COMM_WORLD.rank == 0:
        info.mkdir(parents=True)
        (info / "METADATA").write_text(
            "Metadata-Version: 2.1\nName: omphys-loopback\nVersion: 1.0.0\n"
        )
        (info / "entry_points.txt").write_text(
            "[omphys.fenicsx.cosimulation]\nloopback = omphys_loopback:create\n"
        )
    MPI.COMM_WORLD.barrier()
    monkeypatch.syspath_prepend(str(info.parent))
    module = ModuleType("omphys_loopback")
    monkeypatch.setitem(sys.modules, "omphys_loopback", module)

    def install(participant: Loopback) -> None:
        module.create = lambda model: participant  # type: ignore[attr-defined]

    return install


def _model(folder: Path, text: str) -> tuple[SimulationModel, Any]:
    """Read and mesh a model file."""
    from mpi4py import MPI

    from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher

    path = folder / "model.yaml"
    if MPI.COMM_WORLD.rank == 0:
        path.write_text(text, encoding="utf-8")
    MPI.COMM_WORLD.barrier()
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    source = report.document.geometry.source
    return report.model, GmshPrimitiveMesher().mesh(report.model, source, folder)


def _co_simulated(
    model: SimulationModel, reads: Mapping[str, tuple[str, History]], label: str = "heat"
) -> SimulationModel:
    """Return the model with the parameters ``reads`` of its first condition read from outside."""
    names = {parameter: f"{parameter}_in" for parameter in reads}
    shared = CoSimulation(
        "loopback",
        Identifier("main"),
        (
            CoSimulationInterface(
                Identifier("side"),
                Identifier(label),
                (Identifier("left"),),
                tuple(ExternalField(Identifier(names[p]), unit) for p, (unit, _) in reads.items()),
            ),
        ),
    )
    [setup] = model.physics
    first, *others = setup.boundary_conditions
    values = {
        parameter: Expression.parse(name).with_external(shared.external)
        for parameter, name in names.items()
    }
    kept = {str(name): value for name, value in first.parameters.given}
    condition = replace(first, parameters=Parameters.of({**kept, **values}))
    changed = replace(setup, boundary_conditions=(condition, *others))
    return replace(model, physics=(changed,), co_simulation=shared)


@dataclass
class Run:
    """What a run solved: every instant written with the owned values, and the engine's info."""

    times: list[float]
    values: list[Any]
    info: Mapping[str, Any]
    result: Any


def _solve(model: SimulationModel, mesh: Any, out: Path, monkeypatch: pytest.MonkeyPatch) -> Run:
    """Solve with the backend, recording what is written."""
    from omphys.infrastructure.fenicsx import FenicsxSolverBackend, backend

    times: list[float] = []
    values: list[Any] = []
    plain = backend.FieldOutput.write

    def write(self: Any, function: Any, time: float = 0.0, *combination: Any) -> None:
        if function.name in RECORDED:
            space = function.function_space
            owned = space.dofmap.index_map.size_local * space.dofmap.index_map_bs
            times.append(time)
            values.append(function.x.array[:owned].copy())
        plain(self, function, time, *combination)

    with monkeypatch.context() as patch:
        patch.setattr(backend.FieldOutput, "write", write)
        result = FenicsxSolverBackend().solve(model, mesh, out)
    return Run(times, values, result.info, result)


def _difference(a: Run, b: Run) -> float:
    """Largest relative difference between two runs, over instants and processes."""
    import numpy as np
    from mpi4py import MPI

    assert a.times == b.times
    comm = MPI.COMM_WORLD
    worst = 0.0
    for x, y in zip(a.values, b.values, strict=True):
        change = comm.allreduce(float(np.max(np.abs(x - y), initial=0.0)), op=MPI.MAX)
        size = comm.allreduce(float(np.max(np.abs(y), initial=0.0)), op=MPI.MAX)
        worst = max(worst, change / size if size else change)
    return worst


def _named(reads: Mapping[str, tuple[str, History]]) -> dict[str, History]:
    return {f"{parameter}_in": history for parameter, (_, history) in reads.items()}


@pytest.mark.parametrize(
    ("scheme", "adaptive"),
    [("backward_euler", False), ("crank_nicolson", False), ("crank_nicolson", True)],
    ids=["euler", "cn", "cn-adaptive"],
)
@pytest.mark.parametrize("kind", list(CONDITIONS))
def test_same_as_the_built_in_condition(
    kind: str,
    scheme: str,
    adaptive: bool,
    shared_dir: Path,
    publish: Callable[[Loopback], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    condition, reads = CONDITIONS[kind]
    text = PLATE.format(
        name=kind,
        condition=condition,
        other=COOLED,
        extra="",
        scheme=scheme,
        adaptive=", adaptive: {tolerance: 1e-4}" if adaptive else "",
    )
    model, mesh = _model(shared_dir, text)
    built_in = _solve(model, mesh, shared_dir / "a", monkeypatch)
    publish(Loopback(_named(reads), window=0.25, end=2.0))
    read = _solve(_co_simulated(model, reads), mesh, shared_dir / "b", monkeypatch)
    assert len(read.times) == 9
    start = Run(read.times, [read.values[0]] * len(read.times), read.info, read.result)
    assert _difference(read, start) > 1.0 / 300  # the data heat the plate by over 1 K
    difference = _difference(read, built_in)
    print(f"{kind}, {scheme}, adaptive {adaptive}: relative difference {difference:.1e}")
    assert difference < ROUND_OFF
    for key in ("time_steps", "time_steps_rejected", "newton_iterations"):
        assert read.info.get(key) == built_in.info.get(key), key
    flows = [
        {(q.name, q.boundary): q.value for q in run.result.boundary_quantities}
        for run in (read, built_in)
    ]
    assert flows[0] == pytest.approx(flows[1], rel=1e-9, abs=1e-6)
    assert read.info["co_simulation"] == {
        "type": "loopback",
        "study": "main",
        "step": 1,
        "physics": "heat",
        "implicit": False,
        "windows": 8,
        "iterations": 8,
        "iterations_mean": 1.0,
        "iterations_max": 1,
        "participant": "loopback",
    }
    assert "co_simulation" not in built_in.info


@pytest.mark.parametrize(
    ("scheme", "adaptive", "other", "extra"),
    [
        ("backward_euler", False, COOLED, ""),
        ("crank_nicolson", False, COOLED, ""),
        ("crank_nicolson", True, COOLED, ""),
        ("crank_nicolson", True, RADIATES, ""),
        ("backward_euler", False, RADIATES, CURE),
        ("backward_euler", False, COOLED, CURE + "    coupling: implicit\n"),
    ],
    ids=["euler", "cn", "cn-adaptive", "newton-adaptive", "newton-state", "implicit-state"],
)
def test_repeated_windows_change_nothing(
    scheme: str,
    adaptive: bool,
    other: str,
    extra: str,
    shared_dir: Path,
    publish: Callable[[Loopback], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Windows of 0.5 s (two output instants each), each solved three times.

    Bit for bit on one process. In parallel MUMPS adds up in the order the messages
    arrive: the plain model solved 8 times on 2 processes differed from itself by up to
    7.5e-16 (23/12/2026).
    """
    from mpi4py import MPI

    allowed = 0.0 if MPI.COMM_WORLD.size == 1 else ROUND_OFF
    condition, reads = CONDITIONS["neumann"]
    text = PLATE.format(
        name="repeats",
        condition=condition,
        other=other,
        extra=extra,
        scheme=scheme,
        adaptive=", adaptive: {tolerance: 1e-4}" if adaptive else "",
    )
    model, mesh = _model(shared_dir, text)
    model = replace(model, output=replace(model.output, boundary_series=True))
    shared = _co_simulated(model, reads)
    once = Loopback(_named(reads), window=0.5, end=2.0)
    publish(once)
    straight = _solve(shared, mesh, shared_dir / "a", monkeypatch)
    again = Loopback(_named(reads), window=0.5, end=2.0, repeats=2, implicit=True)
    publish(again)
    repeated = _solve(shared, mesh, shared_dir / "b", monkeypatch)
    assert repeated.times == straight.times
    assert (once.closed, again.closed) == (1, 1)
    assert _difference(repeated, straight) <= allowed
    for key in ("time_steps", "time_steps_rejected", "newton_iterations"):
        assert repeated.info.get(key) == straight.info.get(key), key
    entry = repeated.info["co_simulation"]
    assert (entry["windows"], entry["iterations"], entry["iterations_max"]) == (4, 12, 3)
    assert ("newton_iterations_repeated" in entry) == ("newton_iterations" in straight.info)
    ours, theirs = repeated.result.boundary_series, straight.result.boundary_series
    assert [(s.name, s.boundary) for s in ours] == [(s.name, s.boundary) for s in theirs]
    assert len(ours) == 4
    for one, other in zip(ours, theirs, strict=True):  # evaluated before the window is accepted
        assert one.outputs == other.outputs == tuple(0.25 * k for k in range(1, 9))
        if allowed and adaptive:
            # The length of an adaptive step comes from an error estimate, a difference of
            # about 1e-4 of the solution: round-off is that much larger in it.
            assert one.times == pytest.approx(other.times, rel=1e4 * allowed)
            assert one.intervals == pytest.approx(other.intervals, rel=1e4 * allowed)
        else:
            assert (one.times, one.intervals) == (other.times, other.intervals)
        size = max(map(abs, other.values))
        assert one.values == pytest.approx(other.values, rel=0, abs=1e3 * allowed * (1 + size))
    if extra:
        [cured] = [f for f in repeated.result.fields if f.name == "cure"]
        [expected] = [f for f in straight.result.fields if f.name == "cure"]
        assert cured.minimum == pytest.approx(expected.minimum, rel=allowed, abs=allowed)
        assert cured.maximum == pytest.approx(expected.maximum, rel=allowed, abs=allowed)


def test_steps_land_on_windows_that_do_not_divide_the_span_step(
    shared_dir: Path, publish: Callable[[Loopback], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows of 0.1 s in steps of 0.25 s: cut at both, written only at the output instants."""
    condition, reads = CONDITIONS["neumann"]
    text = PLATE.format(
        name="cut", condition=condition, other=COOLED, extra="", scheme="backward_euler",
        adaptive="",
    )  # fmt: skip
    model, mesh = _model(shared_dir, text)
    loopback = Loopback(_named(reads), window=0.1, end=2.0)
    publish(loopback)
    run = _solve(_co_simulated(model, reads), mesh, shared_dir / "a", monkeypatch)
    ends = [t for t, _ in loopback.steps]
    assert ends[:4] == pytest.approx([0.1, 0.2, 0.25, 0.3])
    assert len(ends) == 24  # 20 windows, 4 of them cut by 0.25, 0.75, 1.25 and 1.75 s
    assert run.times == [0.25 * k for k in range(9)]
    assert run.info["co_simulation"]["windows"] == 20
    assert any("longer than the time window" in note for note in run.info["notes"])


def test_quasi_static_physics(
    shared_dir: Path, publish: Callable[[Loopback], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A physics without a time derivative solves a stationary problem at each instant."""
    pytest.importorskip("omphys_electric")
    text = """\
schema_version: 1
name: conductor
geometry:
  space: 2d
  regions: [plate]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [10 mm, 10 mm]
    sides: {left: xmin, right: xmax, bottom: ymin, top: ymax}
mesh: {max_size: 2 mm}
materials:
  m: {regions: plate, properties: {electrical_conductivity: 2 S/m}}
physics:
  current:
    type: electric_currents
    boundary_conditions:
      - type: normal_current_density
        boundaries: left
        current_density: {expression: "3[A/m^2]*(1 + sin(3*t/1[s]))*(1 + y/10[mm])"}
      - {type: ground, boundaries: right}
studies:
  main:
    steps:
      - {type: transient, span: {end: 2 s, step: 0.25 s}}
"""
    reads = {"current_density": ("A/m^2", lambda t, y: 3 * (1 + math.sin(3 * t)) * (1 + y / 0.01))}
    model, mesh = _model(shared_dir, text)
    built_in = _solve(model, mesh, shared_dir / "a", monkeypatch)
    shared = _co_simulated(model, reads, "current")
    for name, repeats in (("b", 0), ("c", 2)):
        publish(Loopback(_named(reads), 0.25, 2.0, repeats, implicit=repeats > 0, label="current"))
        read = _solve(shared, mesh, shared_dir / name, monkeypatch)
        assert len(read.times) == 9
        if repeats:  # the first instant is solved before any window: with start()'s data
            read.times.pop(0), read.values.pop(0)
            built_in.times.pop(0), built_in.values.pop(0)
        assert _difference(read, built_in) < ROUND_OFF


FLOATING = """\
schema_version: 1
name: floating
geometry:
  space: 2d
  regions: [plate]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [10 mm, 10 mm]
    sides: {{left: xmin, right: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: 2 mm}}
materials:
  m: {{regions: plate, properties: {{relative_permittivity: 3}}}}
physics:
  es:
    type: electrostatics
    boundary_conditions:
      - {condition}
      - type: floating_potential
        boundaries: right
        charge: {{expression: "2e-10[C]*cos(3*t/1[s])"}}
      - {{type: {other}, boundaries: bottom}}
studies:
  main:
    steps:
      - {{type: transient, span: {{end: 2 s, step: 0.25 s}}}}
"""


def _noted(run: Run) -> dict[float, float]:
    """Potential (V) of the floating conductor in the run's notes, by instant (s)."""
    pattern = r"floating conductor \(right\) at (\S+) V, .* at t = (\S+) s$"
    found = [re.search(pattern, note) for note in run.info["notes"]]
    return {float(m[2]): float(m[1]) for m in found if m}


@pytest.mark.parametrize("kind", ["electric_potential", "surface_charge_density"])
def test_a_floating_conductor(
    kind: str,
    shared_dir: Path,
    publish: Callable[[Loopback], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Electrostatics: the potential of the conductor follows what is read from outside.

    Its charge is the given ``Q(t)`` at every instant, the charges add up to zero (Gauss) and,
    opposite an electrode, ``V_f = U(t) + Q(t) d / (eps A)``; the run's notes say the same.
    """
    pytest.importorskip("omphys_electric")

    def charge(t: float) -> float:
        return 2e-10 * math.cos(3 * t)

    def potential(t: float, y: Any) -> Any:
        return 5 + 3 * t + 0 * y

    def density(t: float, y: Any) -> Any:
        return 1e-8 * (1 + math.sin(3 * t)) * (1 + y / 0.01)

    if kind == "electric_potential":
        given, other, history = "5[V] + 3[V/s]*t", "zero_charge", ("V", potential)
    else:
        given = "1e-8[C/m^2]*(1 + sin(3*t/1[s]))*(1 + y/10[mm])"
        other, history = "ground", ("C/m^2", density)
    condition = f'{{type: {kind}, boundaries: left, {kind}: {{expression: "{given}"}}}}'
    model, mesh = _model(shared_dir, FLOATING.format(condition=condition, other=other))
    model = replace(model, output=replace(model.output, boundary_series=True))
    built_in = _solve(model, mesh, shared_dir / "a", monkeypatch)
    reads = {kind: history}
    shared = _co_simulated(model, reads, "es")
    for name, repeats in (("b", 0), ("c", 2)):
        publish(Loopback(_named(reads), 0.25, 2.0, repeats, implicit=repeats > 0, label="es"))
        read = _solve(shared, mesh, shared_dir / name, monkeypatch)
        assert len(read.times) == 9
        assert _difference(read, built_in) < 10 * ROUND_OFF
        total = dict.fromkeys(read.times, 0.0)
        for series in read.result.boundary_series:
            if series.name != "charge":
                continue
            for t, value in zip(series.outputs, series.values, strict=True):
                total[t] += value
                if series.boundary == "right":
                    assert value == pytest.approx(charge(t), abs=1e-19)
        assert max(map(abs, total.values())) < 1e-19  # of charges of 2e-10 C/m
        noted, expected = _noted(read), _noted(built_in)
        print(f"{kind}, {repeats} repeats: {noted}, built in {expected}")
        assert sorted(noted) == [0.0, 2.0]
        assert noted == pytest.approx(expected, rel=1e-10)
        if kind == "electric_potential":
            for t, value in noted.items():
                exact = 5 + 3 * t + charge(t) / (3 * 8.8541878188e-12)
                assert value == pytest.approx(exact, rel=1e-10)


BLOCK = """\
schema_version: 1
name: block
geometry:
  space: 2d
  regions: [plate]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [10 mm, 10 mm]
    sides: {{left: xmin, right: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: 2.5 mm}}
materials:
  m:
    regions: plate
    properties: {{youngs_modulus: 1 kPa, poissons_ratio: 0.3, density: 1000 kg/m^3}}
physics:
  solid:
    type: solid_mechanics
    dynamics: dynamic
    options: {{material_model: {material}}}
    damping: {{rayleigh: {{mass: 2 1/s, stiffness: 1e-4 s}}}}
    boundary_conditions:
      - {condition}
      - {{type: fixed, boundaries: right}}
studies:
  main:
    steps:
      - {{type: transient, span: {{end: 40 ms, step: 2.5 ms}}{options}}}
output: {{acceleration: true}}
"""

MOVES: dict[str, tuple[str, dict[str, tuple[str, History]]]] = {
    "traction": (
        "{type: traction, boundaries: left, "
        'traction_x: {expression: "800[Pa/s]*t*(1 + y/10[mm])"}}',
        {"traction_x": ("Pa", lambda t, y: 800 * t * (1 + y / 0.01))},
    ),
    "displacement": (
        "{type: prescribed_displacement, boundaries: left, displacement_y: 0 mm, "
        'displacement_x: {expression: "0.2[mm]*sin(150*t/1[s])*(1 + y/10[mm])"}}',
        {"displacement_x": ("m", lambda t, y: 2e-4 * math.sin(150 * t) * (1 + y / 0.01))},
    ),
}


@pytest.mark.parametrize("kind", list(MOVES))
@pytest.mark.parametrize(
    ("material", "options"),
    [
        ("linear_elastic", ""),
        ("linear_elastic", ", spectral_radius: 1"),
        ("linear_elastic", ", adaptive: {tolerance: 1e-3, absolute_tolerance: 1 um}"),
        ("neo_hookean", ""),
        ("neo_hookean", ", adaptive: {tolerance: 1e-3, absolute_tolerance: 1 um}"),
    ],
    ids=["linear", "linear-newmark", "linear-adaptive", "newton", "newton-adaptive"],
)
def test_solid_with_inertia(
    kind: str,
    material: str,
    options: str,
    shared_dir: Path,
    publish: Callable[[Loopback], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Generalized-alpha in windows: the built-in condition, and repeats bit for bit.

    Generalized-alpha takes the loads inside the step, where an external field is the line
    between its two ends: the traction is linear in time, so that both agree. A
    prescribed displacement is taken at the end of the step and may vary in any way.
    The displacement, the velocity, the acceleration and the energies of every instant are
    compared, and the reactions; the windows hold two steps, so that half of the instants
    are written with the loads already at the next one.
    """
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx import transient

    pytest.importorskip("omphys_solid")
    if material == "linear_elastic" and "adaptive" in options:
        # The linear stepper keeps the matrix of a step that differs from the new one by
        # rounding only; a repeated window may keep another, and differ by rounding too.
        monkeypatch.setattr(transient, "_SAME_STEP", 0.0)
    condition, reads = MOVES[kind]
    text = BLOCK.format(condition=condition, material=material, options=options)
    model, mesh = _model(shared_dir, text)
    model = replace(model, output=replace(model.output, boundary_series=True))
    built_in = _solve(model, mesh, shared_dir / "a", monkeypatch)
    shared = _co_simulated(model, reads, "solid")
    runs = []
    for name, repeats in (("b", 0), ("c", 2)):
        publish(Loopback(_named(reads), 5e-3, 0.04, repeats, implicit=repeats > 0, label="solid"))
        runs.append(_solve(shared, mesh, shared_dir / name, monkeypatch))
    straight, repeated = runs
    assert len(built_in.times) == 3 * 17
    difference = _difference(straight, built_in)
    print(f"{kind}, {material}{options}: relative difference {difference:.1e}")
    assert difference < 1e-9
    for key in ("time_steps", "time_steps_rejected", "newton_iterations"):
        assert straight.info.get(key) == repeated.info.get(key), key
        if "adaptive" not in options:
            assert straight.info.get(key) == built_in.info.get(key), key
    assert _difference(repeated, straight) <= (0.0 if MPI.COMM_WORLD.size == 1 else 1e-9)
    allowed = 0.0 if MPI.COMM_WORLD.size == 1 else 1e-9
    for run, limit in ((straight, 1e-7), (repeated, allowed)):
        others = (built_in if run is straight else straight).result.boundary_series
        assert len(run.result.boundary_series) == len(others) > 0
        largest = max(abs(v) for s in others for v in s.values)
        for one, other in zip(run.result.boundary_series, others, strict=True):
            assert (one.name, one.boundary) == (other.name, other.boundary)
            assert len(one.values) == 16
            assert one.values == pytest.approx(other.values, rel=0, abs=limit * largest)
    [ours], [theirs] = (r.info["dynamics"] for r in (repeated, straight))
    if MPI.COMM_WORLD.size == 1:
        assert ours["energies"] == theirs["energies"]
    [alone] = built_in.info["dynamics"]  # the work counts each window once
    size = max(abs(e["work_J"]) for e in alone["energies"])
    for one, other in zip(theirs["energies"], alone["energies"], strict=True):
        assert one == pytest.approx(other, rel=0, abs=1e-6 * size)  # nor a rejected step
    assert (alone["energies"][-1]["prescribed_work_J"] != 0) == (kind == "displacement")
    entry = repeated.info["co_simulation"]
    assert (entry["windows"], entry["iterations"], entry["iterations_max"]) == (8, 24, 3)


def test_adaptive_solid_whose_boundary_changes_velocity_at_every_window(
    shared_dir: Path, publish: Callable[[Loopback], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A displacement that is one line per window: its velocity jumps where windows meet.

    The error estimate falls with the step there too, so the march goes on, with short
    steps after each jump. (A jump of the displacement itself would stop it.)
    """
    pytest.importorskip("omphys_solid")
    condition, reads = MOVES["displacement"]
    options = ", adaptive: {tolerance: 1e-3, absolute_tolerance: 1 um}"
    text = BLOCK.format(condition=condition, material="linear_elastic", options=options)
    model, mesh = _model(shared_dir, text)

    def line(t: float, y: Any) -> Any:
        number = math.floor(t / 5e-3 + 1e-9)
        part = t / 5e-3 - number
        first, second = (2e-4 * math.sin(150 * n * 5e-3) for n in (number, number + 1))
        return ((1 - part) * first + part * second) * (1 + y / 0.01)

    publish(Loopback({"displacement_x_in": line}, 5e-3, 0.04, 2, implicit=True, label="solid"))
    run = _solve(_co_simulated(model, reads, "solid"), mesh, shared_dir / "a", monkeypatch)
    assert run.info["co_simulation"]["windows"] == 8
    assert 0 < run.info["time_steps_rejected"] < run.info["time_steps"] < 1000


@pytest.mark.parametrize(
    ("participant", "message"),
    [
        ({"window": 0.5, "repeats": 1}, "its coupling is explicit"),
        ({"window": 0.5, "end": 1.0}, "ended at t = 1 s"),
        ({"window": 0.5, "drop_end": True}, "goes on at t = 2 s"),
        ({"window": 0.75}, "does not fit in the span"),
        ({"window": 0.0}, "does not fit in the span"),
    ],
    ids=["explicit-repeat", "early-end", "no-end", "past-the-span", "empty"],
)
def test_refuses_a_participant_that_disagrees(
    participant: dict[str, Any],
    message: str,
    shared_dir: Path,
    publish: Callable[[Loopback], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    condition, reads = CONDITIONS["neumann"]
    text = PLATE.format(
        name="refused", condition=condition, other=COOLED, extra="", scheme="backward_euler",
        adaptive="",
    )  # fmt: skip
    model, mesh = _model(shared_dir, text)
    loopback = Loopback(_named(reads), **{"end": 2.0, **participant})
    publish(loopback)
    with pytest.raises(SimulationError, match=message):
        _solve(_co_simulated(model, reads), mesh, shared_dir / "a", monkeypatch)
    assert loopback.closed == 1  # the other program is not left waiting


def test_refuses_events_with_an_implicit_coupling_and_an_unknown_type(
    shared_dir: Path, publish: Callable[[Loopback], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    condition, reads = CONDITIONS["neumann"]
    extra = """\
probes:
  middle: {point: [5 mm, 5 mm]}
global_variables:
  hottest: {unit: K, initial: 300 K}
events:
  sample: {physics: heat, at: {times: [0.6 s]}, set: hottest, value: temperature, probe: middle}
"""
    text = PLATE.format(
        name="events", condition=condition, other=COOLED, extra=extra, scheme="backward_euler",
        adaptive="",
    )  # fmt: skip
    model, mesh = _model(shared_dir, text)
    shared = _co_simulated(model, reads)
    explicit = Loopback(_named(reads), window=0.5, end=2.0)
    publish(explicit)
    run = _solve(shared, mesh, shared_dir / "a", monkeypatch)
    assert 0.6 in [t for t, _ in explicit.steps]  # an event instant inside a window
    assert [row["time_s"] for row in run.info["events"]] == [0.6]
    publish(Loopback(_named(reads), window=0.5, end=2.0, implicit=True))
    with pytest.raises(SimulationError, match=r"events .* implicit"):
        _solve(shared, mesh, shared_dir / "b", monkeypatch)
    assert shared.co_simulation is not None
    other = replace(shared, co_simulation=replace(shared.co_simulation, type="nothing"))
    with pytest.raises(SimulationError, match=r"'nothing'; installed: .*loopback"):
        _solve(other, mesh, shared_dir / "c", monkeypatch)


@pytest.mark.parametrize("adaptive", [False, True], ids=["fixed", "adaptive"])
def test_the_newton_problem_is_freed_without_the_cycle_collector(
    adaptive: bool,
    shared_dir: Path,
    publish: Callable[[Loopback], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its destruction is collective: left to the collector, ``mpirun -n 2`` hung (23/12/2026)."""
    from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver

    condition, reads = CONDITIONS["robin"]
    text = PLATE.format(
        name="freed",
        condition=condition,
        other=RADIATES,
        extra="",
        scheme="crank_nicolson",
        adaptive=", adaptive: {tolerance: 1e-3}" if adaptive else "",
    )
    model, mesh = _model(shared_dir, text)
    publish(Loopback(_named(reads), window=0.25, end=2.0, repeats=1, implicit=True))
    problems: list[Any] = []
    plain = NewtonSolver.__init__

    def init(self: Any, *args: Any, **kwargs: Any) -> None:
        plain(self, *args, **kwargs)
        problems.append(weakref.ref(self.problem))

    monkeypatch.setattr(NewtonSolver, "__init__", init)
    collecting = gc.isenabled()
    gc.disable()
    try:
        _solve(_co_simulated(model, reads), mesh, shared_dir / "out", monkeypatch)
        assert problems
        assert all(problem() is None for problem in problems), "a problem is in a cycle"
    finally:
        if collecting:
            gc.enable()


EXCHANGE = """\
    sources:
      - {{type: heat_source, regions: plate, power_density: {{expression: "-1e6[W/m^3]*cure"}}}}
state_variables:
  cure:
    physics: heat
    rate: "20[1/s]*((temperature - 300[K])/1[K] - cure)"
    initial: 0
    coupling: {coupling}{degree}
"""


@pytest.mark.parametrize(
    ("scheme", "adaptive", "coupling"),
    [
        ("backward_euler", False, "explicit"),
        ("crank_nicolson", False, "implicit"),
        ("crank_nicolson", True, "explicit"),
    ],
    ids=["euler", "cn-implicit", "cn-adaptive"],
)
def test_a_repeated_window_does_not_count_in_the_balance_of_an_exchange(
    scheme: str,
    adaptive: bool,
    coupling: str,
    shared_dir: Path,
    publish: Callable[[Loopback], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The warning of an exchange that is not conserved (ADR 0042) sees accepted windows only.

    Explicit: the balance of the last steps. Implicit: the part lost because the variable is
    kept at nodes, here one per cell under a P2 temperature and a rate that is not linear, so
    that there is something to count twice.
    """
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.user_state import UserStateVariable

    allowed = 0.0 if MPI.COMM_WORLD.size == 1 else 1e-9
    condition, reads = CONDITIONS["neumann"]
    eliminated = coupling == "implicit"
    extra = EXCHANGE.format(coupling=coupling, degree="\n    degree: 0" if eliminated else "")
    if eliminated:
        linear, squared = (
            "((temperature - 300[K])/1[K] - cure)",
            "(((temperature - 300[K])/10[K])^2 - cure)",
        )
        assert linear in extra
        extra = extra.replace(linear, squared)
    text = PLATE.format(
        name="exchange",
        condition=condition,
        other=COOLED,
        extra=extra,
        scheme=scheme,
        adaptive=", adaptive: {tolerance: 1e-3}" if adaptive else "",
    )
    model, mesh = _model(shared_dir, text)
    shared = _co_simulated(model, reads)
    balances: list[tuple[Any, ...]] = []
    plain = UserStateVariable.finish

    def finish(self: Any) -> None:
        assert self.eliminated is eliminated
        gained = self.defect if eliminated else self.unbalanced.copy()
        balances.append((gained, self.worst, self.largest, self.startup))
        plain(self)

    monkeypatch.setattr(UserStateVariable, "finish", finish)
    warned = []
    for folder, repeats in (("a", 0), ("b", 2)):
        publish(Loopback(_named(reads), 0.5, 2.0, repeats=repeats, implicit=repeats > 0))
        run = _solve(shared, mesh, shared_dir / folder, monkeypatch)
        warned.append([n for n in run.info.get("notes", ()) if "not conserved" in n])
    assert len(warned[0]) == 1
    assert warned[1] == warned[0]
    assert all(worst > 1e-6 * largest for _, worst, largest, _ in balances)
    (gained, *straight), (gained_again, *repeated) = balances
    assert gained_again == pytest.approx(gained, rel=allowed, abs=allowed)
    assert repeated == pytest.approx(straight, rel=allowed, abs=allowed)
    assert eliminated or straight[-1] == 0  # the start-up steps were taken once
