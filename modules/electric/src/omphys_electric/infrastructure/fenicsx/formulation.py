r"""Electric currents for FEniCSx, stationary and quasi-static.

Weak form, for :math:`V` in V and every test function :math:`v` vanishing
where the potential is fixed:

.. math::

    \int_\Omega \sigma \nabla V \cdot \nabla v \, dx
    = \int_\Omega Q_j v \, dx
    + \sum_{\text{current}} \int_{\Gamma} J_n v \, ds

with :math:`\sigma` the electrical conductivity (S/m), :math:`Q_j` a volumetric
current source (A/m³) and :math:`J_n` the inward normal current density
(A/m²). Boundaries without a condition are insulated. On ``2d_axisymmetric``
models the context's measures carry the weight :math:`2 \pi r`, which is all the
scalar operator needs in cylindrical coordinates :math:`(r, z)`.

A conductivity tabulated in the potential, :math:`\sigma(V)`, moves the
conduction term into the nonlinear residual,
:math:`\int_\Omega \sigma(V) \nabla V \cdot \nabla v \, dx`, and the backend uses
Newton's method. A conductivity tabulated in the field of another physics,
such as :math:`\sigma(T)` with the temperature of a heat transfer physics
(ADR 0018), stays in the bilinear form: it is linear in :math:`V`, and the
backend takes the temperature from ``FenicsxContext.fields``, frozen or
iterated with the heat physics.

The physics has no time derivative (``ELECTRIC_CURRENTS.quasi_static``): a
transient step solves it at each instant of its span with the data of that
instant, and this formulation has no mass (:meth:`ElectricFenicsxFormulation.mass`
returns ``None``).

After solving, the current out of the domain through each named boundary,
:math:`I = \int_\Gamma \mathbf{J} \cdot \mathbf{n} \, ds = \int_\Gamma -\sigma \nabla V
\cdot \mathbf{n} \, ds` (outward normal, so positive when current leaves), is
reported as ``current``: in A, or A per metre of depth on plane 2D models. It is the
consistent (residual-based) current that the backend derives from the weak form
(``BoundaryReaction``): the currents through all boundaries add up to the injected
current exactly. :meth:`ElectricFenicsxFormulation.gradient_current` gives the
current from the gradient, for comparison. dolfinx and ufl are imported inside the
methods.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.expressions import Expression, constant_value
from omphys.domain.materials import TabulatedModel
from omphys.domain.physics import PhysicsSetup
from omphys.domain.shared import Quantity
from omphys.infrastructure.fenicsx import (
    BoundaryIntegrand,
    BoundaryReaction,
    FenicsxContext,
    LinearForms,
    NonlinearTerms,
)

FIELD = "electric_potential"
CONDUCTIVITY = "electrical_conductivity"
CURRENT_UNITS = {"m^2": "A", "m": "A/m", "1": "A/m^2"}
"""Unit of the boundary current, by the unit of the boundary measure."""


class ElectricFenicsxFormulation:
    """Lagrange finite elements for electric currents.

    The potential's degree is the model's (``discretization.degree``, read
    through ``context.degree``; ADR 0017), unless the formulation is built
    with a fixed one.

    Parameters
    ----------
    degree : int or None, optional
        Fixed polynomial degree of the potential, which then ignores the
        model's (for scripts and tests that build forms by hand). ``None``
        (the default, and the published formulation) follows the model.
    """

    supports_axisymmetric = True
    """The forms hold on 2d_axisymmetric models (gradients only, weighted measures)."""

    def __init__(self, degree: int | None = None) -> None:
        """Store the fixed element degree, if any."""
        if degree is not None and degree < 1:
            msg = f"degree must be at least 1, got {degree}"
            raise ValueError(msg)
        self.degree = degree

    def element_degree(self, context: FenicsxContext) -> int:
        """Degree of the potential: the fixed one, or else the model's."""
        return self.degree if self.degree is not None else context.degree

    def stationary(self, context: FenicsxContext, setup: PhysicsSetup) -> LinearForms:
        """Build ``a(V, v) = L(v)`` and the fixed-potential conditions.

        A conductivity tabulated in the potential is left to :meth:`nonlinear`.

        Raises
        ------
        SimulationError
            For a physics on part of the domain or an unknown condition.
        """
        import ufl
        from dolfinx import default_scalar_type, fem

        context.check_whole_domain()
        space = fem.functionspace(context.mesh, ("Lagrange", self.element_degree(context)))
        u, v = ufl.TrialFunction(space), ufl.TestFunction(space)
        dx = context.dx()
        zero = fem.Constant(context.mesh, default_scalar_type(0.0))
        tables = context.material_tables(CONDUCTIVITY)
        if _on_potential(tables):
            a: Any = zero * u * v * dx  # conduction with sigma(V) is in :meth:`nonlinear`
        else:  # constant, or tabulated in another physics' field (sigma(T), ADR 0018)
            sigma = (
                context.material_expression(CONDUCTIVITY, {})
                if tables
                else context.material_field(CONDUCTIVITY)
            )
            a = sigma * ufl.inner(ufl.grad(u), ufl.grad(v)) * dx
        rhs: Any = zero * v * dx
        bcs = []
        for condition in setup.boundary_conditions:
            kind = str(condition.type)
            p = condition.parameters
            if kind == "electric_potential":
                value = p.value("electric_potential")
                bcs.append(context.dirichlet(space, condition.boundaries, value))
            elif kind == "ground":
                bcs.append(context.dirichlet(space, condition.boundaries, Quantity.of(0, "V")))
            elif kind == "normal_current_density":
                j_n = context.value(p.value("current_density"))
                rhs += j_n * v * context.ds(condition.boundaries)
            else:
                msg = (
                    f"physics {setup.label}: boundary condition {kind} is not supported by "
                    "the FEniCSx electric currents formulation"
                )
                raise SimulationError(msg)
        for source in setup.sources:
            q_j = context.value(source.parameters.value("current_source"))
            rhs += q_j * v * context.dx(source.regions)
        return LinearForms(FIELD, space, a, rhs, bcs)

    def mass(self, context: FenicsxContext, setup: PhysicsSetup, space: Any) -> None:
        """Return ``None``: the physics has no time derivative (quasi-static).

        The backend does not call it (``ELECTRIC_CURRENTS.quasi_static``); it is
        here to satisfy the formulation protocol.
        """
        return None

    def nonlinear(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> NonlinearTerms | None:
        """Build ``sigma(V) grad V . grad v dx`` for a conductivity tabulated in the potential.

        ``None`` when no conductivity is tabulated in the potential (the problem
        is linear in it).
        Newton starts from the mean of the constant potentials given in the
        conditions (ground counts as 0 V), or else from 0 V.
        """
        import ufl

        if not _on_potential(context.material_tables(CONDUCTIVITY)):
            return None
        v = ufl.TestFunction(u.function_space)
        sigma = context.material_expression(CONDUCTIVITY, {FIELD: u})
        form = sigma * ufl.inner(ufl.grad(u), ufl.grad(v)) * context.dx()
        return NonlinearTerms(form, _guess(setup))

    def boundary_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[BoundaryIntegrand | BoundaryReaction]:
        """Return the outward current through each boundary, ``current``.

        The consistent current, positive when current leaves the domain: the
        backend derives it from the residual of the weak form, whose boundary
        terms are outflows (``-J_n``), so its sign and unit are those of
        ``-sigma grad(V) . n`` integrated over the boundary.
        """
        return [BoundaryReaction("current", CURRENT_UNITS[context.boundary_measure_unit])]

    @staticmethod
    def gradient_current(
        context: FenicsxContext, u: Any, name: str = "current"
    ) -> BoundaryIntegrand:
        """Return the outward current from the gradient, ``-sigma grad(V) . n``, as an integrand.

        Not reported by default: it converges at the rate of the gradient
        (order p for Pp elements) and is not conservative. For comparisons.
        Uses sigma(V) when the conductivity is tabulated.
        """
        import ufl

        if context.material_tables(CONDUCTIVITY):
            sigma = context.material_expression(CONDUCTIVITY, {FIELD: u})
        else:
            sigma = context.material_field(CONDUCTIVITY)
        n = ufl.FacetNormal(context.mesh)
        density = -sigma * ufl.dot(ufl.grad(u), n)
        return BoundaryIntegrand(name, CURRENT_UNITS[context.boundary_measure_unit], density)


def _on_potential(tables: Iterable[TabulatedModel]) -> bool:
    """Whether a conductivity table is in the potential itself (then the problem is nonlinear)."""
    return any(str(table.variable) == FIELD for table in tables)


def _guess(setup: PhysicsSetup) -> float:
    """Newton's uniform starting value, in V (see :meth:`ElectricFenicsxFormulation.nonlinear`)."""
    potentials = []
    for condition in setup.boundary_conditions:
        kind = str(condition.type)
        if kind == "ground":
            potentials.append(0.0)
        elif kind == "electric_potential":
            value = condition.parameters.value("electric_potential")
            if isinstance(value, Quantity):
                potentials.append(value.si_value)
            elif isinstance(value, Expression) and (folded := constant_value(value)) is not None:
                potentials.append(folded)
    return sum(potentials) / len(potentials) if potentials else 0.0


ELECTRIC_FENICSX = ElectricFenicsxFormulation()
"""Formulation published in the ``omphys.fenicsx`` entry-point group; the model sets the degree."""
