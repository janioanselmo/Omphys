r"""Laminar incompressible flow for FEniCSx: Stokes and Navier-Stokes (ADR 0033).

Weak form, on Taylor-Hood elements (velocity :math:`\mathbf{u}` of degree :math:`k \ge
2`, pressure :math:`p` of degree :math:`k - 1`, inf-sup stable), for every
:math:`(\mathbf{v}, q)` whose :math:`\mathbf{v}` vanishes where the velocity is
prescribed:

.. math::

    \int_\Omega \rho (\mathbf{u} \cdot \nabla) \mathbf{u} \cdot \mathbf{v}
    + 2 \mu \, \boldsymbol{\varepsilon}(\mathbf{u}) : \boldsymbol{\varepsilon}(\mathbf{v})
    - p \, \nabla \cdot \mathbf{v} \, dx
    - \int_{\Gamma_{out}} \mu (\nabla \mathbf{u}^T \mathbf{n}) \cdot \mathbf{v} \, ds
    = \int_\Omega \mathbf{f} \cdot \mathbf{v} \, dx
    - \int_{\Gamma_{out} \cup \Gamma_p} p_0 \, \mathbf{n} \cdot \mathbf{v} \, ds,
    \qquad \int_\Omega q \, \nabla \cdot \mathbf{u} \, dx = 0,

with :math:`(\nabla \mathbf{u}^T \mathbf{n})_i = \partial_i u_j n_j`. The integral over
the outlets turns the natural condition :math:`\boldsymbol{\sigma} \mathbf{n} = -p_0
\mathbf{n}` into the undisturbed outflow :math:`(-p \mathbf{I} + \mu \nabla \mathbf{u})
\mathbf{n} = -p_0 \mathbf{n}` (Heywood, Rannacher and Turek 1996), which Poiseuille
flow satisfies. A ``pressure`` boundary keeps the symmetric stress. The two fields are
two blocks (:class:`~omphys.infrastructure.fenicsx.fields.FieldForms`); Newton's method
starts from the Stokes flow, with the Jacobian UFL derives.

The body force and the viscosity may read the fields of other physics, solved before or in
the same coupled group (a buoyancy, a viscosity that falls with the temperature): both are
data of the flow's equations, in which the other fields are held.

On ``2d_axisymmetric`` models (no swirl) the velocity is :math:`(u_r, u_z)`, the strain
gains :math:`\varepsilon_{\theta\theta} = u_r / r`, the divergence :math:`u_r / r`, and
:math:`u_r = 0` is imposed on the axis, which a regular field requires.

**Transient steps** add :math:`\int_\Omega \rho \, \partial_t \mathbf{u} \cdot \mathbf{v}
\, dx` (also without the convective term: unsteady Stokes flow), with the schemes of
:mod:`~omphys.infrastructure.fenicsx.fields_transient`; the pressure is always taken at
the new instant. The prescribed velocities follow the time, and so does the balance of
their net flow below.

**Essential conditions** share degrees of freedom at edges and corners. They are
applied in the order symmetry and slip, inlets, moving walls, walls at rest, and the
last one holds: a wall at rest always has zero velocity (the lid of a cavity leaves
its two corners at rest).

**Symmetry and slip.** A boundary whose every facet is normal to a coordinate axis
gets the velocity component along that axis fixed at zero. Any other boundary (inclined,
curved) gets :math:`\mathbf{u} \cdot \mathbf{n} = 0` weakly, by Nitsche's method: with
:math:`t(\mathbf{u}, p) = -p + 2 \mu \, \mathbf{n} \cdot \boldsymbol{\varepsilon}(\mathbf{u})
\mathbf{n}`,

.. math::

    - \int_\Gamma t(\mathbf{u}, p) \, \mathbf{v} \cdot \mathbf{n} \, ds
    - \int_\Gamma 2 \mu (\mathbf{n} \cdot \boldsymbol{\varepsilon}(\mathbf{v}) \mathbf{n})
    \, \mathbf{u} \cdot \mathbf{n} \, ds
    + \int_\Gamma \gamma k^2 \frac{\mu}{h} (\mathbf{u} \cdot \mathbf{n})
    (\mathbf{v} \cdot \mathbf{n}) \, ds,
    \qquad - \int_\Gamma q \, \mathbf{u} \cdot \mathbf{n} \, ds.

**Pressure level.** When every boundary prescribes the normal velocity, the pressure
is known up to a constant. The formulation detects it from the assembled system (the
gradient of a constant pressure vanishes in every free row) and returns the pressure
with zero mean, or with the value of ``pressure_point``. The prescribed velocities
must then carry no net flow :math:`Q`. What the interpolation of the data leaves of it,
below :data:`NET_FLOW_TOLERANCE` of the flow through the boundaries, is spread as a
uniform source :math:`Q / |\Omega|` in the continuity equation, so that the discrete
system has a solution; a larger one is an error. A fluid in separate parts, with a solid
between them, has a constant, a level and a balance for each part.

**Periodic sides** (ADR 0052) are inside the fluid: the velocity and the pressure are the
same on both, and the backend eliminates the unknowns of one. The mean pressure gradient is
then a ``body_force``. The equations of the eliminated unknowns count in the rows of those they
follow, what the sides join is one part, and no flow through them enters the balance.

**Boundary quantities.** ``volumetric_flow``, :math:`\int \mathbf{u} \cdot \mathbf{n} \,
ds` (positive leaving), and ``force_<axis>``, the force the fluid exerts on the
boundary, :math:`-\int \boldsymbol{\sigma} \mathbf{n} \, ds`, from the residual of the
momentum equations (drag and lift on a body). At an edge or corner shared by two
boundaries with a given velocity the residual gathers the force on both: it is shared out
by the stress :math:`\boldsymbol{\sigma}(\mathbf{u}_h, p_h) \mathbf{n}` on each.
dolfinx and ufl are imported inside the methods.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.physics import BoundaryCondition, PhysicsSetup
from omphys.domain.shared import Identifier, InvariantViolationError
from omphys.domain.study import LinearSolver, Transient
from omphys.infrastructure.fenicsx import (
    BoundaryIntegrand,
    BoundaryReaction,
    FenicsxContext,
    LinearForms,
    NonlinearTerms,
)
from omphys.infrastructure.fenicsx.elimination import block_elimination
from omphys.infrastructure.fenicsx.fields import FieldForms
from omphys.infrastructure.fenicsx.free_level import bodies, regions_of
from omphys.infrastructure.fenicsx.nonlinear import MAX_PSEUDO_STEPS
from omphys.infrastructure.fenicsx.saddle import SchurForms
from omphys_flow.domain import components
from omphys_flow.domain.laminar_flow import (
    drift_refusal,
    free_boundary_rule,
    periodic_rule,
    pressure_point_refusal,
    property_needs,
    reads_rule,
)

VELOCITY = "velocity"
PRESSURE = "pressure"
FLOW_UNITS = {"m^2": "m^3/s", "m": "m^2/s"}
"""Unit of the volumetric flow, by the unit of the boundary measure."""
FORCE_UNITS = {"m^2": "N", "m": "N/m"}
"""Unit of the boundary force, by the unit of the boundary measure."""
NITSCHE = 10.0
"""Penalty of Nitsche's method, times the square of the velocity degree."""
FLAT = 1.0e-8
"""Deviation of a facet normal from an axis, or of a boundary from a plane, taken as none."""
KERNEL = 1.0e-10
"""Free rows of the gradient of a constant pressure, relative to all, taken as zero."""
HELD = 10.0
"""Penalty of a zero pressure at the outlets, in the preconditioner of the iterative solver."""
NET_FLOW_TOLERANCE = 1.0e-3
"""Largest net flow of the data of a closed domain, relative to the flow through its sides."""


ADVICE = (
    "a finer mesh, a lower Reynolds number (the flow may have no stable steady state at this "
    f"one) or more continuation steps (solver.max_iterations above {MAX_PSEUDO_STEPS})"
)
"""What to try when a stationary Navier-Stokes solve does not converge."""


class FlowFenicsxFormulation:
    """Taylor-Hood finite elements for ``laminar_flow`` (see the module docstring)."""

    supports_axisymmetric = True

    def fields(self, context: FenicsxContext, setup: PhysicsSetup) -> FieldForms:
        """Build the blocks of the velocity and the pressure.

        Raises
        ------
        SimulationError
            For a 1D model, a source or a property that reads what it may not
            (:func:`~omphys_flow.domain.laminar_flow.reads_rule`), a velocity degree below
            2, a ``normal_velocity`` on a
            boundary that is not flat, a ``pressure_point`` where the pressure is
            already fixed, or prescribed velocities with a net flow into a closed
            domain.
        """
        import ufl
        from dolfinx import default_scalar_type, fem

        axes = self.axes(context)
        for rule in (periodic_rule, reads_rule, property_needs):  # the validation calls them too
            for finding in rule(context.model, setup, context.step):
                raise SimulationError(f"physics {setup.label}: {finding.message}", finding.path)
        size = len(axes)
        degree = context.degree
        if degree < 2:
            msg = (
                f"physics {setup.label}: Taylor-Hood elements need a velocity of degree 2 or "
                f"more (discretization: {{degree: 2}}), not {degree}"
            )
            raise SimulationError(msg)
        V = context.function_space(("Lagrange", degree, (size,)))  # noqa: N806
        Q = context.function_space(("Lagrange", degree - 1))  # noqa: N806
        u, v = ufl.TrialFunction(V), ufl.TestFunction(V)
        p, q = ufl.TrialFunction(Q), ufl.TestFunction(Q)
        n = ufl.FacetNormal(context.mesh)
        dx = context.dx()
        zero = fem.Constant(context.mesh, default_scalar_type(0.0))
        mu = context.material_expression("dynamic_viscosity", {})

        a00 = 2 * mu * ufl.inner(self.strain(context, u), self.strain(context, v)) * dx
        a01 = -p * self.divergence(context, v) * dx
        a10 = q * self.divergence(context, u) * dx
        load = zero * v[0] * dx
        for condition in setup.boundary_conditions:
            kind = str(condition.type)
            if kind not in ("outlet", "pressure"):
                continue
            ds = context.ds(condition.boundaries)
            if kind == "outlet":
                a00 += -mu * ufl.dot(ufl.dot(ufl.grad(u).T, n), v) * ds
            if PRESSURE in condition.parameters:
                p0 = context.value(condition.parameters.value(PRESSURE))
                load += -p0 * ufl.dot(n, v) * ds
        for source in setup.sources:
            force = self._vector(context, source, axes)
            if str(source.type) == "gravity":
                force = context.material_field("density") * force
            load += ufl.dot(force, v) * context.dx(source.regions)

        bcs, weak, parts = self._essential(context, setup, V)
        if weak:
            self._note_straight_cells(context, setup, weak)
            ds = context.ds(weak)
            h = context.cell_diameter
            normal_u, normal_v = ufl.dot(u, n), ufl.dot(v, n)

            def stretch(w: Any) -> Any:
                return 2 * mu * ufl.dot(n, ufl.dot(ufl.sym(ufl.grad(w)), n))

            a00 += (
                -stretch(u) * normal_v
                - stretch(v) * normal_u
                + NITSCHE * degree**2 * mu / h * normal_u * normal_v
            ) * ds
            a01 += p * normal_v * ds
            a10 += -q * normal_u * ds

        forms = FieldForms(
            (VELOCITY, PRESSURE),
            [V, Q],
            [[a00, a01], [a10, None]],
            [load, zero * q * dx],
            bcs,
        )
        if setup.option("inertia") == "true":
            rho = context.material_field("density")

            def convection(fields: list[Any]) -> list[Any | None]:
                w = fields[0]
                return [rho * ufl.dot(ufl.dot(ufl.grad(w), w), v) * dx, None]

            def carried(held: list[Any]) -> list[list[Any | None]]:
                moved = rho * ufl.dot(ufl.dot(ufl.grad(u), held[0]), v) * dx
                return [[moved, None], [None, None]]

            forms.nonlinear = convection
            forms.picard = carried
            forms.advice = ADVICE
        if context.step.solver.linear_solver is LinearSolver.ITERATIVE:
            forms.schur = self._schur(context, setup, Q)
        balance = self._pressure_level(context, setup, forms, weak)
        self._describe_free_boundaries(context, setup)
        if isinstance(context.step, Transient):
            forms.mass = [context.material_field("density") * ufl.dot(u, v) * dx, None]

            def update() -> None:
                for part in parts:
                    part.fill()
                if balance is not None:
                    balance()

            if context.time_dependent_conditions:
                forms.update = update
            if any(str(c.variable) == PRESSURE for c in setup.initial_conditions):
                context.notes.append(
                    f"physics {setup.label}: the initial pressure is not used: that of the "
                    "start follows from the initial velocity, the loads and the conditions"
                )
        elif setup.initial_conditions:
            context.notes.append(
                f"physics {setup.label}: a stationary step starts from the Stokes flow; the "
                "initial values are not used"
            )
        return forms

    def stationary(self, context: FenicsxContext, setup: PhysicsSetup) -> LinearForms:
        """Refuse: the physics has two fields, formulated by :meth:`fields`."""
        raise SimulationError(self._only_fields(setup))

    def mass(self, context: FenicsxContext, setup: PhysicsSetup, space: Any) -> Any:
        """Refuse: the mass of the velocity is in the blocks of :meth:`fields`."""
        raise SimulationError(self._only_fields(setup))

    def nonlinear(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> NonlinearTerms | None:
        """Refuse: the convective term is in the blocks of :meth:`fields`."""
        raise SimulationError(self._only_fields(setup))

    @staticmethod
    def _only_fields(setup: PhysicsSetup) -> str:
        return (
            f"physics {setup.label}: velocity and pressure are solved together, on their own, "
            "in a stationary or transient step (ADR 0033)"
        )

    def boundary_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, u: list[Any]
    ) -> list[BoundaryIntegrand | BoundaryReaction]:
        """Return the volumetric flow and the force on each boundary (module docstring)."""
        import ufl

        measure = context.boundary_measure_unit
        velocity, pressure = u
        n = ufl.FacetNormal(context.mesh)
        flow = ufl.dot(velocity, n)
        mu = context.material_expression("dynamic_viscosity", {})
        push = pressure * n - 2 * mu * ufl.dot(ufl.sym(ufl.grad(velocity)), n)  # -sigma n
        items: list[BoundaryIntegrand | BoundaryReaction] = [
            BoundaryIntegrand("volumetric_flow", FLOW_UNITS[measure], flow)
        ]
        items.extend(
            BoundaryReaction(f"force_{axis}", FORCE_UNITS[measure], component=i, density=push)
            for i, axis in enumerate(self.axes(context))
        )
        return items

    def _schur(self, context: FenicsxContext, setup: PhysicsSetup, space: Any) -> SchurForms:
        """Return what the iterative solver needs of the pressure (ADR 0077).

        The velocity is free on the boundaries where nothing gives its normal component.
        """
        import ufl

        p, q = ufl.TrialFunction(space), ufl.TestFunction(space)
        dx = context.dx()
        mu = context.material_expression("dynamic_viscosity", {})
        inertia = setup.option("inertia") == "true"
        timed = isinstance(context.step, Transient)
        rho = context.material_field("density") if inertia or timed else 1.0

        def transport(velocity: Any) -> Any:
            entering = ufl.min_value(ufl.dot(velocity, ufl.FacetNormal(context.mesh)), 0)
            inflow = entering * p * q * context.ds(context.outer_faces())
            return ufl.dot(velocity, ufl.grad(p)) * q * dx - inflow

        held = {
            name
            for condition in setup.boundary_conditions
            if str(condition.type) in ("wall", "inlet_velocity", "symmetry", "slip")
            for name in condition.boundaries
        }
        free = [name for name in context.outer_faces() if name not in held]
        laplacian = 1 / rho * ufl.inner(ufl.grad(p), ufl.grad(q)) * dx
        if free:
            laplacian += HELD / (rho * context.cell_diameter) * p * q * context.ds(free)
        return SchurForms(
            laplacian=laplacian,
            mass=p * q * dx,
            viscous=1 / mu * p * q * dx,
            transport=transport if inertia else None,
            tolerance=context.step.solver.relative_tolerance,
        )

    # -------------------------------------------------------------- operators

    def axes(self, context: FenicsxContext) -> tuple[str, ...]:
        """Names of the velocity components in the model's space.

        Raises
        ------
        SimulationError
            For a 1D model.
        """
        try:
            return components(context.model.geometry.space)
        except InvariantViolationError as error:
            raise SimulationError(f"physics {context.setup.label}: {error}") from error

    def strain(self, context: FenicsxContext, u: Any) -> Any:
        """Rate of strain, in 1/s; 3x3 with the hoop term ``u_r / r`` when axisymmetric."""
        import ufl

        e = ufl.sym(ufl.grad(u))
        if not context.axisymmetric:
            return e
        hoop = u[0] / context.radius
        return ufl.as_matrix([[e[0, 0], e[0, 1], 0], [e[1, 0], e[1, 1], 0], [0, 0, hoop]])

    def divergence(self, context: FenicsxContext, u: Any) -> Any:
        """Divergence, in 1/s, with ``u_r / r`` when axisymmetric."""
        import ufl

        return ufl.tr(self.strain(context, u))

    @staticmethod
    def _vector(context: FenicsxContext, source: Any, axes: tuple[str, ...]) -> Any:
        """UFL vector of a source's components; those left out are zero."""
        import ufl

        prefix = "acceleration" if str(source.type) == "gravity" else "force_density"
        p = source.parameters
        return ufl.as_vector(
            [
                context.value(p.value(f"{prefix}_{a}")) if f"{prefix}_{a}" in p else 0.0
                for a in axes
            ]
        )

    # ---------------------------------------------------- essential conditions

    def _essential(
        self, context: FenicsxContext, setup: PhysicsSetup, space: Any
    ) -> tuple[list[Any], list[Identifier], list[_Part]]:
        """Dirichlet conditions in the order they hold, boundaries with weak slip, parts in time.

        The parts are what the conditions are filled from again when the time changes.
        """
        parts: list[_Part] = []
        planes: list[Any] = []
        inlets: list[Any] = []
        moving: list[Any] = []
        still: list[Any] = []
        weak: list[Identifier] = []
        for condition in setup.boundary_conditions:
            kind = str(condition.type)
            if kind in ("symmetry", "slip"):
                for name in condition.boundaries:
                    facets = self._facets_by_axis(context, name)
                    if facets is None:
                        weak.append(name)
                        continue
                    planes.extend(
                        _zero_component(context, space, axis, found)
                        for axis, found in enumerate(facets)
                    )
            elif kind == "inlet_velocity" and "normal_velocity" in condition.parameters:
                inlets.extend(
                    self._normal_inlet(context, setup, space, condition, name, parts)
                    for name in condition.boundaries
                )
            elif kind == "inlet_velocity":
                inlets.append(self._prescribed(context, space, condition, "velocity", parts))
            elif kind == "wall":
                bc = self._prescribed(context, space, condition, "wall_velocity", parts)
                (moving if condition.parameters.names else still).append(bc)
        if context.axisymmetric:
            planes.append(_axis_condition(context, space))
        return [*planes, *inlets, *moving, *still], weak, parts

    def _prescribed(
        self,
        context: FenicsxContext,
        space: Any,
        condition: BoundaryCondition,
        prefix: str,
        parts: list[_Part],
    ) -> Any:
        """Fix the whole velocity on some boundaries; components left out are zero."""
        from dolfinx import fem

        prescribed = fem.Function(space)
        p = condition.parameters
        for index, axis in enumerate(self.axes(context)):
            if f"{prefix}_{axis}" in p:
                part = _Part(prescribed, *_component(space, index))
                what = f"{condition.type} {prefix}_{axis}"
                value = p.value(f"{prefix}_{axis}")
                context.interpolate(part.source, value, what, follow_time=True)
                part.fill()
                parts.append(part)
        dofs = context.boundary_dofs(space, condition.boundaries)
        return fem.dirichletbc(prescribed, dofs)

    def _normal_inlet(
        self,
        context: FenicsxContext,
        setup: PhysicsSetup,
        space: Any,
        condition: BoundaryCondition,
        name: Identifier,
        parts: list[_Part],
    ) -> Any:
        """Fix the velocity ``-U n`` on a flat boundary."""
        from dolfinx import fem

        normal, area = _mean_normal(context, name)
        if not _is_flat(normal) or area == 0:
            msg = (
                f"physics {setup.label}: normal_velocity needs a flat boundary, and {name} is "
                "not; give the velocity by component (velocity_x, ...)"
            )
            raise SimulationError(msg)
        prescribed = fem.Function(space)
        for index, component in enumerate(normal):
            part = _Part(prescribed, *_component(space, index), -component)
            speed = condition.parameters.value("normal_velocity")
            context.interpolate(
                part.source, speed, "inlet_velocity normal_velocity", follow_time=True
            )
            part.fill()
            parts.append(part)
        return fem.dirichletbc(prescribed, context.boundary_dofs(space, [name]))

    @staticmethod
    def _facets_by_axis(context: FenicsxContext, name: Identifier) -> list[Any] | None:
        """Facets of a boundary normal to each axis; ``None`` if some is normal to none."""
        import numpy as np
        from dolfinx.cpp.mesh import cell_normals
        from mpi4py import MPI

        mesh = context.mesh
        fdim = context.dimension - 1
        facets = context.facet_tags.find(context.facet_tag(name)).astype(np.int32)
        mesh.topology.create_connectivity(fdim, context.dimension)
        size = mesh.geometry.dim
        normals = np.abs(cell_normals(mesh._cpp_object, fdim, facets)).reshape(-1, 3)[:, :size]
        aligned = normals > 1 - FLAT
        straight = bool(aligned.any(axis=1).all())
        if not mesh.comm.allreduce(straight, op=MPI.LAND):
            return None
        if mesh.geometry.cmaps[0].degree > 1 and _curved_off_axis(context, name):
            return None  # cell_normals sees the vertices only (mesh.geometric_order: 2)
        return [facets[aligned[:, axis]] for axis in range(size)]

    # --------------------------------------------------------- pressure level

    def _pressure_level(
        self,
        context: FenicsxContext,
        setup: PhysicsSetup,
        forms: FieldForms,
        weak: list[Identifier],
    ) -> Callable[[], None] | None:
        """Mark a pressure known up to a constant, balance the data and choose the level.

        Before that, find what the periodic sides tie together (ADR 0052); ``weak`` are the
        boundaries whose normal velocity is zero weakly.

        Returns what balances the data again when the time changes, if anything.

        Raises
        ------
        SimulationError
            If the prescribed velocities have a net flow, a ``pressure_point`` is
            given where a boundary already fixes the pressure, or nothing holds back a steady
            periodic flow.
        """
        point = next(
            (c for c in setup.boundary_conditions if str(c.type) == "pressure_point"), None
        )
        forms.constraint = block_elimination(context, forms.spaces, forms.bcs)
        parts = _FluidParts(context, setup, forms)
        if forms.constraint is not None and not isinstance(context.step, Transient):
            parts.require_hold(weak)
        held = None  # the part that has the point
        if point is not None:
            p = point.parameters
            if parts.free.any():
                where = tuple(p.value(f"point_{a}") for a in self.axes(context))
                located = _locate(context, setup, where)
                held = parts.at(located)
            if held is None or not parts.free[held]:
                for finding in free_boundary_rule(context.model, setup, context.step):
                    raise SimulationError(finding.message, finding.path)
                fixed_by = "a boundary (an outlet, a pressure, or one without a condition)"
                msg = f"physics {setup.label}: {pressure_point_refusal(fixed_by)}"
                raise SimulationError(msg)
        if not parts.free.any():
            return None
        parts.balance()
        forms.constant = 1
        if len(parts.free) > 1:
            forms.constant_parts = parts.unknowns()
        note = parts.note(held)
        if note:
            context.notes.append(f"physics {setup.label}: {note}")
        if held is None:
            forms.settle = lambda u: parts.settle(u[1])
            return parts.balance
        level = p.value(PRESSURE).si_value if PRESSURE in p else 0.0  # type: ignore[union-attr]

        def settle(u: list[Any]) -> None:
            parts.settle(u[1], held, level - float(located.evaluate(u[1])[0, 0]))

        forms.settle = settle
        return parts.balance

    @staticmethod
    def _note_straight_cells(
        context: FenicsxContext, setup: PhysicsSetup, weak: list[Identifier]
    ) -> None:
        """Note the curved slip boundaries meshed with straight cells (first order only)."""
        if context.mesh.geometry.cmaps[0].degree > 1:
            return
        bent = [str(b) for b in weak if not _is_flat(_mean_normal(context, b)[0])]
        if bent:
            context.notes.append(
                f"physics {setup.label}: slip or symmetry on {', '.join(bent)}, which is not "
                "flat: straight cells hold the fluid back at their corners; use "
                "mesh.geometric_order: 2"
            )

    @staticmethod
    def _describe_free_boundaries(context: FenicsxContext, setup: PhysicsSetup) -> None:
        """Note the outer boundaries left without a condition, which are free of stress."""
        given = {
            b
            for c in setup.boundary_conditions
            if str(c.type) != "pressure_point"
            for b in c.boundaries
        }
        given |= _periodic_sides(context)
        free = [str(b) for b in context.outer_faces() if b not in given]
        if free:
            context.notes.append(
                f"physics {setup.label}: no condition on {', '.join(free)}: free of stress, so "
                "the fluid may cross there (a solid wall needs the condition wall)"
            )


@dataclass(frozen=True, slots=True)
class _Part:
    """One component of a prescribed velocity: ``factor`` times ``source`` on ``dofs``."""

    target: Any
    source: Any
    dofs: Any
    factor: float = 1.0

    def fill(self) -> None:
        """Copy the current values of the source."""
        self.target.x.array[self.dofs] = self.factor * self.source.x.array


def _component(space: Any, index: int) -> tuple[Any, Any]:
    """Return a function on one velocity component's space, and its map to ``space``."""
    import numpy as np
    from dolfinx import fem

    collapsed, dofs = space.sub(index).collapse()
    return fem.Function(collapsed), np.asarray(dofs, dtype=np.int64)


def _zero_component(context: FenicsxContext, space: Any, index: int, facets: Any) -> Any:
    """Fix one velocity component at zero on some facets."""
    from dolfinx import fem

    sub = space.sub(index)
    zero, _ = _component(space, index)
    dofs = fem.locate_dofs_topological((sub, zero.function_space), context.dimension - 1, facets)
    return fem.dirichletbc(zero, dofs, sub)


def _axis_condition(context: FenicsxContext, space: Any) -> Any:
    """Fix the radial velocity at zero on the axis of an axisymmetric model."""
    import numpy as np
    from dolfinx import mesh as dmesh
    from mpi4py import MPI

    x = context.mesh.geometry.x
    largest = context.mesh.comm.allreduce(float(x[:, 0].max(initial=0.0)), op=MPI.MAX)
    facets = dmesh.locate_entities_boundary(
        context.mesh, context.dimension - 1, lambda y: np.isclose(y[0], 0, atol=1e-10 * largest)
    )
    return _zero_component(context, space, 0, facets)


def _integral(context: FenicsxContext, form: Any) -> float:
    """Assemble a scalar UFL form, summed over the processes."""
    return _total(context, context.form(form))


def _total(context: FenicsxContext, compiled: Any) -> float:
    """Assemble a compiled scalar form, summed over the processes."""
    from dolfinx import fem
    from mpi4py import MPI

    local = float(fem.assemble_scalar(compiled))
    return float(context.mesh.comm.allreduce(local, op=MPI.SUM))


def _plain_measure(context: FenicsxContext, name: Identifier) -> Any:
    """Return the measure of a boundary for its shape: no ``2 pi r``, a few points per facet.

    On curved cells the normal is not a polynomial, and the degree UFL estimates for it
    takes minutes to compile.
    """
    import ufl

    tag, data = context.exterior_subdomain(name)
    metadata = {"quadrature_degree": 4}
    return ufl.Measure("ds", domain=context.mesh, subdomain_data=data, metadata=metadata)(tag)


def _periodic_sides(context: FenicsxContext) -> set[Identifier]:
    """Return the boundaries of the periodic constraints of the flow (ADR 0052)."""
    constraints = context.model.constraints_of(context.setup.label)
    return {name for c in constraints for name in c.boundaries}


def _is_flat(normal: list[float]) -> bool:
    """Whether a mean normal has unit length, so the normal is the same everywhere."""
    return abs(sum(c * c for c in normal) - 1) <= FLAT


def _mean_normal(context: FenicsxContext, name: Identifier) -> tuple[list[float], float]:
    """Mean outward normal of a boundary (a unit vector only if it is flat) and its area."""
    import ufl

    n = ufl.FacetNormal(context.mesh)
    ds = _plain_measure(context, name)
    one = ufl.dot(n, n)
    area = _integral(context, one * ds)
    if area == 0:
        return [0.0] * len(n), area
    return [_integral(context, n[i] * ds) / area for i in range(len(n))], area


def _curved_off_axis(context: FenicsxContext, name: Identifier) -> bool:
    """Whether the normal leaves the coordinate axes somewhere on a boundary."""
    import ufl

    n = ufl.FacetNormal(context.mesh)
    ds = _plain_measure(context, name)
    off = _integral(context, (1 - sum(n[i] ** 4 for i in range(len(n)))) * ds)
    return abs(off) > FLAT * _integral(context, ufl.dot(n, n) * ds)


class _FluidParts:
    """The separate parts of the fluid, and those whose pressure is known up to a constant.

    A part is made of the cells joined by shared unknowns of the pressure
    (:func:`~omphys.infrastructure.fenicsx.free_level.bodies`), or by a periodic constraint,
    whose sides are then inside the fluid: no flow is counted through them. Its pressure is
    *free* when a constant one has no gradient in any free row of the momentum equations of
    the part.

    Parameters
    ----------
    context, setup, forms
        The assembled flow; a source is added to the continuity equation, ``forms.L[1]``,
        if the pressure of some part is free.

    Attributes
    ----------
    free : array of bool
        The parts whose pressure is free. Every process has the same.
    """

    def __init__(self, context: FenicsxContext, setup: PhysicsSetup, forms: FieldForms) -> None:
        import numpy as np
        import ufl
        from dolfinx import fem, la
        from mpi4py import MPI

        self._context, self._label, self._bcs = context, setup.label, forms.bcs
        V, Q = forms.spaces  # noqa: N806
        self._ties = forms.constraint
        self._labels, count = bodies(Q)
        if self._ties is not None:
            count = self._join(Q, count)
        self._cells = self._labels[Q.dofmap.list[:, 0]]
        self._chosen = fem.Function(Q)  # 1 on a part, 0 on the others
        self._chosen.x.array[:] = 1.0
        vector = fem.assemble_vector(context.form(ufl.action(forms.a[0][1], self._chosen)))
        vector.scatter_reverse(la.InsertMode.add)
        fixed = fem.Function(V)
        for bc in forms.bcs:
            fixed.x.array[bc.dof_indices()[0]] = 1.0
        fixed.x.scatter_reverse(la.InsertMode.add)
        size = V.dofmap.index_map_bs
        owned = V.dofmap.index_map.size_local * size
        of_node = np.zeros(len(fixed.x.array) // size, dtype=np.int64)  # the part of each
        of_node[V.dofmap.list] = self._cells[:, None]
        of_row = np.repeat(of_node, size)[:owned]
        values = vector.array[:owned]
        largest, left = np.zeros(count), np.zeros(count)
        np.maximum.at(largest, of_row, np.abs(values))
        unknown = fixed.x.array[:owned] == 0
        self._fixed = of_row, ~unknown, size
        if self._ties is not None:  # the equations of the slaves are in those of their masters
            values = self._ties.gather(0, values)
        np.maximum.at(left, of_row[unknown], np.abs(values[unknown]))
        for found in (largest, left):
            context.mesh.comm.Allreduce(MPI.IN_PLACE, found, op=MPI.MAX)
        self.free = left <= KERNEL * largest
        if not self.free.any():
            return
        self._lift, self._source, self._still = fem.Function(V), fem.Function(Q), fem.Function(Q)
        n = ufl.FacetNormal(context.mesh)
        inside = _periodic_sides(context)
        names = [name for name in context.outer_faces() if name not in inside]
        integrands = [ufl.action(ufl.action(forms.a[1][0], self._lift), self._chosen)]
        if names:  # none, with every side periodic
            ds = context.ds(names)
            integrands += [
                abs(ufl.dot(self._lift, n)) * self._chosen * ds,
                ufl.sqrt(ufl.dot(self._lift, self._lift)) * self._chosen * ds,  # tangential too
            ]
        self._flows = [context.form(f) for f in integrands]
        self._volumes = self._over_parts([context.form(self._chosen * context.dx())])[:, 0]
        self._pressure = fem.Function(Q)
        self._level = [context.form(self._pressure * self._chosen * context.dx())]
        forms.L[1] = self._source * ufl.TestFunction(Q) * context.dx()

    def _join(self, space: Any, count: int) -> int:
        """Join the parts that a periodic constraint ties together; return their number."""
        import numpy as np
        from dolfinx import fem

        assert self._ties is not None
        root = list(range(count))
        pairs: set[tuple[int, int]] = set()
        still = fem.Function(self._ties.spaces[0])
        for part in range(count):  # where the slaves follow a node of the part
            mark = fem.Function(space)
            mark.x.array[:] = self._labels == part
            self._ties.complete([still, mark], offset=False)
            slaves = self._ties.slaves[1]
            touched = self._labels[slaves[mark.x.array[slaves] > 0.5]]
            pairs.update((part, int(other)) for other in np.unique(touched))
        for a, b in sorted(set().union(*self._context.mesh.comm.allgather(pairs))):
            low, high = sorted((root[a], root[b]))
            root = [low if r == high else r for r in root]
        _, joined = np.unique(root, return_inverse=True)
        self._labels = np.asarray(joined).reshape(-1)[self._labels]
        return int(joined.max()) + 1

    def require_hold(self, weak: list[Identifier]) -> None:
        """Refuse a steady periodic flow in which a part of the fluid may drift (ADR 0052).

        A uniform velocity has no stress and no net flow through periodic sides. It is not a
        solution if some component is prescribed, if it crosses a boundary of ``weak``, where
        the normal velocity is zero, or if a rotational constraint turns it.

        Raises
        ------
        SimulationError
            If a uniform velocity is left free in some part.
        """
        import numpy as np
        import ufl
        from mpi4py import MPI

        context = self._context
        of_row, fixed, size = self._fixed
        count = len(self.free)
        held = np.zeros((count, size, size))
        axis = np.arange(len(of_row)) % size
        np.maximum.at(held, (of_row[fixed], axis[fixed], axis[fixed]), 1.0)
        context.mesh.comm.Allreduce(MPI.IN_PLACE, held, op=MPI.MAX)
        constraints = context.model.constraints_of(self._label)
        for constraint in constraints:
            turn = np.array(constraint.transform.affine(), dtype=float).reshape(4, 4)
            change = np.eye(size) - turn[:size, :size]
            held += change.T @ change
        if weak:
            n = ufl.FacetNormal(context.mesh)
            ds = [_plain_measure(context, name) for name in weak]
            area = _integral(context, sum(ufl.dot(n, n) * d for d in ds))
            forms = [
                context.form(sum(n[i] * n[j] * self._chosen * d for d in ds))
                for i in range(size)
                for j in range(size)
            ]
            for part in range(count):
                self._chosen.x.array[:] = self._labels == part
                crossed = [_total(context, form) / area for form in forms]
                held[part] += np.reshape(crossed, (size, size))
            self._chosen.x.array[:] = 1.0
        for matrix in held:
            values, vectors = np.linalg.eigh(matrix)
            if values[0] <= FLAT:
                names = ", ".join(str(c.name) for c in constraints)
                along = ", ".join(f"{v:.3g}" for v in vectors[:, 0] + 0.0)
                msg = drift_refusal(names, f"move along ({along})")
                raise SimulationError(f"physics {self._label}: {msg}")

    def _over_parts(self, compiled: list[Any]) -> Any:
        """Return the integrals of compiled forms over each free part: (part, form)."""
        import numpy as np

        found = np.zeros((len(self.free), len(compiled)))
        for part in np.flatnonzero(self.free):
            self._chosen.x.array[:] = self._labels == part
            found[part] = [_total(self._context, form) for form in compiled]
        return found

    def at(self, located: Any) -> int:
        """Return the part that has a located point."""
        self._chosen.x.array[:] = self._labels
        return round(float(located.evaluate(self._chosen)[0, 0]))

    def unknowns(self) -> list[Any]:
        """Return the local unknowns of the pressure in each free part."""
        import numpy as np

        return [np.flatnonzero(self._labels == part) for part in np.flatnonzero(self.free)]

    def balance(self) -> None:
        """Spread the round-off and interpolation net flow of the data over each free part.

        Raises
        ------
        SimulationError
            If the velocities prescribed around a part have a net flow.
        """
        for bc in self._bcs:
            bc.set(self._lift.x.array)
        self._lift.x.scatter_forward()
        if self._ties is not None:  # and what the slaves take from the prescribed values
            self._ties.refresh()
            self._ties.complete([self._lift, self._still])
        self._source.x.array[:] = 0.0
        for part, (net, *sizes) in enumerate(self._over_parts(self._flows)):
            if not self.free[part]:
                continue
            through, along = sizes or (0.0, 0.0)
            if abs(net) > NET_FLOW_TOLERANCE * through + KERNEL * along:
                unit = FLOW_UNITS[self._context.boundary_measure_unit]
                where = "" if self._ties is None else " that is not periodic"
                where += (
                    f" of one part of the fluid ({self._names(part)})" if self._several else ""
                )
                msg = (
                    f"physics {self._label}: every boundary{where} prescribes the velocity, and "
                    f"together they leave a net flow of {net:.6g} {unit} out of an "
                    "incompressible fluid; make them balance or give an outlet"
                )
                raise SimulationError(msg)
            self._source.x.array[self._labels == part] = net / self._volumes[part]

    def settle(self, pressure: Any, held: int | None = None, by: float = 0.0) -> None:
        """Give each free part zero mean; add ``by`` instead to the part ``held``."""
        self._pressure.x.array[:] = pressure.x.array
        integrals = self._over_parts(self._level)[:, 0]
        for part, integral in enumerate(integrals):
            if self.free[part]:
                shift = by if part == held else -integral / self._volumes[part]
                pressure.x.array[self._labels == part] += shift

    @property
    def _several(self) -> bool:
        return len(self.free) > 1

    def _names(self, part: int) -> str:
        """Return the regions of a part."""
        return ", ".join(regions_of(self._context, self._cells == part))

    def note(self, held: int | None) -> str:
        """Say which pressures have an arbitrary level; empty if there is none."""
        import numpy as np

        others = "" if self._ties is None else " that is not periodic"
        if not self._several:
            return (
                ""
                if held is not None
                else (
                    f"every boundary{others} prescribes the velocity, so the "
                    "pressure is known up to a constant: it is given with zero mean (set its "
                    "level with pressure_point)"
                )
            )
        zero = [int(part) for part in np.flatnonzero(self.free) if part != held]
        if not zero:
            return ""
        names = "; ".join(sorted([self._names(part) for part in zero]))
        return (
            f"the fluid is in {len(self.free)} separate parts, and in {len(zero)} of them "
            f"({names}) every boundary{others} prescribes the velocity, so the pressure is "
            "known up to a constant of its own: it is given with zero mean over the part "
            "(pressure_point sets the level of one)"
        )


def _locate(context: FenicsxContext, setup: PhysicsSetup, where: tuple[Any, ...]) -> Any:
    """Locate the point of ``pressure_point`` on the physics' mesh.

    Raises
    ------
    SimulationError
        If the point is outside the fluid.
    """
    from omphys.domain.results import PointProbe
    from omphys.infrastructure.fenicsx.probes import ProbePoints

    probe = PointProbe(Identifier("pressure_point"), where)
    try:
        return ProbePoints(context.mesh, (probe,), context.model.geometry.space)
    except SimulationError as error:
        msg = f"physics {setup.label}: pressure_point is outside the fluid: {error}"
        raise SimulationError(msg) from error


FLOW_FENICSX = FlowFenicsxFormulation()
"""The formulation of ``laminar_flow``."""
