r"""The user-written PDE for FEniCSx, stationary, transient and quasi-static (ADR 0026).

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

**General form.** The flux :math:`\Gamma` and the source :math:`F` are
written directly; their terms :math:`-\int \Gamma \cdot \nabla v \, dx` and
:math:`-\int F v \, dx` of the residual go to ``L`` when they do not read the
field and to ``N`` otherwise (a flux always reads it). A ``storage``
:math:`S(u)` makes a transient step solve

.. math::

    \int_\Omega \frac{S(u^{n+1}) - S(u^n)}{\Delta t} v \, dx + \dots = 0

through the backend's ``storage`` protocol (ADR 0024), with ``damping`` folded
into it as :math:`d_a u + S(u)`; without ``storage``, ``damping`` gives the
mass form as in the coefficient form.

**Weak form.** The contributions are written in the usual weak-form sign
convention (they sum to zero), so the residual is their negative:

.. math::

    R(u; v) = -\sum \int_\Omega W(u, v) \, dx
              - \sum_{\text{weak\_contribution}} \int_\Gamma W_b(u, v) \, ds
              + \text{(flux conditions)}

with ``test(u)`` translated to the test function :math:`v`. A contribution
that reads the field goes to ``N`` (Newton's method; one iteration if it is
linear), one that does not to ``L``; the time terms are ``damping`` and
``storage`` as in the general form.

On ``2d_axisymmetric`` models the context's measures carry :math:`2\pi r`, so
the same integrals are the weak form of the physical divergence in
:math:`(r, z)`.

**Split.** A term whose coefficient depends on the physics' own field goes to
:meth:`PdeFenicsxFormulation.nonlinear` (Newton, Jacobian by UFL); so does a
term of ``a`` whose coefficient depends on time (the backend assembles ``a``
once), and so does one that reads a user state variable (ADR 0042), which
changes between steps. Coefficients that read only fields of other physics stay in ``a`` and
``L`` (ADR 0018), including those that read their gradients, ``diff(w, x)``
(ADR 0026, PR 7): a system is several ``pde`` physics solved as a coupled
group, segregated or monolithic. ``mass`` (:math:`e_a`) is ignored by stationary steps,
the mass form of eigenfrequency ones (ADR 0051) and refused by transient ones for now.

**Cell Péclet number.** With ``convection`` or ``conservative_convection``
that does not depend on a field (its own or another physics'),
:meth:`PdeFenicsxFormulation.stationary` measures
:math:`Pe_h = |\mathbf{v}| h / (2 c_v)` on every cell, with
:math:`\mathbf{v} = \alpha + \beta`, :math:`h` the cell diameter and
:math:`c_v = \mathbf{v} \cdot c \mathbf{v} / |\mathbf{v}|^2` the diffusion
along the flow, and leaves a note above 1: the plain Galerkin method
oscillates there and no stabilisation is offered yet (ADR 0026).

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
from omphys.domain.study import Eigenvalue
from omphys.infrastructure.fenicsx import (
    RATES_MAY_BE_FAR_OFF,
    BoundaryIntegrand,
    BoundaryReaction,
    FenicsxContext,
    LinearForms,
    NonlinearTerms,
    largest_on_cells,
)
from omphys.infrastructure.fenicsx.user_state import reaction_measure
from omphys_pde.domain import (
    CoefficientForm,
    Coefficients,
    CoefficientValue,
    destination,
    weak_destination,
)
from omphys_pde.domain.coefficient_form import symmetry_rule

BILINEAR = ("diffusion", "conservative_convection", "convection", "absorption")
"""Coefficients of terms that multiply the field (those of ``a``)."""

REACTION = ("absorption", "source")
"""Coefficients of terms without a derivative: those an exchange is written with."""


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
        for finding in symmetry_rule(setup, context.step):  # the validation says it too
            path = ("physics", str(setup.label), *finding.path)
            raise SimulationError(f"physics {setup.label}: {finding.message}", path)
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
        peclet = cell_peclet(context, setup)
        if peclet is not None and peclet > 1:
            consequence = (
                RATES_MAY_BE_FAR_OFF
                if isinstance(context.step, Eigenvalue)
                else "convection dominates diffusion on the cells and the solution may oscillate "
                "(no stabilisation yet, ADR 0026); refine the mesh where the flow is fastest"
            )
            context.notes.append(
                f"physics {setup.label}: largest cell Péclet number {peclet:.3g} > 1: "
                f"{consequence}"
            )
        return LinearForms(str(form.field), space, a, rhs, bcs)

    def mass(self, context: FenicsxContext, setup: PhysicsSetup, space: Any) -> Any:
        """Build ``m(u, v) = e_a u v dx`` of a second-order equation, else ``d_a u v dx``.

        Raises
        ------
        SimulationError
            With ``mass`` and ``storage`` (ADR 0051).
        """
        form = _form(setup)
        if form.inertial and form.given("storage"):
            msg = (
                f"physics {setup.label}: mass (e_a) together with storage (S) is not solved yet "
                "(ADR 0051)"
            )
            raise SimulationError(msg)
        return self._density(context, form, "mass" if form.inertial else "damping", space)

    def viscous_damping(
        self, context: FenicsxContext, setup: PhysicsSetup, space: Any
    ) -> Any | None:
        """Build ``c(u, v) = d_a u v dx`` next to ``mass`` (ADR 0028); ``None`` without either."""
        form = _form(setup)
        if not form.inertial or not form.given("damping"):
            return None
        return self._density(context, form, "damping", space)

    def conserves_energy(self, setup: PhysicsSetup) -> bool:
        """Whether the spatial operator comes from an energy (a symmetric one)."""
        return _form(setup).symmetric

    def _density(
        self, context: FenicsxContext, form: CoefficientForm, name: str, space: Any
    ) -> Any:
        """Build ``d u v dx`` of a coefficient that varies in space only."""
        import ufl
        from dolfinx import default_scalar_type, fem

        u, v = ufl.TrialFunction(space), ufl.TestFunction(space)
        zero = fem.Constant(context.mesh, default_scalar_type(0.0))
        m: Any = zero * u * v * context.dx()
        for regions, coefficients in _pieces(context, form):
            density = coefficients.get(name)
            if density is not None:
                assert not isinstance(density, tuple)
                m = m + context.value(density) * u * v * context.dx(regions)
        return m

    def storage(self, context: FenicsxContext, setup: PhysicsSetup, u: Any) -> Any | None:
        r"""Build :math:`S(u; v) = \int (d_a u + S(u)) v \, dx` when ``storage`` is given.

        ``None`` otherwise, so the backend uses :meth:`mass`. The backend
        takes :math:`(S(u^{n+1}; v) - S(u^n; v)) / \Delta t` and solves each
        step with Newton's method (ADR 0024).

        Raises
        ------
        SimulationError
            With a ``mass`` coefficient (ADR 0051).
        """
        import ufl
        from dolfinx import default_scalar_type, fem

        form = _form(setup)
        if not form.given("storage"):
            return None
        self.mass(context, setup, u.function_space)  # refuses mass (e_a) next to it
        fields = {str(form.field): u}
        v = ufl.TestFunction(u.function_space)
        zero = fem.Constant(context.mesh, default_scalar_type(0.0))
        stored: Any = zero * v * context.dx()
        for regions, coefficients in _pieces(context, form):
            dx = context.dx(regions)
            damping = coefficients.get("damping")
            if damping is not None:
                assert not isinstance(damping, tuple)
                stored = stored + context.value(damping) * u * v * dx
            amount = coefficients.get("storage")
            if amount is not None:
                assert not isinstance(amount, tuple)
                stored = stored + context.value(amount, fields) * v * dx
        return stored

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

    def manufactured(
        self, context: FenicsxContext, setup: PhysicsSetup, exact: Any, v: Any
    ) -> Any:
        r"""Return :math:`M(v)`, the residual at a manufactured solution, from the strong form.

        In the general form :math:`\Gamma_m = \Gamma(u_m)` and the strong
        operator is :math:`\nabla \cdot \Gamma_m - F(u_m)`; otherwise

        .. math::

            M(v) = \int_\Omega (\nabla \cdot \Gamma_m + \beta \cdot \nabla u_m
                   + a u_m - f) v \, dx
                   - \int_{\partial\Omega} \Gamma_m \cdot \mathbf{n} \, v \, ds
                   + \sum_{\text{flux}} \int_\Gamma (q u_m - g) v \, ds

        with :math:`\Gamma_m = -c \nabla u_m - \alpha u_m + \gamma` and every
        coefficient evaluated at :math:`u_m` (cylindrical divergence on
        axisymmetric models). ``omphys verify`` solves :math:`F(u; v) = M(v)`
        (ADR 0026, item 5).

        Raises
        ------
        SimulationError
            With ``by_region`` entries: the coefficients jump between regions,
            and the strong form holds only inside each one.
        """
        import math

        import ufl

        form = _form(setup)
        if form.by_region:
            msg = (
                f"physics {setup.label}: omphys verify needs smooth coefficients; by_region "
                "makes them jump between regions (ADR 0026)"
            )
            raise SimulationError(msg)
        if form.form == "weak":
            return self._weak_residual(context, setup, exact, v)
        fields = {str(form.field): exact}
        coefficients = form.coefficients
        dim = context.mesh.geometry.dim

        def value(item: ParameterValue) -> Any:
            return context.value(item, fields)

        def vector(name: str) -> Any:
            items = coefficients.get(name)
            if items is None:
                return ufl.as_vector([0.0] * dim)
            assert isinstance(items, tuple)
            return ufl.as_vector([value(item) for item in items])  # type: ignore[arg-type]

        def scalar(name: str) -> Any:
            item = coefficients.get(name)
            if item is None:
                return 0.0
            assert not isinstance(item, tuple)
            return value(item)

        def tensor() -> Any:
            items = coefficients.get("diffusion")
            if items is None:
                return 0.0
            if not isinstance(items, tuple):
                return value(items)
            if all(not isinstance(item, tuple) for item in items):
                return ufl.diag(vector("diffusion"))
            return ufl.as_matrix([[value(x) for x in row] for row in items])  # type: ignore[union-attr]

        grad = ufl.grad(exact)
        if form.form == "general":
            flux = vector("flux")
        else:
            flux = -tensor() * grad - vector("conservative_convection") * exact
            flux = flux + vector("conservative_source")
        divergence = ufl.div(flux)
        if context.axisymmetric:
            divergence = divergence + flux[0] / context.radius
        strong = divergence - scalar("source")
        if form.form != "general":
            strong = strong + ufl.dot(vector("convection"), grad) + scalar("absorption") * exact
        weight = 2 * math.pi * context.radius if context.axisymmetric else 1.0
        boundary = ufl.Measure("ds", domain=context.mesh)
        n = ufl.FacetNormal(context.mesh)
        result = strong * v * context.dx() - ufl.dot(flux, n) * v * weight * boundary
        for bc in setup.boundary_conditions:
            if str(bc.type) != "flux":
                continue
            ds = context.ds(bc.boundaries)
            p = bc.parameters
            if "absorption" in p:
                result = result + value(p.value("absorption")) * exact * v * ds
            if "flux" in p:
                result = result - value(p.value("flux")) * v * ds
        return result

    # ------------------------------------------------------------------ helpers

    def _weak_residual(
        self, context: FenicsxContext, setup: PhysicsSetup, exact: Any, v: Any
    ) -> Any:
        r"""Residual of the weak form at ``exact``: the residual MMS of ADR 0026 (V2).

        :math:`M(v) = R(u_m; v)`, every contribution and flux condition
        evaluated at :math:`u_m`, so :math:`u_m` solves :math:`R(u; v) = M(v)`
        exactly. It checks convergence, not the translation of the form (a
        wrong form is wrong on both sides).
        """
        form = _form(setup)
        own = str(form.field)
        fields, tests = {own: exact}, {own: v}
        result: Any = 0
        for contribution in form.weak:
            result = result - context.value(contribution, fields, tests) * context.dx()
        for bc in setup.boundary_conditions:
            ds = context.ds(bc.boundaries)
            p = bc.parameters
            if str(bc.type) == "weak_contribution":
                result = result - context.value(p.value("contribution"), fields, tests) * ds
            elif str(bc.type) == "flux":
                if "absorption" in p:
                    result = result + context.value(p.value("absorption"), fields) * exact * v * ds
                if "flux" in p:
                    result = result - context.value(p.value("flux"), fields) * v * ds
        return result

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
            goes_to_n = destination(coefficient, own, bilinear=bilinear) == "N" or (
                bilinear and _reads_state(context, coefficient)
            )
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
            reaction = [coefficients.get(name) for name in REACTION]
            for name, coefficient in coefficients.entries:
                c = coefficient
                if name in REACTION:  # an exchange with a state variable: ADR 0061, item 6
                    on_field = name == "absorption"
                    dx_r = reaction_measure(context, c, reaction, regions, on_field=on_field)
                if name == "diffusion":
                    add(c, True, lambda c=c, dx=dx: ufl.inner(tensor(c) * grad_u, grad_v) * dx)
                elif name == "conservative_convection":
                    add(c, True, lambda c=c, dx=dx: u * ufl.dot(vector(c), grad_v) * dx)
                elif name == "convection":
                    add(c, True, lambda c=c, dx=dx: ufl.dot(vector(c), grad_u) * v * dx)
                elif name == "absorption":
                    add(c, True, lambda c=c, dx=dx_r: tensor(c) * u * v * dx)
                elif name in ("conservative_source", "flux"):  # +gamma, or the whole Gamma
                    add(c, False, lambda c=c, dx=dx: ufl.dot(vector(c), grad_v) * dx)
                elif name == "source":
                    add(c, False, lambda c=c, dx=dx_r: tensor(c) * v * dx)
        tests = {own: v}

        def weak(contribution: ParameterValue, measure: Any) -> None:
            """Add a weak contribution W (contributions sum to zero): the residual takes -W."""
            goes_to_n = weak_destination(contribution, own) == "N"
            if goes_to_n != nonlinear:
                return
            term = context.value(contribution, fields, tests) * measure
            if nonlinear:
                terms.N.append(-term)
            else:
                terms.L.append(term)

        for contribution in form.weak:
            weak(
                contribution,
                reaction_measure(context, contribution, contribution, pointwise=False),
            )
        for bc in setup.boundary_conditions:
            if str(bc.type) == "weak_contribution":
                weak(bc.parameters.value("contribution"), context.ds(bc.boundaries))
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


def cell_peclet(context: FenicsxContext, setup: PhysicsSetup) -> float | None:
    """Largest cell Péclet number of the convection terms, or ``None`` if there is none.

    ``None`` too when a convection or diffusion coefficient depends on the
    physics' own field (the number would change with the solution) or on the
    field of another physics (in a coupled group the forms are built before
    that field is solved, ADR 0018, so its values are not known here), save in an
    eigenvalue step, which has those of the steps before it.
    """
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    form = _form(setup)
    own = str(form.field)
    space = fem.functionspace(context.mesh, ("DG", 0))
    owned = context.mesh.topology.index_map(context.mesh.topology.dim).size_local
    h = context.cell_diameter
    dim = context.mesh.geometry.dim
    largest = -1.0
    for regions, coefficients in _pieces(context, form):
        flows = [
            f
            for n in ("convection", "conservative_convection")
            if (f := coefficients.get(n)) is not None
        ]
        diffusion = coefficients.get("diffusion")
        if not flows or diffusion is None:
            continue
        scalars = [s for item in (*flows, diffusion) for s in _scalars(item)]
        read = {n for s in scalars if isinstance(s, Expression) for n in s.fields}
        others = any(Dependence.FIELD in _depends(s, own) for s in scalars)
        if others and not (isinstance(context.step, Eigenvalue) and read <= set(context.fields)):
            return None
        velocity: Any = ufl.as_vector([0.0] * dim)
        for flow in flows:
            assert isinstance(flow, tuple)
            velocity = velocity + ufl.as_vector([context.value(s) for s in flow])  # type: ignore[arg-type]
        if isinstance(diffusion, tuple):
            if all(not isinstance(item, tuple) for item in diffusion):
                matrix = ufl.diag(ufl.as_vector([context.value(s) for s in diffusion]))  # type: ignore[arg-type]
            else:
                matrix = ufl.as_matrix(
                    [[context.value(s) for s in row] for row in diffusion]  # type: ignore[union-attr]
                )
            speed2 = ufl.dot(velocity, velocity)
            along = ufl.dot(velocity, matrix * velocity) / ufl.conditional(
                ufl.gt(speed2, 0), speed2, 1.0
            )
        else:
            along = context.value(diffusion)
        speed = ufl.sqrt(ufl.dot(velocity, velocity))
        if others:
            here = regions or context.regions()
            mean = bool(context.entity_maps)
            found = largest_on_cells(context, speed * h / (2 * along), here, mean=mean)
            largest = max(largest, found)
            continue
        number = fem.Function(space)
        number.interpolate(
            fem.Expression(speed * h / (2 * along), space.element.interpolation_points)
        )
        values = number.x.array[:owned]
        if regions:
            tags = [context.region_tag(r) for r in regions]
            cells = np.concatenate([context.cell_tags.find(t) for t in tags])
            values = values[cells[cells < owned]]
        if values.size:
            largest = max(largest, float(np.max(values)))
    largest = context.mesh.comm.allreduce(largest, op=MPI.MAX)
    return None if largest < 0 else largest


def _reads_state(context: FenicsxContext, value: CoefficientValue) -> bool:
    """Whether a value reads a user state or global variable (ADR 0042, 0043).

    Both change between steps; the backend assembles ``a`` once, so such a term
    goes to Newton's residual, as a term of ``a`` that varies in time does.
    """
    names = set(context.state_fields) | set(getattr(context, "global_fields", {}))
    return bool(names) and any(
        isinstance(s, Expression) and names.intersection(s.fields) for s in _scalars(value)
    )


def _form(setup: PhysicsSetup) -> CoefficientForm:
    if not isinstance(setup.specification, CoefficientForm):
        msg = f"physics {setup.label}: the pde formulation needs an equation of the pde module"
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
