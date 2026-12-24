r"""Electrostatic (Maxwell) force on conductors and bodies, from volume integrals (ADR 0049).

The force on a conductor with surface :math:`S` and outward normal :math:`\mathbf{n}_c`
(into the dielectric) is :math:`\mathbf{F} = \oint_S \mathbf{T} \mathbf{n}_c \, dS`,
with the Maxwell stress

.. math::

    T_{ij} = E_i D_j - \tfrac12 (\mathbf{E} \cdot \mathbf{D}) \, \delta_{ij} , \qquad
    \partial_j T_{ij} = \rho_v E_i
        - \tfrac12 \mathbf{E} \cdot (\partial_i \varepsilon) \mathbf{E} ,

the last term where the permittivity varies inside a region. Integrating the discrete stress over
:math:`S` converges slowly: it samples the field on the surface, where it is least
accurate, and squares it at the corners, where it is singular. With a function
:math:`\gamma` equal to 1 on :math:`S` and 0 on the other conductors, the divergence
theorem gives the same force as an integral over the dielectric,

.. math::

    F_i = - \int_\Omega T_{ij} \, \partial_j \gamma \, dx
          - \int_\Omega \gamma \, \rho_v E_i \, dx
          + \int_\Omega \tfrac12 \gamma \,
            \mathbf{E} \cdot (\partial_i \varepsilon) \mathbf{E} \, dx
          - \int_{\Gamma_n} \tfrac12 (\mathbf{E} \cdot \mathbf{D}) \, \gamma \, n_i \, ds ,

:math:`\Gamma_n` the outer boundaries without charge, where :math:`\mathbf{D} \cdot
\mathbf{n} = 0`. This is the derivative of the energy when the conductor moves with
velocity :math:`\gamma \mathbf{e}_i` (virtual work), and converges like the energy
where the field is smooth.

:math:`\gamma` is the P1 solution of :math:`\Delta \gamma = 0` in each region,
0 on every other conductor, on boundaries with a surface charge and **on the
interfaces between regions**, so the force on a dielectric body, which acts on
its surface, is never counted as a force on the conductor. Spreading
:math:`\gamma` as far as it can go, not over one layer of cells, keeps
:math:`\nabla \gamma` bounded away from the corners as the mesh is refined.

The term in :math:`\partial_i \varepsilon` removes the force that the field exerts
inside a graded dielectric, so only the force on the conductor is left. It needs a
permittivity whose gradient UFL can give (:func:`check_permittivity`): continuous
in each region, and not a function of the potential or of the field itself, whose
stress is another one (:math:`\int \mathbf{D} \cdot d\mathbf{E}` in place of
:math:`\tfrac12 \mathbf{E} \cdot \mathbf{D}`).

Nodes shared by two conductors' boundaries are split equally, as the charge is:
the forces on the boundaries of one conductor add up to its force whatever the split.

**Dielectric bodies** (:func:`body_forces`): groups of regions named by the model. The force
on a body is the flux of the stress just **outside** its surface, the same integral over the
regions around it only, with :math:`\gamma = 1` on the whole body and 0 on the electrodes, on
charged boundaries and on the interfaces between the other regions. It holds everything inside:
the polarisation at its surface and within it, and its free charge. Where the body reaches an
uncharged outer boundary (a symmetry plane), the integral over :math:`\Gamma_n` closes its
surface with the stress inside it. On an electrode near the contact with a body, where
:math:`\gamma` is neither 0 nor 1, the stress is the full :math:`\mathbf{T} \mathbf{n}`.

Where a body **touches an electrode**, the force along the contact is defined (the field is
normal to it) and the one across it is not: that component is left out, with a note.

In a liquid, the Maxwell stress is that of the field together with the pressure the field sets
up in it: for an incompressible liquid at rest the result is the total force on the body.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.expressions import (
    TABLE_TIME,
    TIME,
    Call,
    Conditional,
    Derivative,
    Expression,
    Interpolation,
    Node,
    Table,
    Variable,
)
from omphys.domain.expressions.nodes import walk
from omphys.domain.materials import ExpressionModel, PrincipalModel, TabulatedModel, scalar_parts
from omphys.domain.physics import Body, BoundaryCondition, PhysicsSetup
from omphys.domain.shared import Identifier
from omphys.infrastructure.fenicsx import BoundaryIntegrand, FenicsxContext, StateQuantity

HELD = ("electric_potential", "ground", "floating_potential")
"""Conditions whose boundaries are surfaces of conductors."""
CHARGED = "surface_charge_density"
TOUCHING = 1e-12
"""Share of a boundary, weighted by the squared normal, that counts as a contact."""
FORCE_UNITS = {"m^2": "N", "m": "N/m", "1": "N/m^2"}
"""Unit of the force, by the unit of the boundary measure."""


def force_axes(context: FenicsxContext) -> dict[int, str]:
    """Components reported, by coordinate index: only ``z`` on axisymmetric models.

    The radial forces of a revolved conductor cancel.
    """
    if context.axisymmetric:
        return {1: "z"}
    return dict(enumerate("xyz"[: context.dimension]))


def check_permittivity(context: FenicsxContext, setup: PhysicsSetup, name: str) -> None:
    """Refuse a permittivity for which the volume integral would not give the force.

    Accepted: constants (also tensors), and tables and expressions that are
    continuous in each region: of the coordinates, the time, the global variables
    and the fields of other physics (continuous in each region; a contact breaks them
    only on interfaces, where the weights are zero).

    Parameters
    ----------
    context : FenicsxContext
        The context the forms are built with.
    setup : PhysicsSetup
        The physics.
    name : str
        The material property, ``relative_permittivity``.

    Raises
    ------
    SimulationError
        If the property reads the physics' own potential or field, a state variable or the
        gradient of a field, or if it may jump inside a region.
    """
    own = str(setup.interface.variables[0].name)
    for region in context.regions():
        material = context.model.material_of(region)
        if material is None:  # pragma: no cover - the model already checks this
            continue
        for problem in _problems(context, material.get_property(name).model, own):
            msg = f"physics {setup.label}: maxwell_force: the {name} of {material.id} {problem}"
            raise SimulationError(f"{msg} (ADR 0049)")


def _problems(context: FenicsxContext, model: Any, own: str) -> Iterator[str]:
    """Reasons why a property model has no usable gradient, in words."""
    expressions: list[Expression] = []
    reads: set[str] = set()
    for part in scalar_parts(model):
        if isinstance(part, TabulatedModel):
            reads.add(str(part.variable))
        elif isinstance(part, ExpressionModel):
            expressions.append(part.expression)
    if isinstance(model, PrincipalModel):
        expressions.extend(model.orientation.expressions)
    for expression in expressions:
        reads.update(expression.fields)
    if own in reads:
        yield (
            f"reads {own}: the force on a dielectric that responds nonlinearly to the field "
            "needs another stress; it may read the coordinates, the time and other fields"
        )
    for read in sorted(reads):
        if read in context.state_fields:
            yield f"reads the state variable {read}, which has no gradient"
    for expression in expressions:
        nodes = walk(expression.root)
        if any(isinstance(n, Derivative) or _is_gradient(n) for n in nodes):
            yield f"reads the gradient of a field ({expression}), which jumps between cells"
        if any(_may_jump(n, context) for n in nodes):
            yield (
                f"may jump inside a region ({expression}): write a continuous change with min "
                "and max instead of if, and a jump as two regions"
            )


def _is_gradient(node: Node) -> bool:
    return isinstance(node, Call) and node.function == "grad"


def _may_jump(node: Node, context: FenicsxContext) -> bool:
    """Whether a node is an ``if`` (or a table with steps) decided by something not uniform."""
    if isinstance(node, Conditional):
        decided_by = {n.name for n in walk(node.condition) if isinstance(n, Variable)}
    elif isinstance(node, Table) and node.interpolation is Interpolation.PREVIOUS:
        decided_by = {node.variable}
    else:
        return False
    return bool(decided_by - {TIME, TABLE_TIME, *context.global_fields})


def conductor_forces(
    context: FenicsxContext, setup: PhysicsSetup, u: Any, permittivity: Any
) -> list[BoundaryIntegrand]:
    """Return ``maxwell_force_x``, ``_y``, ``_z`` on every outer boundary with a potential.

    The backend integrates boundary quantities over their boundary, while these
    forces are integrals over the dielectric: each one is given as the uniform
    traction whose integral over the boundary is the force.

    Parameters
    ----------
    context : FenicsxContext
        The context the forms were built with.
    setup : PhysicsSetup
        The physics.
    u : Any
        The potential, in V (cell by cell if thin layers break it).
    permittivity : Any
        ``eps_0 eps_r`` in F/m (UFL), scalar or tensor, accepted by :func:`check_permittivity`.

    Raises
    ------
    SimulationError
        If the solve of a weight function fails.
    """
    import math

    import ufl
    from dolfinx import default_scalar_type, fem
    from mpi4py import MPI

    outer = context.outer_faces()
    held = [
        name
        for name in outer
        if any(str(c.type) in HELD and name in c.boundaries for c in setup.boundary_conditions)
    ]
    if not held:
        return []
    comm = context.mesh.comm

    def integral(form: Any) -> float:
        return float(comm.allreduce(float(fem.assemble_scalar(form)), op=MPI.SUM))

    weights = _Weights(context, setup, held)
    gamma = weights.gamma
    electric = -ufl.grad(u)
    displacement = permittivity * electric
    density = 0.5 * ufl.inner(electric, displacement)
    normal = ufl.FacetNormal(context.mesh)
    revolved = 2 * math.pi * context.radius if context.axisymmetric else 1.0
    everywhere = ufl.Measure(
        "ds", domain=context.mesh, subdomain_data=context.facet_tags, metadata=context.quadrature
    )
    on_held = everywhere(tuple(context.facet_tag(name) for name in held))
    axes = force_axes(context)
    forms = {}
    for i in axes:
        stress = electric[i] * ufl.dot(displacement, ufl.grad(gamma)) - density * gamma.dx(i)
        graded = 0.5 * ufl.inner(electric, permittivity.dx(i) * electric)  # 0 for constants
        form = (graded * gamma - stress) * context.dx()
        wall = density * normal[i] * gamma * revolved
        form = form - wall * everywhere + wall * on_held  # the outer facets without a potential
        for source in setup.sources:
            rho = context.value(
                source.parameters.value("space_charge_density"),
                {str(setup.interface.variables[0].name): u},
            )
            form = form - rho * electric[i] * gamma * context.dx(source.regions)
        forms[i] = context.form(form)
    tractions: dict[int, dict[str, Any]] = {i: {} for i in axes}
    try:
        for name in held:
            weights.solve(name)
            one = fem.Constant(context.mesh, default_scalar_type(1.0))
            area = integral(context.form(one * context.ds([name])))
            for i, form in forms.items():
                traction = default_scalar_type(integral(form) / area)
                tractions[i][str(name)] = fem.Constant(context.mesh, traction)
    finally:
        weights.destroy()
    unit = FORCE_UNITS[context.boundary_measure_unit]
    return [
        BoundaryIntegrand(f"maxwell_force_{axis}", unit, tractions[i]) for i, axis in axes.items()
    ]


def body_forces(
    context: FenicsxContext, setup: PhysicsSetup, u: Any, permittivity: Any
) -> list[StateQuantity]:
    """Return ``maxwell_force_x``, ``_y``, ``_z`` on each dielectric body of the setup.

    See the module's docstring for the integral. A component is left out, with a line in the
    context's notes, when the body touches an electrode that faces that way, and every
    component when it touches an outer boundary with a surface charge.

    Parameters
    ----------
    context : FenicsxContext
        A context of the physics, for example that of the derived fields.
    setup : PhysicsSetup
        The physics, with its bodies.
    u : Any
        The potential, in V (cell by cell if thin layers break it).
    permittivity : Any
        ``eps_0 eps_r`` in F/m (UFL), accepted by :func:`check_permittivity`.

    Raises
    ------
    SimulationError
        If the solve of a weight function fails.
    """
    import math

    import ufl

    electric = -ufl.grad(u)
    displacement = permittivity * electric
    density = 0.5 * ufl.inner(electric, displacement)
    normal = ufl.FacetNormal(context.mesh)
    revolved = 2 * math.pi * context.radius if context.axisymmetric else 1.0
    everywhere = ufl.Measure(
        "ds", domain=context.mesh, subdomain_data=context.facet_tags, metadata=context.quadrature
    )
    outer = context.outer_faces()
    held = [
        name for name in outer if any(name in c.boundaries for c in _of_kinds(setup, set(HELD)))
    ]
    unit = FORCE_UNITS[context.boundary_measure_unit]
    found: list[StateQuantity] = []
    for body in setup.bodies:
        refused = _touched(context, setup, body)
        axes = {i: axis for i, axis in force_axes(context).items() if i not in refused}
        if refused:
            _note_refused(context, setup, body, refused)
        if not axes:
            continue
        around = [region for region in context.regions() if region not in body.regions]
        gamma = _body_weight(context, setup, body, around)
        for i, axis in axes.items():
            # the outer facets where gamma is not 0: D . n = 0 on them, or they are electrodes
            form = -density * normal[i] * gamma * revolved * everywhere
            if held:
                on_held = everywhere(tuple(context.facet_tag(name) for name in held))
                form += electric[i] * ufl.dot(displacement, normal) * gamma * revolved * on_held
            if around:
                stress = electric[i] * ufl.dot(displacement, ufl.grad(gamma))
                stress -= density * gamma.dx(i)
                graded = 0.5 * ufl.inner(electric, permittivity.dx(i) * electric)
                form += (graded * gamma - stress) * context.dx(around)
            for source in setup.sources:
                charged = [r for r in source.regions or context.regions() if r in around]
                if charged:
                    rho = context.value(
                        source.parameters.value("space_charge_density"),
                        {str(setup.interface.variables[0].name): u},
                    )
                    form -= rho * electric[i] * gamma * context.dx(charged)
            value = _integral(context, form)
            found.append(StateQuantity(f"maxwell_force_{axis}", str(body.name), unit, value))
    return found


def _integral(context: FenicsxContext, form: Any) -> float:
    """Assemble a scalar form, summed over the processes."""
    from dolfinx import fem
    from mpi4py import MPI

    local = float(fem.assemble_scalar(context.form(form)))
    return float(context.mesh.comm.allreduce(local, op=MPI.SUM))


def _of_kinds(setup: PhysicsSetup, kinds: set[str]) -> list[BoundaryCondition]:
    """Boundary conditions of some types."""
    return [c for c in setup.boundary_conditions if str(c.type) in kinds]


def _touched(context: FenicsxContext, setup: PhysicsSetup, body: Body) -> dict[int, list[str]]:
    """Components (by coordinate index) that touching boundaries forbid, with their names.

    Where a body touches an electrode, the traction normal to the contact is shared between
    the two in a way the field does not say. A boundary with a surface charge has a traction
    along it too.
    """
    import ufl
    from dolfinx import default_scalar_type, fem

    axes = force_axes(context)
    outer = context.outer_faces()
    inside = fem.Function(fem.functionspace(context.mesh, ("DG", 0)))
    for region in body.regions:
        inside.x.array[context.cell_tags.find(context.region_tag(region))] = 1.0
    inside.x.scatter_forward()
    one = fem.Constant(context.mesh, default_scalar_type(1.0))
    refused: dict[int, list[str]] = {}
    for condition in _of_kinds(setup, {*HELD, CHARGED}):
        for name in condition.boundaries:
            touching: Any = one
            if name in outer:
                touching, surface = inside, context.ds([name])
                normal = ufl.FacetNormal(context.mesh)
            elif str(condition.type) == CHARGED:
                continue  # a charge on the body's own surface, which moves with it
            elif sum(side in body.regions for side in context.interface_sides(name)) == 1:
                surface, normal = context.dS([name]), context.interface_normal(name)
            else:
                continue
            whole = _integral(context, one * surface)
            for i in axes:
                facing = normal[i] ** 2 if str(condition.type) != CHARGED else one
                if _integral(context, facing * touching * surface) > TOUCHING * whole:
                    refused.setdefault(i, []).append(str(name))
    return refused


def _note_refused(
    context: FenicsxContext, setup: PhysicsSetup, body: Body, refused: dict[int, list[str]]
) -> None:
    """Say in the run's notes which components of a body's force are not reported, and why."""
    axes = force_axes(context)
    charged = {str(n) for c in _of_kinds(setup, {CHARGED}) for n in c.boundaries}
    for i, names in sorted(refused.items()):
        listing = ", ".join(dict.fromkeys(names))
        why = (
            "the charge there is pulled by the field too"
            if charged.issuperset(names)
            else "the force across that contact is not defined by the field"
        )
        context.notes.append(
            f"physics {setup.label}: maxwell_force_{axes[i]} on body {body.name} is not reported: "
            f"it touches {listing}, and {why}; leave a gap between them (ADR 0049)"
        )


def _body_weight(
    context: FenicsxContext, setup: PhysicsSetup, body: Body, around: list[Identifier]
) -> Any:
    """``gamma`` of a body: 1 on it, 0 on what else carries a force, harmonic in between.

    Raises
    ------
    SimulationError
        If the solve fails.
    """
    import numpy as np
    from dolfinx import fem

    space = fem.functionspace(context.mesh, ("Lagrange", 1))
    own = _region_flags(context, space, body.regions)
    fixed = own + _between(context, space, around)
    for condition in setup.boundary_conditions:
        for name in condition.boundaries:
            if str(condition.type) != "zero_charge":
                fixed += _node_flags(space, context.boundary_dofs(space, [name]))
    harmonic = _Harmonic(space, np.flatnonzero(fixed > 0))
    try:
        harmonic.solve(own, f"body {body.name}")
    finally:
        harmonic.destroy()
    return harmonic.gamma


def _node_flags(space: Any, dofs: Any) -> Any:
    """1.0 at the nodes flagged by any process, ghosts included, else 0.0."""
    import numpy as np
    from dolfinx import fem, la

    flags = fem.Function(space)
    flags.x.array[dofs] = 1.0
    flags.x.scatter_reverse(la.InsertMode.add)
    flags.x.scatter_forward()
    return np.where(flags.x.array > 0, 1.0, 0.0)


def _region_flags(context: FenicsxContext, space: Any, regions: Iterable[Identifier]) -> Any:
    """1.0 at the nodes of some regions, their surfaces included, else 0.0."""
    import numpy as np
    from dolfinx import fem

    found = [context.cell_tags.find(context.region_tag(region)) for region in regions]
    cells = np.concatenate(found).astype(np.int32)
    dimension = context.mesh.topology.dim
    return _node_flags(space, fem.locate_dofs_topological(space, dimension, cells))


def _between(context: FenicsxContext, space: Any, regions: Iterable[Identifier]) -> Any:
    """1.0 at the nodes shared by two or more of the regions, else 0.0."""
    import numpy as np
    from dolfinx import fem

    touching = np.zeros_like(fem.Function(space).x.array)
    for region in regions:
        touching += _region_flags(context, space, [region])
    return np.where(touching > 1, 1.0, 0.0)


class _Harmonic:
    """P1 solves of the Laplacian with one set of fixed nodes, factorised once (LU).

    :meth:`solve` leaves its result in :attr:`gamma`.
    """

    def __init__(self, space: Any, fixed: Any) -> None:
        """Assemble and factorise the Laplacian with the nodes ``fixed``."""
        import numpy as np
        import ufl
        from dolfinx import default_scalar_type, fem
        from dolfinx.fem import petsc
        from petsc4py import PETSc

        self.space = space
        self.gamma = fem.Function(space)
        v, w = ufl.TrialFunction(space), ufl.TestFunction(space)
        dx = ufl.dx(domain=space.mesh)
        self.bilinear = fem.form(ufl.inner(ufl.grad(v), ufl.grad(w)) * dx)
        nothing = fem.Constant(space.mesh, default_scalar_type(0.0))
        self.linear = fem.form(nothing * w * dx)
        self.values = fem.Function(space)
        self.condition = fem.dirichletbc(self.values, fixed.astype(np.int32))
        self.matrix = petsc.assemble_matrix(self.bilinear, bcs=[self.condition])
        self.matrix.assemble()
        self.solver = PETSc.KSP().create(space.mesh.comm)
        self.solver.setOperators(self.matrix)
        self.solver.setType("preonly")
        preconditioner = self.solver.getPC()
        preconditioner.setType("lu")
        preconditioner.setFactorSolverType("mumps")

    def solve(self, values: Any, what: str) -> None:
        """Compute ``gamma`` with the fixed nodes at ``values`` (one per node).

        Raises
        ------
        SimulationError
            If the solve fails.
        """
        from dolfinx.fem import petsc
        from petsc4py import PETSc

        self.values.x.array[:] = values
        vector = petsc.assemble_vector(self.linear)
        petsc.apply_lifting(vector, [self.bilinear], bcs=[[self.condition]])
        vector.ghostUpdate(addv=PETSc.InsertMode.ADD, mode=PETSc.ScatterMode.REVERSE)
        petsc.set_bc(vector, [self.condition])
        # Into a vector destroyed here, as in the superposition solves (MPI, ADR 0049).
        solution = self.matrix.createVecRight()
        self.solver.solve(vector, solution)
        vector.destroy()
        reason = self.solver.getConvergedReason()
        owned = solution.getLocalSize()
        self.gamma.x.array[:owned] = solution.getArray(readonly=True)
        solution.destroy()
        if reason < 0:
            msg = f"electrostatics: the force on {what} failed (PETSc reason {reason})"
            raise SimulationError(msg)
        self.gamma.x.scatter_forward()

    def destroy(self) -> None:
        """Free the PETSc objects."""
        self.solver.destroy()
        self.matrix.destroy()


class _Weights:
    """The weight functions ``gamma`` of the conductors: one harmonic solve per boundary.

    Every node on a conductor, on a charged boundary or on an interface between
    regions is fixed, whichever boundary is raised, so one LU factorisation serves
    all the solves. :meth:`solve` leaves its result in :attr:`gamma`.
    """

    def __init__(
        self, context: FenicsxContext, setup: PhysicsSetup, held: list[Identifier]
    ) -> None:
        """Mark the fixed nodes; assemble and factorise the Laplacian."""
        import numpy as np
        from dolfinx import fem

        space = fem.functionspace(context.mesh, ("Lagrange", 1))
        self.flags = {
            name: _node_flags(space, context.boundary_dofs(space, [name])) for name in held
        }
        self.shares = np.maximum(sum(self.flags.values()), 1.0)
        fixed = sum(self.flags.values()) > 0
        for condition in setup.boundary_conditions:  # charges, and sheets inside the dielectric
            for name in condition.boundaries:
                if str(condition.type) != "zero_charge" and name not in self.flags:
                    fixed |= _node_flags(space, context.boundary_dofs(space, [name])) > 0
        fixed |= _between(context, space, context.regions()) > 0
        self.harmonic = _Harmonic(space, np.flatnonzero(fixed))
        self.gamma = self.harmonic.gamma

    def solve(self, name: Identifier) -> None:
        """Compute ``gamma`` for one boundary: 1 on it (shared nodes split), 0 on the others."""
        self.harmonic.solve(self.flags[name] / self.shares, str(name))

    def destroy(self) -> None:
        """Free the PETSc objects."""
        self.harmonic.destroy()
