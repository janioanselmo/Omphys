"""Values of a UFL expression at points of some cells, worked out with numpy.

``dolfinx.fem.Expression`` compiles each expression, which takes as long as a form (1 to 6 s,
again whenever a number in it changes). A check that reads a property once per solution does not
need that: :class:`PointValues` walks the expression, component by component as UFL's own
``evaluate`` does, with an array of all the points in the place of a number.

It knows what the expressions of a model file become (ADR 0015): numbers, constants, coordinates,
functions of a space without a map (Lagrange and its broken form) and their gradients, the
operations and the functions of the language. Anything else raises :class:`NotReadError`.

basix, dolfinx, numpy and ufl are imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from functools import cached_property, lru_cache
from typing import Any

__all__ = ["CHUNK", "NotReadError", "PointValues", "lattice", "nodes_of_facets", "span"]

CHUNK = 2000
"""Cells taken at once: the memory is that of the values of every operation on them."""


class NotReadError(Exception):
    """The expression has something that :class:`PointValues` does not know."""


def lattice(mesh: Any, degree: int) -> Any:
    """Return the reference nodes of a Lagrange element of a degree, 1 at least."""
    import basix

    family, variant = basix.ElementFamily.P, basix.LagrangeVariant.gll_warped
    return basix.create_element(family, mesh.basix_cell(), max(degree, 1), variant).points


def nodes_of_facets(mesh: Any, points: Any) -> Any:
    """Return, by facet of the reference cell and point, whether the point is on the facet."""
    import basix
    import numpy as np

    cell = mesh.basix_cell()
    corners = basix.geometry(cell)
    found = []
    for facet in basix.topology(cell)[-2]:
        start, *others = corners[facet]
        away = points - start
        if others:  # less its part in the plane of the facet
            plane = np.array(others) - start
            away = away - away @ np.linalg.pinv(plane) @ plane
        found.append(np.abs(away).max(axis=1) < 1e-9)
    return np.array(found)


class PointValues:
    """A scalar UFL expression, to be evaluated at the same points of each cell.

    Parameters
    ----------
    expression : Any
        The expression.
    mesh : Any
        The dolfinx mesh whose cells are asked for.
    points : array of shape (points, dimension)
        Reference coordinates.
    same_cells : callable, optional
        For a function on another mesh: given that mesh, the cell of it that is each cell of
        ``mesh`` (-1 where there is none), or ``None`` if the two are not related.

    Raises
    ------
    NotReadError
        If the expression has something that is not known here.
    """

    def __init__(
        self,
        expression: Any,
        mesh: Any,
        points: Any,
        same_cells: Callable[[Any], Any] | None = None,
    ) -> None:
        import ufl
        from ufl.algorithms import expand_derivatives
        from ufl.corealg.traversal import unique_pre_traversal

        self._mesh = mesh
        self._points = points
        self._expression = expand_derivatives(ufl.as_ufl(expression))
        self.functions: list[Any] = []
        """The functions it reads, whose ghost values must be up to date."""
        self._cells_of: dict[int, Any] = {}
        operations = _operations()
        for e in unique_pre_traversal(self._expression):
            kind = type(e)
            if isinstance(e, ufl.Coefficient):
                element = e.function_space.ufl_element()
                if len(e.ufl_shape) > 1 or not _without_map(element):
                    raise NotReadError(f"a function of {element}")
                if e.function_space.mesh is not mesh:
                    cells = None if same_cells is None else same_cells(e.function_space.mesh)
                    if cells is None:
                        raise NotReadError(f"{e}: a function on a mesh that is not related")
                    self._cells_of[id(e)] = cells
                self.functions.append(e)
            elif isinstance(e, ufl.classes.Grad):
                if not isinstance(e.ufl_operands[0], ufl.Coefficient):
                    raise NotReadError(f"a second derivative: {e}")
            elif kind not in operations and not isinstance(e, _known()):
                raise NotReadError(f"{kind.__name__}")

    def __call__(
        self, cells: Any, moved: tuple[Any, Any] | None = None
    ) -> Iterator[tuple[Any, Any]]:
        """Yield some of the cells and the values there, an array by cell and point.

        Parameters
        ----------
        cells : array of int
            Cells of the mesh.
        moved : tuple of function and array, optional
            One of :attr:`functions` and what to add to each of its components, as if it were
            that much higher everywhere: its gradient is the same.
        """
        import numpy as np

        for start in range(0, len(cells), CHUNK):
            some = cells[start : start + CHUNK]
            with np.errstate(all="ignore"):
                found = _Evaluation(self, some, moved).of(self._expression, (), {})
            yield some, np.broadcast_to(found, (len(some), len(self._points)))

    def position(self, cell: int, point: int) -> Any:
        """Return the coordinates of a point of a cell."""
        import numpy as np

        x = _Geometry(self._mesh, np.array([cell]), self._points[[point]]).x[0, 0]
        x[np.abs(x) < 1e-12 * np.abs(x).max()] = 0.0  # round-off of a sum that is zero
        return x


def span(function: Any) -> Any:
    """Return the range of each component of a Lagrange function, its nodal values; collective."""
    import numpy as np
    from mpi4py import MPI

    dofs = function.function_space.dofmap
    own = function.x.array[: dofs.index_map.size_local * dofs.index_map_bs]
    nodal = own.reshape(-1, dofs.index_map_bs)
    ends = np.full((2, dofs.index_map_bs), -np.inf)
    if len(nodal):
        ends[:] = -nodal.min(axis=0), nodal.max(axis=0)
    function.function_space.mesh.comm.Allreduce(MPI.IN_PLACE, ends, op=MPI.MAX)
    return ends.sum(axis=0)


class _Geometry:
    """Where the points of some cells are, and the derivatives of the reference coordinates."""

    def __init__(self, mesh: Any, cells: Any, points: Any) -> None:
        self._mesh = mesh
        self._corners = mesh.geometry.x[mesh.geometry.dofmaps[0][cells]]
        element = mesh.ufl_domain().ufl_coordinate_element().basix_element
        self._shapes = _tabulated(element, points, 1)

    @cached_property
    def x(self) -> Any:
        """Coordinates, by cell, point and axis."""
        import numpy as np

        return np.einsum("pn,cni->cpi", self._shapes[0], self._corners)

    @cached_property
    def inverse(self) -> Any:
        """Derivative of each reference coordinate along each axis."""
        import numpy as np

        corners = self._corners[:, :, : self._mesh.geometry.dim]
        return np.linalg.inv(np.einsum("jpn,cni->cpij", self._shapes[1:], corners))


class _Evaluation:
    """The values of an expression and its parts on one group of cells."""

    def __init__(self, whole: PointValues, cells: Any, moved: tuple[Any, Any] | None) -> None:
        self._whole = whole
        self._cells = cells
        self._moved = moved
        self._geometry = _Geometry(whole._mesh, cells, whole._points)
        self._done: dict[Any, Any] = {}

    def of(self, e: Any, component: tuple[int, ...], indices: Mapping[int, int]) -> Any:
        """Return a component of ``e``, with a value for each of its free indices."""
        key = id(e), component, tuple(indices[i] for i in e.ufl_free_indices)
        if key not in self._done:
            self._done[key] = self._value(e, component, indices)
        return self._done[key]

    def _value(self, e: Any, component: tuple[int, ...], indices: Mapping[int, int]) -> Any:
        import numpy as np
        from ufl import classes

        operands = e.ufl_operands
        operation = _operations().get(type(e))
        if operation is not None:
            if isinstance(e, classes.Sum):  # the only one that has components
                return sum(self.of(o, component, indices) for o in operands)
            return operation(*(self.of(o, (), indices) for o in operands))
        if isinstance(e, classes.Zero):
            return 0.0
        if isinstance(e, classes.ScalarValue):
            return float(e)
        if isinstance(e, classes.Identity):
            return float(component[0] == component[1])
        if isinstance(e, classes.SpatialCoordinate):
            return self._geometry.x[:, :, component[0]]
        if isinstance(e, classes.Constant):
            return float(np.asarray(e.value)[component])
        if isinstance(e, classes.Coefficient):
            return self._function(e, 0)[(..., *component[:1])] if component else self._scalar(e)
        if isinstance(e, classes.Grad):
            slopes = self._function(operands[0], 1)  # by cell, point, component, direction
            own, axis = (component[0] if len(component) > 1 else 0), component[-1]
            return np.einsum("cpj,cpj->cp", slopes[:, :, own], self._geometry.inverse[..., axis])
        if isinstance(e, classes.Indexed):
            at = tuple(
                int(i) if isinstance(i, classes.FixedIndex) else indices[i.count()]
                for i in operands[1]
            )
            return self.of(operands[0], at, indices)
        if isinstance(e, classes.ComponentTensor):
            named = {i.count(): c for i, c in zip(operands[1], component, strict=True)}
            return self.of(operands[0], (), {**indices, **named})
        if isinstance(e, classes.IndexSum):
            [index] = operands[1]
            return sum(
                self.of(operands[0], component, {**indices, index.count(): i})
                for i in range(e.dimension())
            )
        assert isinstance(e, classes.ListTensor)
        return self.of(operands[component[0]], component[1:], indices)

    def _scalar(self, function: Any) -> Any:
        return self._function(function, 0)[:, :, 0]

    def _function(self, function: Any, order: int) -> Any:
        """Return a function by cell, point and component, or its reference derivatives."""
        import numpy as np

        key = id(function), order
        if key not in self._done:
            space = function.function_space
            cells = self._whole._cells_of.get(id(function))
            cells = self._cells if cells is None else cells[self._cells]
            nodal = function.x.array.reshape(-1, space.dofmap.index_map_bs)
            nodal = nodal[space.dofmap.list[cells]]
            basis = _tabulated(space.ufl_element().basix_element, self._whole._points, order)
            self._done[key] = (
                np.einsum("pn,cnk->cpk", basis[0], nodal)
                if order == 0
                else np.einsum("jpn,cnk->cpkj", basis[1:], nodal)
            )
            if order == 0 and self._moved is not None and self._moved[0] is function:
                self._done[key] = self._done[key] + self._moved[1]
        return self._done[key]


def _tabulated(element: Any, points: Any, order: int) -> Any:
    """Shape functions of a scalar element, and their derivatives, by point and node."""
    return element.tabulate(order, points)[..., 0]


def _without_map(element: Any) -> bool:
    """Whether the functions of an element are their reference values, one for each node."""
    import basix

    one = getattr(element, "basix_element", None)  # a mixed element has none
    return one is not None and one.map_type == basix.MapType.identity and one.value_shape == []


@lru_cache(maxsize=1)
def _known() -> tuple[type, ...]:
    """Types that :meth:`_Evaluation._value` takes one by one."""
    from ufl import classes

    return (
        classes.Zero,
        classes.ScalarValue,
        classes.Identity,
        classes.SpatialCoordinate,
        classes.Constant,
        classes.Indexed,
        classes.MultiIndex,
        classes.ComponentTensor,
        classes.IndexSum,
        classes.ListTensor,
    )


@lru_cache(maxsize=1)
def _operations() -> dict[type, Callable[..., Any]]:
    """Operations on values, by the type of their UFL node."""
    import numpy as np
    from ufl import classes

    return {
        classes.Sum: np.add,
        classes.Product: np.multiply,
        classes.Division: np.divide,
        classes.Power: lambda a, b: np.power(np.asarray(a, dtype=float), b),
        classes.Abs: np.abs,
        classes.Conj: np.real,  # all the values are real
        classes.Real: np.real,
        classes.MinValue: np.minimum,
        classes.MaxValue: np.maximum,
        classes.Sqrt: np.sqrt,
        classes.Exp: np.exp,
        classes.Ln: np.log,
        classes.Sin: np.sin,
        classes.Cos: np.cos,
        classes.Tan: np.tan,
        classes.Tanh: np.tanh,
        classes.Cosh: np.cosh,
        classes.Sinh: np.sinh,
        classes.Atan2: np.arctan2,
        classes.Conditional: np.where,
        classes.LT: np.less,
        classes.LE: np.less_equal,
        classes.GT: np.greater,
        classes.GE: np.greater_equal,
        classes.EQ: np.equal,
        classes.NE: np.not_equal,
        classes.AndCondition: np.logical_and,
        classes.OrCondition: np.logical_or,
        classes.NotCondition: np.logical_not,
    }
