r"""The field of a physics solved with a mixed element, seen as a field of its own (ADR 0037).

A formulation may solve its field together with auxiliary unknowns in one mixed
function space, e.g. the displacement and the pressure of an incompressible
solid (Taylor-Hood P2-P1): its :class:`~omphys.infrastructure.fenicsx.context.LinearForms`
then names the sub-space of the field (``primary``). The backend solves the
mixed problem as any other (one function, one matrix, the same Newton's
method) and uses a :class:`FieldView` wherever it reads "the field": what it
writes, samples, summarises and checks against material tables is the primary
part, collapsed onto its own space; the reactions are those of the primary
part's equations. The auxiliary unknowns are reported by the formulation, as
derived fields. For a space that is not mixed the view is the identity.

The consistent reactions (:mod:`omphys.infrastructure.fenicsx.reaction`) need
the residual tested with the shape functions of the field only. For a mixed
test function :math:`(\mathbf{v}, q)` the view replaces it by
:math:`(\hat{\mathbf{v}}, 0)`, :math:`\hat{\mathbf{v}}` a test function of the
collapsed space: the residual of the momentum equations alone (the constraint
rows tested with :math:`q` drop out). The Dirichlet conditions are mapped to
the degrees of freedom of the collapsed space. dolfinx is imported inside the
methods.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class _CollapsedCondition:
    """A Dirichlet condition's degrees of freedom in the collapsed space (``dof_indices``)."""

    dofs: Any

    def dof_indices(self) -> tuple[Any, int]:
        """Return the local degrees of freedom (unrolled) and their number, as dolfinx does."""
        return self.dofs, len(self.dofs)


class FieldView:
    """The primary field of a (possibly mixed) solution.

    Parameters
    ----------
    space : Any
        dolfinx function space of the solution (``LinearForms.space``).
    primary : int or None
        Sub-space of the field in a mixed space; ``None`` when ``space`` is the
        field's own space (the view is then the identity).
    name : str
        Name of the field (``LinearForms.field_name``), given to the functions
        the view returns.
    """

    def __init__(self, space: Any, primary: int | None, name: str) -> None:
        """Collapse the primary sub-space, if any, and keep its map into the mixed space."""
        import numpy as np

        self.mixed = primary is not None
        self.parent = space
        self.primary = primary
        self.name = name
        if primary is None:
            self.space = space
            self._map: Any = None
            self._shown: Any = None
            return
        from dolfinx import fem

        collapsed, dofs = space.sub(primary).collapse()
        self.space = collapsed
        self._map = np.asarray(dofs, dtype=np.int64).reshape(-1)
        self._shown = fem.Function(collapsed, name=name)

    def of(self, state: Any) -> Any:
        """Return the field of ``state``: itself, or its primary part (one reused function).

        The values are copied, ghosts included, so the result is ready to write
        or evaluate; it changes with the next call.
        """
        if not self.mixed:
            return state
        self._shown.x.array[:] = state.x.array[self._map]
        return self._shown

    def put(self, field: Any, state: Any) -> None:
        """Copy a function of the collapsed space into the primary part of ``state``."""
        if not self.mixed:
            state.x.array[:] = field.x.array
            return
        state.x.array[self._map] = field.x.array

    def owned(self, size: int) -> Any:
        """Return which of the ``size`` unknowns this process owns are the field's (booleans)."""
        import numpy as np

        primary = np.full(size, not self.mixed)
        if self.mixed:
            primary[self._map[self._map < size]] = True
        return primary

    def residual(self, residual: Any) -> Any:
        """Return the residual tested with the field's shape functions only (module docstring)."""
        if not self.mixed:
            return residual
        import ufl

        [test] = residual.arguments()
        v = ufl.TestFunction(self.space)
        parts = ufl.split(test)
        values: list[Any] = []
        for index, part in enumerate(parts):
            size = 1
            for extent in part.ufl_shape:
                size *= extent
            if index != self.primary:
                values.extend([0] * size)
            elif v.ufl_shape:
                values.extend(v[i] for i in range(size))
            else:
                values.append(v)
        return ufl.replace(residual, {test: ufl.as_vector(values)})

    def conditions(self, bcs: list[Any]) -> list[Any]:
        """Return the Dirichlet conditions on the primary part, by collapsed degrees of freedom."""
        if not self.mixed:
            return bcs
        import numpy as np

        index_map = self.parent.dofmap.index_map
        size = (index_map.size_local + index_map.num_ghosts) * self.parent.dofmap.index_map_bs
        inverse = np.full(size, -1, dtype=np.int64)
        inverse[self._map] = np.arange(self._map.size)
        mapped = []
        for bc in bcs:
            local = inverse[np.asarray(bc.dof_indices()[0], dtype=np.int64)]
            mapped.append(_CollapsedCondition(local[local >= 0].astype(np.int32)))
        return mapped
