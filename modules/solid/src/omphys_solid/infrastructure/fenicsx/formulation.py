r"""Linear elasticity for FEniCSx: stationary, and the inertia of natural modes.

Weak form, for the displacement :math:`\mathbf{u}` in m and every test function
:math:`\mathbf{v}` whose components vanish where the displacement is prescribed:

.. math::

    \int_\Omega \boldsymbol{\sigma}(\mathbf{u}) : \boldsymbol{\varepsilon}(\mathbf{v}) \, dx
    = \int_\Omega \mathbf{f} \cdot \mathbf{v} \, dx
    + \sum_{\text{traction}} \int_\Gamma \mathbf{t} \cdot \mathbf{v} \, ds
    - \sum_{\text{pressure}} \int_\Gamma p \, \mathbf{n} \cdot \mathbf{v} \, ds

with :math:`\boldsymbol{\sigma} = \lambda \operatorname{tr}(\boldsymbol{\varepsilon})
\mathbf{I} + 2 \mu \boldsymbol{\varepsilon}`. Plane strain (``solid_mechanics`` on a
plane 2D model) uses the 2D tensors with :math:`\lambda` and :math:`\mu`; plane stress
(``solid_mechanics_plane_stress``) replaces :math:`\lambda` with
:math:`\lambda^* = 2 \lambda \mu / (\lambda + 2 \mu)`. On ``2d_axisymmetric`` models
the displacement is :math:`(u_r, u_z)`, the strain gains the hoop term
:math:`\varepsilon_{\theta\theta} = u_r / r` and the context's measures carry the
weight :math:`2 \pi r`, so integrals are over the solid of revolution. A node on
the axis needs :math:`u_r = 0` (``prescribed_displacement`` with
``displacement_r: 0 m`` on the axis boundary).

After solving, the backend reports for each named boundary the consistent reaction
force by component, ``reaction_force_x``, ``_y``, ``_z`` (or ``_r``, ``_z``): the
force the surroundings exert on the body through the boundary, from the residual of
the weak form (``BoundaryReaction``), in N (3D, axisymmetric) or N/m (plane 2D, per
metre of depth). On a support it is the support's reaction; on a loaded boundary,
the resultant of the load. Over all boundaries the forces balance the body forces
exactly. On an axisymmetric model ``reaction_force_z`` is the axial force on the
whole surface of revolution and ``reaction_force_r`` the integral of the radial
traction (not a net force: that is zero by symmetry).

The von Mises stress, :math:`\sigma_{vm} = \sqrt{\tfrac32 \mathbf{s} : \mathbf{s}}`
with :math:`\mathbf{s}` the deviatoric part of the 3D stress tensor (with
:math:`\sigma_{zz} = \lambda (\varepsilon_{xx} + \varepsilon_{yy})` in plane strain,
0 in plane stress, and :math:`\sigma_{\theta\theta}` when axisymmetric), is projected
(:math:`L^2`) onto continuous Lagrange elements of the displacement's degree and
written as the derived field ``von_mises_stress`` (Pa).

Eigenstrains (inelastic strains such as the thermal strain
:math:`\alpha (T - T_{ref}) \mathbf{I}`) come from couplings (ADR 0018): the
formulation puts in its context's ``store``, under :data:`EIGENSTRAIN_KEY`, a
function ``add(eps, v)`` that records a 3x3 eigenstrain :math:`\boldsymbol{\varepsilon}^*`
(components :math:`x, y, z`, or :math:`r, z, \theta` when axisymmetric) and returns the
integrand :math:`\boldsymbol{\sigma}^* : \boldsymbol{\varepsilon}(\mathbf{v})`, with
:math:`\boldsymbol{\sigma}^*` the stress the eigenstrain would cause if fully
restrained (in plane strain with its :math:`zz` component, in plane stress with
:math:`\lambda^*`). The coupling subtracts that integrand from the residual, so the
stress is :math:`\boldsymbol{\sigma}(\mathbf{u}) - \boldsymbol{\sigma}^*`; the von
Mises stress and the reactions include it. dolfinx and ufl are imported inside the
methods.
"""

from __future__ import annotations

from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.materials import ConstantModel
from omphys.domain.physics import PhysicsSetup
from omphys.domain.shared import Identifier, InvariantViolationError
from omphys.infrastructure.fenicsx import (
    BoundaryIntegrand,
    BoundaryReaction,
    DerivedField,
    FenicsxContext,
    LinearForms,
    NonlinearTerms,
)
from omphys_solid.domain import components

FIELD = "displacement"
EIGENSTRAIN_KEY = "solid.eigenstrain"
"""Key, in ``FenicsxContext.store``, of the function that adds an eigenstrain (see above)."""
FORCE_UNITS = {"m^2": "N", "m": "N/m"}
"""Unit of the boundary force, by the unit of the boundary measure."""


class SolidFenicsxFormulation:
    """Vector Lagrange finite elements for linear elasticity.

    Parameters
    ----------
    degree : int or None, optional
        Fixed polynomial degree of the displacement, which then ignores the
        model's (for scripts and tests that build forms by hand). ``None``
        (the default, and the published formulations) follows the model.
    plane_stress : bool, optional
        Plane stress on plane 2D models (``solid_mechanics_plane_stress``);
        ``False`` gives plane strain there (``solid_mechanics``).
    """

    def __init__(self, degree: int | None = None, *, plane_stress: bool = False) -> None:
        """Store the fixed element degree, if any, and the plane hypothesis."""
        if degree is not None and degree < 1:
            msg = f"degree must be at least 1, got {degree}"
            raise ValueError(msg)
        self.degree = degree
        self.plane_stress = plane_stress
        self.supports_axisymmetric = not plane_stress
        """Plane strain's interface also solves 2d_axisymmetric models; plane stress does not."""

    def element_degree(self, context: FenicsxContext) -> int:
        """Degree of the displacement: the fixed one, or else the model's."""
        return self.degree if self.degree is not None else context.degree

    def axes(self, context: FenicsxContext) -> tuple[str, ...]:
        """Names of the displacement's components in the model's space.

        Raises
        ------
        SimulationError
            For a 1D model, or plane stress on a model that is not plane 2D.
        """
        space = context.model.geometry.space
        try:
            names = components(space)
        except InvariantViolationError as error:
            raise SimulationError(f"physics {context.setup.label}: {error}") from error
        if self.plane_stress and (context.axisymmetric or len(names) != 2):
            msg = (
                f"physics {context.setup.label}: plane stress is for plane 2d models; "
                f"use solid_mechanics on a {space.value} model"
            )
            raise SimulationError(msg)
        return names

    def lame(self, context: FenicsxContext) -> tuple[Any, Any]:
        """Return the Lamé parameters (lambda, or lambda* in plane stress, and mu), in Pa.

        Raises
        ------
        SimulationError
            If a material lacks a property, tabulates it, or has nu = 0.5.
        """
        young = context.material_field("youngs_modulus")
        nu = context.material_field("poissons_ratio")
        for region in context.regions():
            material = context.model.material_of(region)
            model = None if material is None else material.get_property("poissons_ratio").model
            if isinstance(model, ConstantModel) and model.value.si_value >= 0.5:
                msg = (
                    f"material {material.id if material else '?'}: poissons_ratio 0.5 "
                    "(incompressible) needs a mixed formulation, not available yet; use a "
                    "value below 0.5"
                )
                raise SimulationError(msg)
        mu = young / (2 * (1 + nu))
        lam = young * nu / ((1 + nu) * (1 - 2 * nu))
        if self.plane_stress:
            lam = 2 * lam * mu / (lam + 2 * mu)
        return lam, mu

    def strain(self, context: FenicsxContext, u: Any) -> Any:
        """Small strain tensor: 2x2 or 3x3, and 3x3 with the hoop term when axisymmetric."""
        import ufl

        if not context.axisymmetric:
            return ufl.sym(ufl.grad(u))
        g = ufl.grad(u)
        r = context.radius
        return ufl.as_matrix(
            [
                [g[0, 0], (g[0, 1] + g[1, 0]) / 2, 0],
                [(g[0, 1] + g[1, 0]) / 2, g[1, 1], 0],
                [0, 0, u[0] / r],
            ]
        )

    def stress(self, context: FenicsxContext, u: Any, lam: Any, mu: Any) -> Any:
        """Stress tensor of the forms (the in-plane one on plane 2D models)."""
        import ufl

        eps = self.strain(context, u)
        return lam * ufl.tr(eps) * ufl.Identity(eps.ufl_shape[0]) + 2 * mu * eps

    def eigenstress(self, context: FenicsxContext, eps: Any, lam: Any, mu: Any) -> Any:
        """Stress of a fully restrained 3x3 eigenstrain, in the forms' shape, in Pa.

        3D and axisymmetric: ``lam tr(eps) I + 2 mu eps``. Plane strain: the
        in-plane part, with the 3D trace (``eps_zz`` is restrained). Plane
        stress (``lam`` is lambda*): the in-plane part with the in-plane trace.
        """
        import ufl

        if context.axisymmetric or context.dimension == 3:
            return lam * ufl.tr(eps) * ufl.Identity(3) + 2 * mu * eps
        plane = ufl.as_matrix([[eps[0, 0], eps[0, 1]], [eps[1, 0], eps[1, 1]]])
        trace = ufl.tr(plane) if self.plane_stress else ufl.tr(eps)
        return lam * trace * ufl.Identity(2) + 2 * mu * plane

    def _eigenstrains(self, context: FenicsxContext) -> list[Any]:
        """Return the eigenstrains the couplings added to this context (empty if none)."""
        found: list[Any] = context.store.get(EIGENSTRAIN_KEY + ".list", [])
        return found

    def _publish_eigenstrain(self, context: FenicsxContext) -> None:
        """Put the function ``add(eps, v)`` into the context's store (module docstring)."""
        import ufl

        added: list[Any] = []
        context.store[EIGENSTRAIN_KEY + ".list"] = added

        def add(eps: Any, v: Any) -> Any:
            added.append(eps)
            lam, mu = self.lame(context)  # again: the members' functions, not placeholders
            return ufl.inner(self.eigenstress(context, eps, lam, mu), self.strain(context, v))

        context.store[EIGENSTRAIN_KEY] = add

    def stress_3d(self, context: FenicsxContext, u: Any, lam: Any, mu: Any) -> Any:
        """Full 3x3 stress tensor, with sigma_zz of plane strain (0 in plane stress).

        The eigenstrains added by couplings are subtracted (module docstring).
        """
        import ufl

        sigma = self.stress(context, u, lam, mu)
        eigen = self._eigenstrains(context)
        for eps in eigen:
            sigma = sigma - self.eigenstress(context, eps, lam, mu)
        if sigma.ufl_shape[0] == 3:
            return sigma
        zz = 0 if self.plane_stress else lam * ufl.tr(self.strain(context, u))
        if not self.plane_stress:
            for eps in eigen:
                zz = zz - (lam * ufl.tr(eps) + 2 * mu * eps[2, 2])
        return ufl.as_matrix(
            [
                [sigma[0, 0], sigma[0, 1], 0],
                [sigma[1, 0], sigma[1, 1], 0],
                [0, 0, zz],
            ]
        )

    def von_mises(self, context: FenicsxContext, u: Any, lam: Any, mu: Any) -> Any:
        """Von Mises equivalent stress, in Pa, as a UFL expression."""
        import ufl

        sigma = self.stress_3d(context, u, lam, mu)
        s = ufl.dev(sigma)
        return ufl.sqrt(1.5 * ufl.inner(s, s))

    def _vector(
        self,
        context: FenicsxContext,
        setup: PhysicsSetup,
        owner: str,
        p: Any,
        prefix: str,
        axes: tuple[str, ...],
    ) -> Any:
        """UFL vector of the components ``<prefix>_<axis>`` given in ``p``; the others are zero.

        Raises
        ------
        SimulationError
            If a component does not belong to the model's space.
        """
        import ufl

        _check_axes(setup, owner, p, prefix, axes)
        values = [
            context.value(p.value(f"{prefix}_{a}")) if f"{prefix}_{a}" in p else 0.0 for a in axes
        ]
        return ufl.as_vector(values)

    def stationary(self, context: FenicsxContext, setup: PhysicsSetup) -> LinearForms:
        """Build ``a(u, v) = L(v)`` and the displacement conditions.

        Raises
        ------
        SimulationError
            For a 1D model, an unknown condition, or a component outside the
            model's space.
        """
        import numpy as np
        import ufl
        from dolfinx import default_scalar_type, fem

        axes = self.axes(context)
        size = len(axes)
        self._publish_eigenstrain(context)
        space = context.function_space(("Lagrange", self.element_degree(context), (size,)))
        u, v = ufl.TrialFunction(space), ufl.TestFunction(space)
        dx = context.dx()
        lam, mu = self.lame(context)
        a = ufl.inner(self.stress(context, u, lam, mu), self.strain(context, v)) * dx
        zero = fem.Constant(context.mesh, default_scalar_type(0.0))
        rhs: Any = zero * v[0] * dx
        bcs = []
        n = ufl.FacetNormal(context.mesh)
        for condition in setup.boundary_conditions:
            kind = str(condition.type)
            p = condition.parameters
            owner = f"boundary condition {kind}"
            if kind == "fixed":
                dofs = context.boundary_dofs(space, condition.boundaries)
                bcs.append(fem.dirichletbc(np.zeros(size, dtype=default_scalar_type), dofs, space))
            elif kind == "prescribed_displacement":
                _check_axes(setup, owner, p, "displacement", axes)
                given = [i for i, a in enumerate(axes) if f"displacement_{a}" in p]
                if not given:
                    msg = (
                        f"physics {setup.label}: prescribed_displacement on "
                        f"{', '.join(map(str, condition.boundaries))} gives no component; "
                        f"give some of {', '.join('displacement_' + a for a in axes)}"
                    )
                    raise SimulationError(msg)
                for i in given:
                    value = p.value(f"displacement_{axes[i]}")
                    bcs.append(_component_bc(context, space, i, condition.boundaries, value))
            elif kind == "traction":
                t = self._vector(context, setup, owner, p, "traction", axes)
                rhs += ufl.dot(t, v) * context.ds(condition.boundaries)
            elif kind == "pressure":
                pressure = context.value(p.value("pressure"))
                rhs += -pressure * ufl.dot(n, v) * context.ds(condition.boundaries)
            else:
                msg = (
                    f"physics {setup.label}: boundary condition {kind} is not supported by "
                    "the FEniCSx solid mechanics formulation"
                )
                raise SimulationError(msg)
        for source in setup.sources:
            kind = str(source.type)
            p = source.parameters
            owner = f"source {kind}"
            if kind == "body_force":
                f = self._vector(context, setup, owner, p, "force_density", axes)
                rhs += ufl.dot(f, v) * context.dx(source.regions)
            elif kind == "gravity":
                g = self._vector(context, setup, owner, p, "acceleration", axes)
                rho = context.material_field("density")
                rhs += rho * ufl.dot(g, v) * context.dx(source.regions)
            else:
                msg = (
                    f"physics {setup.label}: source {kind} is not supported by the FEniCSx "
                    "solid mechanics formulation"
                )
                raise SimulationError(msg)
        return LinearForms(FIELD, space, a, rhs, bcs)

    def mass(self, context: FenicsxContext, setup: PhysicsSetup, space: Any) -> Any:
        """Build the inertia ``m(u, v) = rho u . v dx`` (ADR 0028), in kg/m^3 times the field.

        Used by eigenfrequency steps; on axisymmetric models the measure carries
        ``2 pi r``. Transient (elastodynamic) steps are refused until the
        generalized-alpha stepper exists (the model validation refuses them first).

        Raises
        ------
        SimulationError
            In a transient step, or if a material lacks ``density``.
        """
        from omphys.domain.study import Transient

        if isinstance(context.step, Transient):
            msg = (
                f"physics {setup.label}: transient (elastodynamic) steps come with the "
                "generalized-alpha scheme (ADR 0028, PR 4)"
            )
            raise SimulationError(msg)
        import ufl

        u, v = ufl.TrialFunction(space), ufl.TestFunction(space)
        rho = context.material_field("density")
        return rho * ufl.inner(u, v) * context.dx()

    def nonlinear(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> NonlinearTerms | None:
        """Return ``None``: linear elasticity is linear."""
        return None

    def boundary_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[BoundaryIntegrand | BoundaryReaction]:
        """Return the reaction force through each boundary, by component.

        ``reaction_force_<axis>``: the consistent force the surroundings exert
        on the body, from the residual of the weak form (``inward``).
        """
        unit = FORCE_UNITS[context.boundary_measure_unit]
        return [
            BoundaryReaction(f"reaction_force_{a}", unit, component=i, inward=True)
            for i, a in enumerate(self.axes(context))
        ]

    def derived_fields(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[DerivedField]:
        """Return the von Mises stress, projected onto the displacement's Lagrange degree."""
        lam, mu = self.lame(context)
        degree = u.function_space.ufl_element().embedded_superdegree
        stress = project(
            context,
            self.von_mises(context, u, lam, mu),
            ("Lagrange", degree),
            f"omphys_vm_{setup.label}_",
        )
        return [DerivedField("von_mises_stress", "Pa", stress)]


def project(context: FenicsxContext, expression: Any, element: Any, prefix: str) -> Any:
    """L2 projection of a scalar UFL expression onto a space of the mesh.

    Solved with conjugate gradients and a Jacobi preconditioner (a mass
    matrix), which runs in parallel without a direct solver. The integrals
    are over the plane section, unweighted, on axisymmetric models too.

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
        w * q * dx,
        expression * q * dx,
        petsc_options={
            "ksp_type": "cg",
            "pc_type": "jacobi",
            "ksp_rtol": 1e-12,
            "ksp_atol": 1e-30,
            "ksp_max_it": 2000,
        },
        petsc_options_prefix=prefix,
    )
    solution = problem.solve()
    result = solution[0] if isinstance(solution, tuple) else solution
    reason = problem.solver.getConvergedReason()
    if reason < 0:
        msg = f"projection did not converge (PETSc reason {reason})"
        raise SimulationError(msg)
    return result


def _check_axes(
    setup: PhysicsSetup, owner: str, p: Any, prefix: str, axes: tuple[str, ...]
) -> None:
    """Raise if ``p`` has a component ``<prefix>_<axis>`` outside the model's axes."""
    extra = [
        str(name)
        for name in p.names
        if str(name).startswith(f"{prefix}_") and str(name).removeprefix(f"{prefix}_") not in axes
    ]
    if extra:
        msg = (
            f"physics {setup.label}: {owner} gives {', '.join(extra)}, but the model's "
            f"components are {', '.join(axes)}"
        )
        raise SimulationError(msg)


def _component_bc(
    context: FenicsxContext,
    space: Any,
    index: int,
    boundaries: tuple[Identifier, ...],
    value: Any,
) -> Any:
    """Dirichlet condition on one component of the displacement (constant or varying in space)."""
    import numpy as np
    from dolfinx import fem

    sub = space.sub(index)
    collapsed, _ = sub.collapse()
    facets = np.concatenate(
        [context.facet_tags.find(context.facet_tag(b)) for b in boundaries]
    ).astype(np.int32)
    dofs = fem.locate_dofs_topological((sub, collapsed), context.dimension - 1, facets)
    prescribed = fem.Function(collapsed)
    context.interpolate(prescribed, value, "a prescribed displacement")
    return fem.dirichletbc(prescribed, dofs, sub)


SOLID_FENICSX = SolidFenicsxFormulation()
"""``solid_mechanics``: 3D, 2D axisymmetric and plane strain; the model sets the degree."""

SOLID_PLANE_STRESS_FENICSX = SolidFenicsxFormulation(plane_stress=True)
"""``solid_mechanics_plane_stress``: plane 2D in plane stress; the model sets the degree."""
