r"""Consistent (residual-based, "reaction") flow of a scalar field through each named boundary.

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
   fixed; it is split equally when :math:`i` lies on several (an edge or corner
   shared by two fixed boundaries). A fixed degree of freedom on no essential
   boundary (a condition not on named boundaries) gives its reaction to the
   named boundaries containing it, equally; one on no named boundary is left out.

The sum over the named boundaries is then the sum of every reaction plus every
prescribed boundary flow, which is :math:`-R_{cells}(u_h; 1)`: the source minus
the storage, exactly. The value at a shared degree of freedom is a convention;
the total is not.

In a transient step the residual is that of the last step of the θ scheme,
:math:`m(u^{n+1} - u^n, v)/\Delta t + \theta R(u^{n+1}; v) + (1 - \theta)
R(u^n; v)`: backward Euler gives the flow at the final instant with the
backward-difference storage term; Crank-Nicolson gives the mean flow over the
last step, a second-order value at its midpoint. Either way the energy balance
of the step closes exactly. dolfinx is imported inside the function.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.fenicsx.context import FenicsxContext


def boundary_reactions(
    context: FenicsxContext, residual: Any, bcs: Sequence[Any]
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

    Returns
    -------
    list of (str, float)
        Boundary name and outward flow, in the order of the model's boundaries.
        The unit is that of the residual (W for heat in 3D).

    Raises
    ------
    SimulationError
        If the field is not scalar.
    """
    import numpy as np
    import ufl
    from dolfinx import fem, la
    from mpi4py import MPI

    [test] = residual.arguments()
    space = test.ufl_function_space()
    if space.dofmap.index_map_bs != 1 or space.value_shape != ():
        msg = "the consistent boundary flow is implemented for scalar fields only"
        raise SimulationError(msg)
    comm = context.mesh.comm
    owned = space.dofmap.index_map.size_local
    names = [
        b for b in context.model.geometry.boundary_names if str(b) in context.meshed.boundary_tags
    ]

    def owned_indicator(dofs: Any) -> Any:
        """Owned degrees of freedom flagged by any process (ghosts reach their owner)."""
        flags = fem.Function(space)
        flags.x.array[dofs] = 1.0
        flags.x.scatter_reverse(la.InsertMode.add)
        return flags.x.array[:owned] > 0

    vector = fem.assemble_vector(fem.form(residual))
    vector.scatter_reverse(la.InsertMode.add)
    reaction = -vector.array[:owned]
    fixed = owned_indicator(
        np.concatenate([bc.dof_indices()[0] for bc in bcs]) if bcs else np.array([], np.int32)
    )
    on = np.zeros((owned, len(names)), dtype=bool)
    for index, name in enumerate(names):
        on[:, index] = owned_indicator(context.boundary_dofs(space, [name]))
    free_on = comm.allreduce(np.count_nonzero(on & ~fixed[:, None], axis=0), op=MPI.SUM)
    total_on = comm.allreduce(np.count_nonzero(on, axis=0), op=MPI.SUM)
    essential = (free_on == 0) & (total_on > 0)

    takers = on & essential[None, :]
    lone = ~takers.any(axis=1)
    takers[lone] = on[lone]  # fixed off every essential boundary: its named boundaries
    takers &= fixed[:, None]
    counts = np.maximum(takers.sum(axis=1), 1)
    shares = np.where(takers, (reaction / counts)[:, None], 0.0).sum(axis=0)
    shares = comm.allreduce(shares, op=MPI.SUM)

    one = fem.Function(space)
    one.x.array[:] = 1.0
    values = []
    for index, name in enumerate(names):
        flow = float(shares[index])
        part = _boundary_part(context, residual, context.boundary_tag(name))
        if part is not None:
            local = fem.assemble_scalar(fem.form(ufl.action(part, one)))
            flow += float(comm.allreduce(float(local), op=MPI.SUM))
        values.append((str(name), flow))
    return values


def _boundary_part(context: FenicsxContext, residual: Any, tag: int) -> Any:
    """Return the exterior-facet integrals of ``residual`` over the facets tagged ``tag``.

    Integrals over the whole boundary (``ds`` without tags) are restricted to
    the tag too. ``None`` when there is none.

    Raises
    ------
    SimulationError
        For an integral over the facets "otherwise" untagged, which cannot be
        attributed.
    """
    import ufl

    integrals = []
    for integral in residual.integrals():
        if integral.integral_type() != "exterior_facet":
            continue
        where = integral.subdomain_id()
        ids = where if isinstance(where, tuple) else (where,)
        if "otherwise" in ids:
            msg = "a boundary integral over untagged facets cannot be attributed to a boundary"
            raise SimulationError(msg)
        if tag in ids or "everywhere" in ids:
            integrals.append(
                integral.reconstruct(subdomain_id=tag, subdomain_data=context.facet_tags)
            )
    return ufl.Form(integrals) if integrals else None
