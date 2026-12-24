r"""Volume measure on the nodes of an element: what a field exchanges with a stored value.

A state variable is kept at the nodes of its element (ADR 0042), while a form reads it at
quadrature points. If a field gives up :math:`(y^{n+1} - y^n) / \Delta t` there, what it
loses in a step and what the variable gains differ by the interpolation's error. The
difference is taken again in every step, also when nothing changes any more: a sink of
that error over :math:`\Delta t`, which refining the step makes larger.

With the integral taken at the nodes themselves,

.. math::

    \int f \, v \, dx \approx \sum_K \sum_i m_i^K f(x_i) \, v(x_i), \qquad
    m_i^K = \int_K \phi_i \, dx,

the form reads the very values that are stored, and the sum over the steps telescopes to
:math:`\int (y^N - y^0) \, dx`. The rule is exact for functions of the element (P1: the
vertex rule, a lumped mass matrix), and the weights are the integrals of the basis
functions :math:`\phi_i` with the measure of the model, :math:`2 \pi r \, dx` on axisymmetric
ones. It needs weights that are not negative, or a stiff rate would feed the field at some
nodes: P2 on tetrahedra has negative ones at the vertices, and gets no such measure.

basix, dolfinx and ufl are imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from omphys.domain.shared import Identifier
from omphys.infrastructure.fenicsx.context import FenicsxContext, WeightedMeasure

ROUND_OFF = 1e-12
"""Weights of the reference cell below this are zero (P2 vertices of a triangle)."""


def nodal_measure(
    context: FenicsxContext, space: Any, regions: Iterable[Identifier]
) -> Callable[[Iterable[Identifier]], WeightedMeasure] | None:
    """Return the measure on the nodes of a discontinuous Lagrange space, for some regions.

    A function that takes the regions of an integral, among those. ``None`` if a weight
    would be negative.

    Parameters
    ----------
    context : FenicsxContext
        The physics' context.
    space : Any
        dolfinx scalar discontinuous Lagrange space of the stored values.
    regions : iterable of Identifier
        Regions where the values are stored.
    """
    import basix
    import numpy as np
    import ufl
    from dolfinx import fem

    element = space.element.basix_element
    points, exact = basix.make_quadrature(element.cell_type, element.embedded_superdegree)
    weights = exact @ element.tabulate(0, points)[0, :, :, 0]
    if weights.min() < -ROUND_OFF:
        return None
    weights = np.where(weights < ROUND_OFF, 0.0, weights)
    rule = {
        "quadrature_rule": "custom",
        "quadrature_points": np.array(element.points),
        "quadrature_weights": weights,
    }
    dx = ufl.Measure("dx", domain=context.mesh, subdomain_data=context.cell_tags, metadata=rule)

    def over(chosen: Iterable[Identifier]) -> Any:
        return dx(tuple(context.region_tag(region) for region in chosen))

    where = tuple(regions)
    test = ufl.TestFunction(space)
    share = fem.Function(space)  # the model's measure over the rule's own, node by node
    held = fem.assemble_vector(context.form(test * context.dx(where))).array
    own = fem.assemble_vector(context.form(test * over(where))).array
    np.divide(held, own, out=share.x.array[:], where=own > 0.0)
    share.x.scatter_forward()
    return lambda chosen: WeightedMeasure(over(chosen), share)
