"""Omphys as a participant of a preCICE coupling (ADR 0053): a thin adapter of its own.

It implements :class:`~omphys.infrastructure.fenicsx.cosimulation.TimeWindowParticipant`
on the Python bindings of preCICE 3 (``pyprecice``), which the user installs. The
coupling mesh of an interface is the set of nodes of the field's space on its boundaries,
each process giving those it owns, so the data read land on the degrees of freedom of the
external fields without an interpolation here: preCICE maps between the meshes.
"""

from __future__ import annotations

import shutil
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.cosimulation import CoSimulation, CoSimulationInterface
from omphys.domain.model import SimulationModel
from omphys.domain.study import TimeScheme, Transient
from omphys.infrastructure.fenicsx import ExternalFunction, WindowOutcome
from omphys.infrastructure.fenicsx.backend import load_formulation
from omphys.infrastructure.fenicsx.context import BoundaryReaction, FenicsxContext
from omphys_cosim.domain import InterfaceSettings, PreciceSettings, WrittenData
from omphys_cosim.infrastructure.configuration import PreciceConfiguration, read_configuration
from omphys_cosim.infrastructure.fenicsx.flow import BoundaryFlow, InterfaceMass

INSTALL = 'micromamba install -n omphys -c conda-forge "precice=3.4" "pyprecice=3.4"'
"""How to install the coupling library next to the locked engine (ADR 0053)."""

SAME = 1e-9
"""Relative difference under which two lengths of time are the same."""


def load_precice() -> Any:
    """Import the Python bindings of preCICE.

    Raises
    ------
    SimulationError
        If they are missing (with the command that installs them) or not of version 3.
    """
    try:
        import precice
    except ImportError as error:
        msg = (
            "co-simulation of type precice needs the preCICE library and its Python bindings, "
            f"which are not installed ({error}). Install them in the engine's environment "
            f"(named omphys here): {INSTALL}"
        )
        raise SimulationError(msg) from error
    version = library_version(precice)
    if version.split(".")[0] != "3":
        msg = f"co-simulation needs preCICE 3, but {version} is installed; run: {INSTALL}"
        raise SimulationError(msg)
    return precice


def library_version(precice: Any) -> str:
    """Version of the preCICE library, such as ``3.4.0``."""
    text = precice.get_version_information()
    text = text.decode() if isinstance(text, bytes) else str(text)
    return str(text.split(";")[0])


def _check_world(comm: Any) -> None:
    """Refuse a mesh that is not on every process of the run.

    preCICE is left to use the world communicator. The communicator argument of pyprecice
    3.4 cannot be used: it hands preCICE the address of the mpi4py object, not that of its
    ``MPI_Comm``, so preCICE saw one process where there were two.
    """
    from mpi4py import MPI

    if MPI.Comm.Compare(comm, MPI.COMM_WORLD) not in (MPI.IDENT, MPI.CONGRUENT):
        msg = (
            f"co-simulation needs the mesh on all {MPI.COMM_WORLD.size} processes of the run; "
            f"it is on {comm.size}"
        )
        raise SimulationError(msg)


@dataclass(slots=True)
class _Exchange:
    """What one interface exchanges, on this process."""

    settings: InterfaceSettings
    interface: CoSimulationInterface
    dofs: Any
    """Owned degrees of freedom of the field, and of the external fields, on it."""
    points: Any
    vertices: Any = None
    """preCICE's numbers of those nodes."""
    mass: InterfaceMass | None = None
    """For the densities: only when some data are per node or per area."""
    flow: BoundaryFlow | None = None


class PreciceParticipant:
    """The preCICE side of the co-simulated step of a model.

    Parameters
    ----------
    model : SimulationModel
        The model; its co-simulation is of type ``precice``.
    library : callable, optional
        Gives the ``precice`` module (tests pass a double).
    """

    def __init__(self, model: SimulationModel, library: Callable[[], Any] = load_precice) -> None:
        """Import the library, so that a run without it stops before meshing the exchange."""
        assert model.co_simulation is not None
        assert isinstance(model.co_simulation.settings, PreciceSettings)
        self.implicit = False
        self._setup: CoSimulation = model.co_simulation
        self._axes: tuple[str, ...] = ()
        self._settings: PreciceSettings = model.co_simulation.settings
        self._library = library()
        self._precice: Any = None
        self._exchanges: list[_Exchange] = []
        self._signs: dict[str, float] = {}
        self._averages = False
        self._solved: list[tuple[float, list[Any]]] = []
        self._finished = False
        self._iterations = 1
        self._limit: int | None = None
        self._exhausted = 0
        self._spent = 0.0
        self._entry: dict[str, Any] = {}

    # ------------------------------------------------------------ protocol

    def start(
        self, contexts: Mapping[str, FenicsxContext], states: Mapping[str, Any], t0: float
    ) -> float:
        """Register the coupling meshes, connect to the other participant and read the data.

        Raises
        ------
        SimulationError
            If the configuration does not fit the model, or preCICE fails.
        """
        [context] = contexts.values()  # one physics (the core refuses more)
        [state] = states.values()
        self._context, self._state = context, state
        self._axes = context.model.geometry.space.coordinates
        self._time = self._window = t0
        configuration = self._configuration(context, t0)
        self._limit = configuration.max_iterations
        self._exchanges = [
            self._exchange(settings, interface)
            for settings, interface in zip(
                self._settings.interfaces, self._setup.interfaces, strict=True
            )
        ]
        comm = context.mesh.comm
        _check_world(comm)
        with self._calling("start"):
            self._precice = self._library.Participant(
                self._settings.participant, str(configuration.path), comm.rank, comm.size
            )
        for exchange in self._exchanges:
            self._register(exchange)
        with self._calling("initialize"):
            if self._precice.requires_initial_data():
                self._write()
            self._precice.initialize()
            self.implicit = bool(self._precice.requires_writing_checkpoint())
            length = float(self._precice.get_max_time_step_size())
        self._read(0.0)
        self._describe(configuration)
        return length

    def bind(self, residuals: Mapping[str, Any], fixed: Mapping[str, Sequence[Any]]) -> None:
        """Prepare the flows to write from the residual of a step."""
        [residual] = residuals.values()
        [conditions] = fixed.values()
        step = self._context.step
        assert isinstance(step, Transient)
        theta = all(v.time_order == 1 for v in self._context.setup.interface.variables)
        self._averages = (
            bool(self._signs) and theta and step.scheme is not TimeScheme.BACKWARD_EULER
        )
        if self._averages:
            self._context.notes.append(
                "co-simulation: with the Crank-Nicolson scheme the flow written is the mean of "
                "the step; backward Euler gives that of its end"
            )
        for exchange in self._exchanges:
            if any(w.flow for w in exchange.settings.writes):
                exchange.flow = BoundaryFlow(
                    self._context, residual, exchange.interface.boundaries, exchange.dofs
                )
                self._note_shared_nodes(exchange, conditions)

    def _note_shared_nodes(self, exchange: _Exchange, conditions: Sequence[Any]) -> None:
        """Say when a node of the interface also takes the reaction of a fixed neighbour."""
        import numpy as np
        from mpi4py import MPI

        others: list[Any] = [np.empty(0, dtype=np.int32)]
        size = self._state.function_space.dofmap.index_map_bs
        for condition in conditions:
            dofs = condition.dof_indices()[0] // size  # nodes
            inside = np.isin(exchange.dofs, dofs)
            comm = self._context.mesh.comm
            if not comm.allreduce(bool(inside.all()), op=MPI.LAND):  # not the interface's own
                others.append(exchange.dofs[inside])
        shared = len(np.unique(np.concatenate(others)))
        if self._context.mesh.comm.allreduce(shared, op=MPI.SUM):
            self._context.notes.append(
                f"co-simulation: interface {exchange.settings.name} meets a boundary with a fixed "
                "value; the flow written at the nodes they share includes that boundary's, which "
                "is exact only between meshes that match at the interface"
            )

    def max_step(self, now: float) -> float:
        """Return what is left of the time window, in s."""
        with self._calling("get_max_time_step_size"):
            return float(self._precice.get_max_time_step_size())

    def before_step(self, now: float, dt: float) -> None:
        """Read the data of ``now + dt``: preCICE counts from the last step it was told of."""
        self._read(now + dt - self._time)

    def after_solve(self, now: float, dt: float) -> None:
        """Keep the flows of a solve when the step's mean is written (Crank-Nicolson)."""
        if self._averages:
            flows = [None if e.flow is None else e.flow.nodal() for e in self._exchanges]
            self._solved.append((dt, flows))

    def _flow(self, number: int, dt: float) -> Any:
        """Flow through each node of an interface to write for the step of ``dt`` just solved.

        With backward Euler, that of the end of the step. With Crank-Nicolson, the mean
        of the step: its solves may be two halves, each with a flow of its own.
        """
        flow = self._exchanges[number].flow
        assert flow is not None
        if not self._averages:
            return flow.nodal()
        length, total = self._solved[-1][0], self._solved[-1][0] * self._solved[-1][1][number]
        for part, flows in reversed(self._solved[:-1]):
            if length >= dt * (1 - SAME):
                break
            length += part
            total = total + part * flows[number]
        return total / length

    def after_step(self, now: float, dt: float) -> WindowOutcome:
        """Write the data of the step, advance the coupling and say what comes next."""
        self._write(dt)
        self._solved.clear()
        with self._calling("advance"):
            left = float(self._precice.get_max_time_step_size())
            self._precice.advance(left if abs(left - dt) <= SAME * left else dt)
            if self._precice.requires_reading_checkpoint():
                self._time = self._window
                self._iterations += 1
                return WindowOutcome.REPEAT_WINDOW
            self._time = now
            if self._precice.is_time_window_complete():
                self._window = now
                self._exhausted += self.implicit and self._iterations == self._limit
                self._iterations = 1
            if not self._precice.is_coupling_ongoing():
                self._finished = True
                return WindowOutcome.FINISHED
            self._precice.requires_writing_checkpoint()  # the march has taken it, or will
        return WindowOutcome.ACCEPT

    def close(self) -> None:
        """Leave the coupling and move preCICE's own logs next to the results."""
        if self._precice is None:
            return
        try:
            with self._calling("finalize"):
                self._precice.finalize()
        except SimulationError:
            if self._finished:
                raise  # otherwise the run already failed: keep that error
        finally:
            self._precice = None
        if self._exhausted:
            self._context.notes.append(
                f"WARNING: co-simulation: {self._exhausted} time window(s) used all the "
                f"{self._limit} iterations that the preCICE configuration allows, so the two "
                "sides may not agree there and the results may be wrong; see the "
                "precice-...-convergence.log that the second participant of the scheme writes, "
                "and change the acceleration, the convergence measures, the window or "
                "max-iterations"
            )
        self._move_logs()

    def report(self) -> Mapping[str, Any]:
        """Return the names, meshes and data of the coupling, for the manifest."""
        return {
            **self._entry,
            "windows_at_max_iterations": self._exhausted,
            "coupling_library_time_s": round(self._spent, 3),
        }

    # ------------------------------------------------------------ set-up

    def _configuration(self, context: FenicsxContext, t0: float) -> PreciceConfiguration:
        """Read the configuration and check it against the model."""
        path = Path(self._settings.configuration)
        if not path.is_absolute() and context.base_dir is not None:
            path = context.base_dir / path
        path = path.resolve()
        found = read_configuration(path, self._settings)
        if found.problems:
            msg = f"the preCICE configuration {path} does not fit the model: "
            raise SimulationError(msg + "; ".join(found.problems))
        assert isinstance(context.step, Transient)
        length = context.step.span.end.si_value - t0
        if found.max_time is not None and abs(found.max_time - length) > SAME * length:
            msg = (
                f"the co-simulated step lasts {length:g} s, but max-time in {path} is "
                f"{found.max_time:g} s; give both the same length"
            )
            raise SimulationError(msg)
        if found.unset:
            context.notes.append(
                f"WARNING: co-simulation: {', '.join(found.unset)} is zero in the first time "
                'window, because the explicit scheme exchanges no initial data; add initialize="'
                f'true" to its exchange in {path.name}, or use an implicit scheme'
            )
        return found

    def _exchange(
        self, settings: InterfaceSettings, interface: CoSimulationInterface
    ) -> _Exchange:
        """Find the nodes of an interface and check what it writes."""
        import numpy as np

        context, space = self._context, self._state.function_space
        if space.num_sub_spaces and space.value_shape == ():  # a mixed space (ADR 0037)
            msg = (
                f"interface {interface.name}: physics {context.setup.label} solves a mixed "
                "field; co-simulation needs its displacement form"
            )
            raise SimulationError(msg)
        dofs = np.unique(context.boundary_dofs(space, interface.boundaries))
        dofs = dofs[dofs < space.dofmap.index_map.size_local]
        points = space.tabulate_dof_coordinates()[dofs]
        scalar = context.function_space(("Lagrange", space.ufl_element().degree))
        for name in [n for r in settings.reads for n in r.names(self._axes)]:
            other = _field(context, name).function_space
            size = other.dofmap.index_map.size_local
            if size != space.dofmap.index_map.size_local or not np.array_equal(
                other.tabulate_dof_coordinates()[dofs], points
            ):
                msg = f"interface {interface.name}: the nodes of {name} are not the field's"
                raise SimulationError(msg)
        for written in settings.writes:
            if written.flow:
                self._signs[written.source] = self._sign(written)
        mass = None
        if any(w.flow for w in settings.writes) or any(r.nodal for r in settings.reads):
            mass = InterfaceMass(context, scalar, interface.boundaries, dofs)
        return _Exchange(settings, interface, dofs, points, mass=mass)

    def _sign(self, written: WrittenData) -> float:
        """Check that the physics reports a flow; return 1 if it counts it outward, else -1."""
        context = self._context
        name = str(context.setup.interface.name)
        report = getattr(load_formulation(name), "boundary_quantities", None)
        quantities = [] if report is None else report(context, context.setup, self._state)
        flows = {
            q.name if q.component is None else q.name.rsplit("_", 1)[0]: q
            for q in quantities
            if isinstance(q, BoundaryReaction)
        }  # reaction_force_x, reaction_force_y: the vector reaction_force
        if written.source not in flows:
            listed = ", ".join(flows) or "none"
            msg = f"{written.data}: {name} has no boundary flow {written.source}; it has: {listed}"
            raise SimulationError(msg)
        return -1.0 if flows[written.source].inward else 1.0

    def _register(self, exchange: _Exchange) -> None:
        """Give preCICE the nodes of an interface."""
        import numpy as np

        mesh = exchange.settings.mesh
        with self._calling("set_mesh_vertices"):
            dimension = int(self._precice.get_mesh_dimensions(mesh))
            wanted = max(2, self._context.mesh.geometry.dim)  # preCICE has no 1D meshes
            if dimension != wanted:
                msg = f"mesh {mesh} has {dimension} dimensions; this model needs {wanted}"
                raise SimulationError(msg)
            points = np.ascontiguousarray(exchange.points[:, :dimension])
            if len(points):
                exchange.vertices = self._precice.set_mesh_vertices(mesh, points)
            else:
                exchange.vertices = np.empty(0, dtype=np.int32)
            axes = len(self._axes)
            size = axes if self._state.function_space.value_shape != () else 1
            for data, count in [
                *((r.data, axes if r.vector else 1) for r in exchange.settings.reads),
                *((w.data, size) for w in exchange.settings.writes),
            ]:
                found = int(self._precice.get_data_dimensions(mesh, data))
                if found != count:
                    kinds = {True: "a vector", False: "a scalar"}
                    msg = (
                        f"{data} is {kinds[found > 1]} in the preCICE configuration, but "
                        f"{kinds[count > 1]} in the model (interface {exchange.settings.name})"
                    )
                    raise SimulationError(msg)
            if self._precice.requires_mesh_connectivity_for(mesh):
                self._context.notes.append(
                    f"co-simulation: the mapping of mesh {mesh} asks for its edges or faces, "
                    "which are not given yet: preCICE projects to the nearest vertex; use a "
                    "radial basis function mapping between meshes that do not match"
                )

    # ------------------------------------------------------------ data

    def _read(self, relative: float) -> None:
        """Read every external field ``relative`` s after the last step preCICE knows."""
        import numpy as np

        with self._calling("read_data"):
            left = float(self._precice.get_max_time_step_size())
            at = min(max(relative, 0.0), left)
            for exchange in self._exchanges:
                for read in exchange.settings.reads:
                    names = read.names(self._axes)
                    values = np.zeros((len(exchange.dofs), len(names)))
                    if len(exchange.dofs):
                        values[:] = self._precice.read_data(
                            exchange.settings.mesh, read.data, exchange.vertices, at
                        ).reshape(values.shape)
                    if read.nodal:  # every process takes part
                        assert exchange.mass is not None
                        values = exchange.mass.density(values)
                    for column, name in enumerate(names):
                        external = _field(self._context, name)
                        external.x.array[exchange.dofs] = values[:, column]

    def _write(self, dt: float | None = None) -> None:
        """Write every field and flow of a step of ``dt``.

        Without ``dt``, at the start of the run, a flow is not known yet.
        """
        import numpy as np

        space = self._state.function_space
        for number, exchange in enumerate(self._exchanges):
            count = len(exchange.dofs)
            shape = (count, space.dofmap.index_map_bs) if space.value_shape else (count,)
            for written in exchange.settings.writes:
                if not written.flow:
                    rows = self._state.x.array.reshape(-1, space.dofmap.index_map_bs)
                    values = rows[exchange.dofs].reshape(shape)
                elif dt is None:
                    values = np.zeros(shape)
                    self._context.notes.append(
                        f"co-simulation: the initial value of {written.data} is written as zero, "
                        "which is right only for a uniform initial field"
                    )
                else:
                    outward = self._flow(number, dt)
                    if not written.nodal:
                        assert exchange.mass is not None
                        outward = exchange.mass.density(outward)
                    values = self._signs[written.source] * outward
                if len(exchange.dofs) == 0:
                    continue
                with self._calling("write_data"):
                    self._precice.write_data(
                        exchange.settings.mesh, written.data, exchange.vertices, values.copy()
                    )

    # ------------------------------------------------------------ report

    @contextmanager
    def _calling(self, what: str) -> Iterator[None]:
        """Time a call of preCICE and turn its errors into the core's."""
        started = time.perf_counter()
        try:
            yield
        except SimulationError:
            raise
        except Exception as error:
            msg = f"preCICE failed in {what}: {error}"
            raise SimulationError(msg) from error
        finally:
            self._spent += time.perf_counter() - started

    def _describe(self, configuration: PreciceConfiguration) -> None:
        """Collect the manifest entry (ADR 0053, decision 8)."""
        from mpi4py import MPI

        comm = self._context.mesh.comm
        axes = self._axes
        units = {str(f.name): f.unit for i in self._setup.interfaces for f in i.reads}
        interfaces = []
        for exchange in self._exchanges:
            settings = exchange.settings
            interfaces.append(
                {
                    "name": settings.name,
                    "mesh": settings.mesh,
                    "boundaries": [str(b) for b in exchange.interface.boundaries],
                    "vertices": int(comm.allreduce(len(exchange.dofs), op=MPI.SUM)),
                    "read": [
                        {
                            "data": r.data,
                            "name": r.name,
                            "unit": units[r.names(axes)[0]],
                            **({"vector": True} if r.vector else {}),
                            **({"per": "node"} if r.nodal else {}),
                        }
                        for r in settings.reads
                    ],
                    "write": [
                        {
                            "data": w.data,
                            "source": w.source,
                            **({"per": "node" if w.nodal else "area"} if w.flow else {}),
                        }
                        for w in settings.writes
                    ],
                }
            )
        self._entry = {
            "participant": self._settings.participant,
            "coupling_library": f"preCICE {library_version(self._library)}",
            "configuration": str(configuration.path),
            "configuration_sha256": configuration.sha256,
            "interfaces": interfaces,
        }

    def _move_logs(self) -> None:
        """Move the logs preCICE wrote in the working folder to the results."""
        context = self._context
        if context.output_dir is None or context.mesh.comm.rank != 0:
            return
        for kind in ("iterations", "convergence"):
            log = Path(f"precice-{self._settings.participant}-{kind}.log")
            if log.is_file():
                shutil.move(log, context.output_dir / log.name)


def _field(context: FenicsxContext, name: str) -> Any:
    """Return the dolfinx function of an external field on the boundaries of an interface."""
    external = context.external[name]
    assert isinstance(external, ExternalFunction)  # the settings refuse interfaces of regions
    return external.function
