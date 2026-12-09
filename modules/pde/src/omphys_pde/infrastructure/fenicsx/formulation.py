r"""The coefficient-form PDE for FEniCSx, stationary, transient and quasi-static (ADR 0026).

Weak form, for every test function :math:`v` vanishing where the field is
fixed (the flux :math:`\Gamma = -c\nabla u - \alpha u + \gamma` is integrated
by parts, so the boundary terms are outflows, ADR 0013):

.. math::

    a(u, v) &= \int_\Omega (c \nabla u + \alpha u) \cdot \nabla v
              + (\beta \cdot \nabla u + a u) v \, dx
              + \sum_{\text{flux}} \int_\Gamma q u v \, ds \\
    L(v)    &= \int_\Omega \gamma \cdot \nabla v + f v \, dx
              + \sum_{\text{flux}} \int_\Gamma g v \, ds \\
    m(u, v) &= \int_\Omega d_a u v \, dx

On ``2d_axisymmetric`` models the context's measures carry :math:`2\pi r`, so
the same integrals are the weak form of the physical divergence in
:math:`(r, z)`.

**Split.** A term whose coefficient depends on the physics' own field goes to
:meth:`PdeFenicsxFormulation.nonlinear` (Newton, Jacobian by UFL); so does a
term of ``a`` whose coefficient depends on time (the backend assembles ``a``
once). Coefficients that read only fields of other physics stay in ``a`` and
``L`` (ADR 0018). ``mass`` (:math:`e_a`) is ignored by stationary steps and
refused by transient ones until Omphys has a second-order time scheme.

After solving, the consistent outward flow :math:`\int_\Gamma \Gamma \cdot
\mathbf{n} \, ds` through each boundary is reported as ``flow``, in
``source_unit`` * m³ (* m² per metre of depth on plane 2D models).
dolfinx and ufl are imported inside the methods.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.expressions import Dependence, Expression, constant_value
from omphys.domain.physics import ParameterValue, PhysicsSetup
from omphys.domain.shared import Identifier, Quantity
from omphys.infrastructure.fenicsx import (
    BoundaryIntegrand,
    BoundaryReaction,
    FenicsxContext,
    LinearForms,
    NonlinearTerms,
)
from omphys_pde.domain import CoefficientForm, Coefficients, CoefficientValue

BILINEAR = ("diffusion", "conservative_convection", "convection", "absorption")
"""Coefficients of terms that multiply the field (those of ``a``)."""


def _scalars(value: CoefficientValue) -> list[ParameterValue]:
    if isinstance(value, tuple):
        return [s for item in value for s in _scalars(item)]
    return [value]


@dataclass(slots=True)
class _Terms:
    """The terms of the residual, by where they go."""

    a: list[Any] = field(default_factory=list)
    L: list[Any] = field(default_factory=list)
    N: list[Any] = field(default_factory=list)


class PdeFenicsxFormulation:
    """Lagrange finite elements for a coefficient-form PDE.

    Parameters
    ----------
    degree : int or None, optional
        Fixed polynomial degree (for scripts and tests); ``None`` follows the
        model's ``discretization.degree``.
    """

    supports_axisymmetric = True
    """The forms hold on 2d_axisymmetric models (weighted measures)."""

    def __init__(self, degree: int | None = None) -> None:
        """Store the fixed element degree, if any."""
        if degree is not None and degree < 1:
            msg = f"degree must be at least 1, got {degree}"
            raise ValueError(msg)
        self.degree = degree

    def element_degree(self, context: FenicsxContext) -> int:
        """Degree of the field: the fixed one, or else the model's."""
        return self.degree if self.degree is not None else context.degree

    # ------------------------------------------------------------------ forms

    def stationary(self, context: FenicsxContext, setup: PhysicsSetup) -> LinearForms:
        """Build ``a(u, v) = L(v)`` and the Dirichlet conditions."""
        import ufl
        from dolfinx import default_scalar_type, fem

        form = _form(setup)
        space = context.function_space(("Lagrange", self.element_degree(context)))
        u, v = ufl.TrialFunction(space), ufl.TestFunction(space)
        terms = self._terms(context, setup, u, v, nonlinear=False)
        zero = fem.Constant(context.mesh, default_scalar_type(0.0))
        a: Any = zero * u * v * context.dx()
        for term in terms.a:
            a = a + term
        rhs: Any = zero * v * context.dx()
        for term in terms.L:
            rhs = rhs + term
        bcs = [
            context.dirichlet(space, bc.boundaries, bc.parameters.value(str(form.field)))
            for bc in setup.boundary_conditions
            if str(bc.type) == "dirichlet"
        ]
        return LinearForms(str(form.field), space, a, rhs, bcs)

    def mass(self, context: FenicsxContext, setup: PhysicsSetup, space: Any) -> Any:
        """Build ``m(u, v) = d_a u v dx`` over the regions where ``damping`` is given.

        Raises
        ------
        SimulationError
            With a ``mass`` coefficient (second-order time, not available yet).
        """
        import ufl
        from dolfinx import default_scalar_type, fem

        form = _form(setup)
        if form.given("mass"):
            msg = (
                f"physics {setup.label}: a transient step needs a second-order time scheme "
                "for mass (e_a), which Omphys does not have yet (ADR 0026); use damping (d_a) "
                "for a first-order equation"
            )
            raise SimulationError(msg)
        u, v = ufl.TrialFunction(space), ufl.TestFunction(space)
        zero = fem.Constant(context.mesh, default_scalar_type(0.0))
        m: Any = zero * u * v * context.dx()
        for regions, coefficients in _pieces(context, form):
            damping = coefficients.get("damping")
            if damping is not None:
                assert not isinstance(damping, tuple)
                m = m + context.value(damping) * u * v * context.dx(regions)
        return m

    def nonlinear(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> NonlinearTerms | None:
        """Terms whose coefficients depend on the field (or, in ``a``, on time)."""
        import ufl

        v = ufl.TestFunction(u.function_space)
        terms = self._terms(context, setup, u, v, nonlinear=True)
        if not terms.N:
            return None
        residual = terms.N[0]
        for term in terms.N[1:]:
            residual = residual + term
        return NonlinearTerms(residual, _guess(setup))

    def boundary_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[BoundaryIntegrand | BoundaryReaction]:
        """Return the consistent outward flow of the field through each boundary, ``flow``."""
        del u
        return [BoundaryReaction("flow", _form(setup).flow_unit(context.boundary_measure_unit))]

    # ------------------------------------------------------------------ helpers

    def _terms(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any, v: Any, *, nonlinear: bool
    ) -> _Terms:
        """Every term of the residual, sorted into ``a``, ``L`` and ``N``.

        With ``nonlinear`` only the ``N`` terms are built (on the function
        ``u``, with the field passed to the expressions), signed as residual
        terms; otherwise only ``a`` (on the trial function) and ``L``.
        """
        import ufl

        form = _form(setup)
        own = str(form.field)
        fields = {own: u} if nonlinear else None
        terms = _Terms()

        def value(item: ParameterValue) -> Any:
            return context.value(item, fields)

        def vector(items: CoefficientValue) -> Any:
            assert isinstance(items, tuple)
            return ufl.as_vector([value(item) for item in items])  # type: ignore[arg-type]

        def tensor(items: CoefficientValue) -> Any:
            if not isinstance(items, tuple):
                return value(items)
            if all(not isinstance(item, tuple) for item in items):
                return ufl.diag(vector(items))
            return ufl.as_matrix([[value(x) for x in row] for row in items])  # type: ignore[union-attr]

        def add(coefficient: CoefficientValue, bilinear: bool, build: Any) -> None:
            deps = [_depends(s, own) for s in _scalars(coefficient)]
            on_field = any("own" in d for d in deps)
            timed = any(Dependence.TIME in d for d in deps)
            goes_to_n = on_field or (bilinear and timed)
            if goes_to_n != nonlinear:
                return
            term = build()
            if nonlinear:
                terms.N.append(term if bilinear else -term)
            elif bilinear:
                terms.a.append(term)
            else:
                terms.L.append(term)

        grad_u, grad_v = ufl.grad(u), ufl.grad(v)
        for regions, coefficients in _pieces(context, form):
            dx = context.dx(regions)
            for name, coefficient in coefficients.entries:
                c = coefficient
                if name == "diffusion":
                    add(c, True, lambda c=c, dx=dx: ufl.inner(tensor(c) * grad_u, grad_v) * dx)
                elif name == "conservative_convection":
                    add(c, True, lambda c=c, dx=dx: u * ufl.dot(vector(c), grad_v) * dx)
                elif name == "convection":
                    add(c, True, lambda c=c, dx=dx: ufl.dot(vector(c), grad_u) * v * dx)
                elif name == "absorption":
                    add(c, True, lambda c=c, dx=dx: tensor(c) * u * v * dx)
                elif name == "conservative_source":
                    add(c, False, lambda c=c, dx=dx: ufl.dot(vector(c), grad_v) * dx)
                elif name == "source":
                    add(c, False, lambda c=c, dx=dx: tensor(c) * v * dx)
        for bc in setup.boundary_conditions:
            if str(bc.type) != "flux":
                continue
            ds = context.ds(bc.boundaries)
            p = bc.parameters
            if "flux" in p:
                g = p.value("flux")
                add(g, False, lambda g=g, ds=ds: value(g) * v * ds)
            if "absorption" in p:
                q = p.value("absorption")
                add(q, True, lambda q=q, ds=ds: value(q) * u * v * ds)
        return terms


def _form(setup: PhysicsSetup) -> CoefficientForm:
    if not isinstance(setup.specification, CoefficientForm):
        msg = f"physics {setup.label}: the pde formulation needs a coefficient-form equation"
        raise SimulationError(msg)
    return setup.specification


def _depends(value: ParameterValue, own: str) -> set[object]:
    """Return what a value depends on, with ``"own"`` when it reads the physics' own field."""
    if not isinstance(value, Expression):
        return set()
    found: set[object] = set(value.depends_on())
    if own in value.fields:
        found.add("own")
    return found


def _pieces(
    context: FenicsxContext, form: CoefficientForm
) -> list[tuple[tuple[Identifier, ...], Coefficients]]:
    """Regions and the coefficients that hold there: the ``by_region`` entries, then the rest.

    An empty region tuple stands for every region of the physics.
    """
    pieces = [(e.regions, form.coefficients.merged(e.coefficients)) for e in form.by_region]
    if not form.by_region:
        return [((), form.coefficients)]
    covered = {r for e in form.by_region for r in e.regions}
    rest = tuple(r for r in context.regions() if r not in covered)
    if rest:
        pieces.append((rest, form.coefficients))
    return pieces


def _guess(setup: PhysicsSetup) -> float:
    """Newton's uniform start: the mean of the constant Dirichlet values, else 0 (SI)."""
    form = _form(setup)
    found: list[float] = []
    for bc in setup.boundary_conditions:
        if str(bc.type) != "dirichlet":
            continue
        value = bc.parameters.value(str(form.field))
        if isinstance(value, Quantity):
            found.append(value.si_value)
        elif isinstance(value, Expression) and (folded := constant_value(value)) is not None:
            found.append(folded)
    return sum(found) / len(found) if found else 0.0


PDE_FENICSX = PdeFenicsxFormulation()
"""Formulation published in the ``omphys.fenicsx`` entry-point group; the model sets the degree."""
