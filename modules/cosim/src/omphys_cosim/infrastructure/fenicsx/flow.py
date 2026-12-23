r"""The flow through some boundaries, by node and as a density, from a step's residual.

With the residual :math:`R(u; v)` of a conservation law integrated by parts
(:mod:`omphys.infrastructure.fenicsx.reaction`) and :math:`B_\Gamma` its integrals over the
interface :math:`\Gamma`, the outward flow through :math:`\Gamma` that belongs to the shape
function :math:`\varphi_i` is

.. math::

    r_i = -\left(R(u; \varphi_i) - B_\Gamma(u; \varphi_i)\right).

It is conservative: it is what the discrete equations of the nodes on the interface lack.
Its density is the function :math:`q_h` of the trace of the field's space with

.. math::

    \int_\Gamma q_h \varphi_i \, ds = r_i \quad \text{for every node } i \text{ of } \Gamma.

A participant on a matching mesh that takes :math:`q_h` as a prescribed flow therefore gets
exactly :math:`r_i` in its equations: two coupled halves solve, at convergence, the discrete
problem of the whole. The mass matrix of the interface is small and well conditioned;
conjugate gradients with its diagonal solve it.

A vector field has one flow per component (for a solid, the force on its surroundings), each
with the same mass matrix.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.shared import Identifier
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.fenicsx.reaction import boundary_part

TOLERANCE = 1e-14
"""Relative residual of the density's system."""

ITERATIONS = 500
"""Most conjugate gradient iterations of the density's system."""


class BoundaryFlow:
    """The outward flow of a physics through an interface.

    Parameters
    ----------
    context : FenicsxContext
        Context of the physics.
    residual : Any
        UFL residual of a step (see the module), whose data are those of the last solve.
    boundaries : sequence of Identifier
        The boundaries of the interface.
    dofs : Any
        Owned nodes of the field on them.
    mass : InterfaceMass
        Mass matrix of the interface.
    """

    def __init__(
        self,
        context: FenicsxContext,
        residual: Any,
        boundaries: Sequence[Identifier],
        dofs: Any,
        mass: InterfaceMass,
    ) -> None:
        """Compile the residual without its integrals over the interface."""
        self._dofs = dofs
        [test] = residual.arguments()
        space = test.ufl_function_space()
        self._components = space.dofmap.index_map_bs
        self._vector = space.value_shape != ()
        form = residual
        for name in boundaries:
            part = boundary_part(context, residual, name)
            if part is not None:
                form = form - part
        self._form = context.form(form)
        self._mass = mass

    def nodal(self) -> Any:
        """Flow through each node of the interface that this process owns (W for heat in 3D).

        One row per node, with a column per component for a vector field.
        """
        from dolfinx import fem, la

        assembled = fem.assemble_vector(self._form)
        assembled.scatter_reverse(la.InsertMode.add)
        rows = -assembled.array.reshape(-1, self._components)[self._dofs]
        return rows if self._vector else rows[:, 0]

    def density(self) -> Any:
        """Density of the flow at the same nodes (W/m^2 for heat)."""
        return self._mass.density(self.nodal())


class InterfaceMass:
    """The mass matrix of the trace of a scalar Lagrange space on an interface.

    Parameters
    ----------
    context : FenicsxContext
        Context of the physics.
    space : Any
        The space.
    boundaries : sequence of Identifier
        The boundaries of the interface.
    dofs : Any
        Owned degrees of freedom of the space on them.
    """

    def __init__(
        self, context: FenicsxContext, space: Any, boundaries: Sequence[Identifier], dofs: Any
    ) -> None:
        """Assemble the rows of this process."""
        import numpy as np
        import ufl
        from dolfinx import fem, la

        u, v = ufl.TrialFunction(space), ufl.TestFunction(space)
        # The plain measure, integrated exactly: not the quadrature the model may choose.
        ds = ufl.Measure("ds", domain=context.mesh, subdomain_data=context.facet_tags)
        tags = tuple(context.facet_tag(b) for b in boundaries)
        matrix = fem.assemble_matrix(context.form(u * v * ds(tags)))
        matrix.scatter_reverse()
        owned = space.dofmap.index_map.size_local
        rows = np.repeat(np.arange(len(matrix.indptr) - 1), np.diff(matrix.indptr))
        kept = (rows < owned) & (matrix.data != 0.0)
        self._rows, self._columns = rows[kept], matrix.indices[kept]
        self._data = matrix.data[kept]
        self._owned = owned
        self._dofs = dofs
        self._comm = context.mesh.comm
        # The matrix may know ghosts that the space does not: its own map of the columns.
        self._work = la.vector(matrix.index_map(1), 1, dtype=matrix.data.dtype)
        diagonal = np.zeros(owned)
        own = self._rows == self._columns
        diagonal[self._rows[own]] = self._data[own]
        self._diagonal = diagonal[dofs]

    def _times(self, x: Any) -> Any:
        import numpy as np

        self._work.array[:] = 0.0
        self._work.array[self._dofs] = x
        self._work.scatter_forward()
        product = self._data * self._work.array[self._columns]
        return np.bincount(self._rows, weights=product, minlength=self._owned)[self._dofs]

    def density(self, nodal: Any) -> Any:
        """Divide what belongs to each node by its share of the interface, by component."""
        import numpy as np

        if nodal.ndim == 1:
            return self.solve(nodal)
        columns = [self.solve(nodal[:, i].copy()) for i in range(nodal.shape[1])]
        return np.stack(columns, axis=1)

    def solve(self, b: Any) -> Any:
        """Solve ``M x = b`` for the values at the interface's owned nodes.

        Raises
        ------
        SimulationError
            If the iterations do not converge.
        """
        import numpy as np
        from mpi4py import MPI

        def dot(a: Any, c: Any) -> float:
            return float(self._comm.allreduce(float(np.dot(a, c)), op=MPI.SUM))

        x = np.zeros_like(b)
        r = b.copy()
        z = r / self._diagonal
        p = z.copy()
        rho = dot(r, z)
        target = rho * TOLERANCE**2
        for _ in range(ITERATIONS):
            if rho <= target:
                return x
            q = self._times(p)
            alpha = rho / dot(p, q)
            x += alpha * p
            r -= alpha * q
            z = r / self._diagonal
            before, rho = rho, dot(r, z)
            p = z + (rho / before) * p
        msg = (
            f"the density of the flow through the interface did not converge in "
            f"{ITERATIONS} iterations"
        )
        raise SimulationError(msg)
