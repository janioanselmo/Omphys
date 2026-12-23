r"""Streamline-upwind Petrov-Galerkin (SUPG) test function of a scalar transport equation.

A physics that transports a scalar with a velocity :math:`\mathbf{u}` and a
diffusivity :math:`\alpha` tests the strong residual of its equation with
:math:`\tau \, \mathbf{u} \cdot \nabla v` besides :math:`v` (Brooks and Hughes
1982; Donea and Huerta 2003, §2.3 and §5.4). The parameter is that of the 1D
optimal scheme, on the element size :math:`h_e = h / p` (cell diameter over the
degree of :math:`v`):

.. math::

    \tau = s \, \frac{h_e}{2 |\mathbf{u}|} \left( \coth \mathrm{Pe}
        - \frac{1}{\mathrm{Pe}} \right), \qquad
    \mathrm{Pe} = \frac{|\mathbf{u}| h_e}{2 \alpha}

which tends to :math:`s h_e^2 / (12 \alpha)` where diffusion dominates.

**Quadrature.** All the terms of the strong residual share one quadrature degree.
The method is consistent because the residual vanishes for the exact solution, so
its parts (transport, diffusion, storage, reactions, sources) must cancel at the
same points: with a degree each, a source and the transport it balances leave a
quadrature error that does not shrink with the residual, larger than the
discretisation error at high Péclet numbers.

UFL estimates the degree of an integrand by adding up its factors, and counts
every square root, quotient and hyperbolic tangent nested in :math:`\tau`: 14 for
:math:`\tau` alone with a quadratic velocity. But :math:`\tau` is one smooth
function of its data, so the common degree is the largest UFL estimates for the
parts without :math:`\tau`, plus ``d + 2`` with ``d`` the largest degree of the data
(what UFL counts for one function of such an argument), or plus 0 where the data
are constant on each cell. Sources, tables and expressions count their full degree.

The strong residual stays in the modules; ufl is imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from omphys.domain.shared import Identifier
from omphys.infrastructure.fenicsx.context import FenicsxContext

SMALL_PECLET = 1e-2
"""Cell Péclet number below which tau takes its series expansion (avoids 1/Pe - coth Pe)."""


@dataclass(frozen=True, slots=True)
class StreamlineTest:
    """The SUPG perturbation ``tau u . grad v`` of a test function ``v``.

    Parameters
    ----------
    tau : Any
        UFL expression of the stabilisation parameter, in s.
    along : Any
        UFL expression of ``u . grad v``.
    degree : int or None
        Quadrature degree of every term tested with it (see the module
        docstring); ``None`` leaves each to UFL's estimate.
    """

    tau: Any
    along: Any
    degree: int | None

    @property
    def expression(self) -> Any:
        """The perturbation ``tau u . grad v`` in UFL."""
        return self.tau * self.along

    def tested(self, context: FenicsxContext, residual: Any, regions: Iterable[Identifier]) -> Any:
        """Return ``residual tau u . grad v dx`` over some regions.

        Parameters
        ----------
        context : FenicsxContext
            The physics' context.
        residual : Any
            UFL expression of a part of the strong residual, one of those given to
            :func:`streamline_test`.
        regions : iterable of Identifier
            Regions of the integral.
        """
        form = residual * self.expression * context.dx(regions)
        return form if self.degree is None else _with_quadrature(form, self.degree)


def streamline_test(
    context: FenicsxContext,
    velocity: Any,
    diffusivity: Any,
    v: Any,
    *,
    factor: float,
    data: Iterable[Any],
    residual: Iterable[Any],
) -> StreamlineTest:
    """Build the SUPG perturbation of a test function.

    UFL's own estimate stands for every term when the model fixes the degree
    (``discretization.quadrature_degree``), when the cells are curved, and when
    ``tau`` or a part of the residual reads the field of another physics: a coupled
    group builds the forms on P1 placeholders and then puts the fields, of any
    degree, in their place, so a degree fixed here could be too low.

    Parameters
    ----------
    context : FenicsxContext
        The physics' context.
    velocity : Any
        UFL vector ``u``, in m/s.
    diffusivity : Any
        UFL scalar: the diffusivity along ``u``, in m^2/s.
    v : Any
        The test function.
    factor : float
        Factor ``s`` of the parameter (1: the optimal one of the 1D problem).
    data : iterable
        The UFL expressions ``tau`` is made of: the velocity and the coefficients
        of the diffusivity.
    residual : iterable
        Every part of the strong residual that will be tested with it, in terms of
        the unknown or of any function of its space.
    """
    import ufl

    h = ufl.CellDiameter(context.mesh) / _degree_of(v)
    speed = ufl.sqrt(ufl.dot(velocity, velocity))
    peclet = speed * h / (2 * diffusivity)
    small = h**2 / (12 * diffusivity) * (1 - peclet**2 / 15)
    large = h / (2 * speed) * (1 / ufl.tanh(peclet) - 1 / peclet)
    tau = factor * ufl.conditional(ufl.lt(peclet, SMALL_PECLET), small, large)
    along = ufl.dot(velocity, ufl.grad(v))
    parts = tuple(residual)
    if (
        context.quadrature
        or _geometric_degree(context) != 1
        or _reads_other_physics(context, (tau, *parts))
    ):
        return StreamlineTest(tau, along, None)
    smooth = max(_estimated_degree(value) for value in data)
    rest = max(_estimated_degree(part * along * context.dx()) for part in parts)
    return StreamlineTest(tau, along, rest + (smooth + 2 if smooth else 0))


def _degree_of(v: Any) -> int:
    """Polynomial degree of the space of the test function ``v``."""
    return int(v.ufl_function_space().ufl_element().embedded_superdegree)


def _reads_other_physics(context: FenicsxContext, expressions: Iterable[Any]) -> bool:
    """Whether any expression contains the field of another physics (``context.fields``)."""
    from ufl.algorithms import extract_coefficients

    others = {c for field in context.fields.values() for c in extract_coefficients(field)}
    return any(not others.isdisjoint(extract_coefficients(e)) for e in expressions)


def _estimated_degree(expression: Any) -> int:
    """UFL's estimate of the polynomial degree of an expression, or of a form's integrands."""
    from ufl.algorithms import expand_derivatives
    from ufl.algorithms.estimate_degrees import estimate_total_polynomial_degree
    from ufl.form import Form

    expanded = expand_derivatives(expression)
    if isinstance(expanded, Form) and not expanded.integrals():
        return 0  # a term that vanishes, e.g. a source of zero
    return int(estimate_total_polynomial_degree(expanded))


def _geometric_degree(context: FenicsxContext) -> int:
    """Polynomial degree of the cells' geometry (1: straight)."""
    return int(context.mesh.ufl_domain().ufl_coordinate_element().embedded_superdegree)


def _with_quadrature(form: Any, degree: int) -> Any:
    """Return the form with a fixed quadrature degree on each of its integrals."""
    from ufl.form import Form

    return Form(
        [
            integral.reconstruct(metadata={**integral.metadata(), "quadrature_degree": degree})
            for integral in form.integrals()
        ]
    )
