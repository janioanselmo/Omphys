r"""FEniCSx weak form of the modes of a cavity (ADR 0072, note of 2026-12-28).

Find :math:`\mathbf{E}` in the Nédélec space of the first kind and :math:`p` in the Lagrange space
of the same degree, both zero on the electric conductors (:math:`\mathbf{n} \times \mathbf{E} = 0`
and :math:`p = 0`), and :math:`\omega^2`, such that for every :math:`\mathbf{v}` and :math:`q`

.. math::

    \int \frac{1}{\mu_0 \mu_r} \nabla \times \mathbf{E} \cdot \nabla \times \mathbf{v} \, dx
    + \int \frac{\varepsilon_r}{\mu_0}
      \left( \nabla p \cdot \mathbf{v} + \mathbf{E} \cdot \nabla q \right) dx
    = \omega^2 \int \varepsilon_0 \varepsilon_r \mathbf{E} \cdot \mathbf{v} \, dx .

Without :math:`p` every gradient is a mode at zero, as many as the mesh has nodes inside, and
the eigensolver returns them in place of the modes. The equation in :math:`q` takes them out;
:math:`p` is zero in every mode. The core knows :math:`p` as an auxiliary unknown (ADR 0037).
dolfinx and ufl are imported inside the methods.
"""

from __future__ import annotations

import math
from typing import Any

from omphys.application.ports.eigen import ModeQuantity
from omphys.domain.physics import PhysicsSetup
from omphys.infrastructure.fenicsx import FenicsxContext, LinearForms, NonlinearTerms
from omphys_rf.domain.cavity_modes import CAVITY_MODES
from omphys_rf.domain.constants import EPS_0, LIGHT_SPEED, MU_0
from omphys_rf.infrastructure.fenicsx.checks import check
from omphys_rf.infrastructure.fenicsx.resolution import CELLS_PER_WAVELENGTH, resolution


class CavityFenicsxFormulation:
    """Nédélec and Lagrange elements for ``cavity_modes`` (see the module docstring)."""

    def stationary(self, context: FenicsxContext, setup: PhysicsSetup) -> LinearForms:
        """Build the stiffness, with the equation that takes the gradients out.

        Raises
        ------
        SimulationError
            For what the rules of the physics refuse, or an outer facet without a condition.
        """
        import basix.ufl
        import ufl

        check(context, setup)
        cell, degree = context.mesh.basix_cell(), context.degree
        space = context.function_space(
            basix.ufl.mixed_element(
                [
                    basix.ufl.element("N1curl", cell, degree),
                    basix.ufl.element("Lagrange", cell, degree),
                ]
            )
        )
        (u, p), (v, q) = ufl.TrialFunctions(space), ufl.TestFunctions(space)
        permeability = context.material_field("relative_permeability", 1.0)
        permittivity = context.material_field("relative_permittivity")
        dx = context.dx()
        a = ufl.inner(ufl.curl(u), ufl.curl(v)) / (MU_0 * permeability) * dx
        a += (permittivity / MU_0) * (ufl.inner(ufl.grad(p), v) + ufl.inner(u, ufl.grad(q))) * dx
        [field] = CAVITY_MODES.variables
        nothing = ufl.inner(ufl.as_vector([0.0] * 3), v) * dx
        return LinearForms(
            str(field.name), space, a, nothing, _conductors(context, setup, space), primary=0
        )

    def mass(self, context: FenicsxContext, setup: PhysicsSetup, space: Any) -> Any:
        """Return the form that ``omega^2`` multiplies, in the field only."""
        import ufl

        del setup
        u, v = ufl.TrialFunctions(space)[0], ufl.TestFunctions(space)[0]
        permittivity = context.material_field("relative_permittivity")
        return EPS_0 * permittivity * ufl.inner(u, v) * context.dx()

    def nonlinear(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> NonlinearTerms | None:
        """Return ``None``: the problem is linear."""
        return None

    def mode_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, mode: Any, eigenvalue: float
    ) -> list[ModeQuantity]:
        """Return ``cells_per_wavelength`` of a mode, where they are fewest.

        The first mode that the mesh does not resolve leaves a note, which holds for those above
        it too. A static field has no wavelength.
        """
        from dolfinx import default_scalar_type, fem

        del mode
        if eigenvalue <= 0:
            return []
        k_squared = fem.Constant(context.mesh, default_scalar_type(eigenvalue / LIGHT_SPEED**2))
        medium = context.material_field("relative_permeability", 1.0) * context.material_field(
            "relative_permittivity"
        )
        worst = resolution(context, (k_squared * medium, 0.0))
        enough = CELLS_PER_WAVELENGTH[context.degree]
        start = f"physics {setup.label}: the mesh is too coarse for the modes from "
        if worst.cells < enough and not any(note.startswith(start) for note in context.notes):
            context.notes.append(
                f"{start}{math.sqrt(eigenvalue) / (2 * math.pi):.4g} Hz up: {worst.cells:.3g} "
                f"cells per wavelength in region {worst.region} ({worst.wavelength:.3g} m in its "
                f"material), and elements of degree {context.degree} need {enough:g}: reduce "
                "mesh.max_size" + (", or use degree 2" if context.degree == 1 else "")
            )
        return [ModeQuantity("cells_per_wavelength", "", worst.cells)]


def _conductors(context: FenicsxContext, setup: PhysicsSetup, space: Any) -> list[Any]:
    """Return ``n x E = 0`` and ``p = 0`` on the electric conductors."""
    from dolfinx import fem

    metal = [
        name
        for condition in setup.boundary_conditions
        if str(condition.type) == "perfect_electric_conductor"
        for name in condition.boundaries
    ]
    if not metal:
        return []
    found = []
    for part in range(space.num_sub_spaces):
        sub = space.sub(part)
        collapsed, _ = sub.collapse()
        dofs = context.boundary_dofs((sub, collapsed), metal)
        found.append(fem.dirichletbc(fem.Function(collapsed), dofs, sub))
    return found


CAVITY_FENICSX = CavityFenicsxFormulation()
"""The instance the entry point ``omphys.fenicsx`` publishes."""
