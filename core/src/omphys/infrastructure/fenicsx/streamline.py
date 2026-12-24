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

**Quadrature.** All the volume terms of the equation share one quadrature degree,
those tested with :math:`v` and those with :math:`\tau \, \mathbf{u} \cdot \nabla v`.
The method is consistent because the residual vanishes for the exact solution, so
its parts (transport, diffusion, storage, reactions, sources) must cancel at the
same points; and a stiff reaction tested with :math:`v` needs as many of them as in
the stabilisation. UFL by itself also gives one degree to the terms of a form.

UFL estimates the degree of an integrand by adding up its factors, and counts
every square root, quotient and hyperbolic tangent nested in :math:`\tau`: 14 for
:math:`\tau` alone with a quadratic velocity. But :math:`\tau` is one smooth
function of its data, so the common degree is the largest UFL estimates for the
parts times :math:`v` or :math:`\mathbf{u} \cdot \nabla v`, plus ``d + 2`` with ``d``
the largest degree of the data (what UFL counts for one function of such an
argument), or plus 0 where the data are constant on each cell. Sources, tables and
expressions count their full degree.
Curved cells add the degree of the Jacobian determinant, as UFL does. The field of
another physics counts with the degree its own ``discretization`` chooses: a coupled
group builds the forms on P1 placeholders and puts the fields in afterwards.

The strong residual stays in the modules; ufl is imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from omphys.domain.shared import Identifier
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.fenicsx.quadrature import (
    estimated_degree,
    quotient_margin,
    scaling_degree,
    stand_ins,
    with_quadrature,
)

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
        Quadrature degree of the physics' volume terms (see the module
        docstring); ``None`` where the model fixes it.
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
        return form if self.degree is None else with_quadrature(form, self.degree)

    def shared(self, context: FenicsxContext, form: Any) -> Any:
        """Give the shared degree to the volume terms of a form that have none yet.

        They are the terms tested with ``v``. One that UFL estimates higher (a
        source outside the regions of the advection) keeps UFL's degree.

        Parameters
        ----------
        context : FenicsxContext
            The physics' context.
        form : Any
            A UFL form of the physics, with the terms of :meth:`tested` or without.
        """
        from ufl.form import Form

        if self.degree is None:
            return form
        known, scaling = stand_ins(context), scaling_degree(context)
        integrals = []
        for integral in form.integrals():
            metadata = integral.metadata()
            if integral.integral_type() == "cell" and "quadrature_degree" not in metadata:
                own = estimated_degree(Form([integral]), known) + scaling
                metadata = {**metadata, "quadrature_degree": max(own, self.degree)}
                integral = integral.reconstruct(metadata=metadata)
            integrals.append(integral)
        return Form(integrals)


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

    It carries the quadrature degree the volume terms share (see the module
    docstring), unless the model fixes it (``discretization.quadrature_degree``).
    Give the finished forms to :meth:`StreamlineTest.shared`.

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

    h = context.cell_diameter / _degree_of(v)
    speed = ufl.sqrt(ufl.dot(velocity, velocity))
    peclet = speed * h / (2 * diffusivity)
    small = h**2 / (12 * diffusivity) * (1 - peclet**2 / 15)
    large = h / (2 * speed) * (1 / ufl.tanh(peclet) - 1 / peclet)
    tau = factor * ufl.conditional(ufl.lt(peclet, SMALL_PECLET), small, large)
    along = ufl.dot(velocity, ufl.grad(v))
    if context.quadrature:
        return StreamlineTest(tau, along, None)
    known = stand_ins(context)
    dx = context.dx()
    smooth = max(estimated_degree(value, known) for value in data)
    rest = max(
        estimated_degree(part * test * dx, known) + quotient_margin(part, v.ufl_function_space())
        for part in residual
        for test in (v, along)
    )
    degree = rest + (smooth + 2 if smooth else 0) + scaling_degree(context)
    return StreamlineTest(tau, along, degree)


def _degree_of(v: Any) -> int:
    """Polynomial degree of the space of the test function ``v``."""
    return int(v.ufl_function_space().ufl_element().embedded_superdegree)
