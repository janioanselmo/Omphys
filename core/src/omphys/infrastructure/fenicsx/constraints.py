"""Periodic constraints in the FEniCSx backend (ADR 0052), through ``dolfinx_mpc``.

This is the only module that imports ``dolfinx_mpc``, and only inside its
functions (infrastructure rule), so that the package installs, and
``omphys validate`` runs, without it. ``dolfinx_mpc`` is a conda-forge package
that follows the dolfinx minor version; it is a run dependency of the conda
environment, not of the PyPI wheel.

How a constrained solve goes (ADR 0052, decision 3):

1. the formulation builds its space and Dirichlet conditions as always;
2. :func:`periodic_space` ties the degrees of freedom of the target boundaries
   to those of the source boundaries in one ``MultiPointConstraint`` per
   physics (several constraints compose on shared edges and corners: a target
   corner maps to the one source corner) and returns it with the constrained
   space, on which the unknown is created;
3. the backend solves with :func:`constrained_linear_problem` or a
   :class:`~omphys.infrastructure.fenicsx.nonlinear.NewtonSolver` built with
   the constraint (which back-substitutes after every accepted iterate);
4. :meth:`PeriodicSpace.restore` copies the solution into a function on the
   formulation's own space, which outputs, probes and other physics read.

Transient steps (ADR 0052, PR 3) keep the field on the formulation's space and
solve each step on the constrained one: :class:`ConstrainedAssembly` assembles
the θ and generalized-alpha systems with the constraint and copies each
solution, slaves set from their masters, back into the field; Newton steps
solve for an unknown on the constrained space (:class:`NewtonSolver` with the
constraint), copied into the field after each step.

The constraint itself: ``dolfinx_mpc`` finds, for every node of the targets, the
source nodes (and interpolation weights) at its mapped point; :func:`_rows` turns
them into one linear relation per component, ``u_t = s R u_s`` (``s = -1`` when
antiperiodic; ``R`` the rotation for a vector field, the identity otherwise),
and passes them to the library's general ``add_constraint``. Three cases need
care there:

- a node on the rotation axis is its own image, so ``u = s R u`` restricts
  its own values: nothing for a periodic scalar, zero for an antiperiodic one,
  only the axial component free for a rotated vector (:func:`_own_relation`);
- a source node may itself follow others (a node of the axis, or a corner next
  to an interpolated point): it is replaced by what it follows (:func:`_resolved`);
- a source node may have a prescribed value (meshes that do not match, or a
  condition that touches only the source). ``dolfinx_mpc`` lifts the Dirichlet
  values of the nodes of a cell, not those its slaves follow, so such a master
  is left out of the constraint and its share, a known value, is carried by
  :class:`_Offset`: ``u = w + g`` with ``w`` tied to the free masters only;
- Dirichlet conditions win: their degrees of freedom are not made slaves; values
  prescribed on a target that contradict the constraint are reported in
  :attr:`PeriodicSpace.notes`.

Scalar and vector fields, stationary, transient and in eigenvalue steps
(:mod:`.eigen` assembles its two matrices with the constraint), of a physics on
its own or of a member of a segregated coupled group (:mod:`.coupled`); the
other solve paths refuse a constrained physics with :func:`refuse_constraints`.

A physics with several fields does not use the library's assembly, which has no block
matrix our solvers take: :func:`tied_fields` gives the same relations of each of its fields to
:mod:`~omphys.infrastructure.fenicsx.elimination`.
"""

from __future__ import annotations

import importlib
import math
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.domain.physics import PeriodicConstraint, Rotation, Translation
from omphys.infrastructure.fenicsx.clocks import settled
from omphys.infrastructure.fenicsx.joint_forms import with_degrees_of

MISSING = (
    "periodic constraints need the package dolfinx_mpc (conda install -c conda-forge dolfinx_mpc,"
    " on Linux or macOS); conda-forge has no build of it for Windows (win-64), so on Windows run"
    " Omphys inside WSL or the Docker image"
)
"""Message when a model has constraints and ``dolfinx_mpc`` is not installed."""

GAP_FRACTION = 0.05
"""Largest accepted distance from a mapped target facet midpoint to the source, as a
fraction of the largest target facet size (ADR 0052, decision 7)."""

_POINT_TOLERANCE = 1e-8
"""Distance (relative to the mesh's bounding box) under which a point lies on a plane or
a facet, or two points coincide."""

_COEFFICIENT_TOLERANCE = 1e-12
"""Magnitude under which an entry of a rotation, or a constraint coefficient, is zero."""

_WEIGHT_TOLERANCE = 1e-9
"""Weight of a source node (0 to 1) under which it is the round-off of the coordinates: that of
a cell of 0.4 mm with 400 divisions is 1e-13, above the cut-off :func:`_tolerance` in metres."""

_VALUE_TOLERANCE = 1e-6
"""Largest accepted difference between values prescribed at paired nodes, relative to the
largest prescribed magnitude (ADR 0052, decision 4)."""


def require_constraints_support(model: SimulationModel) -> None:
    """Stop before solving a model with constraints when ``dolfinx_mpc`` is missing.

    Does nothing for a model without ``constraints:``.

    Raises
    ------
    SimulationError
        If the model has constraints and ``dolfinx_mpc`` cannot be imported.
    """
    if not model.constraints:
        return
    try:
        importlib.import_module("dolfinx_mpc")
    except ImportError as error:
        raise SimulationError(MISSING) from error


def refuse_constraints(model: SimulationModel, labels: list[str], where: str) -> None:
    """Refuse a solve path that cannot impose periodic constraints yet (ADR 0052, decision 6).

    Parameters
    ----------
    model : SimulationModel
        The model.
    labels : list of str
        The physics the path solves.
    where : str
        The path, as it reads after "periodic constraint ... on physics ...: ",
        e.g. ``"a transient step"``.

    Raises
    ------
    SimulationError
        If a constraint applies to one of ``labels``.
    """
    for label in labels:
        constrained = model.constraints_of(label)
        if constrained:
            names = ", ".join(str(c.name) for c in constrained)
            msg = (
                f"periodic constraint {names} on physics {label}: {where} is not "
                "supported yet (ADR 0052)"
            )
            raise SimulationError(msg)


@dataclass(slots=True)
class PeriodicSpace:
    """The constrained space of one physics and what the run manifest records about it."""

    mpc: Any
    """The finalised ``dolfinx_mpc.MultiPointConstraint``."""
    original: Any
    """The formulation's own function space."""
    where: str = ""
    """The constraints and the physics, for messages."""
    entry: dict[str, Any] = field(default_factory=dict)
    """Manifest entry: constraints, slave degrees of freedom, masters, largest gap."""
    notes: list[str] = field(default_factory=list)
    """Warnings for the run report: Dirichlet values that contradict a constraint."""
    offset: _Offset | None = None
    """What the slaves receive from masters with prescribed values; ``None`` if no slave of
    any process has one."""

    @property
    def space(self) -> Any:
        """The constrained space (extra ghosts for masters owned elsewhere); unknowns live here."""
        return self.mpc.function_space

    def restore(self, u: Any) -> Any:
        """Copy a function of :attr:`space` into a new function of the formulation's space.

        Both spaces number the owned degrees of freedom alike; only the ghosts
        differ, so the owned values are copied and scattered forward. The
        name of ``u`` is kept.
        """
        from dolfinx import fem

        out = fem.Function(self.original, name=u.name)
        copy_owned(out, u)
        return out

    def refresh(self) -> None:
        """Read the present Dirichlet values into :attr:`offset` (collective; before a solve)."""
        if self.offset is not None:
            self.offset.refresh()

    def complete(self, u: Any, *, offset: bool = True) -> None:
        """Set the slave values of ``u`` (on :attr:`space`) from its masters, after a solve.

        ``offset=False`` leaves out the share of the prescribed masters, for a
        field that is zero where the solution is prescribed.
        """
        self.mpc.homogenize(u)
        self.mpc.backsubstitution(u)
        if offset and self.offset is not None:
            u.x.array[:] += self.offset.function.x.array


def periodic_space(
    model: SimulationModel, context: Any, setup: Any, forms: Any, *, homogeneous: bool = False
) -> PeriodicSpace | None:
    """Build the multipoint constraint of a physics' periodic conditions; ``None`` without any.

    Parameters
    ----------
    model : SimulationModel
        The model.
    context : FenicsxContext
        The context the forms were built with (mesh, facet tags).
    setup : PhysicsSetup
        The physics.
    forms : LinearForms
        The formulation's space and Dirichlet conditions.
    homogeneous : bool, optional
        Take every prescribed value as zero (the modes of an eigenvalue step).

    Raises
    ------
    SimulationError
        For what is not supported yet (mixed, tensor or non-Lagrange vector
        fields), a map that does not send the target onto the source, several
        constraints on non-planar targets or that close on themselves, a
        Dirichlet condition on only some of the components a rotation mixes,
        or a missing ``dolfinx_mpc``.
    """
    constrained = model.constraints_of(setup.label)
    if not constrained:
        return None
    where = _where(constrained, setup)
    space = forms.space
    for form in (forms.a, forms.L):
        _refuse_interior_facets(form, where)
    if forms.primary is not None:
        msg = f"{where}: a mixed formulation is not supported yet (ADR 0052, decision 5)"
        raise SimulationError(msg)
    _require_lagrange(where, space, constrained, context.mesh.geometry.dim)
    dolfinx_mpc = _library()
    with _enlarged(context.mesh) as times:
        faces = _Faces.of(context, constrained, times)
        relation = _Relation.of(
            dolfinx_mpc, where, space, faces, forms.bcs, homogeneous=homogeneous
        )
    mpc = dolfinx_mpc.MultiPointConstraint(space)
    mpc.add_constraint(space, *relation.rows.arrays(space))
    mpc.finalize()
    count = int(context.mesh.comm.allreduce(int(mpc.num_local_slaves), op=_sum_op()))
    entry = _entry(setup, faces, count, relation.most)
    offset = None
    if relation.known is not None and not homogeneous:
        offset = _Offset.of(mpc.function_space, space, relation.known, forms.bcs)
    return PeriodicSpace(mpc, space, where, entry, relation.notes, offset)


@dataclass(slots=True)
class TiedFields:
    """The relations of a physics with several fields, one per field (ADR 0052).

    For :mod:`~omphys.infrastructure.fenicsx.elimination`, which needs no constrained space.
    """

    ties: list[FieldTie]
    entry: dict[str, Any]
    """Manifest entry, as :attr:`PeriodicSpace.entry`, the fields together."""
    notes: list[str]


@dataclass(slots=True)
class FieldTie:
    """The dependent degrees of freedom of one field: ``u[slave] = sum(w u[master]) + g``."""

    free: tuple[Any, Any, Any, Any]
    """Owned slaves (local) and, per entry, its position among them, the global master and the
    weight; masters with prescribed values are left out."""
    known: tuple[Any, Any, Any, Any]
    """The same slaves, with the entries of the masters with prescribed values."""
    offset: _Offset | None
    """``g``, the share of those masters; ``None`` if no process has any."""


def tied_fields(
    model: SimulationModel, context: Any, setup: Any, spaces: Sequence[Any], bcs: list[list[Any]]
) -> TiedFields | None:
    """Relate the fields of a physics on its periodic sides; ``None`` without constraints.

    The search of the source nodes, the weights and the corners are those of
    :func:`periodic_space`. ``bcs`` holds the Dirichlet conditions of each field. Collective.

    Raises
    ------
    SimulationError
        As :func:`periodic_space`, and for sides that do not have the same nodes.
    """
    constrained = model.constraints_of(setup.label)
    if not constrained:
        return None
    import numpy as np

    where = _where(constrained, setup)
    for space in spaces:
        _require_lagrange(where, space, constrained, context.mesh.geometry.dim)
    dolfinx_mpc = _library()
    with _enlarged(context.mesh) as times:
        faces = _Faces.of(context, constrained, times)
        relations = [
            _Relation.of(dolfinx_mpc, where, space, faces, conditions)
            for space, conditions in zip(spaces, bcs, strict=True)
        ]
    ties: list[FieldTie] = []
    notes: list[str] = []
    count = most = 0
    for space, conditions, relation in zip(spaces, bcs, relations, strict=True):
        if relation.most > 1:  # what leaves one side would not be what enters the other
            msg = (
                f"{where}: the two sides are meshed apart, and a physics with several fields "
                "needs the same nodes on both: interpolated values would not balance what "
                "crosses them; divide the two sides alike"
            )
            raise SimulationError(msg)
        rows, known = relation.rows, relation.known
        owned = rows.slave < space.dofmap.index_map.size_local * space.dofmap.index_map_bs
        position = np.cumsum(owned) - 1

        def of_owned(
            part: _Rows | None,
            owned: Any = owned,
            position: Any = position,
            slave: Any = rows.slave,
        ) -> tuple[Any, Any, Any, Any]:
            if part is None:
                none = np.zeros(0, dtype=np.int64)
                return slave[owned], none, none, np.zeros(0)
            keep = owned[part.row]
            entries = position[part.row[keep]], part.master[keep], part.coefficient[keep]
            return slave[owned], *entries

        offset = None if known is None else _Offset.of(space, space, known, conditions)
        ties.append(FieldTie(of_owned(rows), of_owned(known), offset))
        notes.extend(note for note in relation.notes if note not in notes)
        count += int(context.mesh.comm.allreduce(int(owned.sum()), op=_sum_op()))
        most = max(most, relation.most)
    return TiedFields(ties, _entry(setup, faces, count, most), notes)


@contextmanager
def _enlarged(domain: Any) -> Iterator[float]:
    """Make a small mesh about 1 m large meanwhile; yield by how many times (collective).

    dolfinx takes a point 1e-6 m from a cell as inside it, and its distances fail below some
    1e-10 m: in a mesh of micrometres a node could follow the nodes of another cell. A power of
    two changes no digit of the coordinates.
    """
    import numpy as np

    x = domain.geometry.x
    size = float(domain.comm.allreduce(float(np.abs(x).max(initial=0.0)), op=_max_op()))
    times = 2.0 ** max(0, -math.frexp(size)[1]) if size > 0 else 1.0
    x *= times
    try:
        yield times
    finally:
        x /= times


def _where(constrained: Sequence[PeriodicConstraint], setup: Any) -> str:
    """Name the constraints and the physics, for messages."""
    names = ", ".join(str(c.name) for c in constrained)
    return f"periodic constraint {names} on physics {setup.label}"


def _library() -> Any:
    """Return the module ``dolfinx_mpc``.

    Raises
    ------
    SimulationError
        If it is not installed.
    """
    try:
        return importlib.import_module("dolfinx_mpc")
    except ImportError as error:
        raise SimulationError(MISSING) from error


def _entry(setup: Any, faces: _Faces, slaves: int, most: int) -> dict[str, Any]:
    """Return what the run manifest records of the constraints of a physics."""
    return {
        "physics": str(setup.label),
        "constraints": faces.reports,
        "slave_dofs": slaves,
        "masters": "matching" if most <= 1 else "interpolated",
    }


def _require_lagrange(
    where: str, space: Any, constrained: Sequence[PeriodicConstraint], gdim: int
) -> None:
    """Refuse the spaces whose degrees of freedom are not values of a scalar or vector at nodes.

    Raises
    ------
    SimulationError
        If ``space`` is one, or a rotation applies to a vector of another size than the mesh's.
    """
    if len(space.value_shape) > 1:
        msg = f"{where}: tensor fields are not supported yet (ADR 0052, decision 5)"
        raise SimulationError(msg)
    size = space.value_shape[0] if space.value_shape else 1
    if space.dofmap.index_map_bs != size:
        msg = f"{where}: only Lagrange vector fields are supported (ADR 0052, decision 5)"
        raise SimulationError(msg)
    rotated = any(isinstance(c.transform, Rotation) for c in constrained)
    if size > 1 and rotated and size != gdim:
        msg = (
            f"{where}: a rotation needs a vector with one component per coordinate, "
            f"not {size} (ADR 0052, decision 5)"
        )
        raise SimulationError(msg)


@dataclass(slots=True)
class _Faces:
    """The two sides of every constraint of a physics, checked against each other."""

    sides: list[_Side]
    tags: Any
    """The target facets, tagged 1."""
    diameter: float
    """Diagonal of the mesh's bounding box, in the unit of the enlarged mesh."""
    reports: list[dict[str, Any]]
    """The constraints as the run manifest records them, with their largest gap."""

    @classmethod
    def of(cls, context: Any, constrained: Sequence[PeriodicConstraint], times: float) -> _Faces:
        """Find the facets and check that each map sends the target onto the source (collective).

        The mesh is ``times`` larger than the model (:func:`_enlarged`).

        Raises
        ------
        SimulationError
            If one does not, or several constraints have targets that are not planar.
        """
        import numpy as np
        from dolfinx import mesh as dmesh

        domain = context.mesh
        comm = domain.comm
        fdim = domain.topology.dim - 1
        gdim = domain.geometry.dim
        domain.topology.create_connectivity(fdim, fdim + 1)
        low = _reduced(comm, domain.geometry.x[:, :gdim].min(axis=0, initial=np.inf), _min_op())
        high = _reduced(comm, domain.geometry.x[:, :gdim].max(axis=0, initial=-np.inf), _max_op())
        diameter = float(np.linalg.norm(high - low))
        sides: list[_Side] = []
        reports: list[dict[str, Any]] = []
        for constraint in constrained:
            side = _Side.of(context, constraint, times)
            gap = _largest_gap(domain, side)
            facet = _largest_facet(domain, side.targets)
            allowed = max(GAP_FRACTION * facet, _POINT_TOLERANCE * diameter)  # points have no size
            if gap > allowed:
                msg = (
                    f"constraint {constraint.name}: the {_kind(constraint)} does not map "
                    f"{_listing(constraint.target)} onto {_listing(constraint.source)}; largest "
                    f"gap {gap / times:.3g} m (facets up to {facet / times:.3g} m)"
                )
                raise SimulationError(msg)
            # The source of a physics on part of the regions may face, across the cell, a region
            # without it: there the field has the natural condition of any side of that region.
            if getattr(context, "view", None) is None:
                _refuse_bare_source(domain, side, allowed, times)
            sides.append(side)
            reports.append({**_map_entry(constraint), "largest_gap_m": gap / times})
        if len(sides) > 1:
            for side in sides:
                _require_plane(domain, side, _POINT_TOLERANCE * diameter)
        targets = np.unique(np.concatenate([side.targets for side in sides]))
        tags = dmesh.meshtags(
            domain, fdim, targets.astype(np.int32), np.ones(len(targets), dtype=np.int32)
        )
        return cls(sides, tags, diameter, reports)


@dataclass(slots=True)
class _Relation:
    """What the degrees of freedom of one space on the targets follow."""

    rows: _Rows
    """The free masters of every slave of this process, ghosts too."""
    known: _Rows | None
    """The masters with prescribed values; ``None`` when no process has any."""
    most: int
    """Largest number of source nodes of a target node, over every process."""
    notes: list[str]

    @classmethod
    def of(
        cls,
        dolfinx_mpc: Any,
        where: str,
        space: Any,
        faces: _Faces,
        bcs: list[Any],
        *,
        homogeneous: bool = False,
    ) -> _Relation:
        """Relate the nodes of ``space`` on the targets to those of the sources (collective)."""
        pairs = _pairs(dolfinx_mpc, where, space, faces.tags, faces.sides, faces.diameter)
        prescribed = _Prescribed.of(space, bcs)
        if homogeneous:
            prescribed.value[:] = 0.0
        rows = _resolved(where, space, _rows(where, space, pairs, prescribed), len(faces.sides))
        rows, known = _split(space, rows, prescribed)
        most = int(space.mesh.comm.allreduce(int(pairs.count.max(initial=0)), op=_max_op()))
        return cls(rows, known, most, _incoherent(where, space, pairs, prescribed))


def _refuse_interior_facets(form: Any, where: str) -> None:
    """Refuse a form with integrals over interior facets, which ``dolfinx_mpc`` does not assemble.

    Its error would come from inside a PETSc callback and say nothing of the model.

    Raises
    ------
    SimulationError
        If the UFL ``form`` has one (a source, a condition or a coupling term on an interface).
    """
    if any(i.integral_type().startswith("interior_facet") for i in form.integrals()):
        msg = (
            f"{where}: a source, a condition or a coupling term on an interface is not supported "
            "yet: dolfinx_mpc does not assemble integrals over interior facets (ADR 0052)"
        )
        raise SimulationError(msg)


def constrained_linear_problem(
    forms: Any, periodic: PeriodicSpace, options: dict[str, Any], prefix: str
) -> Any:
    """Return a ``dolfinx_mpc.LinearProblem`` for ``a(u, v) = L(v)`` on the constrained space.

    With an offset ``g`` (masters with prescribed values) it solves
    ``a(w, v) = L(v) - a(g, v)``; :meth:`PeriodicSpace.complete` turns ``w``
    into ``u = w + g``.
    """
    import ufl

    dolfinx_mpc = importlib.import_module("dolfinx_mpc")
    load = forms.L
    if periodic.offset is not None:
        periodic.refresh()
        load = load - ufl.action(forms.a, periodic.offset.function)
    return dolfinx_mpc.LinearProblem(
        settled(forms.a),
        settled(load),
        periodic.mpc,
        bcs=list(forms.bcs),
        petsc_options=options,
        petsc_options_prefix=prefix,
    )


def constrained_nonlinear_problem(
    residual: Any,
    u: Any,
    periodic: PeriodicSpace,
    bcs: list[Any],
    options: dict[str, Any],
    prefix: str,
    entity_maps: Sequence[Any] = (),
    match_quadrature: bool = False,
) -> Any:
    """Return a ``dolfinx_mpc.NonlinearProblem`` (SNES) for ``F(u; v) = 0``.

    ``entity_maps`` relate the meshes of a residual that reads fields of
    physics solved on others (ADR 0025). ``match_quadrature``: see
    :func:`~omphys.infrastructure.fenicsx.joint_forms.with_degrees_of`.

    ``u`` lives on ``periodic.space``; the residual's test function, and
    the Jacobian's trial function, on the formulation's space.

    The library sets the slaves of ``u`` from their masters before every
    evaluation, which would erase an offset ``g`` (masters with prescribed
    values) stored in ``u``. The problem is therefore written for ``w``, with
    ``F(w + g; v)``: while it is being solved ``u`` holds ``w``, and
    :meth:`PeriodicSpace.complete` sets ``u = w + g`` afterwards.
    """
    import ufl

    _refuse_interior_facets(residual, periodic.where)
    dolfinx_mpc = importlib.import_module("dolfinx_mpc")
    [test] = residual.arguments()
    if periodic.offset is not None:
        residual = ufl.replace(residual, {u: u + periodic.offset.function})
    residual = settled(residual)
    jacobian = ufl.derivative(residual, u, ufl.TrialFunction(test.ufl_function_space()))
    if match_quadrature:
        jacobian = with_degrees_of(residual, jacobian)
    return dolfinx_mpc.NonlinearProblem(
        residual,
        u,
        periodic.mpc,
        bcs=bcs,
        J=jacobian,
        petsc_options=options,
        petsc_options_prefix=prefix,
        entity_maps=list(entity_maps) or None,
    )


def tested_on(form: Any, space: Any) -> Any:
    """Return ``form`` with its test function on ``space``.

    A formulation writes its nonlinear terms with a test function of the
    unknown's space, the constrained one; the bilinear form's is on the
    formulation's own space, and one residual needs one test function.
    """
    import ufl

    [test] = form.arguments()
    if test.ufl_function_space() == space:
        return form
    return ufl.replace(form, {test: ufl.TestFunction(space)})


class ConstrainedAssembly:
    """Assemble and solve a stepper's linear systems on the constrained space (ADR 0052).

    The θ and generalized-alpha steppers keep their state (and velocity,
    acceleration, old levels) on the formulation's space; only the PETSc
    vectors and matrices of a step live on the constrained space. The forms
    are those of the formulation's space (their coefficients may be functions
    of either space). After each solve :meth:`assign` sets the slaves from
    their masters and copies the owned values into the state.

    Parameters
    ----------
    periodic : PeriodicSpace
        The constraint and its space.
    """

    def __init__(self, periodic: PeriodicSpace) -> None:
        """Keep the constraint and a work function on its space."""
        from dolfinx import fem

        self.periodic = periodic
        self.mpc = periodic.mpc
        self.work = fem.Function(periodic.space)
        self._action: Any = None  # a(g, v), compiled, and its vector
        self._lift: Any = None

    def lift_through(self, lhs: Any) -> None:
        """Compile what :meth:`apply_lifting` needs of the UFL ``lhs`` of the steps."""
        import ufl
        from dolfinx import fem

        if self.periodic.offset is not None:
            self._action = fem.form(ufl.action(lhs, self.periodic.offset.function))
            self._lift = self.create_vector()

    def create_vector(self) -> Any:
        """Create a PETSc vector of the constrained space (masters owned elsewhere as ghosts)."""
        from dolfinx.fem.petsc import create_vector

        return create_vector(self.mpc.function_space)

    def assemble_matrix(self, form: Any, bcs: list[Any], diagonal: float = 1.0) -> Any:
        """Assemble the compiled bilinear ``form`` with the constraint and Dirichlet rows.

        ``diagonal`` is the value left on the rows of both, slaves and prescribed.
        """
        dolfinx_mpc = importlib.import_module("dolfinx_mpc")
        return dolfinx_mpc.assemble_matrix(form, self.mpc, bcs=bcs, diagval=diagonal)

    def assemble_vector(self, vector: Any, form: Any) -> None:
        """Assemble the compiled linear ``form`` into ``vector`` (zeroed; ghosts not summed)."""
        dolfinx_mpc = importlib.import_module("dolfinx_mpc")
        dolfinx_mpc.assemble_vector(form, self.mpc, vector)

    def apply_lifting(self, vector: Any, lhs: Any, bcs: list[Any]) -> None:
        """Lift ``vector`` by the present Dirichlet values through the constrained ``lhs``.

        ``lhs`` is the compiled form given to :meth:`lift_through`, which
        serves the part of the slaves that follow prescribed values.
        """
        dolfinx_mpc = importlib.import_module("dolfinx_mpc")
        dolfinx_mpc.apply_lifting(vector, [lhs], [bcs], self.mpc)
        if self.periodic.offset is None:
            return
        self.periodic.refresh()
        self.assemble_vector(self._lift, self._action)
        with vector.localForm() as local, self._lift.localForm() as lift:
            local.axpy(-1.0, lift)

    def assign(self, vector: Any, state: Any, *, offset: bool = True) -> None:
        """Set the slaves of a solved ``vector`` from its masters; copy it into ``state``.

        ``offset`` as in :meth:`PeriodicSpace.complete`.
        """
        from petsc4py import PETSc

        vector.ghostUpdate(addv=PETSc.InsertMode.INSERT, mode=PETSc.ScatterMode.FORWARD)
        with vector.localForm() as local:
            self.work.x.array[:] = local.array_r
        self.periodic.complete(self.work, offset=offset)
        copy_owned(state, self.work)


def copy_owned(target: Any, source: Any) -> None:
    """Copy the owned values of ``source`` into ``target`` and update the ghosts of ``target``.

    For two functions that number the owned degrees of freedom alike but not
    the ghosts: a field of the formulation's space and one of the constrained
    space.
    """
    space = target.function_space
    owned = space.dofmap.index_map.size_local * space.dofmap.index_map_bs
    target.x.array[:owned] = source.x.array[:owned]
    target.x.scatter_forward()


@dataclass(slots=True)
class _Side:
    """The facets of one constraint and the map from target points to source points."""

    constraint: PeriodicConstraint
    targets: Any
    sources: Any
    inverse: Any
    """4x4 affine matrix from the target to the source."""

    @classmethod
    def of(cls, context: Any, constraint: PeriodicConstraint, times: float) -> _Side:
        import numpy as np

        def facets(names: tuple[Any, ...]) -> Any:
            found = [context.facet_tags.find(context.boundary_tag(name)) for name in names]
            return np.unique(np.concatenate(found)).astype(np.int32)

        forward = np.array(constraint.transform.affine(), dtype=float).reshape(4, 4)
        forward[:3, 3] *= times
        return cls(
            constraint,
            facets(constraint.target),
            facets(constraint.source),
            np.linalg.inv(forward),
        )

    def to_source(self, x: Any) -> Any:
        """Map points ``x`` (3 x n) of the target to the source."""
        return self.inverse[:3, :3] @ x + self.inverse[:3, 3:4]

    def to_target(self, x: Any) -> Any:
        """Map points ``x`` (3 x n) of the source to the target."""
        import numpy as np

        forward = np.linalg.inv(self.inverse)
        return forward[:3, :3] @ x + forward[:3, 3:4]

    def on_target(self, domain: Any, x: Any, tolerance: float) -> Any:
        """Which points ``x`` (3 x n) lie on a target facet of any process (collective)."""
        import numpy as np

        return np.asarray(_distance(domain, self.targets, x.T) <= tolerance)


def _compose(domain: Any, sides: list[_Side], x: Any, tolerance: float) -> tuple[Any, Any]:
    """Map target points to the source, composed on shared edges (collective).

    A point on the targets of several constraints (a corner of a cell periodic
    in x and y) is mapped by each of them in turn, so that it ends on the one
    source corner, which is not a target. Whether a mapped point is on another
    target is decided on its facets, not on their plane: the plane of the
    target of a half-turn also holds its source.

    The maps may bring a corner back to where it was, after others: a hexagon whose sources are
    not next to each other. The corners of such a closed chain follow the first of them, in
    the order of their coordinates, which is then its own image.

    Returns
    -------
    tuple
        The mapped points (3 x n) and, for each point, the 3x3 matrix ``s R``
        with ``u(x) = s R u(mapped)``: the rotations and signs along the way.
    """
    import numpy as np

    out = np.array(x, dtype=float, copy=True)
    factor = np.tile(np.eye(3), (out.shape[1], 1, 1))
    forward = [side.constraint.scale * np.linalg.inv(side.inverse[:3, :3]) for side in sides]
    if len(sides) == 1:
        return sides[0].to_source(out), factor @ forward[0]
    done = np.zeros((len(sides), out.shape[1]), dtype=bool)
    start = out.copy()
    first, first_factor = out.copy(), factor.copy()  # of the points met on the way
    for _ in sides:
        for index, side in enumerate(sides):
            hit = side.on_target(domain, out, tolerance) & ~done[index]
            out[:, hit] = side.to_source(out[:, hit])
            factor[hit] = factor[hit] @ forward[index]
            done[index] |= hit
            earlier = hit & _comes_before(out, first, tolerance)
            first[:, earlier] = out[:, earlier]
            first_factor[earlier] = factor[earlier]
    closed = np.linalg.norm(out - start, axis=0) <= tolerance
    other = closed & (np.linalg.norm(first - start, axis=0) > tolerance)
    out[:, other] = first[:, other]
    factor[other] = first_factor[other]
    return out, factor


def _comes_before(a: Any, b: Any, tolerance: float) -> Any:
    """Whether each point of ``a`` (3 x n) is before that of ``b`` by x, then y, then z."""
    import numpy as np

    before = np.zeros(a.shape[1], dtype=bool)
    tied = np.ones(a.shape[1], dtype=bool)
    for one, two in zip(a, b, strict=True):
        before |= tied & (one < two - tolerance)
        tied &= np.abs(one - two) <= tolerance
    return before


@dataclass(slots=True)
class _Pairs:
    """The target nodes of this process (ghosts too) and the source nodes at their images."""

    node: Any
    """Local index of each target node (a block of the space)."""
    factor: Any
    """``u(node) = factor @ u(image)``, one ``size x size`` matrix per node."""
    itself: Any
    """Whether a node is its own image (on the rotation axis)."""
    count: Any
    """Number of source nodes of each target node."""
    source: Any
    """Global index of the source nodes, target node after target node."""
    weight: Any
    """Interpolation weight of each source node."""

    @property
    def of(self) -> Any:
        """Position in :attr:`node` of the target node of each source node."""
        import numpy as np

        return np.repeat(np.arange(len(self.node)), self.count)


def _pairs(
    dolfinx_mpc: Any, where: str, space: Any, tags: Any, sides: list[_Side], diameter: float
) -> _Pairs:
    """Find the source nodes and weights of every target node (collective).

    The parallel search is ``dolfinx_mpc``'s, on one component and without
    Dirichlet conditions or scale; :func:`_rows` adds those.
    """
    import numpy as np

    domain = space.mesh
    size = space.dofmap.index_map_bs
    tolerance = _POINT_TOLERANCE * diameter

    def relation(x: Any) -> Any:
        return _compose(domain, sides, x, tolerance)[0]

    component = space.sub(0) if size > 1 else space
    data = dolfinx_mpc.cpp.mpc.create_periodic_constraint_topological(
        component._cpp_object,
        tags._cpp_object,
        1,
        relation,
        [],
        1.0,
        size > 1,
        _tolerance(diameter),
    )
    node = np.asarray(data.slaves, dtype=np.int64) // size
    weight = np.asarray(data.coeffs, dtype=float)
    kept = np.abs(weight) > _WEIGHT_TOLERANCE
    of = np.repeat(np.arange(len(node)), np.diff(np.asarray(data.offsets, dtype=np.int64)))
    count = np.bincount(of[kept], minlength=len(node))
    x = space.tabulate_dof_coordinates()[node].T.reshape(3, -1)
    mapped, factor = _compose(domain, sides, x, tolerance)
    if size > 1:
        factor = factor[:, :size, :size]
    else:  # a scalar takes the sign alone: the determinant of s R is s^3 = s
        factor = np.sign(np.linalg.det(factor)).reshape(-1, 1, 1)
    pairs = _Pairs(
        node,
        factor,
        np.linalg.norm(mapped - x, axis=0) <= tolerance,
        count,
        np.asarray(data.masters, dtype=np.int64)[kept] // size,
        weight[kept],
    )
    total = np.bincount(pairs.of, weights=pairs.weight, minlength=len(node))
    found = (np.abs(total - 1.0) < 1e-6) & (node < space.dofmap.index_map.size_local)
    if domain.geometry.cmaps[0].degree > 1:
        _require_same_nodes(where, space, tags, node[found & (count == 1)])
    lost = _targets_without(space, tags, node[found])
    if lost:
        msg = (
            f"{where}: {lost} target nodes have no source point at their image; the mesh of the "
            "source must cover the image of the target"
        )
        raise SimulationError(msg)
    return pairs


def _require_same_nodes(where: str, space: Any, tags: Any, paired: Any) -> None:
    """Refuse curved cells whose two sides do not have the same nodes (collective).

    ``dolfinx`` looks for the cell that holds a point with the convex hull of the nodes of each
    cell, which is not the curved cell. A node of the mesh is always found; any other point may
    be in the hull of a cell it is not in, whose weights are then wrong and still add up to one, or
    in none, as the nodes of degree 3 or more along an edge that bulges out.

    Raises
    ------
    SimulationError
        If an owned target node is not in ``paired``, those that follow one source node.
    """
    alone = _targets_without(space, tags, paired)
    if not alone:
        return
    msg = (
        f"{where}: with curved cells (geometric_order: 2) each target node needs a source node at "
        f"its image, and {alone} have none that could be found: the two sides need the same mesh"
    )
    if space.element.basix_element.degree > 2:
        msg += ", and a side with an edge that bulges out of the geometry a field of degree 1 or 2"
    raise SimulationError(msg)


def _targets_without(space: Any, tags: Any, found: Any) -> int:
    """Count, over every process, the owned target nodes that are not in ``found``."""
    import numpy as np
    from dolfinx import fem

    component = space.sub(0) if space.dofmap.index_map_bs > 1 else space
    nodes = np.asarray(fem.locate_dofs_topological(component, tags.dim, tags.find(1)))
    nodes = np.unique(nodes // space.dofmap.index_map_bs)
    nodes = nodes[nodes < space.dofmap.index_map.size_local]
    lost = np.count_nonzero(~np.isin(nodes, found))
    return int(space.mesh.comm.allreduce(int(lost), op=_sum_op()))


@dataclass(slots=True)
class _Prescribed:
    """Degrees of freedom (local, ghosts too) fixed by Dirichlet conditions, and their values."""

    fixed: Any
    value: Any

    @classmethod
    def of(cls, space: Any, bcs: list[Any]) -> _Prescribed:
        import numpy as np
        from dolfinx import fem

        fixed, value = fem.Function(space), fem.Function(space)
        for bc in bcs:
            fixed.x.array[bc.dof_indices()[0]] = 1.0
            bc.set(value.x.array)
        fixed.x.scatter_forward()
        value.x.scatter_forward()
        return cls(np.asarray(fixed.x.array > 0.5), np.array(value.x.array))


@dataclass(slots=True)
class _Rows:
    """Linear relations ``u[slave] = sum(coefficient * u[master])``, as flat arrays."""

    slave: Any
    """Local slave degrees of freedom; one may have no master (its value is zero)."""
    row: Any
    """Position in :attr:`slave` of each entry."""
    master: Any
    """Global master degree of freedom of each entry."""
    coefficient: Any

    def merged(self) -> _Rows:
        """Sort the entries by row and add up those with the same master; drop zeros."""
        import numpy as np

        keys, inverse = np.unique(
            np.stack([self.row, self.master], axis=1), axis=0, return_inverse=True
        )
        total = np.bincount(inverse.reshape(-1), weights=self.coefficient, minlength=len(keys))
        keep = np.abs(total) > _COEFFICIENT_TOLERANCE
        return _Rows(self.slave, keys[keep, 0], keys[keep, 1], total[keep])

    def arrays(self, space: Any) -> tuple[Any, Any, Any, Any, Any]:
        """Slaves, masters, coefficients, owners and offsets, as ``add_constraint`` takes them.

        A slave without masters gets itself with a zero coefficient: the
        library's ``assemble_vector`` clears the entry of a slave while it
        goes through its masters, so with none the reaction would stay in the
        residual and Newton's method would stall on it.
        """
        import numpy as np

        size = space.dofmap.index_map_bs
        alone = np.setdiff1d(np.arange(len(self.slave)), self.row)
        node = space.dofmap.index_map.local_to_global((self.slave[alone] // size).astype(np.int32))
        row = np.concatenate([self.row, alone])
        order = np.argsort(row, kind="stable")
        row = row[order]
        master = np.concatenate([self.master, node * size + self.slave[alone] % size])[order]
        coefficient = np.concatenate([self.coefficient, np.zeros(len(alone))])[order]
        starts = np.array(space.mesh.comm.allgather(space.dofmap.index_map.local_range[0]))
        # a process without nodes starts where the next one does: "right" picks the latter
        owners = np.searchsorted(starts, master // size, side="right") - 1
        number = np.bincount(row, minlength=len(self.slave))
        offsets = np.concatenate([[0], np.cumsum(number)])
        return (
            self.slave.astype(np.int32),
            master.astype(np.int64),
            coefficient.astype(float),
            owners.astype(np.int32),
            offsets.astype(np.int32),
        )


@dataclass(slots=True)
class _Offset:
    """The known part ``g`` of the slaves: what they receive from masters with prescribed values.

    ``g[slave] = sum(coefficient * value[master])`` over the prescribed masters,
    zero at every other degree of freedom. The values are read again at each
    :meth:`refresh`, since they may depend on time.
    """

    function: Any
    """``g``, on the constrained space."""
    space: Any
    """The formulation's space, which numbers the masters."""
    rows: _Rows
    """The relation to the prescribed masters."""
    bcs: list[Any]

    @classmethod
    def of(cls, constrained: Any, space: Any, rows: _Rows, bcs: list[Any]) -> _Offset:
        from dolfinx import fem

        offset = cls(fem.Function(constrained), space, rows, list(bcs))
        offset.refresh()
        return offset

    def refresh(self) -> None:
        """Update :attr:`function` from the present values of the conditions (collective)."""
        import numpy as np

        rows, size = self.rows, self.space.dofmap.index_map_bs
        _, value = _fetch(self.space, rows.master // size, _Prescribed.of(self.space, self.bcs))
        share = rows.coefficient * value[np.arange(len(rows.master)), rows.master % size]
        total = np.bincount(rows.row, weights=share, minlength=len(rows.slave))
        # owned degrees of freedom have one number in both spaces; the ghosts follow
        owned = rows.slave < self.space.dofmap.index_map.size_local * size
        self.function.x.array[rows.slave[owned]] = total[owned]
        self.function.x.scatter_forward()


def _split(space: Any, rows: _Rows, prescribed: _Prescribed) -> tuple[_Rows, _Rows | None]:
    """Separate the masters with prescribed values (collective).

    Returns
    -------
    tuple
        The relation to the free masters, of every slave, and the one to the
        prescribed masters, ``None`` when no process has any.
    """
    import numpy as np

    size = space.dofmap.index_map_bs
    fixed, _ = _fetch(space, rows.master // size, prescribed)
    known = fixed[np.arange(len(rows.master)), rows.master % size]
    if not space.mesh.comm.allreduce(bool(known.any()), op=_or_op()):
        return rows, None

    def part(keep: Any) -> _Rows:
        return _Rows(rows.slave, rows.row[keep], rows.master[keep], rows.coefficient[keep])

    return part(~known), part(known)


def _own_relation(factor: Any) -> list[dict[int, float]]:
    """Solve ``u = factor @ u`` at a node that is its own image, component by component.

    Returns
    -------
    list of dict
        For each component, the free components it follows with their
        coefficients: ``{itself: 1}`` when it is free, ``{}`` when it is zero.
        For a rotation about ``n`` only ``n . u`` is free, so the components
        follow the one where ``n`` is largest.
    """
    import numpy as np

    size = len(factor)
    _, singular, rows = np.linalg.svd(np.eye(size) - factor)
    basis = rows[singular <= 1e-9].T  # u = basis @ (free amplitudes)
    free: list[int] = []
    reduced = basis.copy()
    for _ in range(basis.shape[1]):  # independent rows, the largest first
        norms = np.linalg.norm(reduced, axis=1)
        pick = int(np.argmax(norms))
        free.append(pick)
        direction = reduced[pick] / norms[pick]
        reduced = reduced - np.outer(reduced @ direction, direction)
    follow = basis @ np.linalg.inv(basis[free]) if free else np.zeros((size, 0))
    out: list[dict[int, float]] = []
    for component in range(size):
        if component in free:
            out.append({component: 1.0})
            continue
        out.append(
            {
                master: float(value)
                for master, value in zip(free, follow[component], strict=True)
                if abs(value) > _COEFFICIENT_TOLERANCE
            }
        )
    return out


def _rows(where: str, space: Any, pairs: _Pairs, prescribed: _Prescribed) -> _Rows:
    """Turn the node pairs into one relation per free component of each target node.

    Raises
    ------
    SimulationError
        If a Dirichlet condition fixes one component of a target node and not
        another that a rotation mixes with it: the relation would then hold
        for neither.
    """
    import numpy as np

    size = space.dofmap.index_map_bs
    fixed = prescribed.fixed.reshape(-1, size)[pairs.node]
    mixes = np.abs(pairs.factor) > _COEFFICIENT_TOLERANCE
    clash = mixes & (fixed[:, :, None] != fixed[:, None, :])
    if space.mesh.comm.allreduce(bool(clash.any()), op=_or_op()):
        msg = (
            f"{where}: a condition prescribes only some components of the field where its "
            "boundary meets a target, and the rotation mixes them with the others; prescribe "
            "every component there"
        )
        raise SimulationError(msg)
    tie = ~fixed & ~pairs.itself[:, None]
    of = pairs.of
    global_node = space.dofmap.index_map.local_to_global(pairs.node.astype(np.int32))
    keys, masters, coefficients = [], [], []
    for component in range(size):
        for other in range(size):
            keep = tie[of, component] & mixes[of, component, other]
            keys.append(of[keep] * size + component)
            masters.append(pairs.source[keep] * size + other)
            coefficients.append(pairs.factor[of[keep], component, other] * pairs.weight[keep])
    for index in np.flatnonzero(pairs.itself):
        for component, follows in enumerate(_own_relation(pairs.factor[index])):
            if fixed[index, component] or component in follows:
                continue
            tie[index, component] = True
            keys.append(np.full(len(follows), index * size + component))
            masters.append(global_node[index] * size + np.array(list(follows), dtype=np.int64))
            coefficients.append(np.array(list(follows.values()), dtype=float))
    slots = np.flatnonzero(tie.reshape(-1))  # node after node, component after component
    slave = pairs.node[slots // size] * size + slots % size
    row = np.searchsorted(slots, np.concatenate(keys))
    return _Rows(slave, row, np.concatenate(masters), np.concatenate(coefficients)).merged()


def _resolved(where: str, space: Any, rows: _Rows, constraints: int) -> _Rows:
    """Replace every master that is itself a slave by its own masters (collective).

    ``dolfinx_mpc`` does not follow chains. They appear when an image falls on
    the axis of an antiperiodic or vector rotation, or next to a corner on
    meshes that do not match.
    """
    import numpy as np

    comm = space.mesh.comm
    size = space.dofmap.index_map_bs
    index_map = space.dofmap.index_map
    owned = rows.slave < index_map.size_local * size
    names = rows.slave + index_map.local_range[0] * size  # global, right for owned slaves
    every = np.unique(np.concatenate(comm.allgather(names[owned])))
    for _ in range(2 * constraints + 2):
        chained = np.isin(rows.master, every)
        wanted = np.unique(np.concatenate(comm.allgather(rows.master[chained])))
        if not len(wanted):
            return rows
        mine = owned[rows.row] & np.isin(names[rows.row], wanted)
        parts = comm.allgather((names[rows.row[mine]], rows.master[mine], rows.coefficient[mine]))
        name, master, coefficient = (np.concatenate(part) for part in zip(*parts, strict=True))
        order = np.argsort(name, kind="stable")
        name, master, coefficient = name[order], master[order], coefficient[order]
        first = np.searchsorted(name, rows.master[chained], side="left")
        number = np.searchsorted(name, rows.master[chained], side="right") - first
        entry = np.repeat(np.arange(len(first)), number)
        pick = first[entry] + np.arange(len(entry)) - np.repeat(np.cumsum(number) - number, number)
        rows = _Rows(
            rows.slave,
            np.concatenate([rows.row[~chained], rows.row[chained][entry]]),
            np.concatenate([rows.master[~chained], master[pick]]),
            np.concatenate(
                [
                    rows.coefficient[~chained],
                    rows.coefficient[chained][entry] * coefficient[pick],
                ]
            ),
        ).merged()
    msg = f"{where}: the constraints close on themselves; no source node is left independent"
    raise SimulationError(msg)


def _incoherent(where: str, space: Any, pairs: _Pairs, prescribed: _Prescribed) -> list[str]:
    """Report values prescribed on a target that contradict the constraint (collective).

    A Dirichlet condition wins over the constraint, so at a corner where it
    fixes the target node the source node must have the matching value
    (ADR 0052, decision 4). Only nodes with one source node are compared (an
    interpolated source value has its own error), with the values the
    conditions have before the solve.
    """
    import numpy as np

    comm = space.mesh.comm
    size = space.dofmap.index_map_bs
    owned = space.dofmap.index_map.size_local
    single = (pairs.count == 1) & (pairs.node < owned)
    fixed = prescribed.fixed.reshape(-1, size)[pairs.node] & single[:, None]
    target = prescribed.value.reshape(-1, size)[pairs.node]
    first = np.cumsum(pairs.count) - pairs.count
    source = np.zeros(len(pairs.node), dtype=np.int64)
    source[single] = pairs.source[first[single]]
    asked = fixed.any(axis=1)
    known, value = _fetch(space, source[asked], prescribed)
    mixes = np.abs(pairs.factor[asked]) > _COEFFICIENT_TOLERANCE
    free = (mixes & ~known[:, None, :]).any(axis=2) & fixed[asked]
    expected = np.einsum("nij,nj->ni", pairs.factor[asked], value)
    differs = np.where(fixed[asked] & ~free, np.abs(target[asked] - expected), 0.0)
    largest = float(comm.allreduce(float(differs.max(initial=0.0)), op=_max_op()))
    scale = float(comm.allreduce(float(np.abs(prescribed.value).max(initial=0.0)), op=_max_op()))
    alone = int(comm.allreduce(int(free.any(axis=1).sum()), op=_sum_op()))
    notes = []
    if largest > _VALUE_TOLERANCE * scale:
        notes.append(
            f"{where}: values prescribed where a condition meets a target differ from those "
            f"the constraint gives by up to {largest:.3g} (SI units); the prescribed values are "
            "kept, and the field is not periodic there"
        )
    if alone:
        notes.append(
            f"{where}: a condition prescribes the field at {alone} target nodes whose source "
            "nodes are free; the prescribed values are kept, and the field is not periodic there"
        )
    return notes


def _fetch(space: Any, nodes: Any, prescribed: _Prescribed) -> tuple[Any, Any]:
    """Whether the given global nodes are prescribed, and their values (collective)."""
    import numpy as np

    comm = space.mesh.comm
    size = space.dofmap.index_map_bs
    low, high = space.dofmap.index_map.local_range
    wanted = np.unique(np.concatenate(comm.allgather(nodes)))
    table = np.zeros((2, len(wanted), size))
    mine = (wanted >= low) & (wanted < high)
    table[0, mine] = prescribed.fixed.reshape(-1, size)[wanted[mine] - low]
    table[1, mine] = prescribed.value.reshape(-1, size)[wanted[mine] - low]
    table = _reduced(comm, table, _sum_op())
    at = np.searchsorted(wanted, nodes)
    return table[0, at] > 0.5, table[1, at]


def _largest_gap(domain: Any, side: _Side) -> float:
    """Largest distance from a target facet midpoint, mapped to the source, to the source.

    The mapped points of every process are checked against the source facets of
    every process (a source facet may be on another process).
    """
    import numpy as np
    from dolfinx import mesh as dmesh

    fdim = domain.topology.dim - 1
    mids = np.asarray(dmesh.compute_midpoints(domain, fdim, side.targets), dtype=float)
    distance = _distance(domain, side.sources, side.to_source(mids.reshape(-1, 3).T).T)
    return float(domain.comm.allreduce(float(distance.max(initial=0.0)), op=_max_op()))


def _refuse_bare_source(domain: Any, side: _Side, allowed: float, times: float) -> None:
    """Refuse a source that reaches beyond the image of the target (collective).

    Nothing would tie the rest of it: the field would have a natural condition there,
    without a word.

    Raises
    ------
    SimulationError
        If a source facet, moved to the target, is farther from it than ``allowed`` and
        than :data:`GAP_FRACTION` of the largest source facet.
    """
    import numpy as np
    from dolfinx import mesh as dmesh

    fdim = domain.topology.dim - 1
    mids = np.asarray(dmesh.compute_midpoints(domain, fdim, side.sources), dtype=float)
    distance = _distance(domain, side.targets, side.to_target(mids.reshape(-1, 3).T).T)
    gap = float(domain.comm.allreduce(float(distance.max(initial=0.0)), op=_max_op()))
    largest = _largest_facet(domain, side.sources)
    if gap > max(allowed, GAP_FRACTION * largest):
        constraint = side.constraint
        source, target = _listing(constraint.source), _listing(constraint.target)
        msg = (
            f"constraint {constraint.name}: the {_kind(constraint)} does not map {source} "
            f"onto {target}: part of {source} has no counterpart on {target}, up to "
            f"{gap / times:.3g} m away; list on each side only the boundaries that face each other"
        )
        raise SimulationError(msg)


def _distance(domain: Any, facets: Any, points: Any) -> Any:
    """Distance from each point (n x 3) of this process to the facets of all (collective)."""
    import numpy as np
    from dolfinx import geometry

    comm = domain.comm
    fdim = domain.topology.dim - 1
    parts = comm.allgather(np.asarray(points, dtype=float).reshape(-1, 3))
    everyone = np.ascontiguousarray(np.concatenate(parts))
    if not len(everyone):
        return np.zeros(0)
    distance = np.full(len(everyone), np.inf)
    if len(facets):
        tree = geometry.bb_tree(domain, fdim, entities=facets)
        midpoints = geometry.create_midpoint_tree(domain, fdim, facets)
        closest = geometry.compute_closest_entity(tree, midpoints, domain, everyone)
        distance = np.sqrt(geometry.squared_distance(domain, fdim, closest, everyone))
    start = sum(len(part) for part in parts[: comm.rank])
    return _reduced(comm, distance, _min_op())[start : start + len(parts[comm.rank])]


def _largest_facet(domain: Any, facets: Any) -> float:
    """Largest diameter of the given facets, over every process (m)."""
    import numpy as np

    fdim = domain.topology.dim - 1
    local = float(np.max(domain.h(fdim, facets), initial=0.0)) if len(facets) else 0.0
    return float(domain.comm.allreduce(local, op=_max_op()))


def _require_plane(domain: Any, side: _Side, tolerance: float) -> None:
    """Refuse a target whose nodes are not on a plane (a line in 2d, a point in 1d).

    Raises
    ------
    SimulationError
        If the target is not planar: several constraints on one physics are
        composed by locating points on the facets of each target, which a
        curved side only approximates.
    """
    import numpy as np
    from dolfinx import mesh as dmesh

    gdim = domain.geometry.dim
    fdim = domain.topology.dim - 1
    nodes = dmesh.entities_to_geometry(domain, fdim, side.targets).reshape(-1)
    local = np.asarray(domain.geometry.x[nodes, :gdim], dtype=float)
    points = np.concatenate(domain.comm.allgather(local))
    centre = points.mean(axis=0)
    normal = np.linalg.svd(points - centre)[2][-1]
    if np.max(np.abs((points - centre) @ normal), initial=0.0) > tolerance:
        msg = (
            f"constraint {side.constraint.name}: several periodic constraints on one physics "
            f"need planar targets, and {_listing(side.constraint.target)} is not planar"
        )
        raise SimulationError(msg)


def _tolerance(diameter: float) -> float:
    """Return the padding of the collision search, and the cut-off for master weights."""
    import numpy as np

    return max(500 * float(np.finfo(float).eps), 1e-10 * diameter)


def _map_entry(constraint: PeriodicConstraint) -> dict[str, Any]:
    """Return the constraint as the run manifest records it."""
    entry: dict[str, Any] = {
        "name": str(constraint.name),
        "source": [str(b) for b in constraint.source],
        "target": [str(b) for b in constraint.target],
        "antiperiodic": constraint.antiperiodic,
    }
    transform = constraint.transform
    if isinstance(transform, Translation):
        entry["translation_m"] = list(transform.si_vector)
    else:
        entry["rotation"] = {
            "angle_rad": transform.angle.si_value,
            "center_m": list(transform.si_center),
            "axis": None if transform.axis is None else list(transform.axis),
        }
    return entry


def _kind(constraint: PeriodicConstraint) -> str:
    return "translation" if isinstance(constraint.transform, Translation) else "rotation"


def _listing(names: tuple[Any, ...]) -> str:
    return ", ".join(str(name) for name in names)


def _reduced(comm: Any, values: Any, op: Any) -> Any:
    """Element-wise reduction of a float array over the processes (a new array)."""
    import numpy as np
    from mpi4py import MPI

    out = np.ascontiguousarray(values, dtype=float).copy()
    comm.Allreduce(MPI.IN_PLACE, out, op=op)
    return out


def _min_op() -> Any:
    from mpi4py import MPI

    return MPI.MIN


def _max_op() -> Any:
    from mpi4py import MPI

    return MPI.MAX


def _or_op() -> Any:
    from mpi4py import MPI

    return MPI.LOR


def _sum_op() -> Any:
    from mpi4py import MPI

    return MPI.SUM
