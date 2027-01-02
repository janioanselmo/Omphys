r"""Electric currents for FEniCSx: stationary, quasi-static and electroquasistatic.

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

By default the physics has no time derivative (``ELECTRIC_CURRENTS.quasi_static``):
a transient step solves it at each instant of its span with the data of that
instant, and this formulation has no mass (:meth:`ElectricFenicsxFormulation.mass`
returns ``None``).

With ``formulation: electroquasistatic`` (ADR 0044) the displacement current
:math:`\partial \mathbf{D} / \partial t = -\varepsilon \nabla \partial_t V`, with
:math:`\varepsilon = \varepsilon_0 \varepsilon_r`, enters through the mass form

.. math::

    m(V, v) = \int_\Omega \varepsilon_0 \varepsilon_r \nabla V \cdot \nabla v \, dx,

so that :math:`m(\partial_t V, v) + a(V, v) = L(v)` is integrated by the
backend's θ schemes (backward Euler, Crank-Nicolson, adaptive steps) like any
first-order physics. A permittivity tabulated in the potential makes the
stored quantity nonlinear, :math:`S(V; v) = \int \varepsilon(V) \nabla V \cdot
\nabla v \, dx` (:meth:`ElectricFenicsxFormulation.storage`, ADR 0024: the
backend takes :math:`(S(V^{n+1}) - S(V^n)) / \Delta t` with Newton's method);
one tabulated in another physics' field stays in the mass. The consistent
``current`` through a boundary then holds the displacement current too (the
residual of the step has the term :math:`m(V^{n+1} - V^n, v) / \Delta t`); the
derived fields add ``displacement_current_density``
:math:`-\varepsilon \nabla \partial_t V` and ``total_current_density``, from the
rate of change of the last step (``FenicsxContext.rate``).

After solving, the current out of the domain through each named boundary,
:math:`I = \int_\Gamma \mathbf{J} \cdot \mathbf{n} \, ds = \int_\Gamma -\sigma \nabla V
\cdot \mathbf{n} \, ds` (outward normal, so positive when current leaves), is
reported as ``current``: in A, or A per metre of depth on plane 2D models. It is the
consistent (residual-based) current that the backend derives from the weak form
(``BoundaryReaction``): the currents through all boundaries add up to the injected
current exactly. :meth:`ElectricFenicsxFormulation.gradient_current` gives the
current from the gradient, for comparison.

An electrical contact resistance :math:`R_c` (Ω·m²) on an interface :math:`\Gamma`
between a first region :math:`a` and a second :math:`b` (ADR 0020, PR 8) breaks the
potential there: the backend solves one potential per continuity group
(:math:`V_a`, :math:`V_b`, on sub-meshes) and :meth:`ElectricFenicsxFormulation.contact`
couples them with

.. math::

    \int_\Gamma g_c (V_a - V_b)(v_a - v_b) \, dS, \qquad g_c = 1/R_c,

which makes the normal current density continuous and equal to
:math:`g_c (V_a - V_b)` from :math:`a` into :math:`b`. A thin resistive layer
(``thin_resistive_layer``) takes :math:`g_c = \sigma_l / d`. The current through
the contact is the consistent one (each side's residual), reported as ``current``
with its orientation, and the power the contact dissipates,
:math:`\int_\Gamma g_c (V_a - V_b)^2 \, dS = \int_\Gamma R_c J_n^2 \, dS`, as
``contact_power`` (W, or W/m on plane 2D models).

The current density :math:`\mathbf{J} = -\sigma \nabla V` (A/m²), the electric
field :math:`\mathbf{E} = -\nabla V` and its norm :math:`|\mathbf{E}|` (V/m) are
written after the solve as the derived fields ``current_density``,
``electric_field`` and ``electric_field_norm``
(:meth:`ElectricFenicsxFormulation.derived_fields`), in discontinuous Lagrange
elements of one degree less than the potential's. dolfinx and ufl are imported
inside the methods.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.expressions import Expression, constant_value
from omphys.domain.physics import PhysicsSetup
from omphys.domain.shared import Identifier, Quantity
from omphys.infrastructure.fenicsx import (
    BoundaryIntegrand,
    BoundaryReaction,
    DerivedField,
    FenicsxContext,
    LinearForms,
    NonlinearTerms,
)
from omphys_electric.domain import electroquasistatic

FIELD = "electric_potential"
CONDUCTIVITY = "electrical_conductivity"
PERMITTIVITY = "relative_permittivity"
VACUUM_PERMITTIVITY = 8.8541878188e-12
"""Electric constant eps_0, in F/m (CODATA 2022)."""
CURRENT_UNITS = {"m^2": "A", "m": "A/m", "1": "A/m^2"}
"""Unit of the boundary current, by the unit of the boundary measure."""
POWER_UNITS = {"m^2": "W", "m": "W/m", "1": "W/m^2"}
"""Unit of the power dissipated in a contact, by the unit of the boundary measure."""
CONTACTS = ("electrical_contact", "thin_resistive_layer")
"""Conditions that break the potential on an interface (ADR 0020)."""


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

        A conductivity in the residual (``material_nonlinear``) is left to :meth:`nonlinear`,
        the contact conditions to :meth:`contact`.

        Raises
        ------
        SimulationError
            For an unknown condition.
        """
        import ufl

        space = context.function_space(("Lagrange", self.element_degree(context)))
        u, v = ufl.TrialFunction(space), ufl.TestFunction(space)
        dx = context.dx()
        zero = context.constant(Quantity.dimensionless(0))
        if context.material_nonlinear(CONDUCTIVITY, FIELD):
            a: Any = zero * u * v * dx  # sigma(V, |grad V|, t, N, ...) is in :meth:`nonlinear`
        else:  # constant, in space, or in another physics' field (sigma(T), ADR 0018, 0045)
            sigma = (  # a scalar, or a tensor (anisotropic, ADR 0048)
                context.material_tensor_expression(CONDUCTIVITY, {})
                if context.material_varies(CONDUCTIVITY)
                else context.material_tensor_field(CONDUCTIVITY)
            )
            a = ufl.inner(sigma * ufl.grad(u), ufl.grad(v)) * dx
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
            elif kind == "total_current":
                degree = self.element_degree(context)
                [j_n] = context.spread([p.value("current")], condition.boundaries, kind, degree)
                rhs += j_n * v * context.ds(condition.boundaries)
            elif kind in CONTACTS:
                continue  # in :meth:`contact`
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

    def contact(
        self, context: FenicsxContext, setup: PhysicsSetup, spaces: Mapping[Identifier, Any]
    ) -> Any:
        """Build ``g_c (V_a - V_b)(v_a - v_b) dS`` over every contact interface.

        ``V_a``, ``v_a`` live in the space of the interface's first region (its
        ``'+'`` side in :meth:`FenicsxContext.dS`), ``V_b``, ``v_b`` in that of the
        second; ``g_c`` in S/m^2 is ``1/R_c`` (``electrical_contact``) or
        ``sigma_l/d`` (``thin_resistive_layer``). ``None`` without contact.
        """
        import ufl

        form: Any = None
        for condition, g_c in _conductances(context, setup):
            for name in condition.boundaries:
                first, second = context.interface_sides(name)
                v_a, w_a = ufl.TrialFunction(spaces[first]), ufl.TestFunction(spaces[first])
                v_b, w_b = ufl.TrialFunction(spaces[second]), ufl.TestFunction(spaces[second])
                jump = (v_a("+") - v_b("-")) * (w_a("+") - w_b("-"))
                term = g_c * jump * context.dS([name])
                form = term if form is None else form + term
        return form

    def mass(self, context: FenicsxContext, setup: PhysicsSetup, space: Any) -> Any:
        """Build ``m(V, v) = eps_0 eps_r grad V . grad v dx`` (electroquasistatic, ADR 0044).

        In F/m times the gradients: ``m(dV/dt, v)`` is the displacement current
        through the test function. ``eps_r`` is constant per region or tabulated
        in another physics' field (a permittivity tabulated in the potential goes
        through :meth:`storage`, and the backend then does not call this method).
        ``None`` for the quasi-static formulation, which has no time derivative
        (the backend does not call it then, ``PhysicsSetup.quasi_static``).

        Raises
        ------
        SimulationError
            If a material lacks ``relative_permittivity``.
        """
        if not electroquasistatic(setup):
            return None
        import ufl

        u, v = ufl.TrialFunction(space), ufl.TestFunction(space)
        eps = self.permittivity(context, {})
        return ufl.inner(eps * ufl.grad(u), ufl.grad(v)) * context.dx()

    def storage(self, context: FenicsxContext, setup: PhysicsSetup, u: Any) -> Any | None:
        """Build ``S(V; v) = eps(V) grad V . grad v dx`` for a permittivity tabulated in V.

        The electric displacement ``D = -eps(V) grad V`` through the test function
        (ADR 0044); the backend takes ``(S(V^{n+1}; v) - S(V^n; v)) / dt`` with
        Newton's method (ADR 0024). ``None`` when no permittivity is tabulated in
        the potential, or for the quasi-static formulation: :meth:`mass` applies.
        """
        if not electroquasistatic(setup):
            return None
        if not context.material_nonlinear(PERMITTIVITY, FIELD):
            return None
        import ufl

        v = ufl.TestFunction(u.function_space)
        eps = self.permittivity(context, {FIELD: u})
        return ufl.inner(eps * ufl.grad(u), ufl.grad(v)) * context.dx()

    @staticmethod
    def permittivity(context: FenicsxContext, fields: Mapping[str, Any]) -> Any:
        """Return ``eps_0 eps_r`` in F/m, as UFL: constant per region, or tabulated.

        ``fields`` holds the field the tables may depend on (``{FIELD: u}``);
        the fields of the other physics are added by the context. An anisotropic
        ``eps_r`` gives a tensor (ADR 0048).
        """
        if context.material_varies(PERMITTIVITY):
            relative = context.material_tensor_expression(PERMITTIVITY, fields)
        else:
            relative = context.material_tensor_field(PERMITTIVITY)
        return VACUUM_PERMITTIVITY * relative

    def nonlinear(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> NonlinearTerms | None:
        """Build ``sigma grad V . grad v dx`` for a conductivity in the residual.

        A conductivity tabulated in the potential, or an expression (ADR 0045) of
        the potential or its gradient (Newton), of time, of a state or a global
        variable (``FenicsxContext.material_nonlinear``). ``None`` otherwise
        (the conduction term is then in the bilinear form).
        Newton starts from the mean of the constant potentials given in the
        conditions (ground counts as 0 V), or else from 0 V.
        """
        import ufl

        if not context.material_nonlinear(CONDUCTIVITY, FIELD):
            return None
        v = ufl.TestFunction(u.function_space)
        sigma = context.material_tensor_expression(CONDUCTIVITY, {FIELD: u})
        form = ufl.inner(sigma * ufl.grad(u), ufl.grad(v)) * context.dx()
        return NonlinearTerms(form, _guess(setup))

    def boundary_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[BoundaryIntegrand | BoundaryReaction]:
        """Return the outward current through each boundary, ``current``.

        The consistent current, positive when current leaves the domain: the
        backend derives it from the residual of the weak form, whose boundary
        terms are outflows (``-J_n``), so its sign and unit are those of
        ``-sigma grad(V) . n`` integrated over the boundary. Through a contact
        interface, the current from one side into the other (both orientations).

        With contact conditions, also ``contact_power`` on each contact interface:
        the Joule power dissipated in the contact, ``g_c (V_a - V_b)^2`` integrated
        (``u`` is then the broken potential on the whole mesh, whose ``'+'`` side is
        the first region).
        """
        unit = context.boundary_measure_unit
        items: list[BoundaryIntegrand | BoundaryReaction] = [
            BoundaryReaction("current", CURRENT_UNITS[unit])
        ]
        power = self.contact_heat(context, setup, u)
        if power:
            items.append(BoundaryIntegrand("contact_power", POWER_UNITS[unit], power))
        return items

    def contact_heat(self, context: FenicsxContext, setup: PhysicsSetup, u: Any) -> dict[str, Any]:
        """Joule power per unit area of each contact interface, ``g_c (V_a - V_b)^2`` in W/m^2.

        What a coupling such as ``joule_heating`` deposits on the interface. ``u`` is
        the broken potential on the whole mesh; the integrands are for
        :meth:`FenicsxContext.dS`. ``context`` evaluates the contact's parameters: that of
        the physics on whose mesh the form is integrated.
        """
        return {
            str(name): g_c * (u("+") - u("-")) ** 2
            for condition, g_c in _conductances(context, setup)
            for name in condition.boundaries
        }

    def derived_fields(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[DerivedField]:
        """Return ``current_density`` (A/m^2), ``electric_field``, ``electric_field_norm`` (V/m).

        ``current_density`` is the conduction current. After a transient step of
        the electroquasistatic formulation (``context.rate`` set, ADR 0044), also
        ``displacement_current_density``, ``-eps grad(dV/dt)``, with the rate of
        change of the last step, and ``total_current_density``, their sum (A/m^2),
        in the same space (projected).

        ``J = -sigma grad V`` and ``E = -grad V`` have one component per
        coordinate (``(J_r, J_z)`` on axisymmetric models, a scalar ``J_x`` in
        1D), in discontinuous Lagrange elements of one degree less than the
        potential's (DG0 for P1): the space the gradient of the discrete
        potential lives in, so ``E`` is ``-grad V_h`` exactly and, with a
        conductivity constant in each cell, ``J`` is ``-sigma grad V_h`` exactly;
        they keep the jumps of the tangential current between materials and of
        the field across a contact (``u`` is then the broken potential, cell by
        cell). With ``sigma(V)`` or ``sigma(T)`` the conductivity of the solution
        is used and ``J`` is its L2 projection. ``|E|`` is interpolated in the same
        space from ``E`` (exact at its nodes; constant per cell for P1). Through a
        boundary, the consistent ``current`` is the one to integrate, not ``J``.

        Raises
        ------
        SimulationError
            If a projection does not converge.
        """
        import ufl
        from dolfinx import fem

        if context.material_varies(CONDUCTIVITY):
            sigma = context.material_tensor_expression(CONDUCTIVITY, {FIELD: u})
        else:
            sigma = context.material_tensor_field(CONDUCTIVITY)
        gradient = ufl.grad(u)
        degree = u.function_space.ufl_element().embedded_superdegree - 1
        dimension = len(gradient)
        current, field = -sigma * gradient, -gradient
        if dimension == 1:
            element: Any = ("DG", degree)
            current, field = current[0], field[0]
        else:
            element = ("DG", degree, (dimension,))
        density = project(context, current, element, f"omphys_j_{setup.label}_")
        electric = project(context, field, element, f"omphys_e_{setup.label}_")
        norm_space = fem.functionspace(context.mesh, ("DG", degree))
        norm = fem.Function(norm_space)
        magnitude = abs(electric) if dimension == 1 else ufl.sqrt(ufl.dot(electric, electric))
        norm.interpolate(fem.Expression(magnitude, norm_space.element.interpolation_points))
        items = [
            DerivedField("current_density", "A/m^2", density),
            DerivedField("electric_field", "V/m", electric),
            DerivedField("electric_field_norm", "V/m", norm),
        ]
        if electroquasistatic(setup) and context.rate is not None:
            eps = self.permittivity(context, {FIELD: u})
            displacement = -eps * ufl.grad(context.rate)
            total = -sigma * gradient + displacement
            if dimension == 1:
                displacement, total = displacement[0], total[0]
            items += [
                DerivedField(
                    "displacement_current_density",
                    "A/m^2",
                    project(context, displacement, element, f"omphys_jd_{setup.label}_"),
                ),
                DerivedField(
                    "total_current_density",
                    "A/m^2",
                    project(context, total, element, f"omphys_jt_{setup.label}_"),
                ),
            ]
        return items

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

        if context.material_varies(CONDUCTIVITY):
            sigma = context.material_tensor_expression(CONDUCTIVITY, {FIELD: u})
        else:
            sigma = context.material_tensor_field(CONDUCTIVITY)
        n = ufl.FacetNormal(context.mesh)
        density = -ufl.dot(sigma * ufl.grad(u), n)
        return BoundaryIntegrand(name, CURRENT_UNITS[context.boundary_measure_unit], density)


def _conductances(context: FenicsxContext, setup: PhysicsSetup) -> list[tuple[Any, Any]]:
    """Each contact condition with its conductance per unit area ``g_c``, in S/m^2 (UFL)."""
    found: list[tuple[Any, Any]] = []
    for condition in setup.boundary_conditions:
        kind = str(condition.type)
        p = condition.parameters
        if kind == "electrical_contact":
            found.append((condition, 1.0 / context.value(p.value("contact_resistance"))))
        elif kind == "thin_resistive_layer":
            sigma = context.value(p.value("electrical_conductivity"))
            found.append((condition, sigma / context.value(p.value("thickness"))))
    return found


def project(context: FenicsxContext, expression: Any, element: Any, prefix: str) -> Any:
    """L2 projection of a UFL expression (scalar or vector) onto ``element`` on the mesh.

    Conjugate gradients with a Jacobi preconditioner on the mass matrix, which
    runs in parallel without a direct solver (on a discontinuous space the
    mass matrix is block diagonal, so it converges in a few iterations);
    unweighted integrals over the mesh (the plane section on axisymmetric
    models). The forms get the context's entity maps, so the expression may
    read a field on another mesh (``sigma(T)`` with the temperature solved on
    a sub-mesh, ADR 0025).

    Raises
    ------
    SimulationError
        If the solver does not converge.
    """
    import ufl
    from dolfinx import fem
    from dolfinx.fem.petsc import LinearProblem

    space = fem.functionspace(context.mesh, element)
    w, q = ufl.TrialFunction(space), ufl.TestFunction(space)
    dx = ufl.dx(domain=context.mesh)
    problem = LinearProblem(
        ufl.inner(w, q) * dx,
        ufl.inner(expression, q) * dx,
        petsc_options={
            "ksp_type": "cg",
            "pc_type": "jacobi",
            "ksp_rtol": 1e-12,
            "ksp_atol": 0.0,  # the energy density of a weak field in a small part is below 1e-30
            "ksp_max_it": 2000,
        },
        petsc_options_prefix=prefix,
        entity_maps=context.entity_maps or None,
    )
    solution = problem.solve()
    result = solution[0] if isinstance(solution, tuple) else solution
    reason = problem.solver.getConvergedReason()
    if reason < 0:
        msg = f"projection of a derived field did not converge (PETSc reason {reason})"
        raise SimulationError(msg)
    return result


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
