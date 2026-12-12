r"""Electrostatics for FEniCSx (ADR 0049).

Weak form, for :math:`V` in V and every test function :math:`v` vanishing
where the potential is fixed:

.. math::

    \int_\Omega \varepsilon_0 \varepsilon_r \nabla V \cdot \nabla v \, dx
    = \int_\Omega \rho_v v \, dx
    + \sum_{\text{outer}} \int_{\Gamma} \rho_s v \, ds
    + \sum_{\text{interface}} \int_{\Gamma} \rho_s v \, dS

with :math:`\varepsilon_0 \varepsilon_r` the permittivity (F/m), :math:`\rho_v`
the space charge density (C/m³) and :math:`\rho_s` the surface charge density
(C/m²). Integrating by parts leaves :math:`\int (\varepsilon \nabla V \cdot
\mathbf{n}) v \, ds` with :math:`\varepsilon \nabla V \cdot \mathbf{n} =
-\mathbf{D} \cdot \mathbf{n}`: on an outer boundary :math:`-\mathbf{n} \cdot
\mathbf{D} = \rho_s`, and on an interface the jump of the normal displacement is
:math:`\rho_s` (the potential stays continuous, so :math:`v` is one-valued there).
Boundaries without a condition have :math:`\mathbf{n} \cdot \mathbf{D} = 0`
(``zero_charge``). On ``2d_axisymmetric`` models the context's measures carry the
weight :math:`2 \pi r`.

A permittivity that reads the potential (a table or an expression of it or of
its gradient) or the time goes to the residual, :math:`\int \varepsilon(V)
\nabla V \cdot \nabla v \, dx`, and the backend uses Newton's method; so does a
space charge density that reads the potential. The permittivity helper is the
one of ``electric_currents`` (:meth:`ElectricFenicsxFormulation.permittivity`).

**Floating conductors** (``floating_potential``, ADR 0049, decision 4): for a
permittivity that does not read the potential the problem is linear, and with
:math:`n` floating conductors

.. math::

    V = V_0 + \sum_{k=1}^{n} V_{f,k} \varphi_k ,

where :math:`V_0` solves the model with every floating conductor at 0 V and
:math:`\varphi_k` solves it with conductor :math:`k` at 1 V, the other floating
conductors and the fixed boundaries at 0 V and no charges. The consistent charges
(below) are linear in the unknowns, :math:`Q_k = Q_{0,k} + \sum_j C_{kj}
V_{f,j}`, and :math:`C V_f = Q - Q_0` gives the potentials: :math:`n + 1` solves
with one matrix and one LU factorisation, before the forms are returned; the
backend then solves the model with each floating conductor at its potential,
which is :math:`V` above, and reports its charge (:math:`Q` to the solver's
tolerance). Each :math:`V_f` goes to the run's notes.

**Outputs.** The boundary quantity ``charge`` (C; C/m on plane 2D models, per unit
depth; C/m² in 1D, per unit area), on every named boundary: the consistent
(residual-based) charge, :math:`Q = -\int_\Gamma \mathbf{D} \cdot \mathbf{n} \,
ds` with :math:`\mathbf{n}` the outward normal of the dielectric, the charge on
the electrode; on a boundary with a surface charge, the charge given there. The
derived fields ``electric_field`` :math:`\mathbf{E} = -\nabla V` (V/m),
``electric_field_norm`` (V/m), ``electric_displacement`` :math:`\mathbf{D} =
\varepsilon_0 \varepsilon_r \mathbf{E}` (C/m²) and ``electric_energy_density``
:math:`w = \tfrac12 \mathbf{E} \cdot \mathbf{D}` (J/m³); the region quantity
``electric_energy`` :math:`W = \tfrac12 \int \mathbf{E} \cdot \mathbf{D} \, dx`
per region and in total (J; J/m on plane 2D models). With a permittivity that
reads the field, :math:`\tfrac12 \mathbf{E} \cdot \mathbf{D}` is the stored
energy only for a linear medium (ADR 0049, open question 3).

dolfinx, ufl and petsc4py are imported inside the methods.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.expressions import Expression
from omphys.domain.physics import BoundaryCondition, PhysicsSetup
from omphys.domain.shared import Identifier, Quantity
from omphys.infrastructure.fenicsx import (
    BoundaryIntegrand,
    BoundaryReaction,
    DerivedField,
    FenicsxContext,
    LinearForms,
    NonlinearTerms,
)
from omphys.infrastructure.fenicsx.coupling import RegionIntegrand
from omphys_electric.domain.electrostatics import FLOATING
from omphys_electric.infrastructure.fenicsx.formulation import (
    PERMITTIVITY,
    ElectricFenicsxFormulation,
    _guess,
    project,
)

CHARGE_UNITS = {"m^2": "C", "m": "C/m", "1": "C/m^2"}
"""Unit of the boundary charge, by the unit of the boundary measure."""
ENERGY_UNITS = {"m^3": "J", "m^2": "J/m", "m": "J/m^2"}
"""Unit of the electric energy, by the unit of the volume measure."""
SINGULAR = 1e12
"""Largest condition number accepted for the matrix of the floating conductors."""


def _field(setup: PhysicsSetup) -> str:
    """Name of the solved field (``electric_potential``, unless the model renames it)."""
    return str(setup.interface.variables[0].name)


def _reads_field(value: Any, field: str) -> bool:
    """Whether a parameter value is an expression or table that reads ``field``."""
    return isinstance(value, Expression) and field in value.fields


class ElectrostaticsFenicsxFormulation:
    """Lagrange finite elements for electrostatics.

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

        A permittivity or a space charge that reads the potential (or a permittivity
        that reads the time) is left to :meth:`nonlinear`. Floating conductors are
        solved here by superposition and enter as fixed potentials.

        Raises
        ------
        SimulationError
            For an unknown condition, or a floating conductor that cannot be solved.
        """
        import ufl
        from dolfinx import default_scalar_type, fem

        field = _field(setup)
        space = context.function_space(("Lagrange", self.element_degree(context)))
        u, v = ufl.TrialFunction(space), ufl.TestFunction(space)
        dx = context.dx()
        zero = fem.Constant(context.mesh, default_scalar_type(0.0))
        nonlinear = context.material_nonlinear(PERMITTIVITY, field)
        if nonlinear:
            a: Any = zero * u * v * dx  # eps(V, |grad V|, t, ...) is in :meth:`nonlinear`
        else:
            eps = ElectricFenicsxFormulation.permittivity(context, {})  # or a tensor (ADR 0048)
            a = ufl.inner(eps * ufl.grad(u), ufl.grad(v)) * dx
        rhs: Any = zero * v * dx
        bcs: list[Any] = []
        fixed: list[BoundaryCondition] = []
        floating: list[BoundaryCondition] = []
        outer = {str(name) for name in context.outer_faces()}
        for condition in setup.boundary_conditions:
            kind = str(condition.type)
            p = condition.parameters
            if kind == "electric_potential":
                bcs.append(context.dirichlet(space, condition.boundaries, p.value(kind)))
                fixed.append(condition)
            elif kind == "ground":
                bcs.append(context.dirichlet(space, condition.boundaries, Quantity.of(0, "V")))
                fixed.append(condition)
            elif kind == "zero_charge":
                continue  # the natural condition
            elif kind == "surface_charge_density":
                rho_s = context.value(p.value(kind))
                on_outer = [b for b in condition.boundaries if str(b) in outer]
                inner = [b for b in condition.boundaries if str(b) not in outer]
                if on_outer:
                    rhs += rho_s * v * context.ds(on_outer)
                if inner:  # V is continuous: v('+') = v('-')
                    rhs += rho_s * v("+") * context.dS(inner)
            elif kind == FLOATING:
                floating.append(condition)
            else:
                msg = (
                    f"physics {setup.label}: boundary condition {kind} is not supported by "
                    "the FEniCSx electrostatics formulation"
                )
                raise SimulationError(msg)
        charged = False
        for source in setup.sources:
            value = source.parameters.value("space_charge_density")
            if _reads_field(value, field):
                charged = True  # in :meth:`nonlinear`
                continue
            rhs += context.value(value) * v * context.dx(source.regions)
        if floating:
            if nonlinear or charged:
                msg = (
                    f"physics {setup.label}: a floating_potential needs a linear problem "
                    "(ADR 0049, open question 2): the permittivity and the space charge "
                    "may not read the potential, and the permittivity may not read the time"
                )
                raise SimulationError(msg)
            potentials, charges = _floating_potentials(
                context, space, a, rhs, bcs, fixed, floating, outer
            )
            for condition, held, charge in zip(floating, potentials, charges, strict=True):
                bcs.append(context.dirichlet(space, condition.boundaries, Quantity.of(held, "V")))
                names = ", ".join(str(b) for b in condition.boundaries)
                unit = CHARGE_UNITS[context.boundary_measure_unit]
                context.notes.append(
                    f"physics {setup.label}: floating conductor ({names}) at {held!r} V, "
                    f"charge {charge!r} {unit}"
                )
        return LinearForms(field, space, a, rhs, bcs)

    def nonlinear(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> NonlinearTerms | None:
        """Build the terms that read the potential: ``eps(V)`` and ``rho_v(V)``.

        ``eps(V) grad V . grad v dx`` for a permittivity in the residual
        (``FenicsxContext.material_nonlinear``) and ``-rho_v(V) v dx`` for a space
        charge density that reads the potential. ``None`` when there is neither.
        Newton starts from the mean of the constant potentials given in the
        conditions (ground counts as 0 V), or else from 0 V.
        """
        import ufl

        field = _field(setup)
        v = ufl.TestFunction(u.function_space)
        form: Any = None
        if context.material_nonlinear(PERMITTIVITY, field):
            eps = ElectricFenicsxFormulation.permittivity(context, {field: u})
            form = ufl.inner(eps * ufl.grad(u), ufl.grad(v)) * context.dx()
        for source in setup.sources:
            value = source.parameters.value("space_charge_density")
            if _reads_field(value, field):
                term = -context.value(value, {field: u}) * v * context.dx(source.regions)
                form = term if form is None else form + term
        return None if form is None else NonlinearTerms(form, _guess(setup))

    def boundary_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[BoundaryIntegrand | BoundaryReaction]:
        """Return the consistent ``charge`` on each boundary (C, C/m or C/m^2).

        The inward flow of the electric displacement: the residual of the weak
        form tested with the boundary's shape functions, ``-integral of D . n``
        with ``n`` the outward normal of the dielectric, the charge on an electrode
        (positive when ``D`` leaves it into the dielectric). On a boundary with a
        surface charge, the charge given there.
        """
        return [
            BoundaryReaction("charge", CHARGE_UNITS[context.boundary_measure_unit], inward=True)
        ]

    def derived_fields(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[DerivedField]:
        """Return E, ``|E|`` (V/m), D (C/m^2) and the energy density (J/m^3).

        The fields are ``electric_field``, ``electric_field_norm``,
        ``electric_displacement`` and ``electric_energy_density``.
        ``E = -grad V`` and ``D = eps E`` are in discontinuous Lagrange elements of
        one degree less than the potential's (DG0 for P1), one component per
        coordinate (``(E_r, E_z)`` on axisymmetric models, a scalar in 1D): exact
        for ``E``, and for ``D`` with a permittivity constant in each cell
        (otherwise its L2 projection). ``|E|`` is interpolated in the same space
        from ``E``. ``w = (1/2) E . D`` is projected on discontinuous elements of
        twice that degree (exact with a permittivity constant in each cell).

        Raises
        ------
        SimulationError
            If a projection does not converge.
        """
        import ufl
        from dolfinx import fem

        field = _field(setup)
        eps = ElectricFenicsxFormulation.permittivity(context, {field: u})
        gradient = ufl.grad(u)
        degree = u.function_space.ufl_element().embedded_superdegree - 1
        dimension = len(gradient)
        electric, displacement = -gradient, -eps * gradient
        if dimension == 1:
            element: Any = ("DG", degree)
            electric, displacement = electric[0], displacement[0]
        else:
            element = ("DG", degree, (dimension,))
        label = setup.label
        e_field = project(context, electric, element, f"omphys_es_e_{label}_")
        d_field = project(context, displacement, element, f"omphys_es_d_{label}_")
        norm_space = fem.functionspace(context.mesh, ("DG", degree))
        norm = fem.Function(norm_space)
        magnitude = abs(e_field) if dimension == 1 else ufl.sqrt(ufl.dot(e_field, e_field))
        norm.interpolate(fem.Expression(magnitude, norm_space.element.interpolation_points))
        density = 0.5 * ufl.inner(eps * gradient, gradient)
        energy = project(context, density, ("DG", 2 * degree), f"omphys_es_w_{label}_")
        return [
            DerivedField("electric_field", "V/m", e_field),
            DerivedField("electric_field_norm", "V/m", norm),
            DerivedField("electric_displacement", "C/m^2", d_field),
            DerivedField("electric_energy_density", "J/m^3", energy),
        ]

    def region_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[RegionIntegrand]:
        """Return ``electric_energy``, ``(1/2) integral of E . D``, per region and in total.

        In J (J/m on plane 2D models, per unit depth; J/m^2 in 1D).
        """
        import ufl

        eps = ElectricFenicsxFormulation.permittivity(context, {_field(setup): u})
        gradient = ufl.grad(u)
        density = 0.5 * ufl.inner(eps * gradient, gradient)  # eps may be a tensor (ADR 0048)
        return [
            RegionIntegrand("electric_energy", ENERGY_UNITS[context.volume_measure_unit], density)
        ]


def _floating_potentials(
    context: FenicsxContext,
    space: Any,
    a: Any,
    rhs: Any,
    bcs: Sequence[Any],
    fixed: Sequence[BoundaryCondition],
    floating: Sequence[BoundaryCondition],
    outer: set[str],
) -> tuple[list[float], list[float]]:
    """Potentials (V) and charges of the floating conductors, by superposition (ADR 0049).

    ``V_0`` (floating conductors at 0 V) and each ``phi_k`` (conductor ``k`` at
    1 V, the rest at 0 V, no charges) are solved with one LU factorisation of
    the matrix with every fixed and floating degree of freedom held; their
    consistent charges give ``C V_f = Q - Q_0``.

    Raises
    ------
    SimulationError
        If a floating boundary is not an outer one, the system is singular or a
        solve fails.
    """
    import numpy as np
    import ufl
    from dolfinx import default_scalar_type, fem
    from dolfinx.fem import petsc
    from petsc4py import PETSc

    from omphys.infrastructure.fenicsx.reaction import boundary_reactions

    for condition in floating:
        if inside := [str(b) for b in condition.boundaries if str(b) not in outer]:
            msg = (
                f"floating_potential on {', '.join(inside)}: it goes on outer boundaries "
                "(the surface of a conductor left out of the physics' regions)"
            )
            raise SimulationError(msg)

    def held(value: float, boundaries: Sequence[Identifier]) -> Any:
        dofs = context.boundary_dofs(space, boundaries)
        return fem.dirichletbc(default_scalar_type(value), dofs, space)

    homogeneous = [held(0.0, c.boundaries) for c in fixed]
    grounded = [held(0.0, c.boundaries) for c in floating]
    bilinear = context.form(a)
    matrix = petsc.assemble_matrix(bilinear, bcs=[*bcs, *grounded])
    matrix.assemble()
    comm = context.mesh.comm
    solver = PETSc.KSP().create(comm)
    solver.setOperators(matrix)
    solver.setType("preonly")
    preconditioner = solver.getPC()
    preconditioner.setType("lu")
    preconditioner.setFactorSolverType("mumps")
    v = ufl.TestFunction(space)
    nothing = fem.Constant(context.mesh, default_scalar_type(0.0)) * v * context.dx()

    def solve(linear: Any, conditions: list[Any]) -> list[float]:
        """Solve with ``conditions`` held; return the charge on each floating conductor."""
        compiled = context.form(linear)
        vector = petsc.assemble_vector(compiled)
        petsc.apply_lifting(vector, [bilinear], bcs=[conditions])
        vector.ghostUpdate(addv=PETSc.InsertMode.ADD, mode=PETSc.ScatterMode.REVERSE)
        petsc.set_bc(vector, conditions)
        w = fem.Function(space)
        solver.solve(vector, w.x.petsc_vec)
        vector.destroy()
        if solver.getConvergedReason() < 0:
            msg = f"floating conductors: solve failed (PETSc reason {solver.getConvergedReason()})"
            raise SimulationError(msg)
        w.x.scatter_forward()
        flows = dict(boundary_reactions(context, ufl.action(a, w) - linear, conditions))
        return [-sum(flows[str(b)] for b in c.boundaries) for c in floating]

    try:
        base = solve(rhs, [*bcs, *grounded])
        columns = []
        for k in range(len(floating)):
            unit = [held(1.0 if j == k else 0.0, c.boundaries) for j, c in enumerate(floating)]
            columns.append(solve(nothing, [*homogeneous, *unit]))
    finally:
        solver.destroy()
        matrix.destroy()
    capacitance = np.array(columns).T  # C[k, j]: charge on k with conductor j at 1 V
    if not np.all(np.isfinite(capacitance)) or np.linalg.cond(capacitance) > SINGULAR:
        msg = (
            "floating conductors: their capacitance matrix is singular; each one needs a path "
            "to a fixed potential (an electric_potential or ground condition) through the "
            "dielectric"
        )
        raise SimulationError(msg)
    given = np.array([_charge(c) for c in floating])
    potentials = np.linalg.solve(capacitance, given - np.array(base))
    return [float(x) for x in potentials], [float(x) for x in given]


def _charge(condition: BoundaryCondition) -> float:
    """Given charge of a floating conductor, in SI units (0 when not given)."""
    if "charge" not in {str(n) for n in condition.parameters.names}:
        return 0.0
    return condition.parameters.get("charge").si_value


ELECTROSTATICS_FENICSX = ElectrostaticsFenicsxFormulation()
"""Formulation published in the ``omphys.fenicsx`` entry-point group; the model sets the degree."""
