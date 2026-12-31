r"""Co-simulation through regions: a stand-in cell heats a body (ADR 0065, verification 1 to 3).

The double below is a program without space. It takes the volume mean of the temperature
over the regions of its interface and gives a total heat :math:`Q = Q_0 [1 + \beta (T - T_0)]`
in W, which the core spreads uniformly over the regions. It is published through a temporary
distribution, as a module would, and the model is read from a file.

- **Insulated body, explicit exchange.** The temperature stays uniform, and with backward
  Euler and one step per window it follows :math:`\theta_{n+1} = \theta_n (1 + a) + a / \beta`
  to round-off, with :math:`\theta = T - T_0`, :math:`a = \beta Q_0 \Delta t / C` and
  :math:`C = \rho c_p V`. So the heat given is conserved and the temperature returned is the
  mean: on a 2D axisymmetric model (:math:`V = \pi R^2 H`) and in 3D.
- **Order.** Against :math:`\theta(t) = (e^{\beta Q_0 t / C} - 1) / \beta` the explicit exchange
  is of first order in the window.
- **Implicit exchange.** Windows repeated until the heat settles give
  :math:`\theta_{n+1} = (\theta_n + a / \beta) / (1 - a)`, the law taken at the end of the window.
- **Energy.** A heated core inside a shell that conducts: the heat given by the cell is the
  heat stored in both, and the mean returned is that of the core alone. With the shell
  cooled at its surface, it is the heat stored plus the heat lost there.
- **Manufactured solution** (verification 2), on an axisymmetric model, with a source that
  holds the law: with the implicit exchange the L2 error falls with the mesh at the rate of
  the elements (P1 2, P2 3); with the explicit one, at first order in the window.

Also run under ``mpirun -n 2``: the cell is evaluated on process 0.
"""

from __future__ import annotations

import itertools
import math
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from omphys.domain.cosimulation import CoSimulationType
from omphys.domain.model import SimulationModel
from omphys.domain.shared import Identifier
from omphys.interfaces.api import validate

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")
pytest.importorskip("omphys_heat")

T0 = 300.0  # K
Q0 = 4.0  # W (W/m in 2D)
BETA = 0.02  # 1/K
RHO_CP = 2000.0 * 500.0  # J/(m^3*K)

SHAPES = {
    "axisymmetric": (
        "space: 2d_axisymmetric",
        "primitive: rectangle\n    size: [20 mm, 50 mm]",
        math.pi * 0.02**2 * 0.05,
        "m^3",
    ),
    "box": (
        "space: 3d",
        "primitive: box\n    size: [20 mm, 30 mm, 40 mm]",
        0.02 * 0.03 * 0.04,
        "m^3",
    ),
    "plane": ("space: 2d", "primitive: rectangle\n    size: [20 mm, 50 mm]", 0.02 * 0.05, "m^2"),
}

BODY = """\
schema_version: 1
name: stand_in_cell
geometry:
  {space}
  regions: [jelly_roll]
  boundaries: []
  source:
    {source}
mesh: {{max_size: 10 mm}}
materials:
  m:
    regions: jelly_roll
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 2000 kg/m^3
      heat_capacity: 500 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    sources:
      - {{type: heat_source, regions: jelly_roll, power_density: {{expression: "q_cell"}}}}
    initial: {{temperature: 300 K}}
studies:
  main:
    steps:
      - {{type: transient, span: {{end: {end} s, step: {step} s}}, scheme: backward_euler}}
co_simulation:
  type: stand_in
  study: main
  interfaces:
    cell:
      regions: jelly_roll
      physics: heat
      read:
        heat: {{name: q_cell, unit: W/m^3}}
"""

LAYERED = """\
schema_version: 1
name: stand_in_core
geometry:
  space: 2d_axisymmetric
  regions: [core, shell]
  boundaries: [surface]
  source:
    primitive: disk
    center: [0 m, 0 m]
    layers: {core: 10 mm, shell: 5 mm}
    sides: {surface: outer}
mesh: {max_size: 3 mm}
materials:
  m:
    regions: [core, shell]
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 2000 kg/m^3
      heat_capacity: 500 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    sources:
      - {type: heat_source, regions: core, power_density: {expression: "q_cell"}}
    initial: {temperature: 300 K}
studies:
  main:
    steps:
      - {type: transient, span: {end: 40 s, step: 5 s}, scheme: backward_euler}
co_simulation:
  type: stand_in
  study: main
  interfaces:
    cell:
      regions: core
      physics: heat
      read:
        heat: {name: q_cell, unit: W/m^3}
"""


@dataclass
class StandInCell:
    """A program without space: a total heat that follows the mean temperature it is given."""

    window: float
    end: float
    implicit: bool = False
    tolerance: float = 1e-12
    """Relative change of the heat below which an implicit window is accepted."""
    others: tuple[str, ...] = ()
    """Regions outside the interface whose stored heat is recorded too."""
    means: list[float] = field(default_factory=list)
    """Mean temperature (K) at the end of each accepted window."""
    given: float = 0.0
    """Heat given in the accepted windows, in J."""
    stored: list[float] = field(default_factory=list)
    """Integral of the temperature rise over each of ``others``, at the end (K*m^3)."""
    iterations: int = 0
    calls: int = 0
    """Evaluations of the law on this process."""

    def start(self, contexts: Mapping[str, Any], states: Mapping[str, Any], t0: float) -> float:
        from omphys.infrastructure.fenicsx import ExternalScalar, RegionExchange

        [context] = contexts.values()
        [self.state] = states.values()
        assert context.model.co_simulation is not None
        [interface] = context.model.co_simulation.interfaces
        [external] = interface.reads
        scalar = context.external[str(external.name)]
        assert isinstance(scalar, ExternalScalar)
        self.scalar = scalar
        self.exchange = RegionExchange(context, interface.regions)
        self.rest = [RegionExchange(context, [Identifier(name)]) for name in self.others]
        self.begin = t0
        self.heat = self._law(self.exchange.mean(self.state))
        self._give()
        return self.window

    def _law(self, mean: float) -> float:
        """Heat in W for a mean temperature in K, computed on process 0 only."""

        def compute() -> float:
            self.calls += 1
            return Q0 * (1 + BETA * (mean - T0))

        return float(self.exchange.from_root(compute))

    def _give(self) -> None:
        self.scalar.set(self.exchange.density(self.heat))

    def bind(self, residuals: Mapping[str, Any], fixed: Mapping[str, Any]) -> None:
        pass

    def max_step(self, now: float) -> float:
        return self.begin + self.window - now

    def before_step(self, now: float, dt: float) -> None:
        self._give()

    def after_solve(self, now: float, dt: float) -> None:
        pass

    def after_step(self, now: float, dt: float) -> Any:
        from omphys.infrastructure.fenicsx import WindowOutcome

        if now < self.begin + self.window - 1e-9:
            return WindowOutcome.ACCEPT
        mean = self.exchange.mean(self.state)
        if self.implicit:  # the law at the end of the window, until the heat settles
            heat = self._law(mean)
            settled = abs(heat - self.heat) <= self.tolerance * abs(Q0)
            self.heat = heat
            if not settled:
                self.iterations += 1
                return WindowOutcome.REPEAT_WINDOW
        self.given += self.heat * self.window
        self.means.append(mean)
        self.begin = now
        if not self.implicit:  # the next window, with the temperature at its start
            self.heat = self._law(mean)
        if now >= self.end - 1e-9:
            self.stored = [other.integral(self.state) - T0 * other.volume for other in self.rest]
            return WindowOutcome.FINISHED
        return WindowOutcome.ACCEPT

    def close(self) -> None:
        pass

    def report(self) -> dict[str, Any]:
        return {"participant": "stand_in", "volume": self.exchange.volume}


def _settings(raw: object) -> object:
    return raw


@pytest.fixture
def shared_dir(tmp_path: Path) -> Path:
    """A folder seen by every MPI process (rank 0's ``tmp_path``)."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    return Path(comm.bcast(str(tmp_path) if comm.rank == 0 else None, root=0))


@pytest.fixture
def publish(shared_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[StandInCell], None]:
    """Install the stand-in as the co-simulation type ``stand_in``, for this test only."""
    from mpi4py import MPI

    info = shared_dir / "site" / "omphys_stand_in-1.0.0.dist-info"
    if MPI.COMM_WORLD.rank == 0:
        info.mkdir(parents=True)
        (info / "METADATA").write_text(
            "Metadata-Version: 2.1\nName: omphys-stand-in\nVersion: 1.0.0\n"
        )
        (info / "entry_points.txt").write_text(
            "[omphys.cosimulation]\nstand_in = omphys_stand_in:TYPE\n"
            "[omphys.fenicsx.cosimulation]\nstand_in = omphys_stand_in:create\n"
        )
    MPI.COMM_WORLD.barrier()
    monkeypatch.syspath_prepend(str(info.parent))
    module = ModuleType("omphys_stand_in")
    module.TYPE = CoSimulationType("stand_in", _settings)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "omphys_stand_in", module)

    def install(participant: StandInCell) -> None:
        module.create = lambda model: participant  # type: ignore[attr-defined]

    return install


def _model(folder: Path, text: str) -> tuple[SimulationModel, Any]:
    """Read and mesh a model file."""
    from mpi4py import MPI

    from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher

    path = folder / "model.yaml"
    if MPI.COMM_WORLD.rank == 0:
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    MPI.COMM_WORLD.barrier()
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    source = report.document.geometry.source
    return report.model, GmshPrimitiveMesher().mesh(report.model, source, folder)


def _run(
    folder: Path, text: str, cell: StandInCell, series: list[Any] | None = None
) -> tuple[tuple[float, float], Any]:
    """Solve; return the lowest and highest final temperature (K) and the engine's info.

    ``series`` receives the boundary series of the run.
    """
    import numpy as np
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx import FenicsxSolverBackend, backend

    model, mesh = _model(folder, text)
    last: list[Any] = []
    plain = backend.FieldOutput.write

    def write(self: Any, function: Any, time: float = 0.0, *combination: Any) -> None:
        if function.name == "temperature":
            last[:] = [function.x.array.copy()]
        plain(self, function, time, *combination)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(backend.FieldOutput, "write", write)
        result = FenicsxSolverBackend().solve(model, mesh, folder / "out")
    if series is not None:
        series.extend(result.boundary_series)
    comm = MPI.COMM_WORLD
    low = comm.allreduce(float(np.min(last[0])), op=MPI.MIN)
    high = comm.allreduce(float(np.max(last[0])), op=MPI.MAX)
    return (low, high), result.info


def _explicit(steps: int, a: float) -> float:
    """Rise (K) after ``steps`` windows of the explicit exchange."""
    theta = 0.0
    for _ in range(steps):
        theta = theta * (1 + a) + a / BETA
    return theta


@pytest.mark.parametrize("shape", list(SHAPES))
def test_the_heat_given_is_conserved_and_the_mean_is_returned(
    shape: str, shared_dir: Path, publish: Callable[[StandInCell], None]
) -> None:
    from mpi4py import MPI

    space, source, volume, unit = SHAPES[shape]
    capacity = RHO_CP * volume
    end, window = 200.0, 25.0
    if shape == "plane":  # per metre of depth: a longer run for the same rise
        end, window = 20000.0, 2500.0
    cell = StandInCell(window, end)
    publish(cell)
    text = BODY.format(space=space, source=source, end=end, step=window)
    (low, high), info = _run(shared_dir, text, cell)
    assert cell.exchange.unit == unit
    assert cell.exchange.volume == pytest.approx(volume, rel=1e-12)
    steps = round(end / window)
    rise = _explicit(steps, BETA * Q0 * window / capacity)
    print(f"{shape}: rise {rise:.6f} K, field {low - T0:.6f} to {high - T0:.6f} K")
    assert rise > 5.0
    assert low - T0 == pytest.approx(rise, rel=1e-9)
    assert high - T0 == pytest.approx(rise, rel=1e-9)
    assert cell.means[-1] - T0 == pytest.approx(rise, rel=1e-9)
    assert len(cell.means) == steps
    assert cell.given == pytest.approx(capacity * rise, rel=1e-9)  # heat given = heat stored
    assert cell.calls == (steps + 1 if MPI.COMM_WORLD.rank == 0 else 0)
    assert info["co_simulation"]["windows"] == steps
    assert info["co_simulation"]["volume"] == pytest.approx(volume, rel=1e-12)


def test_the_explicit_exchange_is_of_first_order_in_the_window(
    shared_dir: Path, publish: Callable[[StandInCell], None]
) -> None:
    space, source, volume, _ = SHAPES["axisymmetric"]
    end = 400.0
    exact = (math.exp(BETA * Q0 * end / (RHO_CP * volume)) - 1) / BETA
    errors = []
    for index, window in enumerate((100.0, 50.0, 25.0)):
        cell = StandInCell(window, end)
        publish(cell)
        text = BODY.format(space=space, source=source, end=end, step=window)
        (low, _), _ = _run(shared_dir / str(index), text, cell)
        errors.append(abs(low - T0 - exact))
    rates = [math.log2(coarse / fine) for coarse, fine in itertools.pairwise(errors)]
    print(f"exact rise {exact:.4f} K, errors {errors}, rates {rates}")
    assert exact > 20.0
    assert rates[-1] == pytest.approx(1.0, abs=0.1)


def test_the_implicit_exchange_takes_the_law_at_the_end_of_the_window(
    shared_dir: Path, publish: Callable[[StandInCell], None]
) -> None:
    space, source, volume, _ = SHAPES["axisymmetric"]
    end, window = 200.0, 25.0
    cell = StandInCell(window, end, implicit=True)
    publish(cell)
    text = BODY.format(space=space, source=source, end=end, step=window)
    (low, high), info = _run(shared_dir, text, cell)
    a = BETA * Q0 * window / (RHO_CP * volume)
    theta = 0.0
    for _ in range(round(end / window)):
        theta = (theta + a / BETA) / (1 - a)
    print(f"implicit rise {theta:.6f} K, found {low - T0:.6f} K, {cell.iterations} repeats")
    assert low - T0 == pytest.approx(theta, rel=1e-9)
    assert high - T0 == pytest.approx(theta, rel=1e-9)
    assert cell.given == pytest.approx(RHO_CP * volume * theta, rel=1e-9)
    assert cell.iterations >= 8  # every window was solved again at least once
    assert info["co_simulation"]["implicit"] is True
    assert info["co_simulation"]["iterations"] == 8 + cell.iterations
    assert info["time_steps"] == 8  # the repeated windows leave no trace


@dataclass
class StoppingCell(StandInCell):
    """A cell that ends the step at ``last`` s: inside a window, or at the start of one."""

    last: float = 0.0
    may_stop: bool = True
    stop: float | None = None

    def max_step(self, now: float) -> float:
        end = min(self.begin + self.length, self.last)
        self.stop = self.last if self.last < self.begin + self.length else None
        return end - now

    @property
    def length(self) -> float:
        """Length of a whole window; ``window`` is that of the one being solved."""
        return self.whole

    whole: float = 20.0

    def after_step(self, now: float, dt: float) -> Any:
        from omphys.infrastructure.fenicsx import WindowOutcome

        self.window = min(self.whole, self.last - self.begin)
        outcome = super().after_step(now, dt)
        ended = outcome is WindowOutcome.ACCEPT and self.stop is not None and now >= self.stop
        return WindowOutcome.FINISHED if ended else outcome


@pytest.mark.parametrize("implicit", [False, True], ids=["explicit", "implicit"])
@pytest.mark.parametrize(
    ("last", "lengths"), [(47.0, (20.0, 20.0, 7.0)), (40.0, (20.0, 20.0))], ids=["cut", "between"]
)
def test_the_other_program_may_end_the_step_early(
    last: float,
    lengths: tuple[float, ...],
    implicit: bool,
    shared_dir: Path,
    publish: Callable[[StandInCell], None],
) -> None:
    """The run ends as if the span did: the last fields, time and counts are of that instant."""
    space, source, volume, _ = SHAPES["axisymmetric"]
    cell = StoppingCell(20.0, 100.0, implicit=implicit, last=last)
    publish(cell)
    (low, high), info = _run(
        shared_dir, BODY.format(space=space, source=source, end=100.0, step=20.0), cell
    )
    theta = 0.0
    for length in lengths:
        a = BETA * Q0 * length / (RHO_CP * volume)
        theta = (theta + a / BETA) / (1 - a) if implicit else theta * (1 + a) + a / BETA
    print(f"stopped at {last} s: rise {theta:.6f} K, found {low - T0:.6f} K")
    assert low - T0 == pytest.approx(theta, rel=1e-9)
    assert high - T0 == pytest.approx(theta, rel=1e-9)
    assert cell.given == pytest.approx(RHO_CP * volume * theta, rel=1e-9)
    assert info["co_simulation"]["stopped_at_s"] == last
    assert info["co_simulation"]["windows"] == len(lengths)
    assert info["time_steps"] == len(lengths)


def test_only_a_participant_that_says_so_may_end_early(
    shared_dir: Path, publish: Callable[[StandInCell], None]
) -> None:
    from omphys.application.ports.simulation import SimulationError

    space, source, _, _ = SHAPES["axisymmetric"]
    cell = StoppingCell(20.0, 100.0, last=47.0, may_stop=False)
    publish(cell)
    text = BODY.format(space=space, source=source, end=100.0, step=20.0)
    with pytest.raises(SimulationError, match="ended at t = 47 s, but the span"):
        _run(shared_dir, text, cell)


def test_the_heat_of_a_core_is_stored_in_core_and_shell(
    shared_dir: Path, publish: Callable[[StandInCell], None]
) -> None:
    cell = StandInCell(5.0, 40.0, others=("core", "shell"))
    publish(cell)
    (low, high), _ = _run(shared_dir, LAYERED, cell)
    core, shell = cell.stored
    volume = cell.exchange.volume
    print(
        f"core {volume:.4e} m^3, given {cell.given:.6f} J, stored {RHO_CP * (core + shell):.6f} J,"
        f" field {low - T0:.3f} to {high - T0:.3f} K, core mean {cell.means[-1] - T0:.3f} K"
    )
    assert volume == pytest.approx(4 / 3 * math.pi * 0.01**3, rel=0.02)  # straight edges
    assert high - low > 1.0  # the shell is colder: the mean is not the field's value
    assert cell.given == pytest.approx(RHO_CP * (core + shell), rel=1e-9)
    assert cell.means[-1] - T0 == pytest.approx(core / volume, rel=1e-12)
    assert low < T0 + shell / (4 / 3 * math.pi * 0.015**3 - volume) < cell.means[-1] < high


def test_the_heat_given_is_stored_or_lost_through_a_cooled_boundary(
    shared_dir: Path, publish: Callable[[StandInCell], None]
) -> None:
    cell = StandInCell(5.0, 40.0, others=("core", "shell"))
    publish(cell)
    cooled = """\
    type: heat_transfer
    boundary_conditions:
      - type: convection
        boundaries: surface
        heat_transfer_coefficient: 500 W/(m^2*K)
        external_temperature: 299 K
"""
    text = LAYERED.replace("    type: heat_transfer\n", cooled)
    series: list[Any] = []
    _run(shared_dir, text + "output: {boundary_series: true}\n", cell, series)
    [flow] = [s for s in series if s.name == "heat_flow" and s.boundary == "surface"]
    out = [v * dt for v, dt in zip(flow.values, flow.intervals, strict=True) if dt is not None]
    stored, lost = RHO_CP * sum(cell.stored), sum(out)
    print(f"given {cell.given:.6f} J, stored {stored:.6f} J, lost {lost:.6f} J")
    assert len(out) == 8
    assert abs(lost) > 0.1 * cell.given
    assert cell.given == pytest.approx(stored + lost, rel=1e-9)


# --------------------------------------------------------------- manufactured solution

MMS_R, MMS_H = 1.0, 1.0  # m
MMS_A, MMS_TAU = 10.0, 100.0  # K, s
MMS_K, MMS_RHO_CP = 1.0, 1000.0  # W/(m*K), J/(m^3*K)
MMS_MEAN = 1 + 7 / 30
"""Mean of ``1 + cos(pi z / H) / 2 + (r / R)^2 - (2 / 3) (r / R)^3`` over the cylinder."""

SHAPE = "(1 + cos(pi*z/1[m])/2 + (r/1[m])^2 - 2/3*(r/1[m])^3)"
LAPLACIAN = "(4 - 6*r/1[m] - pi^2*cos(pi*z/1[m])/2)"  # of the shape, in 1/m^2

MMS = """\
schema_version: 1
name: stand_in_mms
geometry:
  space: 2d_axisymmetric
  regions: [jelly_roll]
  boundaries: []
  source:
    primitive: rectangle
    size: [1 m, 1 m]
mesh: {{max_size: {size} m}}
materials:
  m:
    regions: jelly_roll
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    sources:
      - type: heat_source
        regions: jelly_roll
        power_density: {{expression: "q_cell + {rest}"}}
    initial: {{temperature: 300 K}}
studies:
  main:
    steps:
      - {{type: transient, span: {{end: 100 s, step: {step} s}}, scheme: backward_euler}}
co_simulation:
  type: stand_in
  study: main
  interfaces:
    cell:
      regions: jelly_roll
      physics: heat
      read:
        heat: {{name: q_cell, unit: W/m^3}}
"""


def _mms_error(folder: Path, cell: StandInCell, size: float, degree: int, step: float) -> float:
    r"""Solve the manufactured problem; return the L2 error at the end, in K m^(3/2).

    :math:`T = T_0 + A (t / \tau) s(r, z)`, with the shape :math:`s` above, flat at the axis
    and at every side. The source is :math:`\rho c_p \partial_t T - k \nabla^2 T`, of which
    the cell gives :math:`(Q_0 / V) [1 + \beta (\bar T - T_0)]` and the model file the rest.
    Linear in time, so backward Euler adds no error of its own.
    """
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx import FenicsxSolverBackend, backend

    volume = math.pi * MMS_R**2 * MMS_H
    rate = MMS_A / MMS_TAU
    law = BETA * Q0 / volume * rate * MMS_MEAN
    rest = (
        f"{MMS_RHO_CP * rate}[W/m^3]*{SHAPE} - {MMS_K * rate}[W/(m^3*s)]*t*{LAPLACIAN}"
        f" - {Q0 / volume}[W/m^3] - {law}[W/(m^3*s)]*t"
    )
    text = MMS.format(size=size, degree=degree, step=step, rest=rest)
    model, mesh = _model(folder, text)
    errors: list[float] = []
    plain = backend.FieldOutput.write

    def write(self: Any, function: Any, time: float = 0.0, *combination: Any) -> None:
        if function.name == "temperature" and time > 99.0:
            domain = function.function_space.mesh
            r, z = ufl.SpatialCoordinate(domain)
            shape = 1 + ufl.cos(ufl.pi * z / MMS_H) / 2 + (r / MMS_R) ** 2
            shape -= 2 / 3 * (r / MMS_R) ** 3
            exact = T0 + MMS_A * time / MMS_TAU * shape
            dx = ufl.Measure("dx", domain=domain, metadata={"quadrature_degree": 8})
            form = fem.form((function - exact) ** 2 * 2 * ufl.pi * r * dx)
            total = domain.comm.allreduce(fem.assemble_scalar(form), op=MPI.SUM)
            errors[:] = [float(np.sqrt(total))]
        plain(self, function, time, *combination)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(backend.FieldOutput, "write", write)
        FenicsxSolverBackend().solve(model, mesh, folder / "out")
    assert cell.means[-1] - T0 == pytest.approx(MMS_A * MMS_MEAN, rel=0.05)
    return errors[0]


@pytest.mark.parametrize(
    ("degree", "sizes"), [(1, (0.2, 0.1, 0.05)), (2, (0.2, 0.1, 0.05))], ids=["p1", "p2"]
)
def test_manufactured_solution_in_space(
    degree: int,
    sizes: tuple[float, ...],
    shared_dir: Path,
    publish: Callable[[StandInCell], None],
) -> None:
    """Implicit exchange: only the error of the mesh is left, of order ``degree + 1``."""
    errors = []
    for index, size in enumerate(sizes):
        cell = StandInCell(25.0, 100.0, implicit=True)
        publish(cell)
        errors.append(_mms_error(shared_dir / str(index), cell, size, degree, 25.0))
    rates = [math.log2(coarse / fine) for coarse, fine in itertools.pairwise(errors)]
    print(f"P{degree}: errors {errors}, rates {rates}")
    assert rates[-1] == pytest.approx(degree + 1, abs=0.3)


def test_manufactured_solution_in_time(
    shared_dir: Path, publish: Callable[[StandInCell], None]
) -> None:
    """Explicit exchange on a fine mesh: the error of the window, of first order."""
    errors = []
    for index, window in enumerate((50.0, 25.0, 12.5)):
        cell = StandInCell(window, 100.0)
        publish(cell)
        errors.append(_mms_error(shared_dir / str(index), cell, 0.1, 2, window))
    rates = [math.log2(coarse / fine) for coarse, fine in itertools.pairwise(errors)]
    print(f"explicit: errors {errors}, rates {rates}")
    assert rates[-1] == pytest.approx(1.0, abs=0.1)


def test_a_failure_of_the_other_program_reaches_every_process() -> None:
    """The program runs on process 0 only: the others must not wait for its answer."""
    from types import SimpleNamespace

    from mpi4py import MPI

    from omphys.application.ports.simulation import SimulationError
    from omphys.infrastructure.fenicsx import RegionExchange

    exchange = RegionExchange.__new__(RegionExchange)
    exchange._context = SimpleNamespace(mesh=SimpleNamespace(comm=MPI.COMM_WORLD))  # type: ignore[assignment]

    def fails() -> float:
        raise ValueError("the cell is empty")

    with pytest.raises(SimulationError, match="the cell is empty"):
        exchange.from_root(fails)
    assert exchange.from_root(lambda: MPI.COMM_WORLD.rank) == 0
