"""The values that numpy works out are those of ``dolfinx.fem.Expression`` (ADR 0090)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from omphys.infrastructure.fenicsx.expressions import TableLike, _functions, interpolate_table
from omphys.infrastructure.fenicsx.pointwise import NotReadError, PointValues, lattice, span

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")

np = pytest.importorskip("numpy")
ufl = pytest.importorskip("ufl")
fem = pytest.importorskip("dolfinx.fem")
mesh = pytest.importorskip("dolfinx.mesh")
MPI = pytest.importorskip("mpi4py.MPI")


class _Table:
    points = tuple(type("Q", (), {"si_value": v})() for v in (0.2, 0.5, 0.9))
    values = tuple(type("Q", (), {"si_value": v})() for v in (1.0, -2.0, 3.0))


def _mesh(dimension: int) -> Any:
    """A mesh whose cells are all different; in 2D, with curved sides."""
    comm = MPI.COMM_WORLD
    if dimension == 1:
        made = mesh.create_interval(comm, 7, [0.0, 2.0])
    elif dimension == 2:
        import basix.ufl

        x = np.array([[0, 0], [1, 0], [0, 1], [0.6, 0.6], [0, 0.5], [0.5, -0.1]], dtype=float)
        x = np.vstack([x, [[1.1, 1.2], [0.6, 1.1], [1.2, 0.5]]])
        cells = np.array([[0, 1, 2, 3, 4, 5], [1, 2, 6, 7, 8, 3]])
        element = basix.ufl.element("P", "triangle", 2, shape=(2,))
        if comm.rank:
            x, cells = x[:0], cells[:0]
        return mesh.create_mesh(comm, cells, element, x)
    else:
        made = mesh.create_unit_cube(comm, 2, 2, 3)
    made.geometry.x[:, 0] += 0.1 * made.geometry.x[:, 0] ** 2 + 0.1 * made.geometry.x[:, 1]
    return made


def _expressions(domain: Any, u: Any, flux: Any, cells: Any) -> dict[str, Any]:
    x = ufl.SpatialCoordinate(domain)
    size = fem.Constant(domain, 1.7)
    table: TableLike = _Table()  # type: ignore[assignment]
    call = _functions()
    found = {
        "table": interpolate_table(table, u),
        "power": (1 + u**2) ** -1.5 / (2 + x[0]),
        "constant": size * u - 3,
        "gradient": ufl.grad(u)[domain.geometry.dim - 1] * size,
        "product rule": ufl.grad(u * u * x[0])[0],
        "vector": flux[0] + ufl.div(flux),
        "cells": cells * u,
        "both": ufl.conditional(ufl.And(ufl.gt(u, 0.3), ufl.Not(ufl.ge(u, 0.6))), 1.0, u),
        "either": ufl.conditional(ufl.Or(ufl.lt(u, 0.3), ufl.le(x[0], 0.5)), u, -1.0),
    }
    for name in ("min", "max", "atan2"):
        found[name] = call[name](u, x[0])
    for name in ("abs", "sqrt", "exp", "log", "sin", "cos", "tan", "tanh"):
        found[name] = call[name](u)
    for name in ("dot", "inner"):
        found[name] = call[name](2 * ufl.grad(u), flux)
    found["norm"] = call["norm"](ufl.grad(u) + flux)
    assert set(call) <= {*found, "grad"}  # every function of the language
    return found


@pytest.mark.parametrize("dimension", [1, 2, 3])
@pytest.mark.parametrize("degree", [1, 3])
def test_the_values_are_those_of_the_compiled_expression(dimension: int, degree: int) -> None:
    domain = _mesh(dimension)
    u = fem.Function(fem.functionspace(domain, ("P", degree)))
    u.interpolate(lambda x: 0.1 + 0.8 * np.sin(2 * x[0] + x[1]) ** 2)
    flux = fem.Function(fem.functionspace(domain, ("P", 2, (dimension,))))
    flux.interpolate(lambda x: np.array([np.cos(x[0] + k * x[1]) for k in range(dimension)]))
    parts = fem.Function(fem.functionspace(domain, ("DG", 0)))
    parts.x.array[:] = np.arange(len(parts.x.array)) % 3
    points = lattice(domain, 2)
    cells = np.arange(domain.topology.index_map(dimension).size_local, dtype=np.int32)[::-1]
    nothing = 0 * fem.Constant(domain, 0.0) * u
    for name, expression in _expressions(domain, u, flux, parts).items():
        compiled = fem.Expression(expression + nothing, points).eval(domain, cells)
        for some, values in PointValues(expression, domain, points)(cells):
            assert np.array_equal(some, cells)
            np.testing.assert_allclose(
                values, compiled.reshape(values.shape), rtol=1e-10, atol=1e-10, err_msg=name
            )


def test_a_field_moved_as_a_whole() -> None:
    domain = _mesh(2)
    flux = fem.Function(fem.functionspace(domain, ("P", 2, (2,))))
    flux.interpolate(lambda x: np.array([x[0], 3 * x[1]]))
    points = lattice(domain, 2)
    cells = np.arange(domain.topology.index_map(2).size_local, dtype=np.int32)
    values = PointValues(flux[1] ** 2 + ufl.div(flux), domain, points)
    up = flux, np.array([5.0, 0.5])
    plain = PointValues(flux[1], domain, points)(cells)
    for (_, before), (_, moved) in zip(plain, values(cells, up), strict=True):
        np.testing.assert_allclose(moved, (before + 0.5) ** 2 + 4, atol=1e-10)
    assert span(flux) == pytest.approx([1.2, 3.9])


def test_what_it_does_not_know_is_refused() -> None:
    domain = mesh.create_unit_square(MPI.COMM_WORLD, 2, 2)
    points = lattice(domain, 1)
    u = fem.Function(fem.functionspace(domain, ("P", 2)))
    edges = fem.Function(fem.functionspace(domain, ("N1curl", 1)))
    other = fem.Function(
        fem.functionspace(mesh.create_unit_square(MPI.COMM_WORLD, 1, 1), ("P", 1))
    )
    for expression in (ufl.div(ufl.grad(u)), edges[0], other + 1, ufl.CellVolume(domain) * u):
        with pytest.raises(NotReadError):
            PointValues(expression, domain, points)


@pytest.mark.parametrize(
    ("shape", "facets", "nodes"),
    [
        ("interval", 2, 1),
        ("triangle", 3, 3),
        ("quadrilateral", 4, 3),
        ("tetrahedron", 4, 6),
        ("hexahedron", 6, 9),
    ],
)
def test_the_nodes_of_each_facet_are_those_of_its_closure(
    shape: str, facets: int, nodes: int
) -> None:
    """At degree 2, against the numbering of the element itself."""
    import basix
    import numpy as np

    from omphys.infrastructure.fenicsx.pointwise import nodes_of_facets

    cell = getattr(basix.CellType, shape)
    mesh = SimpleNamespace(basix_cell=lambda: cell)
    on = nodes_of_facets(mesh, lattice(mesh, 2))
    assert on.shape[0] == facets and (on.sum(axis=1) == nodes).all()
    variant = basix.LagrangeVariant.gll_warped
    element = basix.create_element(basix.ElementFamily.P, cell, 2, variant)
    for facet, closure in enumerate(element.entity_closure_dofs[-2]):
        assert sorted(closure) == list(np.flatnonzero(on[facet]))
