r"""Solve a physics with a manufactured solution and measure the error (``omphys verify``).

ADR 0026, item 5 (verification plan, test 10). For a manufactured solution
:math:`u_m` of the field, the formulation's residual
:math:`F(u; v) = a(u, v) - L(v) + N(u; v)` is shifted by its value at
:math:`u_m`, written from the *strong* operator by the formulation:

.. math::

    F(u; v) - M(v) = 0, \qquad
    M(v) = \int_\Omega R(u_m) v \, dx + \int_{\partial\Omega} b(u_m) v \, ds,

where :math:`R` is the strong residual of the equation and :math:`b` that of
the natural boundary conditions (the outward flux of :math:`u_m` and the
condition's own terms). Dirichlet boundaries, and the boundaries the
verification fixes (``ManufacturedSolution.fixed``), take :math:`u_m`. Then
:math:`u_m` solves the discrete problem's continuous counterpart exactly, and
the error must fall at the rates of the elements. Because :math:`M` comes from
the strong operator, not from the weak form, a sign or a term missing in the
weak form is caught.

A formulation offers this by a method ``manufactured(context, setup, exact, v)``
(:class:`ManufacturedFormulation`); a physics whose formulation lacks it cannot
be verified this way. dolfinx and ufl are imported inside the methods.
"""

from __future__ import annotations

import itertools
from typing import Any, Protocol, runtime_checkable

from omphys.application.ports.simulation import (
    ManufacturedErrors,
    MeshedGeometry,
    SimulationError,
)
from omphys.domain.model import SimulationModel
from omphys.domain.physics import BoundaryConditionKind, FieldRank, PhysicsSetup
from omphys.domain.study import SolverSettings, Stationary
from omphys.domain.verification import ManufacturedSolution
from omphys.infrastructure.engine import engine_missing, single_threaded
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.fenicsx.quadrature import nonlinear_terms

_SOLVES = itertools.count()
"""Numbers the PETSc option prefixes of the solves."""


@runtime_checkable
class ManufacturedFormulation(Protocol):
    """A FEniCSx formulation that can build its manufactured right-hand side."""

    def manufactured(
        self, context: FenicsxContext, setup: PhysicsSetup, exact: Any, v: Any
    ) -> Any:
        """Return the linear form ``M(v) = F(u_m; v)`` written from the strong operator.

        Parameters
        ----------
        context : FenicsxContext
            The context of the physics.
        setup : PhysicsSetup
            The physics.
        exact : Any
            UFL expression of the manufactured solution, in SI units.
        v : Any
            The test function of the field's space.

        Raises
        ------
        SimulationError
            If the physics' settings cannot be verified this way (e.g.
            discontinuous coefficients).
        """
        ...


class FenicsxManufacturedSolver:
    """Implements :class:`~omphys.application.ports.simulation.ManufacturedSolver` with FEniCSx."""

    def errors(
        self, model: SimulationModel, mesh: MeshedGeometry, verification: ManufacturedSolution
    ) -> ManufacturedErrors:
        """Solve the physics with the manufactured solution; return the L2 and H1 errors.

        Raises
        ------
        SimulationError
            If the field is not scalar, the formulation offers no manufactured
            right-hand side, or the solve fails.
        """
        try:
            import numpy as np
            import ufl
            from dolfinx import fem
            from mpi4py import MPI
        except ImportError as error:
            raise engine_missing(error) from error

        from omphys.infrastructure.fenicsx.backend import load_formulation, petsc_options
        from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver, newton_options
        from omphys.infrastructure.fenicsx.submesh import SubMeshView

        setup = model.physics_setup(verification.physics)
        variable = next(v for v in setup.interface.variables if v.name == verification.field)
        if variable.rank is not FieldRank.SCALAR or len(setup.interface.variables) != 1:
            msg = (
                f"physics {setup.label}: omphys verify handles physics with one scalar field "
                "for now"
            )
            raise SimulationError(msg)
        name = str(setup.interface.name)
        formulation = load_formulation(name)
        if not isinstance(formulation, ManufacturedFormulation):
            msg = (
                f"physics type {name} does not offer a manufactured right-hand side, so "
                "omphys verify cannot check it (its module ships its own MMS tests)"
            )
            raise SimulationError(msg)
        if not model.is_whole_domain(setup):
            mesh = SubMeshView(model, mesh, model.regions_of(setup)).meshed
        context = FenicsxContext(model, mesh, setup, Stationary())
        with single_threaded():
            forms = formulation.stationary(context, setup)
            space = forms.space
            u = fem.Function(space)
            terms = nonlinear_terms(formulation, context, setup, u)
            exact = context.value(verification.solution)
            v = ufl.TestFunction(space)
            residual = ufl.action(forms.a, u) - forms.L
            residual = residual - formulation.manufactured(context, setup, exact, v)
            if terms is not None:
                residual = residual + terms.form
                u.x.array[:] = terms.guess
            bcs = [
                context.dirichlet(space, bc.boundaries, verification.solution)
                for bc in setup.boundary_conditions
                if setup.interface.boundary_condition_type(bc.type).kind
                is BoundaryConditionKind.DIRICHLET
            ]
            if verification.fixed:  # --per-term: natural conditions taken out
                bcs.append(context.dirichlet(space, verification.fixed, verification.solution))
            settings = SolverSettings(relative_tolerance=1e-10, absolute_tolerance=1e-300)
            options = newton_options(settings, petsc_options(settings))
            NewtonSolver(residual, u, bcs, options, f"verify_{next(_SOLVES)}_").solve()

        degree = int(space.ufl_element().embedded_superdegree)
        dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 2 * degree + 4})
        difference = u - exact
        comm = context.mesh.comm

        def norm(integrand: Any) -> float:
            local = fem.assemble_scalar(context.form(integrand * dx))
            return float(np.sqrt(comm.allreduce(local, op=MPI.SUM)))

        index_map = space.dofmap.index_map
        return ManufacturedErrors(
            unknowns=int(index_map.size_global * space.dofmap.index_map_bs),
            degree=degree,
            dimension=int(context.mesh.topology.dim),
            l2=norm(difference**2),
            h1=norm(ufl.inner(ufl.grad(difference), ufl.grad(difference))),
        )
