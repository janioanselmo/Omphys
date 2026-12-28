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
from omphys.domain.property_needs import models_of
from omphys.domain.shared import Identifier
from omphys.infrastructure.fenicsx import FenicsxContext, LinearForms, NonlinearTerms
from omphys_rf.domain.cavity_modes import CAVITY_MODES
from omphys_rf.domain.constants import (
    EPS_0,
    LIGHT_SPEED,
    MU_0,
    skin_depth,
    surface_resistance,
)
from omphys_rf.domain.electromagnetic_waves import GOOD_CONDUCTOR, THICK, walls_of
from omphys_rf.infrastructure.fenicsx.boundaries import wall_notes
from omphys_rf.infrastructure.fenicsx.checks import check
from omphys_rf.infrastructure.fenicsx.resolution import CELLS_PER_WAVELENGTH, resolution

LEAST_QUALITY = 100.0
"""Below it the losses are not small: a wall then lowers the frequency by 0.5 %."""
SAME_FREQUENCY = 1e-3
"""Relative distance of two frequencies that are taken as one."""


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
        """Return ``cells_per_wavelength``, where they are fewest, and the quality factors.

        What the mesh or the losses do not allow leaves a note, once: it says from which mode up.
        A static field has neither.
        """
        if eigenvalue <= 0:
            return []
        omega = math.sqrt(eigenvalue)
        found = [ModeQuantity("cells_per_wavelength", "", _cells(context, setup, omega))]
        losses = _losses(context, setup, mode, omega)
        if not losses:
            return found
        total = 1 / sum(losses.values())
        _loss_notes(context, setup, omega, total)
        found.append(ModeQuantity("quality_factor", "", total))
        found += [ModeQuantity(f"{of}_quality_factor", "", 1 / d) for of, d in losses.items()]
        return found


def _once(context: FenicsxContext, name: str, note: str) -> None:
    """Leave a note of the modes, the first time only."""
    if name not in context.store:
        context.store[name] = True
        context.notes.append(note)


def _hertz(omega: float) -> str:
    return f"{omega / (2 * math.pi):.4g} Hz"


def _cells(context: FenicsxContext, setup: PhysicsSetup, omega: float) -> float:
    """Return the cells per wavelength at ``omega``, with a note if they are too few."""
    from dolfinx import default_scalar_type, fem

    k_squared = fem.Constant(context.mesh, default_scalar_type((omega / LIGHT_SPEED) ** 2))
    medium = context.material_field("relative_permeability", 1.0) * context.material_field(
        "relative_permittivity"
    )
    worst = resolution(context, (k_squared * medium, 0.0))
    enough = CELLS_PER_WAVELENGTH[context.degree]
    if worst.cells < enough:
        _once(
            context,
            "coarse",
            f"physics {setup.label}: the mesh is too coarse for the modes from {_hertz(omega)} "
            f"up: {worst.cells:.3g} cells per wavelength in region {worst.region} "
            f"({worst.wavelength:.3g} m in its material), and elements of degree "
            f"{context.degree} need {enough:g}: reduce mesh.max_size"
            + (", or use degree 2" if context.degree == 1 else ""),
        )
    return worst.cells


def _losses(
    context: FenicsxContext, setup: PhysicsSetup, mode: Any, omega: float
) -> dict[str, float]:
    r"""Return :math:`1 / Q = P / (\omega W)` of each kind of loss there is. Collective.

    The integrals of the field are the same for every mode, so they are compiled once.
    """
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    def integral(form: Any) -> float:
        return float(
            context.mesh.comm.allreduce(
                fem.assemble_scalar(context.form(form)),
                op=MPI.SUM,
            )
        )

    dx = context.dx()
    square = ufl.inner(mode, mode)
    stored = (
        omega * EPS_0 * integral(context.material_field("relative_permittivity") * square * dx)
    )
    lost = 0.0
    for name, factor in (("dielectric_loss", omega * EPS_0), ("electrical_conductivity", 1.0)):
        if any(given is not None for _, _, given in models_of(context.model, setup, name)):
            lost += factor * integral(context.material_field(name, 0.0) * square * dx)
    in_walls = 0.0
    if walls := walls_of(setup):
        # tangential part only: nothing sets the other one
        current = ufl.cross(
            ufl.FacetNormal(context.mesh), _wall_current(context, setup, mode, omega)
        )
        for wall in walls:
            resistance = surface_resistance(omega, wall.conductivity, wall.permeability)
            in_walls += (resistance / omega**2) * integral(
                ufl.inner(current, current) * context.ds([wall.name])
            )
    return {of: p / stored for of, p in (("wall", in_walls), ("dielectric", lost)) if p > 0}


def _wall_current(context: FenicsxContext, setup: PhysicsSetup, mode: Any, omega: float) -> Any:
    r"""Return a field with the tangential part of :math:`\omega \mathbf{n} \times \mathbf{H}`.

    On the conductors, in A/(m s), up to its sign.

    Not from the curl of the mode there, which loses an order, but from what the weak form of the
    mode leaves on the conductors: for every :math:`\mathbf{v}` of the space,

    .. math::

        \int_\Gamma \mathbf{g} \cdot \mathbf{v} \, ds
        = \int \frac{1}{\mu} \nabla \times \mathbf{E} \cdot \nabla \times \mathbf{v} \, dx
        - \omega^2 \int \varepsilon \mathbf{E} \cdot \mathbf{v} \, dx .

    Collective.
    """
    import numpy as np
    import ufl
    from dolfinx import default_scalar_type, fem
    from dolfinx.fem.petsc import LinearProblem

    space = mode.function_space
    u, v = ufl.TrialFunction(space), ufl.TestFunction(space)
    normal = ufl.FacetNormal(context.mesh)
    metal = _metal(setup)
    dofs = context.boundary_dofs(space, metal)
    index_map, block = space.dofmap.index_map, space.dofmap.index_map_bs
    every = np.arange((index_map.size_local + index_map.num_ghosts) * block, dtype=np.int32)
    inside = fem.dirichletbc(fem.Function(space), np.setdiff1d(every, dofs))
    square = fem.Constant(context.mesh, default_scalar_type(omega**2))
    permeability = MU_0 * context.material_field("relative_permeability", 1.0)
    permittivity = EPS_0 * context.material_field("relative_permittivity")
    problem = LinearProblem(
        ufl.inner(ufl.cross(normal, u), ufl.cross(normal, v)) * context.ds(metal),
        (
            ufl.inner(ufl.curl(mode), ufl.curl(v)) / permeability
            - square * permittivity * ufl.inner(mode, v)
        )
        * context.dx(),
        bcs=[inside],
        petsc_options_prefix="omphys_rf_wall_",
        petsc_options={
            "ksp_type": "cg",
            "pc_type": "jacobi",
            "ksp_rtol": 1e-10,
            "ksp_error_if_not_converged": True,
        },
    )
    return problem.solve()


def _loss_notes(context: FenicsxContext, setup: PhysicsSetup, omega: float, factor: float) -> None:
    """Say where the quality factor is not that of the mode (ADR 0072). Collective."""
    if "walls" not in context.store:
        context.store["walls"] = True
        context.notes += [
            f"{note} (at {_hertz(omega)}, the lowest mode found)"
            for note in wall_notes(context, setup, omega)
        ]
    for wall in walls_of(setup):
        # the skin is deepest at the lowest mode, and a metal conducts worst at the highest one
        depth = skin_depth(omega, wall.conductivity, wall.permeability)
        if wall.conductivity < GOOD_CONDUCTOR * omega * EPS_0:
            reason = "is not a good conductor"
        elif wall.thickness is not None and wall.thickness < THICK * depth:
            reason = f"is thinner than {THICK:g} skin depths"
        else:
            continue
        _once(
            context,
            f"{wall.name} {reason}",
            f"physics {setup.label}: wall {wall.name} {reason} at {_hertz(omega)}: its "
            "quality factor is not to be used; model the wall as a region",
        )
    if factor < LEAST_QUALITY:
        _once(
            context,
            "lossy",
            f"physics {setup.label}: the mode at {_hertz(omega)} has a quality factor of "
            f"{factor:.3g}, below {LEAST_QUALITY:g}: the losses are not small, so its frequency "
            "and its quality factor are rough",
        )
    before = context.store.get("frequency")
    context.store["frequency"] = omega
    if before is not None and omega - before < SAME_FREQUENCY * omega:
        _once(
            context,
            "together",
            f"physics {setup.label}: from {_hertz(before)} up some modes share a frequency, and "
            "the quality factor of each depends on how they are combined: use the mean of 1/Q "
            "over those of one frequency",
        )


def _metal(setup: PhysicsSetup) -> list[Identifier]:
    """Return the boundaries where the field has no tangential part, with losses or not."""
    return [
        name
        for condition in setup.boundary_conditions
        if str(condition.type) in ("perfect_electric_conductor", "surface_impedance")
        for name in condition.boundaries
    ]


def _conductors(context: FenicsxContext, setup: PhysicsSetup, space: Any) -> list[Any]:
    """Return ``n x E = 0`` and ``p = 0`` on the electric conductors."""
    from dolfinx import fem

    metal = _metal(setup)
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
