"""``affine_in``: which residuals are affine in a function, and the near misses (ADR 0018)."""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("dolfinx")

import ufl
from dolfinx import fem, mesh
from mpi4py import MPI
from ufl.algorithms import expand_derivatives

from omphys.infrastructure.fenicsx.affine import affine_in

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def parts() -> tuple[Any, Any, Any, Any]:
    """The unknown, another function, a constant and a test function on an interval."""
    domain = mesh.create_unit_interval(MPI.COMM_WORLD, 4)
    space = fem.functionspace(domain, ("Lagrange", 1))
    return fem.Function(space), fem.Function(space), fem.Constant(domain, 2.0), space


CASES = {
    "diffusion": (lambda u, w, c: c * u.dx(0) + w, True),
    "coefficient of another field": (lambda u, w, c: (1 + w**2) * u + abs(w) * u.dx(0), True),
    "quotient by another field": (lambda u, w, c: u / (1 + w**2), True),
    "upwinding of another field": (
        lambda u, w, c: ufl.conditional(ufl.gt(w, 0), u, -u),
        True,
    ),
    "without the unknown": (lambda u, w, c: w**3, True),
    "square": (lambda u, w, c: u * u, False),
    "coefficient of the unknown": (lambda u, w, c: (1 + c * u) * u.dx(0), False),
    "fourth power": (lambda u, w, c: u**4, False),
    "first power written as one": (lambda u, w, c: ufl.sqrt(u**2), False),
    "absolute value": (lambda u, w, c: abs(u), False),
    "quotient by the unknown": (lambda u, w, c: w / (1 + u), False),
    # The derivative of a step is zero: the Jacobian alone would not show the unknown.
    "step in the unknown": (lambda u, w, c: ufl.conditional(ufl.gt(u, 1), c, w), False),
    "table in the unknown": (
        lambda u, w, c: ufl.conditional(ufl.lt(u, 1), 1 + u, 2 * u),
        False,
    ),
}


@pytest.mark.parametrize("name", CASES)
def test_affine_in(name: str, parts: tuple[Any, Any, Any, Any]) -> None:
    u, w, c, space = parts
    build, expected = CASES[name]
    v = ufl.TestFunction(space)
    form = build(u, w, c) * v * ufl.dx + ufl.inner(ufl.grad(w), ufl.grad(v)) * ufl.dx
    assert affine_in(expand_derivatives(form), u) is expected
