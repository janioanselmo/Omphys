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

import math
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.physics import PhysicsSetup
from omphys.domain.property_needs import models_of
from omphys.domain.shared import Quantity
from omphys.infrastructure.fenicsx import FenicsxContext, LinearForms, NonlinearTerms
from omphys.infrastructure.fenicsx.complex_forms import ComplexPair, complex_blocks
from omphys.infrastructure.fenicsx.context import DerivedField
from omphys.infrastructure.fenicsx.fields import FieldForms
from omphys_rf.domain.electromagnetic_waves import (
    AXES,
    CURRENT_IMAG,
    CURRENT_REAL,
    ELECTROMAGNETIC_WAVES,
    open_boundary_refusal,
)
from omphys_rf.infrastructure.fenicsx.resolution import resolution_note

LIGHT_SPEED = 299_792_458.0
"""Speed of light in vacuum, in m/s (exact)."""
MU_0 = 1.256_637_061_27e-6
"""Magnetic constant, in H/m (CODATA 2022)."""

REAL, IMAG = (str(v.name) for v in ELECTROMAGNETIC_WAVES.variables)


def _si(value: Any) -> float:
    """Return the SI value of a constant parameter."""
    assert isinstance(value, Quantity)
    return value.si_value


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
        from dolfinx import default_scalar_type, fem

        self._check(context, setup)
        omega = 2 * math.pi * _si(setup.parameter("frequency"))
        # constants of the mesh, not numbers in the form: a sweep compiles it once
        k0_squared, omega_mu = (
            fem.Constant(context.mesh, default_scalar_type(value))
            for value in ((omega / LIGHT_SPEED) ** 2, omega * MU_0)
        )
        permeability = context.material_field("relative_permeability", 1.0)
        stiffness = 1 / permeability
        storage = k0_squared * context.material_field("relative_permittivity")
        loss = self._loss(context, setup, k0_squared, omega_mu)
        dx = context.dx()
        k_squared = (permeability * storage, permeability * (0.0 if loss is None else loss))
        context.notes.append(resolution_note(context, setup, k_squared))

        def a(u: Any, v: Any) -> ComplexPair:
            mass = ufl.inner(u, v)
            return ComplexPair(
                (stiffness * ufl.inner(ufl.curl(u), ufl.curl(v)) - storage * mass) * dx,
                None if loss is None else loss * mass * dx,
            )

        def load(v: Any) -> ComplexPair:
            total = ComplexPair()
            for source in setup.sources:
                current = ComplexPair(
                    *(self._vector(context, source, p) for p in (CURRENT_REAL, CURRENT_IMAG))
                )
                drive = ComplexPair(None, -omega_mu) * current  # -j omega mu_0 J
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
        r"""Return ``electric_field_norm`` (V/m), the norm of the complex peak value.

        :math:`\sqrt{|\mathbf{E}_r|^2 + |\mathbf{E}_i|^2}`, interpolated cell by cell in
        discontinuous Lagrange elements of the degree of the field, since its normal component
        jumps between materials.
        """
        import ufl
        from dolfinx import fem

        del setup
        parts = (context.solved[REAL], context.solved[IMAG])
        space = fem.functionspace(context.mesh, ("DG", context.degree))
        norm = fem.Function(space)
        size = ufl.sqrt(sum(ufl.inner(part, part) for part in parts))
        norm.interpolate(fem.Expression(size, space.element.interpolation_points))
        return [DerivedField("electric_field_norm", "V/m", norm)]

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
    def _loss(
        context: FenicsxContext, setup: PhysicsSetup, k0_squared: Any, omega_mu: Any
    ) -> Any | None:
        """Return ``k0^2 eps'' + omega mu_0 sigma`` (1/m^2); ``None`` if no material gives them."""
        terms = [
            factor * context.material_field(name, 0.0)
            for name, factor in (
                ("dielectric_loss", k0_squared),
                ("electrical_conductivity", omega_mu),
            )
            if any(given is not None for _, _, given in models_of(context.model, setup, name))
        ]
        return sum(terms[1:], terms[0]) if terms else None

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
