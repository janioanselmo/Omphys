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

Dirichlet conditions win: their degrees of freedom are not made slaves.
Scalar fields and vector fields (all components, translations only) of a
single physics, stationary and transient; the other solve paths refuse a
constrained physics with :func:`refuse_constraints`.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.domain.physics import PeriodicConstraint, Rotation, Translation

MISSING = (
    "periodic constraints need the package dolfinx_mpc (conda install -c conda-forge dolfinx_mpc,"
    " on Linux or macOS); conda-forge has no build of it for Windows (win-64), so on Windows run"
    " Omphys inside WSL or the Docker image"
)
"""Message when a model has constraints and ``dolfinx_mpc`` is not installed."""

GAP_FRACTION = 0.05
"""Largest accepted distance from a mapped target facet midpoint to the source, as a
fraction of the largest target facet size (ADR 0052, decision 7)."""

_PLANE_TOLERANCE = 1e-8
"""Distance (relative to the mesh's bounding box) under which a point lies on a plane."""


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
    entry: dict[str, Any] = field(default_factory=dict)
    """Manifest entry: constraints, slave degrees of freedom, masters, largest gap."""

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


def periodic_space(
    model: SimulationModel, context: Any, setup: Any, forms: Any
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

    Raises
    ------
    SimulationError
        For what is not supported yet (mixed or tensor fields, rotations,
        antiperiodic constraints), a map that does not send the target onto
        the source, several constraints on non-planar targets, or a missing
        ``dolfinx_mpc``.
    """
    constrained = model.constraints_of(setup.label)
    if not constrained:
        return None
    import numpy as np

    label = str(setup.label)
    names = ", ".join(str(c.name) for c in constrained)
    where = f"periodic constraint {names} on physics {label}"
    space = forms.space
    if forms.primary is not None:
        msg = f"{where}: a mixed formulation is not supported yet (ADR 0052, decision 5)"
        raise SimulationError(msg)
    if len(space.value_shape) > 1:
        msg = f"{where}: tensor fields are not supported yet (ADR 0052, decision 5)"
        raise SimulationError(msg)
    for constraint in constrained:
        if isinstance(constraint.transform, Rotation):
            msg = (
                f"periodic constraint {constraint.name}: rotations are not supported yet "
                "(ADR 0052); use a translation"
            )
            raise SimulationError(msg)
        if constraint.antiperiodic:
            msg = f"periodic constraint {constraint.name}: antiperiodic is not supported yet"
            raise SimulationError(msg + " (ADR 0052)")
    try:
        dolfinx_mpc = importlib.import_module("dolfinx_mpc")
    except ImportError as error:
        raise SimulationError(MISSING) from error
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
        side = _Side.of(context, constraint)
        gap = _largest_gap(domain, side)
        size = _largest_facet(domain, side.targets)
        if gap > GAP_FRACTION * size:
            msg = (
                f"constraint {constraint.name}: the {_kind(constraint)} does not map "
                f"{_listing(constraint.target)} onto {_listing(constraint.source)}; largest "
                f"gap {gap:.3g} m (facets up to {size:.3g} m)"
            )
            raise SimulationError(msg)
        sides.append(side)
        reports.append({**_map_entry(constraint), "largest_gap_m": gap})
    if len(sides) > 1:
        for side in sides:
            side.plane = _plane(domain, side, _PLANE_TOLERANCE * diameter)
    targets = np.unique(np.concatenate([side.targets for side in sides]))
    tags = dmesh.meshtags(
        domain, fdim, targets.astype(np.int32), np.ones(len(targets), dtype=np.int32)
    )
    mpc = dolfinx_mpc.MultiPointConstraint(space)
    # A vector field is tied component by component: on the whole blocked space
    # dolfinx_mpc 0.11 does not skip the degrees of freedom of Dirichlet conditions
    # given on one component (a roller, a prescribed displacement_x), which would
    # make them slaves too; on each component it skips those and the whole-field ones.
    components = (
        [space] if not space.value_shape else [space.sub(i) for i in range(space.value_shape[0])]
    )
    relation = _relation(sides, gdim)
    for component in components:
        mpc.create_periodic_constraint_topological(
            component, tags, 1, relation, list(forms.bcs), 1.0, _tolerance(diameter)
        )
    mpc.finalize()
    count = int(comm.allreduce(int(mpc.num_local_slaves), op=_sum_op()))
    offsets = np.asarray(mpc.masters.offsets)
    most = int(np.diff(offsets).max(initial=0))
    most = int(comm.allreduce(most, op=_max_op()))
    entry = {
        "physics": label,
        "constraints": reports,
        "slave_dofs": count,
        "masters": "matching" if most <= 1 else "interpolated",
    }
    return PeriodicSpace(mpc, space, entry)


def constrained_linear_problem(
    forms: Any, periodic: PeriodicSpace, options: dict[str, Any], prefix: str
) -> Any:
    """Return a ``dolfinx_mpc.LinearProblem`` for ``a(u, v) = L(v)`` on the constrained space."""
    dolfinx_mpc = importlib.import_module("dolfinx_mpc")
    return dolfinx_mpc.LinearProblem(
        forms.a,
        forms.L,
        periodic.mpc,
        bcs=list(forms.bcs),
        petsc_options=options,
        petsc_options_prefix=prefix,
    )


def constrained_nonlinear_problem(
    residual: Any, u: Any, mpc: Any, bcs: list[Any], options: dict[str, Any], prefix: str
) -> Any:
    """Return a ``dolfinx_mpc.NonlinearProblem`` (SNES) for ``F(u; v) = 0``.

    ``u`` lives on ``mpc.function_space``; the residual's test function, and
    the Jacobian's trial function, on the formulation's space.
    """
    import ufl

    dolfinx_mpc = importlib.import_module("dolfinx_mpc")
    [test] = residual.arguments()
    jacobian = ufl.derivative(residual, u, ufl.TrialFunction(test.ufl_function_space()))
    return dolfinx_mpc.NonlinearProblem(
        residual, u, mpc, bcs=bcs, J=jacobian, petsc_options=options, petsc_options_prefix=prefix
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
    mpc : Any
        A finalised ``dolfinx_mpc.MultiPointConstraint``.
    """

    def __init__(self, mpc: Any) -> None:
        """Keep the constraint and a work function on its space."""
        from dolfinx import fem

        self.mpc = mpc
        self.work = fem.Function(mpc.function_space)

    def create_vector(self) -> Any:
        """Create a PETSc vector of the constrained space (masters owned elsewhere as ghosts)."""
        from dolfinx.fem.petsc import create_vector

        return create_vector(self.mpc.function_space)

    def assemble_matrix(self, form: Any, bcs: list[Any]) -> Any:
        """Assemble the compiled bilinear ``form`` with the constraint and Dirichlet rows."""
        dolfinx_mpc = importlib.import_module("dolfinx_mpc")
        return dolfinx_mpc.assemble_matrix(form, self.mpc, bcs=bcs, diagval=1.0)

    def assemble_vector(self, vector: Any, form: Any) -> None:
        """Assemble the compiled linear ``form`` into ``vector`` (zeroed; ghosts not summed)."""
        dolfinx_mpc = importlib.import_module("dolfinx_mpc")
        dolfinx_mpc.assemble_vector(form, self.mpc, vector)

    def apply_lifting(self, vector: Any, lhs: Any, bcs: list[Any]) -> None:
        """Lift ``vector`` by the Dirichlet values through the constrained ``lhs``."""
        dolfinx_mpc = importlib.import_module("dolfinx_mpc")
        dolfinx_mpc.apply_lifting(vector, [lhs], [bcs], self.mpc)

    def assign(self, vector: Any, state: Any) -> None:
        """Set the slaves of a solved ``vector`` from its masters; copy it into ``state``."""
        from petsc4py import PETSc

        vector.ghostUpdate(addv=PETSc.InsertMode.INSERT, mode=PETSc.ScatterMode.FORWARD)
        with vector.localForm() as local:
            self.work.x.array[:] = local.array_r
        back_substitute(self.mpc, self.work)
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


def back_substitute(mpc: Any, u: Any) -> None:
    """Set the slave values of ``u`` from its masters (after a solve or an accepted iterate)."""
    mpc.homogenize(u)
    mpc.backsubstitution(u)


@dataclass(slots=True)
class _Side:
    """The facets of one constraint and the map from target points to source points."""

    constraint: PeriodicConstraint
    targets: Any
    sources: Any
    inverse: Any
    """4x4 affine matrix from the target to the source."""
    plane: tuple[Any, Any, float] | None = None
    """``(point, normal, tolerance)`` of a planar target, when several constraints compose."""

    @classmethod
    def of(cls, context: Any, constraint: PeriodicConstraint) -> _Side:
        import numpy as np

        def facets(names: tuple[Any, ...]) -> Any:
            found = [context.facet_tags.find(context.boundary_tag(name)) for name in names]
            return np.unique(np.concatenate(found)).astype(np.int32)

        forward = np.array(constraint.transform.affine(), dtype=float).reshape(4, 4)
        return cls(
            constraint,
            facets(constraint.target),
            facets(constraint.source),
            np.linalg.inv(forward),
        )

    def to_source(self, x: Any) -> Any:
        """Map points ``x`` (3 x n) of the target to the source."""
        return self.inverse[:3, :3] @ x + self.inverse[:3, 3:4]

    def on_target(self, x: Any, gdim: int) -> Any:
        """Which points ``x`` (3 x n) lie on the target (all, if it has no plane)."""
        import numpy as np

        if self.plane is None:
            return np.ones(x.shape[1], dtype=bool)
        point, normal, tolerance = self.plane
        distance = normal @ (x[:gdim] - point[:, None])
        return np.asarray(np.abs(distance) <= tolerance)


def _relation(sides: list[_Side], gdim: int) -> Any:
    """Return the map from slave to master coordinates, composed on shared edges.

    A point on the targets of several constraints (a corner of a cell periodic
    in x and y) is mapped by each of them in turn, so that it ends on the one
    source corner, which is not a target.
    """
    import numpy as np

    def relation(x: Any) -> Any:
        out = np.array(x, dtype=float, copy=True)
        if len(sides) == 1:
            return sides[0].to_source(out)
        done = np.zeros((len(sides), out.shape[1]), dtype=bool)
        for _ in sides:
            moved = False
            for index, side in enumerate(sides):
                hit = side.on_target(out, gdim) & ~done[index]
                if hit.any():
                    out[:, hit] = side.to_source(out[:, hit])
                    done[index] |= hit
                    moved = True
            if not moved:
                break
        return out

    return relation


def _largest_gap(domain: Any, side: _Side) -> float:
    """Largest distance from a target facet midpoint, mapped to the source, to the source.

    The mapped points of every process are checked against the source facets of
    every process (a source facet may be on another process).
    """
    import numpy as np
    from dolfinx import geometry
    from dolfinx import mesh as dmesh

    comm = domain.comm
    fdim = domain.topology.dim - 1
    mids = dmesh.compute_midpoints(domain, fdim, side.targets)
    mapped = side.to_source(np.asarray(mids, dtype=float).T).T if len(side.targets) else mids
    points = np.ascontiguousarray(np.concatenate(comm.allgather(np.asarray(mapped))))
    if not len(points):
        return 0.0
    distance = np.full(len(points), np.inf)
    if len(side.sources):
        tree = geometry.bb_tree(domain, fdim, entities=side.sources)
        midpoints = geometry.create_midpoint_tree(domain, fdim, side.sources)
        closest = geometry.compute_closest_entity(tree, midpoints, domain, points)
        distance = np.sqrt(geometry.squared_distance(domain, fdim, closest, points))
    return float(np.max(_reduced(comm, distance, _min_op())))


def _largest_facet(domain: Any, facets: Any) -> float:
    """Largest diameter of the given facets, over every process (m)."""
    import numpy as np

    fdim = domain.topology.dim - 1
    local = float(np.max(domain.h(fdim, facets), initial=0.0)) if len(facets) else 0.0
    return float(domain.comm.allreduce(local, op=_max_op()))


def _plane(domain: Any, side: _Side, tolerance: float) -> tuple[Any, Any, float]:
    """Fit a plane (a line in 2d, a point in 1d) through the target's nodes.

    Raises
    ------
    SimulationError
        If the target is not planar: several constraints on one physics are
        composed by locating points on each target, which needs planes.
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
    return centre, normal, tolerance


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


def _sum_op() -> Any:
    from mpi4py import MPI

    return MPI.SUM
