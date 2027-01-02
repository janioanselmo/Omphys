r"""Consistent (residual-based, "reaction") flow of a field through each named boundary.

A formulation solves :math:`R(u_h; v) = 0` for every test function :math:`v`
that vanishes where the field is fixed, with the residual

.. math::

    R(u; v) = a(u, v) - L(v) + N(u; v)

(plus the storage term of the time scheme in a transient step). For a
conservation law written in divergence form and integrated by parts, the
cell integrals of :math:`R` tested with any :math:`v` equal
:math:`-\int_{\partial\Omega} f_n v \, ds`, where :math:`f_n` is the outward
flow density (for heat :math:`-k \nabla T \cdot n`), and the boundary integrals
of :math:`R` are the flows the formulation prescribes (:math:`h (T - T_\infty)`,
:math:`-q`, radiation). Testing with functions that are not zero on fixed
boundaries therefore measures the flow through them. Because the discrete
basis adds up to one, the flows obtained this way add up to the source minus
the storage exactly (to round-off and the solver tolerance): they are
conservative, and they converge faster than the gradient of :math:`u_h`.

Attribution to the named boundaries:

1. **Prescribed flows.** The boundary integrals of the residual over each named
   boundary :math:`\Gamma_b`, tested with :math:`v = 1`, go to :math:`\Gamma_b`.
   They equal the prescribed flow (e.g. :math:`\int_{\Gamma_b} h (T_h - T_\infty)
   \, ds`) exactly, whichever degrees of freedom :math:`\Gamma_b` shares with
   its neighbours.
2. **Reactions.** At a fixed degree of freedom :math:`i` the discrete equation
   is not imposed: :math:`-R(u_h; \varphi_i)` is the flow that the prescribed
   terms do not explain (the reaction). It goes to the *essential* named
   boundaries containing :math:`i`, those whose degrees of freedom are all
   fixed, but for one that no condition of the physics holds and whose every node is on
   boundaries that conditions hold: a side one element wide between two fixed ones, which
   has only its prescribed flow; it is split equally when :math:`i` lies on several (an edge
   or corner shared by two fixed boundaries). A fixed degree of freedom on no essential
   boundary (a condition not on named boundaries) gives its reaction to the
   named boundaries containing it, equally; one on no named boundary is left out.

The sum over the named boundaries is then the sum of every reaction plus every
prescribed boundary flow, which is :math:`-R_{cells}(u_h; 1)`: the source minus
the storage, exactly. The value at a shared degree of freedom is a convention;
the total is not. The reaction of a node shared by fixed boundaries :math:`a`
and :math:`b` gathers the flow through the facets of both next to it, so each
boundary's value is off by about :math:`h (f_a - f_b)/4` per shared node
(:math:`h` the facet size there, :math:`f` the flow densities): first order in
:math:`h`, even with a field continuous at the corner. With an anisotropic
property (ADR 0048) a fixed face along which the field varies carries the cross
flow :math:`K_{yx} \partial_x u`, so this shows on a rotated slab held on every
face (``test_clamped_rotated_slab_shares_corner_reactions_by_convention``):
each face 6 % to 12 % off on 0.25 m cells, the total zero to round-off.

With the flow density ``density`` (:math:`f(u_h)`, from the solution) the shared nodes
are attributed by what each boundary contributes: boundary :math:`b` gets
:math:`t_b = \int_{\Gamma_b} f(u_h) \varphi_i \, ds`, and only what is left,
:math:`-R(u_h; \varphi_i) - \sum_b t_b`, is split equally. The total is the same, the
other nodes keep their reaction, and the value is exact where the discrete density is
(Poiseuille flow). It matters where the density has a large part of one boundary only,
such as the pressure on an inlet next to a wall (ADR 0033).

In a transient step the residual is that of the last step of the θ scheme,
:math:`m(u^{n+1} - u^n, v)/\Delta t + \theta R(u^{n+1}; v) + (1 - \theta)
R(u^n; v)`: backward Euler gives the flow at the final instant with the
backward-difference storage term; Crank-Nicolson gives the mean flow over the
last step, a second-order value at its midpoint. Either way the energy balance
of the step closes exactly.

Interfaces between regions (ADR 0020, class 1): :func:`interface_reactions`
gives, for each side of each interface, the consistent flow leaving that
region through the interface. It is the residual with the test function
replaced by :math:`\chi \varphi`, where :math:`\chi` is 1 on the cells of the
region and :math:`\varphi` the discrete function equal to 1 at the degrees of
freedom of the interface and 0 elsewhere, with the opposite sign; only the
cell and exterior-facet integrals count, so a surface source on the interface
belongs to neither side. Fixed degrees of freedom are left out of
:math:`\varphi` (their residual holds the reaction of the boundary that fixes
them, e.g. where the interface meets a face at fixed temperature), unless every
degree of freedom of the interface is fixed (a temperature on the interface
itself): then the flows are those of each side into the interface. With
:math:`q_s` deposited on the interface, the two sides add up to
:math:`-\int q_s \varphi`, which is :math:`-\int q_s` when no node is left out;
leaving out the nodes where the interface meets a fixed face is a convention
whose share vanishes with the mesh size.

Vector fields (a displacement): each component is a field of its own here. With
``component`` the functions use the degrees of freedom of that component only,
and test the residual with the unit vector of that axis in place of 1; for a
solid the flow is then the force the body exerts through the boundary along that
axis. dolfinx is imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.physics import Rotation
from omphys.domain.shared import Identifier
from omphys.infrastructure.fenicsx.context import FenicsxContext

if TYPE_CHECKING:
    from omphys.infrastructure.fenicsx.elimination import BlockElimination


def boundary_reactions(
    context: FenicsxContext,
    residual: Any,
    bcs: Sequence[Any],
    component: int | None = None,
    density: Any = None,
) -> list[tuple[str, float]]:
    """Consistent outward flow through each named boundary, summed over the MPI processes.

    Parameters
    ----------
    context : FenicsxContext
        The context the forms were built with.
    residual : Any
        UFL form :math:`R(u_h; v)`, linear in the test function, evaluated at
        the solution (see the module docstring); its sign convention is that of
        ``a - L + N``.
    bcs : sequence
        The Dirichlet conditions of the solve.
    component : int or None, optional
        For a vector field, the component whose flow is wanted; ``None`` for a
        scalar field.
    density : Any, optional
        UFL outward flow density at the solution (with every component), to share
        out the reaction of a node on several fixed boundaries; equal parts
        without it.

    Returns
    -------
    list of (str, float)
        Boundary name and outward flow, in the order of the model's boundaries.
        The unit is that of the residual (W for heat in 3D).

    Raises
    ------
    SimulationError
        If the field is a vector and no valid component is given, or a
        component is given for a scalar field.
    """
    return prepare_boundary_reactions(context, residual, bcs, component, density)()


def prepare_boundary_reactions(
    context: FenicsxContext,
    residual: Any,
    bcs: Sequence[Any],
    component: int | None = None,
    density: Any = None,
    constraint: BlockElimination | None = None,
) -> Callable[[], list[tuple[str, float]]]:
    """Return a function that evaluates :func:`boundary_reactions` (same parameters).

    With ``constraint``, the periodic sides of the physics (ADR 0052; the field is its first
    block) are left out, and the rows of the dependent degrees of freedom go to those they
    follow. Where a fixed boundary meets a periodic side, the rows of both ends hold the flow
    through the side too: with a translation the two cancel in the sum over the boundary;
    with a rotation those of a vector do not, and that flow is taken out with ``density``.

    The forms are compiled and the degrees of freedom found once, here; each call uses the
    current values of the functions and constants of ``residual`` (collective).
    """
    import numpy as np
    import ufl
    from dolfinx import fem, la
    from mpi4py import MPI

    [test] = residual.arguments()
    space = test.ufl_function_space()
    size, c = component_of(space, component)
    comm = context.mesh.comm
    owned = space.dofmap.index_map.size_local
    outer = context.outer_faces()  # a physics on part of the regions: its own (ADR 0025)
    constrained = () if constraint is None else context.model.constraints_of(context.setup.label)
    periodic = {name for c in constrained for name in c.boundaries}
    names = [name for name in outer if name not in periodic]
    turned = {n for c in constrained if isinstance(c.transform, Rotation) for n in c.boundaries}

    def owned_indicator(dofs: Any) -> Any:
        """Owned nodes whose component ``c`` is flagged by any process (ghosts reach their owner).

        ``dofs`` are unrolled indices (node times block size plus component).
        """
        flags = fem.Function(space)
        flags.x.array[dofs] = 1.0
        flags.x.scatter_reverse(la.InsertMode.add)
        return flags.x.array[: owned * size].reshape(owned, size)[:, c] > 0

    fixed = owned_indicator(
        np.concatenate([bc.dof_indices()[0] for bc in bcs]) if bcs else np.array([], np.int32)
    )
    on = np.zeros((owned, len(names)), dtype=bool)
    for index, name in enumerate(names):
        nodes = context.boundary_dofs(space, [name])
        on[:, index] = owned_indicator(nodes * size + c)
    free_on = comm.allreduce(np.count_nonzero(on & ~fixed[:, None], axis=0), op=MPI.SUM)
    total_on = comm.allreduce(np.count_nonzero(on, axis=0), op=MPI.SUM)
    essential = (free_on == 0) & (total_on > 0)
    held = essential & _held_by_a_condition(context, names, c if size > 1 else None)
    elsewhere = ~(on & held[None, :]).any(axis=1)  # nodes that no such boundary has
    own = comm.allreduce(np.count_nonzero(on & elsewhere[:, None], axis=0), op=MPI.SUM)
    essential &= held | (own > 0)

    takers = on & essential[None, :]
    lone = ~takers.any(axis=1)
    takers[lone] = on[lone]  # fixed off every essential boundary: its named boundaries
    takers &= fixed[:, None]
    counts = np.maximum(takers.sum(axis=1), 1)
    sharing = []  # (boundary, compiled flow of the density there), where it shares nodes
    shared = takers & (counts > 1)[:, None]
    if density is not None:
        on_shared = comm.allreduce(np.count_nonzero(shared, axis=0), op=MPI.SUM)
        for index in map(int, np.flatnonzero(on_shared)):
            flow = _weighted(context, ufl.inner(density, test), names[index])
            sharing.append((index, context.form(flow)))
    aside = [  # through the sides of a rotation, whose ends do not cancel
        context.form(_weighted(context, ufl.inner(density, test), name))
        for name in (outer if density is not None else ())
        if name in turned
    ]

    one = fem.Function(space)
    one.x.array[c::size] = 1.0  # 1, or the unit vector of the component
    form = context.form(residual)
    parts = [boundary_part(context, residual, name) for name in names]
    prescribed = [None if p is None else context.form(ufl.action(p, one)) for p in parts]

    def evaluate() -> list[tuple[str, float]]:
        assembled = fem.assemble_vector(form)
        assembled.scatter_reverse(la.InsertMode.add)
        rows = assembled.array[: owned * size]
        if constraint is not None:
            rows = constraint.gather(0, rows, prescribed=True)
        reaction = -rows.reshape(owned, size)[:, c]
        direct = np.zeros((owned, len(names)))

        def flows(compiled: Any) -> Any:
            vector = fem.assemble_vector(compiled)
            vector.scatter_reverse(la.InsertMode.add)
            return vector.array[: owned * size].reshape(owned, size)[:, c]

        for compiled in aside:
            reaction = reaction - np.where(fixed, flows(compiled), 0.0)
        for index, compiled in sharing:
            direct[:, index] = np.where(shared[:, index], flows(compiled), 0.0)
        left = (reaction - direct.sum(axis=1)) / counts
        shares = np.where(takers, left[:, None] + direct, 0.0).sum(axis=0)
        shares = comm.allreduce(shares, op=MPI.SUM)
        values = []
        for index, (name, part) in enumerate(zip(names, prescribed, strict=True)):
            flow = float(shares[index])
            if part is not None:
                local = fem.assemble_scalar(part)
                flow += float(comm.allreduce(float(local), op=MPI.SUM))
            values.append((str(name), flow))
        return values

    return evaluate


def _held_by_a_condition(
    context: FenicsxContext, names: Sequence[Identifier], component: int | None
) -> Any:
    """Whether an essential condition of the physics is on each boundary, for this component.

    One that prescribes components has parameters that end in their axes (``displacement_x``).
    """
    import numpy as np

    setup = context.setup
    axes = context.model.geometry.space.coordinates
    held: set[Identifier] = set()
    for condition in setup.boundary_conditions:
        if not setup.interface.boundary_condition_type(condition.type).kind.is_essential:
            continue
        given = {
            a for a in axes if any(str(p).endswith(f"_{a}") for p in condition.parameters.names)
        }
        if component is None or not given or axes[component] in given:
            held.update(condition.boundaries)
    return np.array([name in held for name in names], dtype=bool)


def _weighted(context: FenicsxContext, integrand: Any, name: Identifier) -> Any:
    """Integral over a boundary, whose facets are tagged 1 so that every boundary has one kernel.

    The tag is part of the signature FFCx compiles by: with the model's own tags the same
    form would be compiled once per boundary.
    """
    import math

    import numpy as np
    import ufl
    from dolfinx import mesh as dmesh

    tag, data = context.exterior_subdomain(name)
    facets = data.find(tag)
    own = dmesh.meshtags(context.mesh, data.dim, facets, np.ones(len(facets), dtype=np.int32))
    ds = ufl.Measure("ds", domain=context.mesh, subdomain_data=own, metadata=context.quadrature)(1)
    return (2 * math.pi * context.radius if context.axisymmetric else 1) * integrand * ds


def component_of(space: Any, component: int | None) -> tuple[int, int]:
    """Return the block size of ``space`` and the component to use (0 for a scalar field).

    Raises
    ------
    SimulationError
        If a vector field gets no component or one out of range, or a scalar
        field gets one.
    """
    size = int(space.dofmap.index_map_bs)
    vector = space.value_shape != ()
    if component is None:
        if size != 1 or vector:
            msg = (
                "the consistent boundary flow of a vector field is reported by component; "
                "the formulation must give one"
            )
            raise SimulationError(msg)
        return size, 0
    if not vector or size == 1:
        msg = f"component {component} was given for a scalar field"
        raise SimulationError(msg)
    if not 0 <= component < size:
        msg = f"component {component} does not exist in a field of {size} components"
        raise SimulationError(msg)
    return size, component


def boundary_part(context: FenicsxContext, residual: Any, name: Identifier) -> Any:
    """Return the exterior-facet integrals of ``residual`` over the facets of a boundary.

    Integrals over the whole boundary (``ds`` without tags) are restricted to
    the boundary too. ``None`` when there is none. A load that is zero everywhere
    (``0*x``) is left out: UFL simplifies it to a zero without the test function, which
    :func:`ufl.action` cannot take. The subdomain id and data
    are the context's (:meth:`FenicsxContext.exterior_subdomain`), so a
    continuity group of a broken field (ADR 0020, J2) gets only its facets.

    Raises
    ------
    SimulationError
        For an integral over the facets "otherwise" untagged, which cannot be
        attributed.
    """
    import ufl
    from ufl.algorithms import extract_arguments

    tag, data = context.exterior_subdomain(name)
    integrals = []
    for integral in residual.integrals():
        if integral.integral_type() != "exterior_facet":
            continue
        where = integral.subdomain_id()
        ids = where if isinstance(where, tuple) else (where,)
        if "otherwise" in ids:
            msg = "a boundary integral over untagged facets cannot be attributed to a boundary"
            raise SimulationError(msg)
        if (tag in ids or "everywhere" in ids) and extract_arguments(integral.integrand()):
            integrals.append(integral.reconstruct(subdomain_id=tag, subdomain_data=data))
    return ufl.Form(integrals) if integrals else None


def interface_reactions(
    context: FenicsxContext, residual: Any, bcs: Sequence[Any], component: int | None = None
) -> list[tuple[str, str, str, float]]:
    """Consistent flow leaving each side of each interface, summed over the MPI processes.

    Parameters
    ----------
    context : FenicsxContext
        The context the forms were built with.
    residual : Any
        UFL form :math:`R(u_h; v)`, as for :func:`boundary_reactions`.
    bcs : sequence
        The Dirichlet conditions of the solve.
    component : int or None, optional
        For a vector field, the component whose flow is wanted; ``None`` for a
        scalar field.

    Returns
    -------
    list of (str, str, str, float)
        Interface name, the region the flow leaves, the region it enters and
        the flow (unit of the residual), first region first, in the order of
        the model's interfaces. Only interfaces with both regions among the
        context's (for a continuity group of a broken field, those inside it).
    """
    return prepare_interface_reactions(context, residual, bcs, component)()


def prepare_interface_reactions(
    context: FenicsxContext, residual: Any, bcs: Sequence[Any], component: int | None = None
) -> Callable[[], list[tuple[str, str, str, float]]]:
    """Return a function that evaluates :func:`interface_reactions` (same parameters).

    As :func:`prepare_boundary_reactions`: the forms are compiled once, here.
    """
    import ufl
    from dolfinx import fem, la
    from mpi4py import MPI

    [test] = residual.arguments()
    space = test.ufl_function_space()
    size, c = component_of(space, component)
    comm = context.mesh.comm
    cells = ufl.Form(
        [i for i in residual.integrals() if i.integral_type() in ("cell", "exterior_facet")]
    )
    import numpy as np

    regions = fem.functionspace(context.mesh, ("DG", 0))
    fixed = fem.Function(space)
    for bc in bcs:
        fixed.x.array[bc.dof_indices()[0]] = 1.0
    fixed.x.scatter_reverse(la.InsertMode.add)
    fixed.x.scatter_forward()
    is_fixed = fixed.x.array > 0
    owned = space.dofmap.index_map.size_local * size  # unrolled
    sides: list[tuple[str, str, str, Any]] = []
    inside = set(context.regions())
    for boundary in context.model.geometry.boundaries:
        if boundary.sides is None or str(boundary.name) not in context.meshed.interface_tags:
            continue
        if not set(boundary.sides) <= inside:  # another continuity group's, or a contact one
            continue
        phi = fem.Function(space)
        phi.x.array[context.boundary_dofs(space, [boundary.name]) * size + c] = 1.0
        phi.x.scatter_reverse(la.InsertMode.add)  # a ghost on the interface reaches its owner
        on = phi.x.array > 0
        free = comm.allreduce(int(np.count_nonzero(on[:owned] & ~is_fixed[:owned])), op=MPI.SUM)
        phi.x.array[:] = on if free == 0 else on & ~is_fixed
        phi.x.scatter_forward()
        first, second = boundary.sides
        for side, other in ((first, second), (second, first)):
            chi = fem.Function(regions)
            chi.x.array[context.cell_tags.find(context.region_tag(side))] = 1.0
            chi.x.scatter_forward()
            form = context.form(ufl.replace(cells, {test: chi * phi}))
            sides.append((str(boundary.name), str(side), str(other), form))

    def evaluate() -> list[tuple[str, str, str, float]]:
        return [
            (name, leaves, enters, -float(comm.allreduce(float(fem.assemble_scalar(f)), MPI.SUM)))
            for name, leaves, enters, f in sides
        ]

    return evaluate


class Reactions:
    """The consistent flows of one residual, prepared at the first use of each component.

    For the evaluation at every output instant of a step, whose residual is one UFL form
    with values that change.

    Parameters
    ----------
    context, residual, bcs
        As for :func:`boundary_reactions`.
    constraint
        As for :func:`prepare_boundary_reactions`.
    """

    def __init__(
        self,
        context: FenicsxContext,
        residual: Any,
        bcs: Sequence[Any],
        constraint: BlockElimination | None = None,
    ) -> None:
        self._given = (context, residual, bcs)
        self._constraint = constraint
        self._prepared: dict[int | None, tuple[Any, Any]] = {}

    def __call__(
        self, component: int | None = None, density: Any = None
    ) -> tuple[list[tuple[str, float]], list[tuple[str, str, str, float]]]:
        """Return the :func:`boundary_reactions` and :func:`interface_reactions` of now.

        ``density`` is read at the first call for each component.
        """
        if component not in self._prepared:
            self._prepared[component] = (
                prepare_boundary_reactions(*self._given, component, density, self._constraint),
                prepare_interface_reactions(*self._given, component),
            )
        boundaries, interfaces = self._prepared[component]
        return boundaries(), interfaces()
