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

**Sources of a coupling.** The heat of a current or of a reaction is part of the residual too,
but the physics that receives it does not know it: the backend gives each coupling term to
:meth:`StreamlineTest.with_source`, through the formulation (:class:`TakesStreamlineTest`).
Left out, the perturbation tests a residual that does not vanish for the exact solution, and
the method is of order 2 with any degree.

The strong residual stays in the modules; ufl is imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from omphys.application.ports.simulation import SimulationError
from omphys.domain.physics import PhysicsSetup
from omphys.domain.shared import Identifier
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.fenicsx.expressions import tanh

SMALL_PECLET = 1e-2
"""Cell Péclet number below which tau takes its series expansion (avoids 1/Pe - coth Pe)."""

AT_REST = 1e-60
"""Added to ``|u|^2``, in m^2/s^2. It changes no value of ``tau`` (a speed below 1e-22 m/s has a
Péclet number of zero), but the derivative of the root has one where a flow solved together with
the scalar is at rest: a monolithic group differentiates ``tau`` in the velocity."""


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
    extra : int, optional
        What ``degree`` has above UFL's estimate of the parts of the residual.
    """

    tau: Any
    along: Any
    degree: int | None
    extra: int = 0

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
        stand_ins, scaling = _stand_ins(context), _scaling_degree(context)
        integrals = []
        for integral in form.integrals():
            metadata = integral.metadata()
            if integral.integral_type() == "cell" and "quadrature_degree" not in metadata:
                own = _estimated_degree(Form([integral]), stand_ins) + scaling
                metadata = {**metadata, "quadrature_degree": max(own, self.degree)}
                integral = integral.reconstruct(metadata=metadata)
            integrals.append(integral)
        return Form(integrals)

    def with_source(
        self, context: FenicsxContext, form: Any, v: Any, regions: Iterable[Identifier]
    ) -> Any:
        """Return a coupling's term with the same source tested with the perturbation too.

        Its surface terms stay as they are: the residual that the perturbation tests is that
        of the inside of the cells.

        Parameters
        ----------
        context : FenicsxContext
            The physics' context.
        form : Any
            UFL form linear in ``v``, a part of the physics' residual.
        v : Any
            The test function, as in ``form``.
        regions : iterable of Identifier
            Regions of the perturbation.

        Raises
        ------
        SimulationError
            If a volume term has a derivative of ``v``: it is no source.
        """
        from ufl import replace
        from ufl.form import Form

        tags = {context.region_tag(region) for region in regions}
        stand_ins = _stand_ins(context)
        integrals = []
        for integral in form.integrals():
            if integral.integral_type() != "cell":
                integrals.append(integral)
                continue
            if _differentiates(integral.integrand(), v):
                msg = (
                    "a term with the gradient of the test function cannot be stabilised "
                    "(streamline_stabilization)"
                )
                raise SimulationError(msg)
            metadata = integral.metadata()
            if self.degree is not None and "quadrature_degree" not in metadata:
                whole = Form([integral])
                parts = (whole, replace(whole, {v: self.along}))
                own = max(_estimated_degree(part, stand_ins) for part in parts) + self.extra
                metadata = {**metadata, "quadrature_degree": max(own, self.degree)}
                integral = integral.reconstruct(metadata=metadata)
            integrals.append(integral)
            mine = integral.subdomain_id()
            if mine == "everywhere":  # a measure that is not the context's
                mine = tuple(sorted(tags))
                integral = integral.reconstruct(subdomain_data=context.cell_tags)
            shared = tuple(t for t in (mine if isinstance(mine, tuple) else (mine,)) if t in tags)
            if shared:
                tested = replace(integral.integrand(), {v: self.expression})
                integrals.append(integral.reconstruct(integrand=tested, subdomain_id=shared))
        return Form(integrals)


@runtime_checkable
class TakesStreamlineTest(Protocol):
    """A formulation whose residual a :class:`StreamlineTest` may test."""

    def with_coupling_source(
        self, context: FenicsxContext, setup: PhysicsSetup, form: Any, v: Any
    ) -> Any:
        """Return a coupling's term as :meth:`StreamlineTest.with_source` does.

        As it is if the physics has no advection, or no stabilisation of it.
        """
        ...


def _differentiates(integrand: Any, v: Any) -> bool:
    """Whether an integrand has a derivative of ``v``."""
    from ufl.algorithms import expand_derivatives, extract_arguments
    from ufl.classes import Derivative
    from ufl.corealg.traversal import unique_pre_traversal

    return any(
        isinstance(node, Derivative) and v in extract_arguments(node)
        for node in unique_pre_traversal(expand_derivatives(integrand))
    )


RATES_MAY_BE_FAR_OFF = (
    "where it is above 1 the decay rates may be far off, and modes may oscillate that should not; "
    "refine the mesh until the rates stop changing (ADR 0051)"
)
"""What a cell Péclet number above 1 means in an ``eigenvalue`` step, for a note."""


def largest_on_cells(
    context: FenicsxContext, number: Any, regions: Iterable[Identifier], *, mean: bool
) -> float:
    """Return the largest value of a scalar expression over the cells of some regions. Collective.

    Parameters
    ----------
    context : FenicsxContext
        The physics' context.
    number : Any
        UFL expression, for example a cell Péclet number.
    regions : iterable of Identifier
        The regions.
    mean : bool
        Whether to take the mean of each cell instead of the value at its middle: what is solved
        on another mesh (part of the regions, ADR 0025) can only be read by an integral.
    """
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    space = fem.functionspace(context.mesh, ("DG", 0))
    values = fem.Function(space)
    regions = tuple(regions)
    if mean:
        q = ufl.TestFunction(space)
        dx = context.dx(regions)
        total = fem.assemble_vector(context.form(number * q * dx)).array
        size = fem.assemble_vector(context.form(q * dx)).array
        values.x.array[:] = np.divide(total, size, out=np.zeros_like(total), where=size > 0)
    else:
        values.interpolate(fem.Expression(number, space.element.interpolation_points))
    owned = context.mesh.topology.index_map(context.mesh.topology.dim).size_local
    cells = np.concatenate([context.cell_tags.find(context.region_tag(r)) for r in regions])
    local = values.x.array[cells[cells < owned]]
    return float(context.mesh.comm.allreduce(float(local.max(initial=0.0)), op=MPI.MAX))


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
    speed = ufl.sqrt(ufl.dot(velocity, velocity) + AT_REST)
    peclet = speed * h / (2 * diffusivity)
    small = h**2 / (12 * diffusivity) * (1 - peclet**2 / 15)
    large = h / (2 * speed) * (1 / tanh(peclet) - 1 / peclet)
    tau = factor * ufl.conditional(ufl.lt(peclet, SMALL_PECLET), small, large)
    along = ufl.dot(velocity, ufl.grad(v))
    if context.quadrature:
        return StreamlineTest(tau, along, None)
    stand_ins = _stand_ins(context)
    dx = context.dx()
    smooth = max(_estimated_degree(value, stand_ins) for value in data)
    rest = max(
        _estimated_degree(part * test * dx, stand_ins) for part in residual for test in (v, along)
    )
    extra = (smooth + 2 if smooth else 0) + _scaling_degree(context)
    return StreamlineTest(tau, along, rest + extra, extra)


def _degree_of(v: Any) -> int:
    """Polynomial degree of the space of the test function ``v``."""
    return int(v.ufl_function_space().ufl_element().embedded_superdegree)


def _stand_ins(context: FenicsxContext) -> dict[Any, Any]:
    """Map the other physics' fields of too low a degree to coefficients of the model's.

    Those are the P1 placeholders of a coupled group; a function already solved
    has the degree of its own space and stays as it is.
    """
    import ufl
    from basix.ufl import element
    from ufl.algorithms import extract_coefficients

    degrees = {
        str(variable.name): setup.discretization.degree
        for setup in context.model.physics
        for variable in setup.interface.variables
    }
    stand_ins: dict[Any, Any] = {}
    for name, field in context.fields.items():
        degree = degrees.get(name, 0)
        for coefficient in extract_coefficients(field):
            space = coefficient.ufl_function_space()
            if space.ufl_element().embedded_superdegree >= degree:
                continue
            domain = space.ufl_domain()
            higher = element(
                "Lagrange", domain.ufl_cell().cellname, degree, shape=coefficient.ufl_shape
            )
            stand_ins[coefficient] = ufl.Coefficient(ufl.FunctionSpace(domain, higher))
    return stand_ins


def _estimated_degree(expression: Any, stand_ins: Mapping[Any, Any]) -> int:
    """UFL's estimate of the polynomial degree of an expression, or of a form's integrands."""
    import ufl
    from ufl.algorithms import expand_derivatives
    from ufl.algorithms.estimate_degrees import estimate_total_polynomial_degree
    from ufl.form import Form

    if stand_ins:
        expression = ufl.replace(expression, dict(stand_ins))
    expanded = expand_derivatives(expression)
    if isinstance(expanded, Form) and not expanded.integrals():
        return 0  # a term that vanishes, e.g. a source of zero
    return int(estimate_total_polynomial_degree(expanded))


def _scaling_degree(context: FenicsxContext) -> int:
    """Degree of the Jacobian determinant of the cells (0: straight simplices).

    UFL adds it to its own estimates, not to a degree given in the measure.
    """
    import ufl
    from ufl.algorithms.apply_geometry_lowering import apply_geometry_lowering

    determinant = ufl.JacobianDeterminant(context.mesh.ufl_domain())
    return _estimated_degree(apply_geometry_lowering(determinant), {})


def _with_quadrature(form: Any, degree: int) -> Any:
    """Return the form with a fixed quadrature degree on each of its integrals."""
    from ufl.form import Form

    return Form(
        [
            integral.reconstruct(metadata={**integral.metadata(), "quadrature_degree": degree})
            for integral in form.integrals()
        ]
    )
