"""Essential conditions whose value reads the field of another physics (ADR 0018).

A fixed value such as Sieverts' law, ``c = K_s(T) sqrt(p)``, follows a temperature the
model solves. :class:`FieldCondition` holds the function a ``dolfinx.fem.dirichletbc``
takes its values from and interpolates the expression into it again on each
:meth:`~FieldCondition.refresh`: the backend asks for one once the fields read are
final (a physics solved on its own) and before each solve of a member of a coupled
group (:mod:`~omphys.infrastructure.fenicsx.coupled`), so the condition holds at the
present iterate of the others. The value is exact at the nodes, as that of any other
essential condition.

A monolithic block does not take such a condition when the field read is one of its own
unknowns (the condition's row would need the derivative in the other field); the model
refuses it.

The fields read may live on another mesh of the family: the whole mesh, or the sub-mesh
of another physics (ADR 0025) or of a continuity group (ADR 0020). Each such function has
then a twin on the condition's mesh, filled cell by cell, which is exact. dolfinx and ufl
are imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.expressions import Expression
from omphys.infrastructure.fenicsx.expressions import UflScope, to_ufl

if TYPE_CHECKING:
    from omphys.infrastructure.fenicsx.context import FenicsxContext


class FieldCondition:
    """The prescribed values of an essential condition that reads other physics' fields.

    Parameters
    ----------
    context : FenicsxContext
        Context of the physics (its :attr:`~FenicsxContext.fields` are read at the first
        :meth:`refresh`, when they are the functions solved and no longer placeholders).
    space : Any
        dolfinx function space of the conditioned field.
    value : Expression
        The value, in SI units once evaluated.
    dofs : Any
        Degrees of freedom of the condition, on this process.

    Raises
    ------
    SimulationError
        If the value reads something other than a field of another physics.
    """

    def __init__(self, context: FenicsxContext, space: Any, value: Expression, dofs: Any) -> None:
        import numpy as np
        from dolfinx import fem

        others = {str(field.name) for field in context.setup.other_fields}
        if wrong := sorted(set(value.fields) - others):
            msg = (
                f"physics {context.setup.label}: the value of an essential condition reads "
                f"{', '.join(wrong)} ({value}); it may vary in space and time and read the "
                "fields of other physics"
            )
            raise SimulationError(msg)
        self.context = context
        self.value = value
        self.dofs = dofs
        self.prescribed: Any = fem.Function(space)
        """Function that holds the values; not a number until the first :meth:`refresh`."""
        self.prescribed.x.array[:] = np.nan
        self._compiled: Any = None
        self._twins: list[tuple[Any, Any, tuple[Any, Any] | None]] = []

    def refresh(self, *, start: bool = False) -> None:
        """Interpolate the value again, at the present fields and time. Collective.

        Parameters
        ----------
        start : bool, optional
            Whether the fields read may not have been solved yet, so that the value may be
            undefined (``exp(E/(R*T))`` at 0 K): it is then taken as zero there.

        Raises
        ------
        SimulationError
            If the value is not a finite number somewhere on the boundary (not with ``start``).
        """
        import numpy as np
        from mpi4py import MPI

        if self._compiled is None:
            self._compile()
        for source, twin, cells in self._twins:
            if cells is None:
                twin.value = source.value
                continue
            twin.interpolate(source, cells0=cells[0], cells1=cells[1])
            twin.x.scatter_forward()
        with np.errstate(all="ignore"):
            self.prescribed.interpolate(self._compiled)
        self.prescribed.x.scatter_forward()
        values = self.prescribed.x.array
        undefined = int(np.count_nonzero(~np.isfinite(values[self.dofs])))
        if start:
            values[~np.isfinite(values)] = 0.0
        elif self.prescribed.function_space.mesh.comm.allreduce(undefined, op=MPI.SUM):
            msg = (
                f"the value of an essential condition ({self.value}) is not a finite number on "
                "the whole boundary, with the present fields of the other physics"
            )
            raise SimulationError(msg)

    def _compile(self) -> None:
        """Compile the value on the condition's mesh, with a twin of what lives on another."""
        import ufl
        from dolfinx import fem
        from ufl.algorithms.analysis import extract_coefficients, extract_constants

        context, space = self.context, self.prescribed.function_space
        x = ufl.SpatialCoordinate(space.mesh)
        names = context.model.geometry.space.coordinates
        scope = UflScope({n: x[i] for i, n in enumerate(names)}, context.time, context.fields)
        expression = to_ufl(self.value, scope)
        twins: dict[Any, Any] = {}
        for constant in extract_constants(expression):
            if constant.ufl_domain() is not space.mesh.ufl_domain():
                twins[constant] = fem.Constant(space.mesh, constant.value.copy())
                self._twins.append((constant, twins[constant], None))
        for function in extract_coefficients(expression):
            source = function.function_space
            if source.mesh is space.mesh:
                continue
            cells = _cells_between(source.mesh, space.mesh, context.entity_maps)
            if cells is None:
                msg = (
                    f"physics {context.setup.label}: the value of an essential condition "
                    f"({self.value}) reads a field solved on another mesh, not related to "
                    "that of the physics"
                )
                raise SimulationError(msg)
            twins[function] = fem.Function(fem.functionspace(space.mesh, source.ufl_element()))
            self._twins.append((function, twins[function], cells))
        if twins:
            expression = ufl.replace(expression, twins)
        self._compiled = fem.Expression(expression, space.element.interpolation_points)


def _cells_between(source: Any, target: Any, entity_maps: Sequence[Any]) -> tuple[Any, Any] | None:
    """Pairs of the same cell in two meshes of a family, on this process (ghosts included).

    Follows the entity maps from ``target`` to ``source``, up to a parent mesh or down to a
    sub-mesh; ``None`` when no chain of maps joins them.
    """
    import numpy as np

    def key(mesh_or_topology: Any) -> Any:
        topology = getattr(mesh_or_topology, "topology", mesh_or_topology)
        return topology._cpp_object

    index_map = target.topology.index_map(target.topology.dim)
    own = np.arange(index_map.size_local + index_map.num_ghosts, dtype=np.int32)
    queue: list[tuple[Any, Any]] = [(key(target), own)]
    seen: list[Any] = []
    while queue:
        place, cells = queue.pop(0)
        if place is key(source):
            shared = cells >= 0
            return cells[shared], own[shared]
        seen.append(place)
        for entity_map in entity_maps:
            if entity_map.dim != target.topology.dim:
                continue
            above, below = key(entity_map.topology), key(entity_map.sub_topology)
            for start, end, inverse in ((below, above, False), (above, below, True)):
                if start is not place or any(end is s for s in seen):
                    continue
                reached = np.full(len(cells), -1, dtype=np.int32)
                known = cells >= 0
                reached[known] = entity_map.sub_topology_to_topology(cells[known], inverse)
                queue.append((end, reached))
    return None
