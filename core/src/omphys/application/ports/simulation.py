"""Ports for meshing, solving and recording a simulation run."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from omphys.application.ports.documents import Location
from omphys.application.ports.eigen import ModalMass, ModeQuantity
from omphys.domain.model import SimulationModel
from omphys.domain.physics import RIGID
from omphys.domain.verification import ManufacturedSolution


class SimulationError(Exception):
    """Raised by an adapter when a valid model cannot be meshed or solved.

    For example, a feature the engine does not support yet, a geometry source
    that cannot be built or a solver that does not converge. The message is
    shown to the user as is.

    Parameters
    ----------
    message : str
        What went wrong.
    location : Location, optional
        Path in the model description of the value that caused it, such as
        ``("geometry", "source", "size")``; empty when no single value did.
    """

    def __init__(self, message: str = "", location: Location = ()) -> None:
        super().__init__(message)
        self.location = location


@dataclass(frozen=True, slots=True)
class MeshedGeometry:
    """A mesh ready for the solver, with the tags of the named regions, boundaries and interfaces.

    Parameters
    ----------
    handle : Any
        Engine-specific mesh object, opaque to the application.
    region_tags : Mapping of str to int
        Physical tag of each region.
    boundary_tags : Mapping of str to int
        Physical tag of each outer boundary.
    cells : int
        Number of cells (all processes).
    vertices : int
        Number of vertices (all processes).
    report : Mapping of str to Any, optional
        How the geometry was built, for the run manifest; for a CAD file, how
        its solids and faces were mapped to regions and boundaries (RF-31).
    interface_tags : Mapping of str to int, optional
        Tag of each interface between two regions (ADR 0020), in the same facet
        tags as the outer boundaries of ``boundary_tags``. Empty by default.
    base_dir : Path or None, optional
        Folder of the model file, for relative paths in physics settings (a
        shared cache directory, ADR 0022), as the mesher got it; ``None`` if unknown.
    quality : Mapping of str to Any, optional
        Quality of the cells (RF-04): SICN and gamma, overall, per region and
        the worst cells; see :data:`MESH_QUALITY_WARNING`. Empty when not
        measured (1D meshes).
    shape : Any, optional
        Engine-specific link to the curved sides of the geometry, for the nodes that
        ``mesh.adaptive`` adds (ADR 0062); ``None`` without them.
    """

    handle: Any
    region_tags: Mapping[str, int]
    boundary_tags: Mapping[str, int]
    cells: int
    vertices: int
    report: Mapping[str, Any] = field(default_factory=dict)
    interface_tags: Mapping[str, int] = field(default_factory=dict)
    base_dir: Path | None = None
    quality: Mapping[str, Any] = field(default_factory=dict)
    shape: Any = None


MESH_QUALITY_WARNING = 0.1
"""SICN under which a cell is poor and the run warns (RF-04).

The signed inverse condition number of a simplex is 1 when it is equilateral,
tends to 0 as it flattens and is negative when it is inverted. Below 0.1 a
cell is close to degenerate: its gradients are badly conditioned and the
stiffness matrix with it, which costs accuracy and solver iterations.
"""


class MeshQualityInspector(Protocol):
    """Meshes a model's geometry as a run does and measures its cells (RF-04)."""

    def quality(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> Mapping[str, Any]:
        """Return the quality report (as :attr:`MeshedGeometry.quality`).

        Raises
        ------
        SimulationError
            If the geometry cannot be built or meshed, or the mesher is missing.
        """
        ...


class GeometryMesher(Protocol):
    """Builds the geometry of a model and meshes it (ADR 0003, 0009)."""

    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        """Build and mesh the geometry.

        Parameters
        ----------
        model : SimulationModel
            The validated model (space, region and boundary names, mesh settings).
        source : Mapping or None
            The ``geometry.source`` section of the model file.
        base_dir : Path
            Folder of the model file, for relative CAD paths.

        Raises
        ------
        SimulationError
            If the geometry cannot be built or meshed.
        """
        ...


@dataclass(frozen=True, slots=True)
class FieldSummary:
    """Range of a solved field, for the run report.

    Parameters
    ----------
    physics : str
        Label of the physics setup.
    name : str
        Field name (e.g. ``temperature``).
    unit : str
        SI unit of ``minimum`` and ``maximum``.
    minimum, maximum : float
        Range of the nodal values.
    time : float or None, optional
        Instant of the range, in s, for a transient step (its final time);
        ``None`` for a stationary step.
    study : str, optional
        Name of the study; empty while the step that made the field has not
        said it (the backend does, when it collects the results of the step).
    step : int, optional
        Number of the step in the study, from 1.
    files : tuple of Path, optional
        The files to open to see the field (``.xdmf``, ``.bp``, ``.pvd``),
        without the data files they refer to. Several with several formats, and
        for a field written in one file per side of a contact interface.
    """

    physics: str
    name: str
    unit: str
    minimum: float
    maximum: float
    time: float | None = None
    study: str = ""
    step: int = 0
    files: tuple[Path, ...] = ()


@dataclass(frozen=True, slots=True)
class BoundaryQuantity:
    """A quantity evaluated on a named boundary, for the run report.

    For example the heat flowing out of the domain through a boundary.

    Parameters
    ----------
    study : str
        Name of the study.
    step : int
        Number of the step in the study, from 1.
    physics : str
        Label of the physics setup.
    name : str
        Quantity name, chosen by the physics (e.g. ``heat_flow``) or, for an integral of
        ``output.boundary_integrals`` (ADR 0093), by the user.
    boundary : str or None
        Name of the boundary; ``None`` for all those of a user's integral together.
    unit : str
        SI unit of ``value``. Per unit depth (e.g. W/m) on plane 2D models.
    value : float
        The value (an integral or a flow), summed over all processes.
    time : float or None, optional
        Instant of the value, in s, for a transient step: its final time, or,
        for a flow from the residual of the θ scheme, ``t_n + θ dt``
        of the last time step (the final time with backward Euler, the middle
        of the last step with Crank-Nicolson); ``None`` for a stationary step.
    sides : tuple of (str, str) or None, optional
        On an interface between regions (ADR 0020): the region the flow leaves
        and the region it enters (``value`` is the flow leaving the first of the
        two); ``None`` on an outer boundary.
    """

    study: str
    step: int
    physics: str
    name: str
    boundary: str | None
    unit: str
    value: float
    time: float | None = None
    sides: tuple[str, str] | None = None


@dataclass(frozen=True, slots=True)
class BoundarySeries:
    """A boundary quantity at every output instant of a transient step.

    Asked for with ``output.boundary_series``.

    Parameters
    ----------
    study, step, physics, name, boundary, unit, sides
        As in :class:`BoundaryQuantity`.
    file : Path
        CSV file with the series of the physics in that step.
    times : tuple of float
        Instants the values hold, in s: for a flow of the θ scheme the one inside its
        step (the middle with Crank-Nicolson), as :attr:`BoundaryQuantity.time`.
    outputs : tuple of float
        The output instants, in s (the ends of those steps).
    intervals : tuple of (float or None)
        Length of the step each flow balances, in s; ``None`` for a value that is not
        a flow over a step.
    values : tuple of float
        The values, in ``unit``.
    """

    study: str
    step: int
    physics: str
    name: str
    boundary: str
    unit: str
    sides: tuple[str, str] | None
    file: Path
    times: tuple[float, ...]
    outputs: tuple[float, ...]
    intervals: tuple[float | None, ...]
    values: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class RegionQuantity:
    """A quantity integrated over a region of a physics, for the run report.

    For example the volume of a tissue where the thermal damage reached 1
    (``lesion_volume``, ADR 0038). Reported by the physics' state variables at
    the end of each transient step.

    Parameters
    ----------
    study : str
        Name of the study.
    step : int
        Number of the step in the study, from 1.
    physics : str
        Label of the physics setup.
    name : str
        Quantity name, chosen by the physics (e.g. ``lesion_volume``).
    region : str or None
        Name of the region, or of the body (a group of regions named by the model, ADR
        0049); ``None`` for the total over the regions reported.
    unit : str
        SI unit of ``value``: m^3 for a volume in 3D and axisymmetric models, m^2
        (per metre of depth) on plane 2D models, m in 1D.
    value : float
        The value, summed over all processes.
    time : float or None, optional
        Instant of the value, in s (the end of a transient step).
    """

    study: str
    step: int
    physics: str
    name: str
    region: str | None
    unit: str
    value: float
    time: float | None = None


@dataclass(frozen=True, slots=True)
class ProbeSummary:
    """A field sampled on a probe at the last instant written, for the run report (ADR 0019).

    Parameters
    ----------
    study : str
        Name of the study.
    step : int
        Number of the step in the study, from 1.
    physics : str
        Label of the physics setup.
    field : str
        Field name (e.g. ``temperature``).
    probe : str
        Name of the probe.
    kind : str
        ``"point"`` or ``"line"``.
    unit : str
        SI unit of the values.
    minimum, maximum : float
        Smallest and largest value on the probe's points (equal for a point
        with a scalar field), over all the components of a vector field.
    points : int
        Number of points sampled.
    time : float or None, optional
        Instant of the values, in s, for a transient step (its final time);
        ``None`` for a stationary step.
    file : Path or None, optional
        CSV file with the values at every instant written.
    components : tuple of (str, float, float), optional
        For a vector field, each component's name (``x``, ``y``, ``z``; ``r``,
        ``z``) with its smallest and largest value; empty for a scalar field.
    """

    study: str
    step: int
    physics: str
    field: str
    probe: str
    kind: str
    unit: str
    minimum: float
    maximum: float
    points: int
    time: float | None = None
    file: Path | None = None
    components: tuple[tuple[str, float, float], ...] = ()


@dataclass(frozen=True, slots=True)
class RangeWarning:
    """A solved field left the table or the validity range of a material property.

    Or a table that a coupling reads, such as the rate constants of a mechanism.

    The run goes on: outside a table the backend holds the end values
    (``extrapolation: constant``), and a validity range is advice from the
    data source, not a limit of the solver.

    Parameters
    ----------
    study : str
        Name of the study.
    step : int
        Number of the step in the study, from 1.
    physics : str
        Label of the physics setup.
    material : str
        Material whose property was left; empty for a table of a coupling.
    property : str
        Property name (e.g. ``thermal_conductivity``), or what the coupling's table gives.
    regions : tuple of str
        Regions of the physics made of that material, or those of the coupling.
    field : str
        Field the table or range is in (e.g. ``temperature``).
    unit : str
        SI unit of the field, of ``limits`` and of ``minimum`` and ``maximum``.
    kind : str
        ``"extrapolated"`` (outside the first and last table points) or
        ``"outside_valid_for"`` (outside the property's ``valid_for`` range).
    limits : tuple of float
        First and last table points, or the bounds of ``valid_for``.
    minimum, maximum : float
        Range of the field over the cells of ``regions``: its nodal values over
        the whole step (in a transient, the initial value and every accepted
        time step).
    coupling : str, optional
        Label of the coupling that reads the table; empty for a material property.
    """

    study: str
    step: int
    physics: str
    material: str
    property: str
    regions: tuple[str, ...]
    field: str
    unit: str
    kind: str
    limits: tuple[float, float]
    minimum: float
    maximum: float
    coupling: str = ""

    def owner(self) -> str:
        """Whose table or range it is, for messages: ``material steel``, ``coupling kinetics``."""
        return f"coupling {self.coupling}" if self.coupling else f"material {self.material}"


@dataclass(frozen=True, slots=True)
class PropertyWarning:
    """A property given by an expression left the values its physics takes (ADR 0090).

    The run goes on, but its result may not be that of the problem: where a conductivity is
    negative the equations may have several solutions, or none.

    Parameters
    ----------
    study : str
        Name of the study.
    step : int
        Number of the step in the study, from 1.
    physics : str
        Label of the physics setup.
    material : str
        Material that gives the property; empty if a source or a condition does.
    property : str
        Property name (e.g. ``thermal_conductivity``); ``thermal_conductivity[2]`` is the second
        principal value of an anisotropic one. Or a parameter of a source or a condition.
    regions : tuple of str
        Regions where it went past the bound; boundaries, of a condition.
    unit : str
        SI unit of ``bound`` and ``lowest``.
    bound : float
        The least value that the physics declares for the property; the greatest, with ``above``.
    lowest : float
        The lowest value, over ``regions`` and the whole step; the highest, with ``above``.
    point : tuple of (str, float)
        Where ``lowest`` is: each coordinate by name, in m.
    time : float or None
        When, in s; ``None`` unless the step is transient.
    since : float or None
        The first instant at which the property was past the bound, in s; ``None`` with ``time``.
    source : str, optional
        The source that gives the property in place of the material.
    condition : str, optional
        The boundary condition that gives it, by type.
    above : bool, optional
        Whether it went above its greatest value, and not below its least.
    """

    study: str
    step: int
    physics: str
    material: str
    property: str
    regions: tuple[str, ...]
    unit: str
    bound: float
    lowest: float
    point: tuple[tuple[str, float], ...]
    time: float | None = None
    since: float | None = None
    source: str = ""
    condition: str = ""
    above: bool = False

    def owner(self) -> str:
        """Who gives the property, for messages: ``material steel``, ``source diffusion``."""
        if self.condition:
            return f"boundary condition {self.condition}"
        return f"source {self.source}" if self.source else f"material {self.material}"


SENSITIVE = 1e-3
"""A mode whose estimated relative error passes this is flagged ``sensitive`` (ADR 0051)."""

ROUNDING = 1e-9
"""A damped mode grows if ``Re lambda`` passes this fraction of ``|lambda|``, and its error."""


@dataclass(frozen=True, slots=True)
class ModeSummary:
    """One mode of an eigenvalue step, for the run report (ADR 0028).

    Parameters
    ----------
    study : str
        Name of the study.
    step : int
        Number of the step in the study, from 1.
    physics : str
        Label of the physics setup.
    field : str
        Field of the mode shape (e.g. ``displacement``).
    kind : str
        ``"eigenfrequency"`` (``eigenvalue`` is ``omega^2``, in 1/s^2),
        ``"eigenvalue"`` (a decay rate, in 1/s) or ``"buckling"`` (a load
        factor, dimensionless; ADR 0051).
    number : int
        Mode number, from 1, in ascending order of the eigenvalue; also the
        time value of the mode in the result file.
    eigenvalue : float
        The eigenvalue, in SI (1/s^2 or 1/s).
    residual : float
        Relative residual ``||K phi - lambda M phi|| / ||lambda M phi||``.
    zero : bool, optional
        A zero eigenvalue to the solver's precision (a rigid-body mode, or a
        field that does not decay): reported as exactly zero.
    file : Path or None, optional
        Result file holding the mode shapes of the step.
    modal_mass : ModalMass or None, optional
        Participation factors and effective masses of a natural mode of a
        displacement field (ADR 0051, section 6); ``None`` for other modes.
    modal_mass_note : str, optional
        Why a natural mode of a displacement field has no ``modal_mass``: they are
        then not available, which is not the same as zero. Empty otherwise.
    imaginary : float or None, optional
        Imaginary part of the eigenvalue of a non-symmetric problem (a field carried by a
        flow), whose ``eigenvalue`` is the real part: ``None`` for the other problems. A
        complex pair is two modes, one after the other: the field ``exp(-eigenvalue t)
        (a cos(w t) + b sin(w t))`` with ``w`` the positive one, ``a`` the first shape and
        ``b`` the second.
    error : float or None, optional
        Estimated error of that eigenvalue, in its unit, or of ``root``, in 1/s; ``None`` for
        the other problems.
    root : complex or None, optional
        ``lambda``, in 1/s, of a damped mode ``u exp(lambda t)`` (ADR 0051), the one of a
        conjugate pair with a positive imaginary part; ``eigenvalue`` is then
        ``|lambda|^2``. ``None`` for the other modes.
    proportional : bool, optional
        The damping is Rayleigh's, so this is an undamped mode, with its ``eigenvalue``
        ``omega^2``, its frequency and its shape, and ``root`` is what the damping makes of
        it: of two real roots, the slower one (the other is ``eigenvalue / root``).
    imaginary_file : Path or None, optional
        Result file holding the imaginary parts of the shapes of damped modes, whose real
        parts are in ``file``.
    quantities : tuple of ModeQuantity, optional
        What the physics itself reports of the mode; empty for complex modes.
    zero_flag : str, optional
        What a mode at zero frequency is (``FieldVariable.zero_mode``).
    """

    study: str
    step: int
    physics: str
    field: str
    kind: str
    number: int
    eigenvalue: float
    residual: float
    zero: bool = False
    file: Path | None = None
    modal_mass: ModalMass | None = None
    modal_mass_note: str = ""
    imaginary: float | None = None
    error: float | None = None
    root: complex | None = None
    proportional: bool = False
    imaginary_file: Path | None = None
    quantities: tuple[ModeQuantity, ...] = ()
    zero_flag: str = RIGID

    @property
    def frequency(self) -> float | None:
        """Natural frequency ``sqrt(lambda) / (2 pi)`` in Hz; ``|lambda| / (2 pi)`` if damped.

        ``None`` for a decay rate or a load factor, for a negative ``omega^2`` (a prestress
        beyond a buckling load, flagged ``unstable``) and for a damped mode that does not
        oscillate.
        """
        if self.kind != "eigenfrequency":
            return None
        if self.zero:
            return 0.0
        if self.root is not None and not self.root.imag and not self.proportional:
            return None
        if self.eigenvalue < 0:
            return None
        return math.sqrt(self.eigenvalue) / (2 * math.pi)

    @property
    def time_constant(self) -> float | None:
        """Time constant ``1 / lambda`` in s of a decay rate; ``None`` otherwise or if zero."""
        if self.kind != "eigenvalue" or self.zero or self.eigenvalue == 0:
            return None
        return 1 / self.eigenvalue

    @property
    def oscillation_frequency(self) -> float | None:
        """Frequency ``|Im lambda| / (2 pi)`` in Hz at which a decaying mode oscillates.

        ``None`` where the problem is symmetric, whose modes cannot oscillate.
        """
        return None if self.imaginary is None else abs(self.imaginary) / (2 * math.pi)

    @property
    def damped_frequency(self) -> float | None:
        """Frequency ``Im lambda / (2 pi)`` in Hz of a damped mode, 0 if it does not oscillate.

        ``None`` for the other modes.
        """
        return None if self.root is None else abs(self.root.imag) / (2 * math.pi)

    @property
    def damping_ratio(self) -> float | None:
        """``-Re lambda / |lambda|`` of a damped mode; ``None`` for the others.

        1 for one that decays without oscillating, negative for one that grows. With a
        proportional damping, the modal ratio ``(a_M / omega + b_K omega) / 2``, which passes 1
        for a mode that does not oscillate; ``None`` for a rigid one.
        """
        if self.root is None or self.root == 0:
            return None
        if self.proportional and self.eigenvalue > 0:
            total = self.root + self.eigenvalue / self.root
            return -total.real / (2 * math.sqrt(self.eigenvalue))
        return -self.root.real / abs(self.root)

    @property
    def load_factor(self) -> float | None:
        """Buckling load factor (times the reference loads); ``None`` for other kinds."""
        return self.eigenvalue if self.kind == "buckling" else None

    @property
    def flag(self) -> str:
        """``rigid``, ``unstable``, ``reversed``, ``sensitive``, ``overdamped``... or empty.

        ``rigid``, or :attr:`zero_flag`: a zero natural frequency; ``unstable``: a negative
        ``omega^2`` (a prestress beyond a buckling load); ``reversed``: a
        negative load factor, which buckles the body under the reversed
        reference loads (ADR 0051, sections 3 and 6). For the modes of a non-symmetric
        problem, ``sensitive``: the estimated error passes :data:`SENSITIVE` of the
        eigenvalue; ``oscillating``: one of a complex pair. For damped modes, ``unstable``:
        one that grows, ``Re lambda`` above its error; ``sensitive``, as above;
        ``overdamped``: one that decays without oscillating.
        """
        if self.kind == "eigenfrequency" and self.zero:
            return self.zero_flag
        if self.root is not None and not self.proportional:
            return self._damped_flag(self.root)
        if self.kind == "eigenfrequency" and self.eigenvalue < 0:
            return "unstable"
        if self.kind == "buckling" and self.eigenvalue < 0:
            return "reversed"
        if self.root is not None:
            return "" if self.root.imag else "overdamped"
        if self.imaginary is not None and not self.zero:
            if self.error is None or self.error > SENSITIVE * abs(
                complex(self.eigenvalue, self.imaginary)
            ):
                return "sensitive"
            if self.imaginary:
                return "oscillating"
        return ""

    def _damped_flag(self, root: complex) -> str:
        size = abs(root)
        error = math.inf if self.error is None else self.error
        if root.real > max(ROUNDING * size, min(error, size / 2)):
            return "unstable"
        if error > SENSITIVE * size:
            return "sensitive"
        return "" if root.imag else "overdamped"


@dataclass(frozen=True, slots=True)
class SolveResult:
    """What a solver produced.

    Parameters
    ----------
    files : tuple of Path
        Result files written.
    fields : tuple of FieldSummary
        One summary per solved field.
    info : Mapping of str to Any
        Engine details for the run manifest (versions, processes, unknowns, timings).
    boundary_quantities : tuple of BoundaryQuantity, optional
        Quantities integrated over each named boundary, for the physics that
        define them.
    probes : tuple of ProbeSummary, optional
        Each solved field on each probe of the model, at the last instant written.
    warnings : tuple of RangeWarning or PropertyWarning, optional
        Material tables and validity ranges that the solved fields left.
    modes : tuple of ModeSummary, optional
        The modes of the eigenvalue steps (ADR 0028).
    region_quantities : tuple of RegionQuantity, optional
        Quantities integrated over regions (e.g. a lesion volume), per region and in total.
    boundary_series : tuple of BoundarySeries, optional
        The boundary quantities at every output instant, if the model asks for them.
    mesh : MeshedGeometry or None, optional
        The mesh of the results when it is not the one given: refined by the
        solver (ADR 0062).
    names : Mapping of str to Any, optional
        For the run manifest: the numbers of the named regions and boundaries, and the file, one
        of ``files``, that says where they are. Empty if none was written.
    """

    files: tuple[Path, ...]
    fields: tuple[FieldSummary, ...]
    info: Mapping[str, Any] = field(default_factory=dict)
    boundary_quantities: tuple[BoundaryQuantity, ...] = ()
    probes: tuple[ProbeSummary, ...] = ()
    warnings: tuple[RangeWarning | PropertyWarning, ...] = ()
    modes: tuple[ModeSummary, ...] = ()
    region_quantities: tuple[RegionQuantity, ...] = ()
    boundary_series: tuple[BoundarySeries, ...] = ()
    mesh: MeshedGeometry | None = None
    names: Mapping[str, Any] = field(default_factory=dict)


class SolverBackend(Protocol):
    """Solves the studies of a model on a mesh and writes the fields."""

    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        """Solve every study of the model.

        Raises
        ------
        SimulationError
            If a feature is not supported or the solver fails.
        """
        ...


@dataclass(frozen=True, slots=True)
class ManufacturedErrors:
    """Errors of a physics solved with a manufactured solution on one mesh (ADR 0026).

    Parameters
    ----------
    unknowns : int
        Degrees of freedom of the field.
    degree : int
        Polynomial degree of the field's elements.
    dimension : int
        Dimension of the mesh.
    l2 : float
        L2 norm of the error, in SI units.
    h1 : float
        L2 norm of the gradient of the error, in SI units.
    """

    unknowns: int
    degree: int
    dimension: int
    l2: float
    h1: float


class ManufacturedSolver(Protocol):
    """Solves one physics with a manufactured solution and measures its error (omphys verify)."""

    def errors(
        self, model: SimulationModel, mesh: MeshedGeometry, verification: ManufacturedSolution
    ) -> ManufacturedErrors:
        """Solve the stationary equation whose exact solution is the manufactured one.

        Raises
        ------
        SimulationError
            If the physics offers no manufactured source, or the solve fails.
        """
        ...


class ManifestWriter(Protocol):
    """Records how a run was made (RNF-02)."""

    def write(self, path: Path, manifest: Mapping[str, Any]) -> None:
        """Write the manifest to ``path``, and remove one that :meth:`set_aside` left."""
        ...

    def set_aside(self, path: Path) -> bool:
        """Give another name to the manifest of the run before, if there is one.

        ``False``: it is still there, because the system refused it.
        """
        ...
