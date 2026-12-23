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

**Quadrature.** UFL estimates the degree of an integrand by adding up its
factors, and counts every square root, quotient and hyperbolic tangent nested in
:math:`\tau`: 14 for :math:`\tau` alone with a quadratic velocity. But
:math:`\tau` is one smooth function of its data, so :meth:`StreamlineTest.tested`
gives each term the degree UFL estimates for it without :math:`\tau`, plus
``d + 2`` with ``d`` the largest degree of the data (what UFL counts for one
function of such an argument), or plus 0 where the data are constant on each
cell. Sources, tables and expressions in the residual keep their full degree.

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
    degree : int
        Quadrature degree ``tau`` counts for (see the module docstring).
    """

    tau: Any
    along: Any
    degree: int

    @property
    def expression(self) -> Any:
        """The perturbation ``tau u . grad v`` in UFL."""
        return self.tau * self.along

    def tested(self, context: FenicsxContext, residual: Any, regions: Iterable[Identifier]) -> Any:
        """Return ``residual tau u . grad v dx`` over some regions, with its own quadrature.

        UFL's own estimate stands when the model fixes the degree
        (``discretization.quadrature_degree``), when the cells are curved, and
        when the term reads the field of another physics: a coupled group builds the
        forms on P1 placeholders and then puts the fields, of any degree, in their
        place, so a degree fixed here could be too low.

        Parameters
        ----------
        context : FenicsxContext
            The physics' context.
        residual : Any
            UFL expression of a part of the strong residual.
        regions : iterable of Identifier
            Regions of the integral.
        """
        dx = context.dx(regions)
        form = residual * self.tau * self.along * dx
        if (
            context.quadrature
            or _geometric_degree(context) != 1
            or _reads_other_physics(context, form)
        ):
            return form
        return _with_quadrature(form, _estimated_degree(residual * self.along * dx) + self.degree)


def streamline_test(
    context: FenicsxContext,
    velocity: Any,
    diffusivity: Any,
    v: Any,
    *,
    factor: float,
    data: Iterable[Any],
) -> StreamlineTest:
    """Build the SUPG perturbation of a test function.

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
        The UFL expressions ``tau`` is made of, whose largest degree sets the
        quadrature degree it counts for: the velocity and the coefficients of the
        diffusivity.
    """
    import ufl

    h = ufl.CellDiameter(context.mesh) / _degree_of(v)
    speed = ufl.sqrt(ufl.dot(velocity, velocity))
    peclet = speed * h / (2 * diffusivity)
    small = h**2 / (12 * diffusivity) * (1 - peclet**2 / 15)
    large = h / (2 * speed) * (1 / ufl.tanh(peclet) - 1 / peclet)
    tau = factor * ufl.conditional(ufl.lt(peclet, SMALL_PECLET), small, large)
    degree = max(_estimated_degree(value) for value in data)
    return StreamlineTest(tau, ufl.dot(velocity, ufl.grad(v)), degree + 2 if degree else 0)


def _degree_of(v: Any) -> int:
    """Polynomial degree of the space of the test function ``v``."""
    return int(v.ufl_function_space().ufl_element().embedded_superdegree)


def _reads_other_physics(context: FenicsxContext, form: Any) -> bool:
    """Whether a form contains the field of another physics (``context.fields``)."""
    from ufl.algorithms import extract_coefficients

    others = {
        coefficient
        for field in context.fields.values()
        for coefficient in extract_coefficients(field)
    }
    return not others.isdisjoint(extract_coefficients(form))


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
