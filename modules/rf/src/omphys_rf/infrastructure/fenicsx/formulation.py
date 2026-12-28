r"""FEniCSx weak form of time-harmonic electromagnetic waves (ADR 0072).

Find :math:`\mathbf{E}` in the complex Nédélec space of the first kind, with
:math:`\mathbf{n} \times \mathbf{E} = 0` on the electric conductors, such that for every
:math:`\mathbf{v}` of that space

.. math::

    \int \mu_r^{-1} \nabla \times \mathbf{E} \cdot \nabla \times \mathbf{v} \, dx
    - k_0^2 \int \varepsilon' \mathbf{E} \cdot \mathbf{v} \, dx
    + j \int \left( k_0^2 \varepsilon'' + \omega \mu_0 \sigma \right)
      \mathbf{E} \cdot \mathbf{v} \, dx
    = -j \omega \mu_0 \int \mathbf{J} \cdot \mathbf{v} \, dx .

The boundary term :math:`\int (\mathbf{n} \times \mu_r^{-1} \nabla \times \mathbf{E}) \cdot
\mathbf{v} \, ds` is zero on a magnetic conductor. No factor is conjugated, so the matrix is
symmetric; the core solves for the real and imaginary parts as two real fields
(:mod:`omphys.infrastructure.fenicsx.complex_forms`). dolfinx and ufl are imported inside the
methods.
"""

from __future__ import annotations

from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.physics import PhysicsSetup
from omphys.infrastructure.fenicsx import FenicsxContext, LinearForms, NonlinearTerms
from omphys.infrastructure.fenicsx.complex_forms import ComplexPair, complex_blocks
from omphys.infrastructure.fenicsx.context import (
    BoundaryIntegrand,
    BoundaryReaction,
    DerivedField,
    StateQuantity,
)
from omphys.infrastructure.fenicsx.coupling import RegionIntegrand
from omphys.infrastructure.fenicsx.fields import FieldForms
from omphys_rf.domain.electromagnetic_waves import (
    AXES,
    CURRENT_IMAG,
    CURRENT_REAL,
    ELECTROMAGNETIC_WAVES,
    currents_of,
    open_boundary_refusal,
    ports_of,
)
from omphys_rf.infrastructure.fenicsx.boundaries import (
    absorbing_notes,
    read_sheets,
    sheet_forms,
    wall_notes,
)
from omphys_rf.infrastructure.fenicsx.layers import inside_layers, on_a_layer, read_layers
from omphys_rf.infrastructure.fenicsx.medium import Medium
from omphys_rf.infrastructure.fenicsx.ports import port_forms, port_quantities, read_ports
from omphys_rf.infrastructure.fenicsx.resolution import resolution_note

REAL, IMAG = (str(v.name) for v in ELECTROMAGNETIC_WAVES.variables)


class WavesFenicsxFormulation:
    """Nédélec elements for ``electromagnetic_waves`` (see the module docstring)."""

    def fields(self, context: FenicsxContext, setup: PhysicsSetup) -> FieldForms:
        """Build the blocks of the real and imaginary parts.

        Raises
        ------
        SimulationError
            For what the rules of the physics refuse, or an outer facet without a condition.
        """
        import ufl

        self._check(context, setup)
        medium = Medium.of(context, setup)
        stiffness, storage, loss = 1 / medium.permeability, medium.storage, medium.loss
        layers = read_layers(context, setup, medium)
        free = [r for r in context.regions() if layers is None or r not in layers.regions]
        dx = context.dx(free)
        context.notes.append(resolution_note(context, setup, medium.k_squared))
        context.notes.extend(wall_notes(context, setup, medium))
        ports = read_ports(context, setup, medium)
        sheets = read_sheets(context, setup, medium)

        def a(u: Any, v: Any) -> ComplexPair:
            mass = ufl.inner(u, v)
            volume = ComplexPair(
                (stiffness * ufl.inner(ufl.curl(u), ufl.curl(v)) - storage * mass) * dx,
                None if loss is None else loss * mass * dx,
            )
            around = port_forms(context, ports, u, v)[0] + sheet_forms(context, sheets, u, v)
            if layers is not None:
                volume += layers.integrand(medium, u, v) * layers.measure(context)
            return volume + around

        def load(v: Any) -> ComplexPair:
            total = port_forms(context, ports, None, v)[1]
            for _, source in currents_of(setup):
                current = ComplexPair(
                    *(self._vector(context, source, p) for p in (CURRENT_REAL, CURRENT_IMAG))
                )
                drive = ComplexPair(None, -medium.omega_mu) * current  # -j omega mu_0 J
                over = context.dx(source.regions)
                total += drive.product(ufl.inner, v) * over
            return total

        space = context.function_space(("N1curl", context.degree))
        blocks = complex_blocks(space, a, load)
        return FieldForms(
            (REAL, IMAG),
            blocks.spaces,
            blocks.a,
            blocks.L,
            self._conductors(context, setup, blocks.spaces),
            symmetric=True,
        )

    def derived_fields(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[DerivedField]:
        r"""Return ``electric_field_norm`` (V/m) and ``dissipated_power_density`` (W/m^3).

        The norm of the complex peak value, :math:`\sqrt{|\mathbf{E}_r|^2 + |\mathbf{E}_i|^2}`,
        and, if some material has losses, the heat of :meth:`loss_density`. Both are
        interpolated cell by cell in discontinuous Lagrange elements of the degree of the
        field, since the normal component of the field and the losses jump between materials.
        """
        import ufl
        from dolfinx import fem

        parts = (context.solved[REAL], context.solved[IMAG])
        space = fem.functionspace(context.mesh, ("DG", context.degree))

        def nodal(expression: Any) -> Any:
            function = fem.Function(space)
            function.interpolate(fem.Expression(expression, space.element.interpolation_points))
            return function

        norm = nodal(ufl.sqrt(sum(ufl.inner(part, part) for part in parts)))
        found = [DerivedField("electric_field_norm", "V/m", norm)]
        if (density := self.loss_density(context, setup, *parts)) is not None:
            found.append(DerivedField("dissipated_power_density", "W/m^3", nodal(density)))
        return found

    def loss_density(
        self, context: FenicsxContext, setup: PhysicsSetup, real: Any, imag: Any
    ) -> Any | None:
        """Return the heat of the field, in W/m^3 as UFL; ``None`` if no material has losses.

        ``(omega eps_0 eps'' + sigma) |E|^2 / 2``: the mean over a period, which the coupling
        ``electromagnetic_heating`` puts into a temperature. Zero in matched layers, where the
        field is not that of the medium.
        """
        density = Medium.of(context, setup).loss_density(real, imag)
        inside = None if density is None else inside_layers(context, setup)
        return density if inside is None else (1 - inside) * density

    def region_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[RegionIntegrand]:
        """Return ``dissipated_power`` (W), the integral of :meth:`loss_density` per region.

        With matched layers, also ``outgoing_power`` (W), what each of them takes from the wave.
        """
        del u
        parts = (context.solved[REAL], context.solved[IMAG])
        density = self.loss_density(context, setup, *parts)
        found = [] if density is None else [RegionIntegrand("dissipated_power", "W", density)]
        medium = Medium.of(context, setup)
        if (layers := read_layers(context, setup, medium)) is not None:
            found.append(
                RegionIntegrand("outgoing_power", "W", layers.absorbed(context, medium, *parts))
            )
        return found

    def scalar_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[StateQuantity]:
        """Return the S-parameters (:mod:`omphys_rf.infrastructure.fenicsx.ports`).

        It also notes the absorbing boundaries that send a part of the wave back.
        """
        parts = (context.solved[REAL], context.solved[IMAG])
        medium = Medium.of(context, setup)
        sheets = read_sheets(context, setup, medium)
        sheets = [sheet for sheet in sheets if not on_a_layer(context, setup, sheet.name)]
        context.notes.extend(absorbing_notes(context, setup, medium, sheets, *parts))
        if not ports_of(setup):
            return []
        return port_quantities(context, setup, read_ports(context, setup, medium), *parts)

    def boundary_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[BoundaryIntegrand | BoundaryReaction]:
        """Return the power (W) that leaves by the absorbing boundaries and that the walls take."""
        import ufl

        medium = Medium.of(context, setup)
        normal = ufl.FacetNormal(context.mesh)
        taken: dict[bool, dict[str, Any]] = {False: {}, True: {}}
        for sheet in read_sheets(context, setup, medium):
            taken[sheet.metal][str(sheet.name)] = sheet.taken(medium, normal, *u)
        names = {False: "outgoing_power", True: "wall_dissipated_power"}
        return [BoundaryIntegrand(names[metal], "W", by) for metal, by in taken.items() if by]

    def wall_loss(
        self, context: FenicsxContext, setup: PhysicsSetup, real: Any, imag: Any, normal: Any
    ) -> dict[str, Any]:
        """Return the power the walls take, in W/m^2 as UFL, by the name of the boundary.

        ``normal`` is the normal of the mesh it is integrated on: that of the temperature, for
        the coupling ``electromagnetic_heating``.
        """
        medium = Medium.of(context, setup)
        return {
            str(sheet.name): sheet.taken(medium, normal, real, imag)
            for sheet in read_sheets(context, setup, medium)
            if sheet.metal
        }

    def stationary(self, context: FenicsxContext, setup: PhysicsSetup) -> LinearForms:
        """Refuse: the physics has two fields, formulated by :meth:`fields`."""
        raise SimulationError(self._only_fields(setup))

    def mass(self, context: FenicsxContext, setup: PhysicsSetup, space: Any) -> Any:
        """Refuse: the fields are phasors, without a time derivative."""
        raise SimulationError(self._only_fields(setup))

    def nonlinear(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> NonlinearTerms | None:
        """Refuse: the physics has two fields, formulated by :meth:`fields`."""
        raise SimulationError(self._only_fields(setup))

    @staticmethod
    def _only_fields(setup: PhysicsSetup) -> str:
        return (
            f"physics {setup.label}: the real and imaginary parts of the electric field are "
            "solved together, in a stationary step (ADR 0072)"
        )

    @staticmethod
    def _check(context: FenicsxContext, setup: PhysicsSetup) -> None:
        """Refuse what the validation refuses, and an outer facet without a condition."""
        import numpy as np
        from dolfinx import mesh
        from mpi4py import MPI

        interface = setup.interface
        found = [f for r in interface.rules for f in r(setup, context.model.geometry.space)]
        found += [f for r in interface.step_rules for f in r(setup, context.step)]
        found += [f for r in interface.model_rules for f in r(context.model, setup, context.step)]
        for finding in found:
            raise SimulationError(f"physics {setup.label}: {finding.message}", finding.path)

        faces = context.mesh.topology.dim - 1
        context.mesh.topology.create_connectivity(faces, faces + 1)
        outer = mesh.exterior_facet_indices(context.mesh.topology)
        given = [context.boundary_facets(c.boundaries) for c in setup.boundary_conditions]
        bare = np.setdiff1d(outer, np.concatenate([np.empty(0, np.int32), *given]))
        comm = context.mesh.comm
        if comm.allreduce(len(bare), op=MPI.SUM):
            names = [
                str(name)
                for name in context.outer_faces()
                if comm.allreduce(
                    len(np.intersect1d(bare, context.boundary_facets([name]))), op=MPI.SUM
                )
            ]
            refusal = open_boundary_refusal(
                names or ["outer faces that no boundary or interface names"]
            )
            raise SimulationError(f"physics {setup.label}: {refusal}")

    @staticmethod
    def _vector(context: FenicsxContext, source: Any, prefix: str) -> Any | None:
        """Return a vector from its components, zero where left out; ``None`` without any."""
        import ufl

        names = [f"{prefix}_{axis}" for axis in AXES]
        if not any(name in source.parameters for name in names):
            return None
        return ufl.as_vector(
            [
                context.value(source.parameters.value(name)) if name in source.parameters else 0
                for name in names
            ]
        )

    @staticmethod
    def _conductors(context: FenicsxContext, setup: PhysicsSetup, spaces: list[Any]) -> list[Any]:
        """Return ``n x E = 0`` on the electric conductors, for each part."""
        from dolfinx import fem

        metal = [
            name
            for condition in setup.boundary_conditions
            if str(condition.type) == "perfect_electric_conductor"
            for name in condition.boundaries
        ]
        if not metal:
            return []
        # the degrees of freedom of a Nédélec element on a face are its tangential field
        return [
            fem.dirichletbc(fem.Function(space), context.boundary_dofs(space, metal))
            for space in spaces
        ]


WAVES_FENICSX = WavesFenicsxFormulation()
"""The instance the entry point ``omphys.fenicsx`` publishes."""
