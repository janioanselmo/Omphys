"""What a module's FEniCSx formulation receives: mesh, tags, measures and material fields.

Formulations (``<module>/infrastructure/fenicsx/``) build UFL forms from a
:class:`FenicsxContext`, so they never deal with Gmsh tags, units or material
lookups themselves. dolfinx and ufl are imported inside the methods.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from omphys.application.ports.eigen import ModeQuantity
from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.domain.expressions import Dependence, Expression
from omphys.domain.geometry import Space
from omphys.domain.materials import (
    TENSOR_MODELS,
    Angle2D,
    Axes3D,
    ConstantModel,
    EulerZYX,
    ExpressionModel,
    Material,
    Orientation,
    PrincipalModel,
    ScalarModel,
    TabulatedModel,
    TensorModel,
    scalar_parts,
)
from omphys.domain.model import SimulationModel
from omphys.domain.physics import PhysicsSetup
from omphys.domain.physics.parameters import ParameterValue
from omphys.domain.property_needs import (
    beyond_space,
    held_ends_refusal,
    names_read,
    space_only_refusal,
)
from omphys.domain.shared import Identifier, Quantity, UnknownEntityError
from omphys.domain.study import (
    Buckling,
    Eigenfrequency,
    Eigenvalue,
    Stationary,
    Step,
    Transient,
)
from omphys.infrastructure.fenicsx.clocks import clock, settled
from omphys.infrastructure.fenicsx.combination import Combination
from omphys.infrastructure.fenicsx.expressions import (
    TableFactor,
    UflScope,
    integrate_table_product,
    interpolate_table,
    to_ufl,
)
from omphys.infrastructure.fenicsx.field_conditions import FieldCondition
from omphys.infrastructure.fenicsx.matrices import MatrixReport

if TYPE_CHECKING:
    from omphys.infrastructure.fenicsx.cosimulation import ExternalFunction, ExternalScalar

__all__ = [
    "BoundaryIntegrand",
    "BoundaryQuantities",
    "BoundaryReaction",
    "Contact",
    "DerivedField",
    "DerivedFields",
    "FactoredJacobian",
    "FenicsxContext",
    "FenicsxFormulation",
    "LinearForms",
    "LowRankJacobian",
    "NonlinearTerms",
    "Nonlocal",
    "NonlocalTerm",
    "StateQuantity",
    "StateVariable",
    "StateVariables",
    "Storage",
    "WeightedMeasure",
    "interpolate_table",
]


def _unclear_level(regions: tuple[str, ...]) -> str:
    where = f" of {', '.join(regions)}" if regions else ""
    return (
        f"a coefficient{where} is not a finite number at the start, so whether the auxiliary "
        "field is known only up to a constant cannot be told"
    )


def _changed_level(free: bool, regions: tuple[str, ...]) -> str:
    where = f" in {', '.join(regions)}" if regions else ""
    known = "only up to a constant" if free else "with its constant"
    return (
        f"the solution shows that the auxiliary field is known {known}{where}, the opposite of "
        "what its coefficients gave at the start"
    )


@dataclass(frozen=True, slots=True)
class LevelReport:
    """What a mixed formulation says of an auxiliary field known only up to a constant.

    The core finds the bodies where that happens (a pressure enclosed by prescribed
    displacements) and gives the field zero mean there
    (:mod:`omphys.infrastructure.fenicsx.free_level`); the words are the module's.

    Parameters
    ----------
    note : callable
        ``note(regions)``: the note of the run. ``regions`` are the names of the regions
        concerned, empty when they are all those of the physics.
    excess : callable
        ``excess(value, regions)``: the error when the prescribed values admit no solution;
        ``value`` is the sum of the residual's auxiliary rows over the body, in SI units.
    noise : callable
        ``noise()``: the part of that sum, per unit volume of the body, that is round-off of
        what a coupling writes into the rows (a temperature less its reference); 0 by default.
    unclear : callable
        ``unclear(regions)``: the error when the operator is not a number, so that whether the
        field has a free constant cannot be told.
    changed : callable
        ``changed(free, regions)``: the error when the solution shows the opposite of what was
        taken before it (a coefficient reads a field); ``free`` is what the solution shows.
    """

    note: Callable[[tuple[str, ...]], str]
    excess: Callable[[float, tuple[str, ...]], str]
    noise: Callable[[], float] = float
    unclear: Callable[[tuple[str, ...]], str] = _unclear_level
    changed: Callable[[bool, tuple[str, ...]], str] = _changed_level


@dataclass(slots=True)
class LinearForms:
    """A linear problem ``a(u, v) = L(v)`` with Dirichlet conditions.

    Parameters
    ----------
    field_name : str
        Name of the solved field (e.g. ``temperature``).
    space : Any
        dolfinx function space of the field.
    a, L : Any
        UFL bilinear and linear forms.
    bcs : list
        dolfinx Dirichlet boundary conditions.
    primary : int or None, optional
        ``None`` (the default): ``space`` is the field's space. An index: ``space``
        is a mixed space (ADR 0037, e.g. displacement and pressure of an
        incompressible solid) and its sub-space ``primary`` holds the field
        ``field_name``; the other sub-spaces are auxiliary unknowns, solved with
        it, which the formulation reports as derived fields. The backend writes,
        samples and summarises the primary part, and reports the reactions of
        its equations (:mod:`omphys.infrastructure.fenicsx.mixed`).
    level : LevelReport or None, optional
        For a mixed space whose auxiliary field may be known only up to a constant: the
        backend then looks for the bodies where it is and settles its level there.
        ``None``: it does not look.
    held : list of (boundaries, components), optional
        For a vector field, what each essential condition holds: its boundaries and the
        indices of the components it prescribes there. ``mesh.adaptive`` (ADR 0062) reads
        it, and refuses a vector field whose conditions are not all in it.
    """

    field_name: str
    space: Any
    a: Any
    L: Any
    bcs: list[Any] = field(default_factory=list)
    primary: int | None = None
    level: LevelReport | None = None
    held: list[tuple[tuple[Identifier, ...], tuple[int, ...]]] = field(default_factory=list)


@dataclass(slots=True)
class NonlinearTerms:
    """Terms of the residual that depend nonlinearly on the field.

    The backend solves ``a(u, v) - L(v) + N(u; v) = 0`` with Newton's method.

    Parameters
    ----------
    form : Any
        UFL form ``N(u; v)``, linear in the test function, built on the
        function ``u`` given to :meth:`FenicsxFormulation.nonlinear`.
    guess : float
        Uniform starting value of the field, in SI units, for Newton's method
        when neither a previous step nor an initial condition gives one.
    size : float
        Size, in the unit of the field, of what the terms add the field to (the coordinates,
        for the displacement in a deformation gradient): their round-off is that of a field of
        this size, however small the field itself.
    loads : Any, optional
        The part of ``form`` that is a load which follows the field (a follower pressure): a
        step with inertia counts its work with that of the loads (ADR 0028), not as stored.
    """

    form: Any
    guess: float
    size: float = 0.0
    loads: Any = None


@dataclass(frozen=True, slots=True)
class LowRankJacobian:
    r"""The derivative of a non-local term, of low rank (ADR 0022, option C).

    A term whose coefficients depend on the field through a few integrals of it
    (e.g. the patch-mean emitted powers of a radiation enclosure) has a
    derivative of rank at most the number of those integrals. With ``left``
    the vectors :math:`\ell_i` of the linear forms :math:`\ell_i(v)`,
    ``right`` the vectors :math:`r_j` of :math:`r_j(v)` and ``coupling`` the
    small dense matrix :math:`K`, the Jacobian of the residual is

    .. math::

        J = J_\mathrm{local} + \sum_{i,j} \ell_i K_{ij} r_j^\mathsf{T},

    :math:`J_\mathrm{local}` being UFL's derivative with the coefficients held
    fixed. The backend assembles the forms at the current iterate (they are
    compiled on the function the residual is written on) and applies :math:`J`
    without forming it (see
    :func:`~omphys.infrastructure.fenicsx.nonlocal_terms.install_jacobian`).

    Parameters
    ----------
    left : tuple
        Compiled dolfinx linear forms (``fem.Form``) on the field's test function; or, for a
        block system, arrays of the values of the vectors that this process owns, zero at the
        prescribed ones.
    coupling : numpy.ndarray
        Shape ``(len(left), len(right))``; the same on every MPI process.
    right : tuple
        Compiled dolfinx linear forms on the field's test function, evaluated at
        the current field; or arrays, as in ``left``.
    """

    left: tuple[Any, ...]
    coupling: Any
    right: tuple[Any, ...]


@dataclass(frozen=True, slots=True)
class FactoredJacobian:
    r"""A low-rank derivative whose factors are matrices (ADR 0022, PR 5).

    The form of :class:`LowRankJacobian` for a rank that grows with the mesh
    (one patch per boundary facet): with :math:`L` and :math:`R` the matrices
    of the bilinear forms ``left`` and ``right`` (rows: the field's degrees of
    freedom; columns: an auxiliary space :math:`W`, typically piecewise
    constants on a boundary sub-mesh) and :math:`C` the linear map ``coupling``
    on :math:`W`,

    .. math::

        J = J_\mathrm{local} + L\, C\, R^\mathsf{T}.

    :math:`C` is applied without forming it (e.g. a radiosity solve), so
    neither a dense matrix nor one vector per column is stored.

    Parameters
    ----------
    left, right : Any
        Compiled dolfinx bilinear forms (``fem.Form``), test function on the
        field's space, trial function on :math:`W`; ``right`` evaluated at the
        current field. Their entity maps are compiled in.
    coupling : callable
        ``coupling(values, transpose)``: :math:`C y` (or :math:`C^\mathsf{T} y`)
        for the values of :math:`y` this process owns in :math:`W`, returning
        the owned values of the result. Collective: every process calls it.
    """

    left: Any
    coupling: Callable[[Any, bool], Any]
    right: Any


@dataclass(slots=True)
class NonlocalTerm:
    """Data of a residual term that is not a local UFL form of the field (ADR 0022, §3).

    Some terms depend on the field everywhere at once, such as the irradiation
    of a surface in a radiation enclosure, which depends on the temperature of
    every surface it sees. The formulation writes them in its
    :meth:`~FenicsxFormulation.nonlinear` forms with ``coefficients`` (dolfinx
    constants or functions) that it computes from the field in ``update``. The
    backend calls ``update`` with the current field before every evaluation of
    the residual of Newton's method (so the residual is exact) and before the
    consistent boundary flow is taken from it. The Jacobian is UFL's derivative
    of the forms with the coefficients held fixed plus, if the term gives
    ``jacobian``, the coefficients' own derivative (exact, so Newton's method
    converges quadratically; ADR 0022 option C); without it, the *local*
    Jacobian alone makes Newton's method a quasi-Newton method, which converges
    linearly (option B).

    With ``lagged`` the backend instead keeps the coefficients fixed during each
    Newton solve and iterates: update, solve, until the coefficients change by
    less than the study's relative tolerance (a fixed point, or Picard,
    iteration; ADR 0022 option A, a fallback).

    Parameters
    ----------
    name : str
        What the term is, for messages (e.g. ``surface-to-surface radiation in
        enclosure oven``).
    coefficients : tuple
        The dolfinx constants or functions the forms of ``nonlinear`` use and
        ``update`` sets.
    update : callable
        ``update(u)``: compute the coefficients from the field ``u`` (the
        function given to :meth:`Nonlocal.nonlocal_terms`, which already holds
        the values to use). Collective under MPI: every process calls it.
    jacobian : callable, optional
        ``jacobian()``: the term's derivative as a :class:`LowRankJacobian` (or a
        :class:`FactoredJacobian`), at
        the field the function given to :meth:`Nonlocal.nonlocal_terms` holds
        (the backend calls it after an ``update`` at that field). With it,
        Newton's method uses the exact Jacobian and converges quadratically
        (ADR 0022 option C); without it, the local Jacobian above (option B).
    lagged : bool, optional
        Iterate the coefficients outside Newton's method (see above).
    report : callable, optional
        ``report()``: a JSON-serialisable mapping for the run manifest (sizes,
        settings, corrections, counts), with an optional ``summary`` line that
        ``omphys run`` prints.
    """

    name: str
    coefficients: tuple[Any, ...]
    update: Callable[[Any], None]
    jacobian: Callable[[], LowRankJacobian | FactoredJacobian] | None = None
    lagged: bool = False
    report: Callable[[], Mapping[str, Any]] | None = None


@dataclass(slots=True)
class BoundaryIntegrand:
    """A quantity a physics reports for each named boundary: the integral of a UFL expression.

    The backend integrates ``integrand`` with :meth:`FenicsxContext.ds` over
    each named boundary (so with the weight ``2 pi r`` on axisymmetric models),
    sums over the processes and records the value in the run manifest.

    Parameters
    ----------
    name : str
        Quantity name, e.g. ``heat_flow``.
    unit : str
        SI unit of the integral (see :attr:`FenicsxContext.boundary_measure_unit`).
    integrand : Any
        Scalar UFL expression on the solved field, e.g. ``-k grad(T) . n``;
        or a mapping from boundary names to such expressions, to report the
        quantity on those boundaries only, each with its own integrand (e.g. the
        net radiation of the surfaces of an enclosure, ADR 0022).
    """

    name: str
    unit: str
    integrand: Any


@dataclass(slots=True)
class BoundaryReaction:
    """A quantity a physics reports for each named boundary: the consistent flow of its field.

    The backend derives it from the residual of the solved weak form tested
    with the shape functions of the boundary (the "reaction"; see
    :mod:`omphys.infrastructure.fenicsx.reaction`), not from the gradient of
    the field. It is exactly conservative: over all boundaries it adds up to
    the source minus the storage. Through a fixed-value boundary it converges
    faster than the gradient; through a boundary with a prescribed flow it is
    the integral of that flow. A vector field reports one component per
    item (``component``).

    The residual ``a - L + N`` (and the storage term of a transient) must be
    that of a conservation law written in divergence form and integrated by
    parts, with prescribed boundary flows entering as outflow: then the value
    is the outward flow of the conserved quantity (heat in W for temperature).
    For linear momentum (a solid: ``a(u, v) = integral of sigma(u) : eps(v)``,
    tractions in ``L``) the outward flow of component ``i`` is the force the
    body exerts on its surroundings through the boundary; ``inward=True``
    reports its opposite, the force the surroundings (a support, a load)
    exert on the body: the reaction force.

    Parameters
    ----------
    name : str
        Quantity name, e.g. ``heat_flow``.
    unit : str
        SI unit of the flow (that of the residual tested with 1).
    component : int or None, optional
        For a vector field, the component reported (0 for x or r, 1 for y or
        z, 2 for z); ``None`` (the default) for a scalar field.
    inward : bool, optional
        Report the inward flow, minus the outward one. ``False`` by default.
    density : Any, optional
        UFL outward flow density on a boundary, from the solution (a vector for a
        vector field, with every component): it shares out the reaction of the
        nodes on several fixed boundaries, which is split equally without it (see
        :func:`~omphys.infrastructure.fenicsx.reaction.boundary_reactions`). Read
        for the physics with several fields (ADR 0033) only, for now.
    """

    name: str
    unit: str
    component: int | None = None
    inward: bool = False
    density: Any = None


@dataclass(slots=True)
class DerivedField:
    """A field a physics computes from its solution, written and summarised next to it.

    For example the von Mises stress of a solid, projected onto a Lagrange
    space. The backend writes it to ``<stem>_<name>`` in the model's output
    formats (as it writes the solved field, see
    :class:`~omphys.infrastructure.fenicsx.output.FieldOutput`) and reports
    its range in the run manifest. In a transient step it is evaluated once,
    at the final time.

    Parameters
    ----------
    name : str
        Field name, e.g. ``von_mises_stress``.
    unit : str
        SI unit of its values, e.g. ``Pa``.
    function : Any
        dolfinx function holding the values, on the physics' mesh.
    combination : Combination, optional
        For a value computed from several fields that cannot be negative or has a kink (a
        norm, a root): those fields and the rule. ``function`` then holds it at the nodes, and
        the probes, the means of the regions and the values written between the nodes apply
        the rule where they read (ADR 0079). See :meth:`combined`.
    """

    name: str
    unit: str
    function: Any
    combination: Combination | None = None

    @classmethod
    def combined(cls, name: str, unit: str, combination: Combination) -> DerivedField:
        """Return the derived field of a combination, with its values at the nodes."""
        return cls(name, unit, combination.nodal(), combination)


class DerivedFields(Protocol):
    """Optional part of a :class:`FenicsxFormulation`: fields computed from the solution."""

    def derived_fields(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[DerivedField]:
        """Return the derived fields to write after the solve.

        Parameters
        ----------
        context : FenicsxContext
            A context of the physics, at the instant of the solution.
        setup : PhysicsSetup
            The physics being reported.
        u : Any
            dolfinx function holding the solution (at the final time of a
            transient step).
        """
        ...


class StateVariable(Protocol):
    """A field a physics accumulates in time from its solution (ADR 0038).

    Not solved by a PDE: an ordinary differential equation at every point,
    driven by the solution (the Arrhenius damage of a tissue, a cure degree).
    The backend calls :meth:`start` at the start of a transient step's span and
    :meth:`advance` after every accepted step (never after a rejected adaptive
    attempt), writes :attr:`function` to ``<stem>_<name>`` at the output
    instants, reports its range among the field summaries and carries its
    values to the next step of the study.

    A variable may also define ``region_quantities() -> list[StateQuantity]``:
    integrals over regions of its values (a lesion volume), which the backend
    asks for at the end of each transient step and records in the run manifest
    under ``region_quantities``.

    Attributes
    ----------
    name : str
        Field name, e.g. ``thermal_damage``.
    unit : str
        SI unit of its values, e.g. ``1`` for a dimensionless one.
    function : Any
        dolfinx function holding the values, on the physics' mesh; the backend
        may overwrite them with those of the previous step before :meth:`start`.
    """

    name: str
    unit: str
    function: Any

    def start(self, time: float, u: Any) -> None:
        """Record the solution ``u`` at the start of the span, ``time`` in s."""
        ...

    def advance(self, time: float, u: Any) -> None:
        """Integrate from the last recorded instant to ``time`` (s); ``u`` is the solution then.

        ``u`` must not be changed. A call with the last recorded time adds nothing.
        """
        ...


@dataclass(frozen=True, slots=True)
class StateQuantity:
    """A number reported for one region, or in total (ADR 0038), or for a body (ADR 0049).

    State variables report them, and so does a formulation that defines
    ``scalar_quantities`` (see :mod:`~omphys.infrastructure.fenicsx.derived`).

    Parameters
    ----------
    name : str
        Quantity name, e.g. ``lesion_volume``.
    region : str or None
        Name of the region or of the body; ``None`` for the total.
    unit : str
        SI unit of ``value`` (see :attr:`FenicsxContext.volume_measure_unit` for volumes).
    value : float
        The value, already summed over the MPI processes (the same on every one).
    """

    name: str
    region: str | None
    unit: str
    value: float


class StateVariables(Protocol):
    """Optional part of a :class:`FenicsxFormulation`: state variables (ADR 0038)."""

    def state_variables(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[StateVariable]:
        """Return the state variables of a transient step; an empty list if none is asked for.

        Called once per transient step of a first-order physics, after the
        solution function exists and holds the initial value, before the march.

        Parameters
        ----------
        context : FenicsxContext
            The context the forms were built with.
        setup : PhysicsSetup
            The physics being solved.
        u : Any
            dolfinx function that holds the solution during the march (the
            values change in place; the variable may keep a reference).
        """
        ...


class BoundaryQuantities(Protocol):
    """Optional part of a :class:`FenicsxFormulation`: quantities integrated over boundaries."""

    def boundary_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[BoundaryIntegrand | BoundaryReaction]:
        """Return the quantities to report for each named boundary.

        A :class:`BoundaryIntegrand` is integrated over the boundary; a
        :class:`BoundaryReaction` is the consistent flow of the solved field.

        Parameters
        ----------
        context : FenicsxContext
            The context the solved forms were built with.
        setup : PhysicsSetup
            The physics being reported.
        u : Any
            dolfinx function holding the solution (at the final time of a
            transient step).
        """
        ...


class Contact(Protocol):
    """Optional part of a :class:`FenicsxFormulation`: conditions that break the field (ADR 0020).

    A physics with a condition of kind ``CONTACT`` on an interface (a thermal
    contact resistance) is solved with one space per continuity group, each on
    a sub-mesh (see :mod:`~omphys.infrastructure.fenicsx.blocks`). The backend
    calls :meth:`FenicsxFormulation.stationary` once per group, with a context
    whose :meth:`~FenicsxContext.function_space`, ``dx``, ``ds`` and
    ``boundary_dofs`` are the group's (so the formulation must build its space
    with ``context.function_space`` and skip the contact conditions there), and
    then this method for the terms that couple the groups.
    """

    def contact(
        self, context: FenicsxContext, setup: PhysicsSetup, spaces: Mapping[Identifier, Any]
    ) -> Any:
        """Return the bilinear form coupling the groups across the contact interfaces.

        For example ``h (u_a('+') - u_b('-')) (v_a('+') - v_b('-')) * context.dS([name])``,
        with ``u_a``, ``v_a`` the trial and test functions of the space of the
        interface's first region (its ``'+'`` side) and ``u_b``, ``v_b`` those of
        the second. Integrated on the whole mesh.

        Parameters
        ----------
        context : FenicsxContext
            The context of the physics on the whole mesh.
        setup : PhysicsSetup
            The physics being formulated.
        spaces : Mapping[Identifier, Any]
            The space of each region's group, by region.
        """
        ...


class Storage(Protocol):
    """Optional part of a :class:`FenicsxFormulation`: a stored quantity nonlinear in the field.

    A transient step then solves ``d/dt S(u; v) + a(u, v) - L(v) + N(u; v) = 0``
    in place of ``m(du/dt, v) + ...`` (ADR 0024): the θ scheme takes the
    difference ``(S(u^{n+1}; v) - S(u^n; v)) / dt``, not θ-weighted, and the
    step goes through Newton's method even without nonlinear terms.
    """

    def storage(self, context: FenicsxContext, setup: PhysicsSetup, u: Any) -> Any | None:
        """Return the form ``S(u; v) = integral of e(u) v dx``, or ``None`` to use ``mass``.

        Called only in transient steps, so a stationary model need not have
        the properties it uses.

        Parameters
        ----------
        context : FenicsxContext
            The same context given to :meth:`FenicsxFormulation.stationary`.
        setup : PhysicsSetup
            The physics being formulated.
        u : Any
            dolfinx function, as for :meth:`FenicsxFormulation.nonlinear`; the
            backend evaluates the old level with ``ufl.replace(S, {u: previous})``.
        """
        ...


class StoredEnergy(Protocol):
    """Optional part of a :class:`FenicsxFormulation`: the energy of its nonlinear terms.

    Used by a transient step with inertia (ADR 0028) to report the stored energy
    of a nonlinear physics (a hyperelastic solid's strain energy) in the
    manifest's ``dynamics`` entry.
    """

    def stored_energy(self, context: FenicsxContext, setup: PhysicsSetup, u: Any) -> Any | None:
        """Return the functional ``E(u)`` (a UFL scalar form) whose derivative is ``N(u; v)``.

        Its unit is that of the residual times the field (J for a displacement
        in m; J/m on plane 2D models). ``None`` when there is none (the backend
        then reports the internal work done by the nonlinear terms).

        Parameters
        ----------
        context : FenicsxContext
            The same context given to :meth:`FenicsxFormulation.nonlinear`.
        setup : PhysicsSetup
            The physics being formulated.
        u : Any
            The same function given to :meth:`FenicsxFormulation.nonlinear`.
        """
        ...


class ViscousDamping(Protocol):
    """Optional part of a :class:`FenicsxFormulation`: a first time derivative next to inertia.

    Used by a transient step with inertia (ADR 0028), which solves
    ``m(d2u/dt2, v) + c(du/dt, v) + a(u, v) = L(v)``; the setup's Rayleigh damping adds to it.
    """

    def viscous_damping(
        self, context: FenicsxContext, setup: PhysicsSetup, space: Any
    ) -> Any | None:
        """Return the bilinear form ``c(u, v)`` that multiplies ``du/dt``, or ``None``.

        Parameters
        ----------
        context : FenicsxContext
            The same context given to :meth:`FenicsxFormulation.stationary`.
        setup : PhysicsSetup
            The physics being formulated.
        space : Any
            The space of the stationary forms (trial and test functions).
        """
        ...


class DiscreteGradient(Protocol):
    """Optional part of a :class:`FenicsxFormulation`: an energy-conserving step of its terms.

    Used, with :class:`StoredEnergy`, by a transient step with inertia and
    ``spectral_radius: 1`` (ADR 0028, note of 2026-12-11): the step then conserves
    the energy of an undamped, unloaded physics to Newton's tolerance, where the
    midpoint rule only keeps it within ``O(dt^2)`` and may let it grow.
    """

    def discrete_gradient(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any, previous: Any
    ) -> Any | None:
        """Return ``N(previous, u; v)`` with ``(u - previous) . N = E(u) - E(previous)``.

        A UFL form, linear in the test function, built on ``u`` (the unknown at the
        new time level) and ``previous`` (a function of the same space at the old
        level); ``E`` is :meth:`StoredEnergy.stored_energy`. ``None`` when there is
        none (the backend then uses ``N`` at the midpoint).

        Parameters
        ----------
        context : FenicsxContext
            The same context given to :meth:`FenicsxFormulation.nonlinear`.
        setup : PhysicsSetup
            The physics being formulated.
        u : Any
            The same function given to :meth:`FenicsxFormulation.nonlinear`.
        previous : Any
            The function holding the old time level.
        """
        ...


class GeometricStiffness(Protocol):
    """Optional part of a :class:`FenicsxFormulation`: the initial-stress stiffness (ADR 0051).

    Used by buckling steps, ``K phi = -lambda K_sigma phi``: ``K`` is the bilinear
    form of :meth:`FenicsxFormulation.stationary` and ``K_sigma`` this form, built
    on the stress of the previous step's solution. A formulation without it
    cannot be solved in a buckling step.
    """

    def geometric_stiffness(
        self, context: FenicsxContext, setup: PhysicsSetup, space: Any, state: Any
    ) -> Any | None:
        """Return the bilinear form ``k_sigma(u, v) = integral of sigma_0 : (grad u^T grad v)``.

        ``sigma_0`` is the stress of ``state`` (on axisymmetric models with the
        ``2 pi r`` measure and the hoop term); ``None`` when the setup has none.

        Parameters
        ----------
        context : FenicsxContext
            The same context given to :meth:`FenicsxFormulation.stationary`.
        setup : PhysicsSetup
            The physics being formulated.
        space : Any
            The space of the stationary forms (trial and test functions).
        state : Any
            dolfinx function on ``space``: the previous step's solution.

        Raises
        ------
        SimulationError
            For a setup whose geometric stiffness is not offered.
        """
        ...


@dataclass(frozen=True, slots=True)
class LoadStiffness:
    """The change of a load as the body moves (ADR 0081), and why a step may refuse it.

    Parameters
    ----------
    form : Any
        Bilinear form ``k_p(u, v)``, added to the geometric stiffness: minus the derivative of
        the load's virtual work.
    refusal : str
        What to say when its matrix is not symmetric: the load then has no potential.
    """

    form: Any
    refusal: str


class FollowingLoad(Protocol):
    """Optional part of a :class:`FenicsxFormulation`: loads that follow the body (ADR 0081).

    Used with :class:`GeometricStiffness`, in buckling steps and in modes with
    ``prestress: previous``.
    """

    def load_stiffness(
        self, context: FenicsxContext, setup: PhysicsSetup, space: Any
    ) -> LoadStiffness | None:
        """Return the stiffness of the loads that follow the body; ``None`` without any.

        Parameters
        ----------
        context : FenicsxContext
            The same context given to :meth:`FenicsxFormulation.stationary`.
        setup : PhysicsSetup
            The physics being formulated.
        space : Any
            The space of the stationary forms (trial and test functions).
        """
        ...


class ModeQuantities(Protocol):
    """Optional part of a :class:`FenicsxFormulation`: what it reports of each mode (ADR 0051)."""

    def mode_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, mode: Any, eigenvalue: float
    ) -> list[ModeQuantity]:
        """Return the quantities of one mode of an eigenvalue step, in SI.

        Called for every real mode, in the order they are written; not for the complex modes of
        a damped problem or of a field carried by a flow.
        Collective.

        Parameters
        ----------
        context : FenicsxContext
            The context given to :meth:`FenicsxFormulation.stationary`.
        setup : PhysicsSetup
            The physics being solved.
        mode : Any
            dolfinx function with the shape, scaled as the step says: the field itself, without
            the auxiliary unknowns of a mixed element.
        eigenvalue : float
            ``omega^2`` (1/s^2), a decay rate (1/s) or a load factor; exactly 0 for a mode at
            zero.
        """
        ...


class Nonlocal(Protocol):
    """Optional part of a :class:`FenicsxFormulation`: non-local residual terms (ADR 0022, §3).

    The method is not called ``nonlocal`` (the ADR's name), which is a Python keyword.
    """

    def nonlocal_terms(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[NonlocalTerm]:
        """Return the non-local terms whose coefficients the forms of ``nonlinear`` use.

        Called by the backend after :meth:`FenicsxFormulation.nonlinear`, with the
        same context and function; it should be cheap (the expensive set-up, such
        as view factors, can wait for the first ``update``, which the backend
        calls once at the start of the solve, outside Newton's method). An empty
        list when the setup has none.

        Parameters
        ----------
        context : FenicsxContext
            The same context given to :meth:`FenicsxFormulation.nonlinear`.
        setup : PhysicsSetup
            The physics being formulated.
        u : Any
            The same function given to :meth:`FenicsxFormulation.nonlinear`.
        """
        ...


class FenicsxFormulation(Protocol):
    """Weak form of one physics for FEniCSx, published by a module (``omphys.fenicsx``).

    A transient step solves ``m(du/dt, v) + a(u, v) = L(v)``: the backend builds
    the time scheme from ``a`` and ``L`` (given by :meth:`stationary`) and ``m``
    (given by :meth:`mass`). Time-dependent data use :attr:`FenicsxContext.time`.
    Terms that depend nonlinearly on the field come from :meth:`nonlinear`; the
    backend then uses Newton's method.

    A formulation that is correct on ``2d_axisymmetric`` models sets the
    attribute ``supports_axisymmetric = True``; the backend refuses such models
    otherwise. The context's measures already carry the weight ``2 pi r``, so a
    scalar physics whose operators are gradients needs nothing else; vector
    physics need the hoop terms too.

    The degree of the finite elements is the model's (ADR 0017): a formulation
    builds the spaces of its fields with :attr:`FenicsxContext.degree`. Its
    physics interface lists the degrees it offers (``degrees``), and the model
    is validated against that list.

    A formulation may also define ``boundary_quantities`` (see
    :class:`BoundaryQuantities`): the backend then evaluates them on each
    named boundary after solving (an integral, or the consistent flow of the
    field) and records them in the run manifest.

    A formulation may also define ``contact`` (see :class:`Contact`): the
    coupling across interfaces where the field jumps (ADR 0020, J2).

    A formulation may also define ``derived_fields`` (see :class:`DerivedFields`):
    fields computed from the solution (a stress), written next to it.

    A formulation may also define ``viscous_damping`` (see :class:`ViscousDamping`): a term in
    the first time derivative of a field with inertia. ``conserves_energy(setup)`` says whether
    ``a(u, v)`` comes from an energy (``True`` without it).

    A formulation may also define ``state_variables`` (see :class:`StateVariables`):
    fields accumulated in time from the solution (a thermal damage), advanced by
    the backend after every accepted step of a transient step (ADR 0038).

    A formulation may also define ``nonlocal_terms`` (see :class:`Nonlocal`): terms of
    the residual computed from the field everywhere at once (the irradiation of a
    radiation enclosure, ADR 0022), updated by the backend before every residual
    evaluation.

    A formulation may also define ``stored_energy`` (see :class:`StoredEnergy`): the
    energy of its nonlinear terms, reported by transient steps with inertia; and
    ``discrete_gradient`` (see :class:`DiscreteGradient`): an energy-conserving
    form of those terms over a time step.

    A formulation may also define ``rigid_motions`` (see
    :class:`~omphys.infrastructure.fenicsx.supports.RigidMotionsOf`): the motions its
    supports must stop, checked by the backend before a solve without inertia.

    A formulation may also define ``storage`` (see :class:`Storage`): a stored
    quantity that is nonlinear in the field (a heat capacity tabulated in
    temperature, ADR 0024). When it returns a form, a transient step uses it in
    place of :meth:`mass`, which is then not called.

    A physics declared ``quasi_static`` (no time derivative, ADR 0018) is
    solved by a transient step as a stationary problem at each instant of the
    span; neither :meth:`mass` nor ``storage`` is called for it.
    """

    def stationary(self, context: FenicsxContext, setup: PhysicsSetup) -> LinearForms:
        """Return the linear forms of the steady problem (also the spatial part of a transient).

        Raises
        ------
        SimulationError
            If the setup uses a feature the formulation does not support yet.
        """
        ...

    def mass(self, context: FenicsxContext, setup: PhysicsSetup, space: Any) -> Any:
        """Return the bilinear form ``m(u, v)`` multiplying the time derivative.

        Parameters
        ----------
        context : FenicsxContext
            The same context given to :meth:`stationary`.
        setup : PhysicsSetup
            The physics being formulated.
        space : Any
            The function space returned by :meth:`stationary`.

        Raises
        ------
        SimulationError
            If a material lacks a property needed by transient studies.
        """
        ...

    def nonlinear(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> NonlinearTerms | None:
        """Return the nonlinear terms of the residual, or ``None`` if the problem is linear.

        Parameters
        ----------
        context : FenicsxContext
            The same context given to :meth:`stationary`.
        setup : PhysicsSetup
            The physics being formulated.
        u : Any
            dolfinx function, in the space returned by :meth:`stationary`, that
            stands for the unknown field in ``N(u; v)``.
        """
        ...


class WeightedMeasure:
    """A UFL measure with a weight: ``f * WeightedMeasure(dx, w)`` is ``(f * w) * dx``.

    Parameters
    ----------
    measure : Any
        UFL measure (``dx`` or ``ds``) restricted to some tags.
    weight : Any
        UFL expression multiplying every integrand.
    """

    __slots__ = ("measure", "weight")

    def __init__(self, measure: Any, weight: Any) -> None:
        """Store the measure and the weight."""
        self.measure = measure
        self.weight = weight

    def __rmul__(self, integrand: Any) -> Any:
        """Return the form ``integrand * weight * measure``."""
        return (integrand * self.weight) * self.measure


def _constant_values(expression: Any) -> Callable[[Any], Any]:
    """Interpolation callable of a UFL expression that folded to a constant.

    UFL simplifies ``0 * x`` to zero, so ``473.15[K] + 0[K/m]*x`` becomes a
    number with no mesh, which ``dolfinx.fem.Expression`` refuses ("Could not
    extract MPI communicator"); ``Function.interpolate`` takes this callable
    instead, which fills every point with the number (or the constant vector).
    """
    import numpy as np

    shape = expression.ufl_shape
    if not shape:
        number = float(expression)
        return lambda x: np.full(x.shape[1], number)
    column = np.array([float(expression[i]) for i in np.ndindex(*shape)]).reshape(-1, 1)
    return lambda x: np.repeat(column, x.shape[1], axis=1)


class FenicsxContext:
    """Mesh, tags and helpers for building the forms of one physics setup.

    On a ``2d_axisymmetric`` model the mesh coordinates are ``(r, z)`` and
    :meth:`dx` and :meth:`ds` carry the weight ``2 pi r``: integrals are over
    the solid of revolution, in m^3 and m^2, as in a 3D model.

    Parameters
    ----------
    model : SimulationModel
        The validated model.
    mesh : MeshedGeometry
        The mesh; its handle is a dolfinx ``MeshData``.
    setup : PhysicsSetup
        The physics being formulated.
    step : Step
        The study step being solved.
    """

    def __init__(
        self, model: SimulationModel, mesh: MeshedGeometry, setup: PhysicsSetup, step: Step
    ) -> None:
        """Store the inputs; dolfinx objects are created on demand."""
        self.model = model
        self.meshed = mesh
        self.setup = setup
        self.step = step
        data = mesh.handle
        self.mesh = data.mesh
        self.cell_tags = data.cell_tags
        self.facet_tags = data.facet_tags
        self.view: Any = getattr(data, "view", None)
        """The sub-mesh view when the physics is on part of the regions (ADR 0025), else ``None``.

        A :class:`~omphys.infrastructure.fenicsx.submesh.SubMeshView`: :attr:`mesh`,
        :attr:`cell_tags` and :attr:`facet_tags` are then those of the sub-mesh of the
        physics' regions, where formulations build everything as on a whole mesh.
        Formulations need not look at it.
        """
        self._updates: list[tuple[Any, Any]] = []  # (function, compiled expression) in time
        self._clocks: list[Any] = []  # time constants of sub-meshes, set by :meth:`update`
        self._followers: list[Callable[[], None]] = []  # called last by :meth:`update`
        self._field_conditions: list[FieldCondition] = []  # essential values that read fields
        self._used_properties: list[str] = []  # material properties the forms asked for
        self._optional_properties: set[str] = set()  # those with a default
        self.fixed: list[Any] = []
        """The dolfinx constants of :meth:`constant`: their values never change in a step."""
        self.entity_maps: list[Any] = []
        """dolfinx entity maps of the sub-meshes the forms' spaces live on (ADR 0020, J2).

        Empty unless the field is broken along contact interfaces (see
        :mod:`~omphys.infrastructure.fenicsx.blocks`); :meth:`form` passes them on.
        """
        self.store: dict[str, Any] = {}
        """Objects a formulation shares between its methods for this context.

        For example the constants its ``nonlinear`` forms use and its
        ``nonlocal_terms`` update (ADR 0022); the backend never reads it.
        """
        self.output_dir: Path | None = None
        """Results folder of the run, set by the backend (e.g. for a cache next to the results)."""
        self.base_dir: Path | None = getattr(mesh, "base_dir", None)
        """Folder of the model file (relative paths in settings are taken from it), if known."""
        self.fields: dict[str, Any] = {}
        """dolfinx functions of the fields of *other* physics this one may read, by name.

        Set by the backend before the forms are built (ADR 0018, section 4):
        the members of the physics' coupled group (their latest iterate, or
        the unknown of the same solve) and the results of the groups and steps
        solved before. :meth:`value`, :meth:`material_expression` and
        :meth:`material_integral` add them to the fields a formulation passes,
        so a conductivity tabulated in ``temperature`` works in a formulation
        that only passes ``{"electric_potential": u}``; the formulation never
        knows whether such a field is held fixed or iterated.
        """
        self.rate: Any = None
        """Rate of change of the physics' own field at the end of the last transient step.

        A dolfinx function on the field's space, ``(u1 - u0) / dt`` of
        the last step, set by the backend for the derived fields after a transient
        step that integrated the field in time (ADR 0044: the displacement current
        of the electroquasistatic formulation); ``None`` otherwise (a stationary
        step, a quasi-static physics, a coupled group or a broken field).
        """
        self.solved: dict[str, Any] = {}
        """The solution of every field of the physics, by name, for what is derived from it.

        Set by the backend before ``derived_fields``, ``region_quantities`` and
        ``scalar_quantities``, whose ``u`` is the first field only (ADR 0033).
        """
        self.state_fields: dict[str, Any] = {}
        """UFL of the user state variables (ADR 0042) the forms may read, by name.

        Set by the backend before the forms are built: for the variables the
        physics carries (and those of a physics solved with it on the same mesh),
        their predictor at :attr:`time` in a transient step and their values in a
        stationary one. Merged with :attr:`fields` by :meth:`value` and the material
        helpers; a field a formulation passes wins.
        """
        self.global_fields: dict[str, Any] = {}
        """dolfinx constants of the model's global variables (ADR 0043), by name.

        Set by the backend; events change their values during a transient step.
        """
        self.external: dict[str, ExternalFunction | ExternalScalar] = {}
        """The external fields of a co-simulated step (ADR 0053), by name.

        Set by the backend before the forms are built; only an ``ExternalDatum`` of an
        expression reads them, and the participant of the co-simulation fills them.
        """
        self.notes: list[str] = []
        """Lines a formulation adds to the run's notes while building its forms.

        For example the largest cell Péclet number of a convection term (ADR 0026);
        the backend copies them to the run's notes (printed and in the manifest).
        """
        self.matrices: list[MatrixReport] = []
        """Small matrices a formulation reports while building its forms.

        For example the Maxwell capacitance matrix of electrostatics (ADR 0049); the
        backend writes each one to a CSV file and lists it in the manifest under
        ``engine.matrices`` (see :mod:`~omphys.infrastructure.fenicsx.matrices`).
        """

    @cached_property
    def time(self) -> Any:
        """Current time, in s, as a dolfinx constant (0 s until the backend sets it).

        In a transient step it holds the time being solved for; formulations may
        use it in time-dependent data, and the time scheme evaluates their forms
        at the times it needs.
        """
        return clock(self.mesh)

    @property
    def degree(self) -> int:
        """Degree of the finite elements the model chose for this physics (ADR 0017).

        From ``discretization.degree`` in the model file; 1 (P1) by default.
        Formulations build the spaces of their fields with it, e.g.
        ``fem.functionspace(context.mesh, ("Lagrange", context.degree))``.
        """
        return self.setup.discretization.degree

    @property
    def axisymmetric(self) -> bool:
        """Whether the model is 2D axisymmetric (mesh ``x`` is the radius ``r``)."""
        return self.model.geometry.space is Space.AXISYMMETRIC

    @cached_property
    def radius(self) -> Any:
        """Radial coordinate ``r``, in m, as a UFL expression (axisymmetric models)."""
        import ufl

        return ufl.SpatialCoordinate(self.mesh)[0]

    @cached_property
    def cell_diameter(self) -> Any:
        """Diameter of each cell, in m, as a UFL expression.

        UFL's ``CellDiameter`` on straight cells. UFL does not have it on
        second-order cells: there it is a piecewise constant function with the
        largest distance between two nodes of the cell.
        """
        import numpy as np
        import ufl
        from dolfinx import fem

        if self.mesh.geometry.cmaps[0].degree == 1:
            return ufl.CellDiameter(self.mesh)
        topology = self.mesh.topology
        cell_map = topology.index_map(topology.dim)
        cells = np.arange(cell_map.size_local + cell_map.num_ghosts, dtype=np.int32)
        diameter = fem.Function(fem.functionspace(self.mesh, ("DG", 0)), name="cell_diameter")
        diameter.x.array[diameter.function_space.dofmap.list[:, 0]] = self.mesh.h(
            topology.dim, cells
        )
        return diameter

    @property
    def quadrature(self) -> dict[str, int]:
        """Metadata of the physics' measures: the quadrature degree, if the model fixes it.

        Empty when ``discretization.quadrature_degree`` is not given: UFL then
        estimates the degree of each integrand, which grows without bound with
        nested non-polynomial functions (``exp`` of ``exp`` of a P2 gradient).
        """
        degree = self.setup.discretization.quadrature_degree
        return {} if degree is None else {"quadrature_degree": degree}

    def _weighted(self, measure: Any) -> Any:
        """Add the weight ``2 pi r`` to a measure on axisymmetric models."""
        import math

        if not self.axisymmetric:
            return measure
        return WeightedMeasure(measure, 2 * math.pi * self.radius)

    @property
    def boundary_measure_unit(self) -> str:
        """SI unit of the boundary measure :meth:`ds`: m^2 in 3D and axisymmetric, else m or 1.

        A plane 2D model stands for a unit depth, so a boundary integral is per
        metre of depth; in 1D a boundary is a point.
        """
        if self.axisymmetric or self.dimension == 3:
            return "m^2"
        return "m" if self.dimension == 2 else "1"

    @property
    def volume_measure_unit(self) -> str:
        """SI unit of the volume measure :meth:`dx`: m^3 in 3D and axisymmetric, else m^2 or m.

        A plane 2D model stands for a unit depth, so a volume integral is per
        metre of depth (m^3/m = m^2); in 1D it is per unit cross-section (m).
        """
        if self.axisymmetric or self.dimension == 3:
            return "m^3"
        return "m^2" if self.dimension == 2 else "m"

    @property
    def dimension(self) -> int:
        """Topological dimension of the mesh."""
        return int(self.mesh.topology.dim)

    def region_tag(self, name: Identifier) -> int:
        """Physical tag of a region."""
        return int(self.meshed.region_tags[str(name)])

    def boundary_tag(self, name: Identifier) -> int:
        """Physical tag of an outer boundary."""
        return int(self.meshed.boundary_tags[str(name)])

    def interface_tag(self, name: Identifier) -> int:
        """Physical tag of an interface between two regions (ADR 0020)."""
        return int(self.meshed.interface_tags[str(name)])

    def facet_tag(self, name: Identifier) -> int:
        """Physical tag of an outer boundary or an interface, in the facet tags."""
        key = str(name)
        if key in self.meshed.interface_tags:
            return int(self.meshed.interface_tags[key])
        return int(self.meshed.boundary_tags[key])

    def interface_sides(self, name: Identifier) -> tuple[Identifier, Identifier]:
        """Return the two regions of an interface: ``(first, second)``, its ``'+'`` and ``'-'``."""
        sides = self.model.geometry.boundary(name).sides
        if sides is None:  # pragma: no cover - callers pass interfaces
            msg = f"{name} is an outer boundary, not an interface between two regions"
            raise SimulationError(msg)
        return sides

    def interface_normal(self, name: Identifier) -> Any:
        """Return the unit normal of an interface, from its first region into its second.

        Valid inside integrals over :meth:`dS` of that interface, whose ``'+'``
        side is the first region.
        """
        import ufl

        del name  # every interface is oriented the same way: '+' is its first region
        return ufl.FacetNormal(self.mesh)("+")

    @cached_property
    def _interface_data(self) -> list[tuple[int, Any]]:
        """Ordered interior-facet integration entities of every interface (ADR 0020, O1).

        For each interface, ``(cell, local facet)`` of its first region come
        first, so that ``'+'`` is the first region in :meth:`dS` (UFL's own
        choice of side is arbitrary). Owned facets only, as dolfinx assembles;
        the mesh is ghosted across shared facets, so both cells are local.
        """
        import numpy as np
        from dolfinx import fem

        topology = self.mesh.topology
        tdim = topology.dim
        topology.create_connectivity(tdim - 1, tdim)
        topology.create_connectivity(tdim, tdim - 1)
        cell_map = topology.index_map(tdim)
        region = np.full(cell_map.size_local + cell_map.num_ghosts, -1, dtype=np.int64)
        region[self.cell_tags.indices] = self.cell_tags.values
        data: list[tuple[int, Any]] = []
        covered = set(self.model.regions_of(self.setup))
        for name in self.model.geometry.interface_names:
            if str(name) not in self.meshed.interface_tags:  # pragma: no cover - mesher tags all
                continue
            if not set(self.interface_sides(name)) <= covered:  # outer for the physics, or off
                continue
            tag = self.interface_tag(name)
            facets = self.facet_tags.find(tag)
            entities = fem.compute_integration_domains(
                fem.IntegralType.interior_facet, topology, facets
            )
            pairs = np.array(entities, dtype=np.int32).reshape(-1, 4)
            first = self.region_tag(self.interface_sides(name)[0])
            swap = region[pairs[:, 0]] != first
            pairs[swap] = pairs[swap][:, [2, 3, 0, 1]]
            data.append((tag, pairs.reshape(np.shape(entities))))
        return data

    def regions(self) -> tuple[Identifier, ...]:
        """Regions where the physics applies (those of the continuity group, for a group)."""
        return self.model.regions_of(self.setup)

    def function_space(self, element: Any) -> Any:
        """Return a dolfinx function space for the physics' field, e.g. ``("Lagrange", 2)``.

        On the mesh, or on the sub-mesh of a continuity group when the field
        is broken along contact interfaces (ADR 0020, J2). Formulations build
        their spaces with this, never with ``fem.functionspace(context.mesh, ...)``.
        """
        from dolfinx import fem

        return fem.functionspace(self.mesh, element)

    def form(self, form: Any) -> Any:
        """Compile a UFL form (or lists of them), passing the sub-meshes' entity maps if any."""
        from omphys.infrastructure.fenicsx.joint_forms import compile_form

        return compile_form(form, self.entity_maps)

    def outer_faces(self) -> tuple[Identifier, ...]:
        """Outer faces of the physics, in model order, for the quantities reported per boundary.

        Every outer boundary of the model on the whole mesh; on the sub-mesh of a
        physics on part of the regions (ADR 0025), the outer boundaries that
        touch its regions and the one-sided interfaces (outer faces for it).
        """
        if self.view is not None:
            faces: tuple[Identifier, ...] = self.view.outer_faces()
            return faces
        names = self.model.geometry.boundary_names
        return tuple(b for b in names if str(b) in self.meshed.boundary_tags)

    def dx(self, regions: Iterable[Identifier] = ()) -> Any:
        """Volume measure over some regions; all regions of the physics when empty.

        Weighted by ``2 pi r`` on axisymmetric models.
        """
        import ufl

        measure = ufl.Measure(
            "dx", domain=self.mesh, subdomain_data=self.cell_tags, metadata=self.quadrature
        )
        tags = tuple(self.region_tag(r) for r in (tuple(regions) or self.regions()))
        return self._weighted(measure(tags))

    def ds(self, boundaries: Iterable[Identifier]) -> Any:
        """Surface measure over some outer faces; weighted by ``2 pi r`` if axisymmetric.

        Outer boundaries of the model and, for a physics on part of the regions
        (ADR 0025), one-sided interfaces, which are outer faces for it (the
        normal points out of its regions).
        """
        import ufl

        measure = ufl.Measure(
            "ds", domain=self.mesh, subdomain_data=self.facet_tags, metadata=self.quadrature
        )
        return self._weighted(measure(tuple(self.facet_tag(b) for b in boundaries)))

    def exterior_subdomain(self, name: Identifier) -> tuple[int, Any]:
        """Return the subdomain id and data of an outer face's facets, as :meth:`ds` uses."""
        return self.facet_tag(name), self.facet_tags

    def dS(self, interfaces: Iterable[Identifier]) -> Any:  # noqa: N802 - UFL's name
        """Measure over some interfaces between two regions (ADR 0020).

        The ``'+'`` side of each interface is its first region (``between``),
        so ``n('+')`` points from the first region into the second (see
        :meth:`interface_normal`). Integrands must be restricted (``v('+')``);
        on axisymmetric models the weight ``2 pi r('+')`` is added.
        """
        import math

        import ufl

        measure = ufl.Measure(
            "dS", domain=self.mesh, subdomain_data=self._interface_data, metadata=self.quadrature
        )
        restricted = measure(tuple(self.interface_tag(i) for i in interfaces))
        if not self.axisymmetric:
            return restricted
        return WeightedMeasure(restricted, 2 * math.pi * self.radius("+"))

    def faces(self, boundary: Identifier, side: Identifier | None = None) -> Any:
        """Return the faces of a boundary as ``(cell, local facet)``, one row each.

        Each face has the cell that its values are taken from: the only one of an outer face,
        or that of the region ``side`` on an interface between two regions of the physics
        (ADR 0093). With ``side``, only the faces of the cells of that region. Each face is on
        one process.
        """
        import numpy as np
        from dolfinx import fem

        topology = self.mesh.topology
        tdim = topology.dim
        topology.create_connectivity(tdim - 1, tdim)
        topology.create_connectivity(tdim, tdim - 1)
        tagged = self.facet_tags.find(self.facet_tag(boundary))
        sides = self.model.geometry.boundary(boundary).sides
        if sides is not None and set(sides) <= set(self.regions()):
            kind = fem.IntegralType.interior_facet
        else:
            kind = fem.IntegralType.exterior_facet
        found = np.array(
            fem.compute_integration_domains(kind, topology, tagged), dtype=np.int32
        ).reshape(-1, 2)
        if side is None:
            return found
        return found[np.isin(found[:, 0], self.cell_tags.find(self.region_tag(side)))]

    def ds_of(self, faces: Any) -> Any:
        """Surface measure over some :meth:`faces`, read from the cell of each one.

        Weighted by ``2 pi r`` on axisymmetric models.
        """
        import ufl

        measure = ufl.Measure(
            "ds",
            domain=self.mesh,
            subdomain_data=[(1, faces.reshape(-1))],
            metadata=self.quadrature,
        )
        return self._weighted(measure(1))

    def no_area(self) -> float:
        """Area up to which faces have none: the round-off of those on the axis. Collective."""
        import numpy as np
        from mpi4py import MPI

        if not self.axisymmetric:
            return 0.0
        size = float(np.abs(self.mesh.geometry.x).max(initial=0.0))
        return 1e-12 * float(self.mesh.comm.allreduce(size, op=MPI.MAX)) ** 2

    def area(self, boundaries: Iterable[Identifier], degree: int = 1) -> float:
        """Area of some outer faces together, as the measure :meth:`ds` has it.

        In :attr:`boundary_measure_unit`: m^2 in 3D and, with the revolution, on axisymmetric
        models; m in plane 2D; a count of faces in 1D. Of the whole physics, also where the
        field is broken along contacts. Collective.

        Parameters
        ----------
        boundaries : iterable of Identifier
            The faces.
        degree : int, optional
            Degree of the test functions of the form that the area is for. On curved cells the
            quadrature is not exact, and the area is then integrated at the points of that
            form, so that what is divided by it adds up again.
        """
        from dolfinx import default_scalar_type, fem
        from mpi4py import MPI

        simplex = self.mesh.topology.cell_name() in ("interval", "triangle", "tetrahedron")
        straight = simplex and self.mesh.geometry.cmaps[0].degree == 1
        one: Any = fem.Constant(self.mesh, default_scalar_type(1.0))
        if not straight:
            one = fem.Function(fem.functionspace(self.mesh, ("Lagrange", degree)))
            one.x.array[:] = 1.0
        local = fem.assemble_scalar(fem.form(one * self.ds(boundaries)))
        return float(self.mesh.comm.allreduce(float(local), op=MPI.SUM))

    def spread(
        self,
        totals: Sequence[ParameterValue],
        boundaries: Sequence[Identifier],
        what: str,
        degree: int = 1,
    ) -> list[Any]:
        """Densities of totals spread evenly over some outer faces, as UFL, in SI units.

        Each total (a power, a current, the components of a force) divided by the
        :meth:`area` of the faces together, measured on this mesh, so that the integral of the
        density over them is the total. The run's notes say the area. Collective.

        Parameters
        ----------
        totals : sequence of Quantity or Expression
            The totals; they may vary in time.
        boundaries : sequence of Identifier
            The faces that share them.
        what : str
            What is spread, for the note and the error (the type of the condition).
        degree : int, optional
            Degree of the test functions (see :meth:`area`).

        Raises
        ------
        SimulationError
            If the faces have no area, as those on the axis of revolution.
        """
        area = self.area(boundaries, degree)
        names = ", ".join(map(str, boundaries))
        if area <= self.no_area():
            msg = (
                f"physics {self.setup.label}: {what} on {names}: no area to spread it over; "
                "a boundary on the axis of revolution has none"
            )
            raise SimulationError(msg)
        unit = self.boundary_measure_unit
        where = f"physics {self.setup.label}: {what} on {names}"
        if unit == "m^2":
            note = f"{where}: spread evenly over {area:.3g} m^2"
        elif unit == "m":
            note = f"{where}: spread evenly over {area:.3g} m; it is per metre of depth"
        else:
            note = f"{where}: spread evenly over {round(area)} point(s); it is per square metre"
        if note not in self.notes:
            self.notes.append(note)
        return [self.value(total) / area for total in totals]

    def constant(self, value: Quantity) -> Any:
        """Return a dolfinx constant holding the SI value of a quantity."""
        from dolfinx import default_scalar_type, fem

        constant = fem.Constant(self.mesh, default_scalar_type(value.si_value))
        self.fixed.append(constant)
        return constant

    @cached_property
    def coordinates(self) -> dict[str, Any]:
        """Coordinate names of the model's space to UFL expressions, in m.

        ``x``, ``y``, ``z`` as the space has them; ``r`` and ``z`` (mesh ``x``
        and ``y``) on axisymmetric models.
        """
        import ufl

        x = ufl.SpatialCoordinate(self.mesh)
        names = self.model.geometry.space.coordinates
        return {name: x[i] for i, name in enumerate(names)}

    def value(
        self,
        value: ParameterValue,
        fields: Mapping[str, Any] | None = None,
        tests: Mapping[str, Any] | None = None,
    ) -> Any:
        """UFL expression of a parameter value, in SI units (ADR 0015).

        A constant becomes a dolfinx constant, as :meth:`constant` gives; an
        expression or a table becomes UFL: coordinates are components of the
        spatial coordinate (in m), ``t`` is :attr:`time` (so the time scheme
        evaluates it at the instants it needs) and fields are taken from
        ``fields``, then from the other physics' :attr:`fields`.

        Terms with a value that depends on a field belong in the formulation's
        ``nonlinear``; so do terms of the bilinear form ``a`` whose coefficient
        depends on time, because the backend assembles ``a`` once (it refuses
        an ``a`` that uses :attr:`time`). Time-dependent data of ``L`` are
        fine: the right-hand side is assembled at every step.

        Parameters
        ----------
        value : Quantity or Expression
            The parameter value (``Parameters.value(name)``).
        fields : Mapping[str, Any], optional
            UFL objects of the solved fields by name, e.g. ``{"temperature": u}``,
            in SI units.
        tests : Mapping[str, Any], optional
            UFL test functions by field name, for ``test(field)`` in a weak
            contribution (ADR 0026, item 8).

        Raises
        ------
        SimulationError
            If the value depends on a field not in ``fields``, is a table
            in space or a field that refuses extrapolation, or is a vector.
        """
        if isinstance(value, Quantity):
            return self.constant(value)
        merged = self._merged(fields)
        merged.update({name: e.value for name, e in self.external.items()})  # names are unique
        scope = UflScope(self.coordinates, self.time, merged, dict(tests or {}))
        vectors = [n for n in value.fields if getattr(merged.get(n), "ufl_shape", ())]
        try:
            result: Any = to_ufl(value, scope)
        except ValueError:  # UFL on "velocity + 1[m/s]"
            if not vectors:
                raise
            result = None
        # "velocity" where a component is meant (ADR 0063)
        if result is None or len(getattr(result, "ufl_shape", ())) > 0:
            named = ", ".join(f"{n}_{c}" for n in vectors for c in self.coordinates)
            msg = (
                f"physics {self.setup.label}: the value {value} "
                + ("uses" if result is None else "is")
                + " a vector, a number is needed; "
                f"read a component ({named})"
            )
            raise SimulationError(msg)
        return result

    def _merged(self, fields: Mapping[str, Any] | None) -> dict[str, Any]:
        """Return the fields a formulation passes, over the other physics' (:attr:`fields`).

        A global variable keeps its name against a component (``velocity_x``, ADR 0063),
        as the validation reads it, whether or not the vector field is solved yet.
        """
        merged = {**self.fields, **self.state_fields, **dict(fields or {})}
        return {**merged, **self.global_fields}

    def _compiled(self, value: Expression, space: Any, what: str) -> Any:
        """Compile a value that does not depend on a field for interpolation into ``space``.

        A ``dolfinx.fem.Expression``, or a callable of the points when UFL folded
        the value to a constant (``473.15[K] + 0[K/m]*x``), which has no mesh to
        compile on (:func:`_constant_values`).

        Raises
        ------
        SimulationError
            If the value depends on a solved field.
        """
        import ufl
        from dolfinx import fem

        if Dependence.FIELD in value.depends_on():
            msg = (
                f"physics {self.setup.label}: {what} cannot depend on a solved field "
                f"({value}); it may vary in space and time"
            )
            raise SimulationError(msg)
        if space.mesh is self.mesh:
            expression = self.value(value)
        else:  # a sub-mesh space (ADR 0020, J2): its own coordinates and time constant
            x = ufl.SpatialCoordinate(space.mesh)
            names = self.model.geometry.space.coordinates
            now = clock(space.mesh, float(self.time.value))
            self._clocks.append(now)  # follows :attr:`time` in :meth:`update`
            expression = to_ufl(value, UflScope({n: x[i] for i, n in enumerate(names)}, now, {}))
        if not ufl.domain.extract_domains(expression):
            return _constant_values(expression)
        return fem.Expression(settled(expression), space.element.interpolation_points)

    def interpolate(
        self,
        target: Any,
        value: ParameterValue,
        what: str = "the value",
        *,
        follow_time: bool = False,
    ) -> None:
        """Fill a dolfinx function with a value at the current :attr:`time`.

        A constant fills every degree of freedom; an expression or a table in
        space and time is interpolated into the function's space. With
        ``follow_time``, a value that depends on time is interpolated again by
        :meth:`update`, like the data of :meth:`dirichlet` (for essential
        conditions a formulation builds itself, e.g. on one component of a
        vector field).

        Parameters
        ----------
        target : Any
            dolfinx function to fill.
        value : Quantity or Expression
            The value, e.g. an initial temperature.
        what : str, optional
            What the value is, for messages.
        follow_time : bool, optional
            Interpolate a value that depends on time again at each change of time.

        Raises
        ------
        SimulationError
            If the value depends on a solved field.
        """
        if isinstance(value, Quantity):
            target.x.array[:] = value.si_value
            return
        compiled = self._compiled(value, target.function_space, what)
        target.interpolate(compiled)
        target.x.scatter_forward()
        if follow_time and Dependence.TIME in value.depends_on():
            self._updates.append((target, compiled))

    def dirichlet(
        self, space: Any, boundaries: Iterable[Identifier], value: ParameterValue
    ) -> Any:
        """Essential condition fixing the field to ``value`` on some boundaries (ADR 0015).

        A constant gives a plain dolfinx condition, as before. An expression or a
        table in space and/or time is interpolated into a function of ``space``;
        when it depends on time, :meth:`update` interpolates it again, and the
        backend calls that after each change of :attr:`time` (so a θ step uses the
        value at its new time level). One that reads the field of another physics is
        interpolated by :meth:`refresh_conditions`, before each solve
        (:mod:`~omphys.infrastructure.fenicsx.field_conditions`).

        Parameters
        ----------
        space : Any
            dolfinx function space of the field.
        boundaries : iterable of Identifier
            Boundaries where the field is fixed.
        value : Quantity or Expression
            The prescribed value, in SI units once evaluated.

        Raises
        ------
        SimulationError
            If the value reads the physics' own field, a state or a global variable.
        """
        from dolfinx import default_scalar_type, fem

        dofs = self.boundary_dofs(space, boundaries)
        if isinstance(value, Quantity):
            return fem.dirichletbc(default_scalar_type(value.si_value), dofs, space)
        if Dependence.FIELD in value.depends_on():
            condition = FieldCondition(self, space, value, dofs)
            self._field_conditions.append(condition)
            return fem.dirichletbc(condition.prescribed, dofs)
        compiled = self._compiled(value, space, "the value of an essential condition")
        prescribed = fem.Function(space)
        prescribed.interpolate(compiled)
        prescribed.x.scatter_forward()
        if Dependence.TIME in value.depends_on():
            self._updates.append((prescribed, compiled))
        return fem.dirichletbc(prescribed, dofs)

    @property
    def time_dependent_conditions(self) -> bool:
        """Whether some essential condition depends on time (see :meth:`update`)."""
        return bool(self._updates or self._followers)

    def follow(self, follower: Callable[[], None]) -> None:
        """Have ``follower`` called by :meth:`update`, after the conditions given by values.

        For an essential condition whose value a formulation computes itself at each time,
        such as the potential of a floating conductor (ADR 0049): it writes the values into
        the function of its condition. Collective.
        """
        self._followers.append(follower)

    def update(self) -> None:
        """Compute the time-dependent essential conditions again at the current time."""
        for of_submesh in self._clocks:
            of_submesh.value = self.time.value
        for prescribed, compiled in self._updates:
            prescribed.interpolate(compiled)
            prescribed.x.scatter_forward()
        for follower in self._followers:
            follower()

    def refresh_conditions(self, *, start: bool = False) -> bool:
        """Evaluate the essential conditions that read other physics' fields, as these are now.

        The backend calls it before each solve; with ``start``, where the fields read may
        not have been solved yet (see :meth:`FieldCondition.refresh`). Returns whether
        there is any such condition.
        """
        for condition in self._field_conditions:
            condition.refresh(start=start)
        return bool(self._field_conditions)

    @staticmethod
    def depends_on(value: ParameterValue) -> frozenset[Dependence]:
        """Return what a value depends on: space, time and/or a field; empty if constant."""
        return value.depends_on() if isinstance(value, Expression) else frozenset()

    @property
    def used_properties(self) -> tuple[str, ...]:
        """Material properties the formulation has asked for so far, in order of first use.

        The backend checks the solved field against their tables and validity
        ranges after the solve (see :mod:`~omphys.infrastructure.fenicsx.table_range`).
        """
        return tuple(self._used_properties)

    def _property_models(self, name: str) -> list[tuple[Identifier, Material, Any]]:
        """(region, material, property model) of a property over the physics' regions.

        Those whose material does not give it are left out if the formulation has a default
        for it (:meth:`material_field`).
        """
        if name not in self._used_properties:
            self._used_properties.append(name)
        models = []
        for region in self.regions():
            material = self.model.material_of(region)
            if material is None:  # pragma: no cover - the model already checks this
                msg = f"region {region} has no material"
                raise SimulationError(msg)
            if name in self._optional_properties and not material.has_property(name):
                continue
            try:
                prop = material.get_property(name)
            except UnknownEntityError as error:
                kinds = {Stationary: "stationary", Transient: "transient"}
                kinds |= {Eigenfrequency: "eigenfrequency", Eigenvalue: "eigenvalue"}
                kinds |= {Buckling: "buckling"}
                kind = kinds[type(self.step)]
                msg = f"physics {self.setup.label}: {error} (needed by the {kind} step)"
                raise SimulationError(msg) from error
            models.append((region, material, prop.model))
        return models

    def _scalar_models(self, name: str) -> list[tuple[Identifier, Material, ScalarModel]]:
        """(region, material, scalar model): the property, or each principal value (ADR 0048)."""
        return [
            (region, material, part)
            for region, material, model in self._property_models(name)
            for part in scalar_parts(model)
        ]

    def material_tables(self, name: str) -> tuple[TabulatedModel, ...]:
        """Tables of a property over the physics' regions (empty if it is constant everywhere).

        A formulation uses this to know whether a property depends on a field
        (then its terms are nonlinear, see :meth:`material_expression`). The
        principal values of an anisotropic property count (ADR 0048).
        """
        models = self._scalar_models(name)
        return tuple(m for _, _, m in models if isinstance(m, TabulatedModel))

    def material_expressions(self, name: str) -> tuple[ExpressionModel, ...]:
        """Expressions of a property over the physics' regions (ADR 0045); empty if none."""
        models = self._scalar_models(name)
        return tuple(m for _, _, m in models if isinstance(m, ExpressionModel))

    def material_varies(self, name: str) -> bool:
        """Whether a property (or a principal value) is tabulated or an expression somewhere.

        Then a formulation builds it with :meth:`material_expression` (or
        :meth:`material_tensor_expression`); otherwise :meth:`material_field`
        (:meth:`material_tensor_field`) gives the cell-wise constants (ADR 0045, 0048).
        """
        return any(not isinstance(m, ConstantModel) for _, _, m in self._scalar_models(name))

    def material_is_tensor(self, name: str) -> bool:
        """Whether some region gives the property as a tensor or principal values (ADR 0048)."""
        return any(isinstance(m, TENSOR_MODELS) for _, _, m in self._property_models(name))

    def material_reads(self, name: str) -> frozenset[str]:
        """Names a property reads over the physics' regions (ADR 0045).

        The variable of each table and the fields, state and global variables of
        each expression, plus ``"t"`` when an expression reads the time; for an
        anisotropic property, those of its principal values (ADR 0048).
        """
        return frozenset().union(*(names_read(m) for _, _, m in self._property_models(name)))

    def material_nonlinear(self, name: str, field: str) -> bool:
        """Whether a property belongs in Newton's residual rather than in the bilinear form.

        True when it reads the physics' own ``field`` (a table in it, or an
        expression of it or of its gradient: the problem is nonlinear), or when an
        expression reads something that changes while the backend keeps ``a``:
        the time, a user state variable (its predictor, ADR 0042) or a global
        variable (ADR 0043). The residual is re-evaluated at every Newton
        iteration and step; a term linear in the field converges in one
        iteration (ADR 0045).
        """
        reads = self.material_reads(name)
        moving = {"t", *self.state_fields, *self.global_fields}
        return field in reads or bool(reads & moving)

    def material_field(self, name: str, default: float | None = None) -> Any:
        """Field of a material property over the physics' regions, for any form.

        A cell-wise (DG0) function of the constant values; where a region gives
        the property as an expression of space only (ADR 0045), that expression
        is added in its cells, so the result is UFL.

        Parameters
        ----------
        name : str
            The property.
        default : float, optional
            Its SI value in the regions whose material does not give it.

        Raises
        ------
        SimulationError
            If a region's material lacks the property and there is no ``default``, or the
            property is tabulated or an expression of time or of a field (use
            :meth:`material_expression`, and :meth:`material_nonlinear` to place it),
            or a tensor (use :meth:`material_tensor_field`, ADR 0048).
        """
        from dolfinx import fem

        if default is not None:
            self._optional_properties.add(name)
        self._refuse_tensor(name, "material_field", "material_tensor_field")
        space = fem.functionspace(self.mesh, ("DG", 0))
        values = fem.Function(space, name=name)
        expression: Any = values
        if default is not None:
            values.x.array[:] = default
        for region, material, model in self._property_models(name):
            cells = self.cell_tags.find(self.region_tag(region))
            if isinstance(model, ExpressionModel) and beyond_space(model) is None:
                values.x.array[cells] = 0  # not the default: the expression is added
                expression = expression + self.in_cells(cells, self._expression_ufl(model, {}))
                continue
            if refusal := space_only_refusal(material, name, model, self.setup.label):
                raise SimulationError(refusal)
            values.x.array[cells] = model.value.si_value
        values.x.scatter_forward()
        return expression

    def _region_indicator(self, cells: Any) -> Any:
        """DG0 function equal to 1 in some cells and 0 elsewhere."""
        from dolfinx import fem

        indicator = fem.Function(fem.functionspace(self.mesh, ("DG", 0)))
        indicator.x.array[cells] = 1.0
        indicator.x.scatter_forward()
        return indicator

    def in_cells(self, cells: Any, value: Any, elsewhere: Any = None) -> Any:
        """UFL equal to ``value`` in some cells, where alone it is read, and to another elsewhere.

        ``cells`` are those of :meth:`region_cells`; ``elsewhere``, of the shape of ``value``, is
        zero if not given. A conditional and not a product by the indicator: outside its regions
        an expression may have no value (``1 / temperature`` where the temperature, not solved
        there, is zero), and zero times that is not a number (ADR 0045, note of 2026-12-28).
        UFL differentiates a conditional branch by branch, so this holds for its derivative too.
        """
        import ufl

        if elsewhere is None:
            elsewhere = ufl.zero(ufl.shape(value))
        return ufl.conditional(ufl.gt(self._region_indicator(cells), 0.5), value, elsewhere)

    def _expression_ufl(self, model: ExpressionModel, fields: Mapping[str, Any]) -> Any:
        """UFL of a property given as an expression (ADR 0045), with the merged fields."""
        scope = UflScope(self.coordinates, self.time, self._merged(fields))
        return to_ufl(model.expression, scope)

    def material_expression(self, name: str, fields: Mapping[str, Any]) -> Any:
        """UFL expression of a material property that may be tabulated in a solved field.

        Constant regions contribute a DG0 field; each tabulated region adds its
        table, linearly interpolated in the field it depends on and held
        constant outside the table, times the region's indicator; each region
        that gives an expression (ADR 0045) adds it, translated with the
        coordinates, :attr:`time`, the fields given and those of the other
        physics, the state and the global variables, in its cells only (a field
        it reads may not be solved in the others).

        Parameters
        ----------
        name : str
            The property, e.g. ``thermal_conductivity``.
        fields : Mapping[str, Any]
            UFL expressions of the fields the tables may depend on, by variable
            name, e.g. ``{"temperature": u}``, in SI units. The fields of the
            other physics (:attr:`fields`) are added (ADR 0018).

        Raises
        ------
        SimulationError
            If a material lacks the property, a table or an expression depends
            on a variable not in ``fields``, a table refuses extrapolation
            (not supported), or the property is a tensor (use
            :meth:`material_tensor_expression`, ADR 0048).
        """
        from dolfinx import fem

        self._refuse_tensor(name, "material_expression", "material_tensor_expression")
        fields = self._merged(fields)
        space = fem.functionspace(self.mesh, ("DG", 0))
        constant = fem.Function(space, name=name)
        expression: Any = constant
        for region, material, model in self._property_models(name):
            cells = self.cell_tags.find(self.region_tag(region))
            if isinstance(model, ConstantModel):
                constant.x.array[cells] = model.value.si_value
                continue
            if isinstance(model, ExpressionModel):
                try:
                    value = self._expression_ufl(model, fields)
                except SimulationError as error:
                    msg = f"material {material.id}: {name}: {error}"
                    raise SimulationError(msg, error.location) from error
                expression = expression + self.in_cells(cells, value)
                continue
            self._check_table(material, name, model, fields)
            variable = str(model.variable)
            indicator = fem.Function(space)
            indicator.x.array[cells] = 1.0
            indicator.x.scatter_forward()
            expression = expression + indicator * interpolate_table(model, fields[variable])
        constant.x.scatter_forward()
        return expression

    def _refuse_tensor(self, name: str, helper: str, tensor_helper: str) -> None:
        """Raise if a property is anisotropic: a scalar helper must not read it (ADR 0048)."""
        for _, material, model in self._property_models(name):
            if isinstance(model, TENSOR_MODELS):
                msg = (
                    f"material {material.id}: {name} is anisotropic (a tensor, ADR 0048), "
                    f"and physics {self.setup.label} reads it as a scalar here ({helper}; "
                    f"a formulation that supports tensors uses {tensor_helper})"
                )
                raise SimulationError(msg)

    def material_tensor_field(self, name: str) -> Any:
        """Tensor of an anisotropic material property over the physics' regions (ADR 0048).

        A ``d x d`` UFL matrix (``d`` the size of the gradient): ``R diag(k_1, ...,
        k_d) R^T`` for principal values (the columns of ``R`` the normalised local
        axes, in UFL, so an orientation that varies in space works), the matrix
        for a full tensor (its ``(r, z)`` block on axisymmetric models), and
        ``k I`` for a region that gives a scalar. Regions with constant matrices
        share a cell-wise (DG0) tensor function; the others add their matrix in the
        cells of the region. Where no region gives a tensor, the result is
        :meth:`material_field`'s scalar, so isotropic forms are unchanged
        (``K * grad(u)`` is then ``k grad(u)``).

        Raises
        ------
        SimulationError
            As :meth:`material_field`: a value (or principal value) that is
            tabulated or reads time or a field.
        """
        if not self.material_is_tensor(name):
            return self.material_field(name)
        return self._tensor(name, None)

    def material_tensor_expression(self, name: str, fields: Mapping[str, Any]) -> Any:
        """Tensor of an anisotropic property whose principal values may read fields (ADR 0048).

        As :meth:`material_tensor_field`, with principal values tabulated in, or
        expressions of, the fields given and those of the other physics (as
        :meth:`material_expression`). Where no region gives a tensor, the
        result is :meth:`material_expression`'s scalar.

        Raises
        ------
        SimulationError
            As :meth:`material_expression`.
        """
        if not self.material_is_tensor(name):
            return self.material_expression(name, fields)
        return self._tensor(name, self._merged(fields))

    @staticmethod
    def along(value: Any, direction: Any) -> Any:
        """Directional value ``(u . K u) / |u|^2`` of a tensor along ``u`` (ADR 0048).

        The scalar a stabilisation parameter (SUPG) needs: ``k`` itself for a
        scalar, exact for a flow along a principal axis, ``tr(K)/d`` where ``u`` is
        zero.
        """
        import ufl

        if ufl.shape(value) == ():
            return value
        norm2 = ufl.dot(direction, direction)
        safe = ufl.conditional(ufl.gt(norm2, 0), norm2, 1.0)
        mean = ufl.tr(value) / ufl.shape(value)[0]
        return ufl.conditional(
            ufl.gt(norm2, 0), ufl.dot(direction, value * direction) / safe, mean
        )

    def _tensor(self, name: str, fields: dict[str, Any] | None) -> Any:
        """Build the tensor of ``material_tensor_field`` (``fields=None``) or ``_expression``."""
        import numpy as np
        from dolfinx import fem

        d = self.mesh.geometry.dim
        space = fem.functionspace(self.mesh, ("DG", 0, (d, d)))
        constant = fem.Function(space, name=name)
        blocks = constant.x.array.reshape(-1, d * d)
        expression: Any = constant
        for region, material, model in self._property_models(name):
            cells = self.cell_tags.find(self.region_tag(region))
            matrix = _constant_matrix(model, d)
            if matrix is not None:
                blocks[cells] = np.asarray(matrix, dtype=float).ravel()
                continue
            value = self._varying_tensor(material, name, model, d, fields)
            expression = expression + self.in_cells(cells, value)
        constant.x.scatter_forward()
        return expression

    def _varying_tensor(
        self,
        material: Material,
        name: str,
        model: Any,
        d: int,
        fields: dict[str, Any] | None,
    ) -> Any:
        """UFL matrix of a property that varies: a scalar times I, or rotated principal values."""
        import ufl

        if not isinstance(model, PrincipalModel):  # a varying scalar (a tensor is constant)
            return self._scalar_ufl(material, name, model, fields) * ufl.Identity(d)
        values = [self._scalar_ufl(material, name, v, fields) for v in model.values[:d]]
        rotation = self._rotation_ufl(material, name, model.orientation, d)
        return ufl.as_matrix(
            [
                [
                    sum(rotation[i][k] * values[k] * rotation[j][k] for k in range(d))
                    for j in range(d)
                ]
                for i in range(d)
            ]
        )

    def _scalar_ufl(
        self, material: Material, name: str, model: ScalarModel, fields: dict[str, Any] | None
    ) -> Any:
        """UFL of one scalar value; ``fields=None`` refuses what reads time or a field."""
        if isinstance(model, ConstantModel):
            return self.constant(model.value)
        if fields is None and (
            refusal := space_only_refusal(
                material, f"a principal value of {name}", model, self.setup.label
            )
        ):
            raise SimulationError(refusal)
        if isinstance(model, ExpressionModel):
            try:
                return self._expression_ufl(model, fields or {})
            except SimulationError as error:
                msg = f"material {material.id}: {name}: {error}"
                raise SimulationError(msg, error.location) from error
        assert fields is not None
        self._check_table(material, name, model, fields)
        return interpolate_table(model, fields[str(model.variable)])

    def _rotation_ufl(
        self, material: Material, name: str, orientation: Orientation, d: int
    ) -> list[list[Any]]:
        """Columns of ``R`` (the local axes) as nested lists of UFL or floats."""
        import ufl

        if isinstance(orientation, Angle2D):
            angle = self._orientation_value(orientation.angle)
            c, s = ufl.cos(angle), ufl.sin(angle)
            return [[c, -s], [s, c]]
        if isinstance(orientation, Axes3D):
            e1 = ufl.as_vector([self._orientation_value(c) for c in orientation.e1])
            e2 = ufl.as_vector([self._orientation_value(c) for c in orientation.e2])
            e1, e2 = e1 / ufl.sqrt(ufl.dot(e1, e1)), e2 / ufl.sqrt(ufl.dot(e2, e2))
            e3 = ufl.cross(e1, e2)
            note = (
                f"material {material.id}: the local axes of {name} vary in space; they are "
                "normalised, and keeping them orthogonal is the model's responsibility "
                "(ADR 0048)"
            )
            if note not in self.notes:
                self.notes.append(note)
            return [[e1[i], e2[i], e3[i]] for i in range(3)]
        if isinstance(orientation, EulerZYX):
            a, b, g = (self._orientation_value(x) for x in orientation.angles)
            ca, sa, cb, sb = ufl.cos(a), ufl.sin(a), ufl.cos(b), ufl.sin(b)
            cg, sg = ufl.cos(g), ufl.sin(g)
            rz = ufl.as_matrix([[ca, -sa, 0], [sa, ca, 0], [0, 0, 1]])
            ry = ufl.as_matrix([[cb, 0, sb], [0, 1, 0], [-sb, 0, cb]])
            rx = ufl.as_matrix([[1, 0, 0], [0, cg, -sg], [0, sg, cg]])
            r = ufl.dot(ufl.dot(rz, ry), rx)
            return [[r[i, j] for j in range(3)] for i in range(3)]
        return [[1.0 if i == j else 0.0 for j in range(d)] for i in range(d)]

    def _orientation_value(self, value: Quantity | Expression | float) -> Any:
        """UFL of an angle (in rad) or a direction component; expressions read only space."""
        if isinstance(value, Expression):
            return to_ufl(value, UflScope(self.coordinates, self.time, {}))
        if isinstance(value, Quantity):
            return self.constant(value)
        return self.constant(Quantity.dimensionless(value))

    def material_integral(
        self, names: Iterable[str], fields: Mapping[str, Any], reference: float
    ) -> Any:
        r"""Antiderivative in a solved field of a product of material properties (ADR 0024).

        For the properties :math:`f_1, \dots, f_m` it returns, region by region,
        :math:`H(x) = \int_{x_{ref}}^{x} f_1(s) \cdots f_m(s) \, ds`, with ``x``
        the field the tables depend on: exact (piecewise polynomial, see
        :func:`~omphys.infrastructure.fenicsx.expressions.table_product_integral`)
        where some property is tabulated, the DG0 product times
        ``x - reference`` where all are constant. The heat formulation asks for
        ``("density", "heat_capacity")`` in the temperature: the enthalpy per
        unit volume, in J/m^3.

        Parameters
        ----------
        names : iterable of str
            The properties to multiply.
        fields : Mapping[str, Any]
            UFL expressions of the fields, by variable name, in SI units. Tabulated
            regions use the field their tables depend on; constant regions use
            the first one given.
        reference : float
            Where ``H`` vanishes, in SI units of the field (the same in every region).

        Raises
        ------
        SimulationError
            If a material lacks a property, a table depends on a variable not in
            ``fields``, the tables of a material depend on different variables,
            or a table refuses extrapolation.
        """
        from dolfinx import fem

        names = tuple(names)
        given = dict(fields)  # constant regions use the first field the formulation gives
        fields = self._merged(fields)
        models = [self._property_models(name) for name in names]
        space = fem.functionspace(self.mesh, ("DG", 0))
        constant = fem.Function(space, name="_".join(names))
        tabulated: dict[str, tuple[list[TableFactor], list[Any]]] = {}
        for index, (region, material, _) in enumerate(models[0]):
            cells = self.cell_tags.find(self.region_tag(region))
            factors: list[TableFactor] = []
            for name, by_region in zip(names, models, strict=True):
                model = by_region[index][2]
                if isinstance(model, ConstantModel):
                    factors.append(model.value.si_value)
                    continue
                if isinstance(model, ExpressionModel):
                    msg = (
                        f"material {material.id}: {name} is an expression; the antiderivative "
                        f"of {', '.join(names)} needs constants or tables (ADR 0024, ADR 0045)"
                    )
                    raise SimulationError(msg)
                self._check_table(material, name, model, fields)
                factors.append(model)
            tables = [f for f in factors if isinstance(f, TabulatedModel)]
            if not tables:
                product = 1.0
                for f in factors:
                    product *= float(f)  # type: ignore[arg-type]
                constant.x.array[cells] = product
                continue
            variables = {str(t.variable) for t in tables}
            if len(variables) > 1:
                msg = (
                    f"material {material.id}: {', '.join(names)} are tabulated in different "
                    f"variables ({', '.join(sorted(variables))}); their product cannot be "
                    "integrated"
                )
                raise SimulationError(msg)
            tabulated.setdefault(str(material.id), (factors, []))[1].append(cells)
        constant.x.scatter_forward()
        expression: Any = constant * (next(iter(given.values())) - reference)
        for factors, cells in tabulated.values():
            [variable] = {str(f.variable) for f in factors if isinstance(f, TabulatedModel)}
            indicator = fem.Function(space)
            for some in cells:
                indicator.x.array[some] = 1.0
            indicator.x.scatter_forward()
            h = integrate_table_product(factors, fields[variable], reference)
            expression = expression + indicator * h
        return expression

    def _check_table(
        self, material: Material, name: str, model: TabulatedModel, fields: Mapping[str, Any]
    ) -> None:
        """Raise unless a material table depends on a given field and allows extrapolation."""
        variable = str(model.variable)
        if variable not in fields:
            solved = ", ".join(fields) or "nothing"
            msg = (
                f"material {material.id}: {name} is tabulated in {variable}, which the "
                f"physics {self.setup.label} neither solves nor reads from another physics "
                f"(it has {solved})"
            )
            raise SimulationError(msg)
        if refusal := held_ends_refusal(material, name, model):
            raise SimulationError(refusal)

    def region_cells(self, region: Identifier) -> Any:
        """Cells of a region, on the mesh of :meth:`function_space` (local and ghost).

        What ``space.dofmap.list`` takes to find the degrees of freedom of a region. On the
        sub-mesh of a continuity group, those of the group.
        """
        return self.cell_tags.find(self.region_tag(region))

    def boundary_facets(self, boundaries: Iterable[Identifier]) -> Any:
        """Facets of some outer boundaries or interfaces, on the mesh of :meth:`function_space`.

        What ``dolfinx.fem.locate_dofs_topological`` takes to find the degrees of freedom of
        a sub-space (one component of a vector field); :meth:`boundary_dofs` does it for a
        whole space. On the sub-mesh of a continuity group, those of the group.
        """
        import numpy as np

        return np.concatenate(
            [self.facet_tags.find(self.facet_tag(b)) for b in boundaries]
        ).astype(np.int32)

    def boundary_dofs(self, space: Any, boundaries: Iterable[Identifier]) -> Any:
        """Degrees of freedom of ``space`` on some outer boundaries or interfaces."""
        from dolfinx import fem

        return fem.locate_dofs_topological(
            space, self.dimension - 1, self.boundary_facets(boundaries)
        )


def _constant_matrix(model: Any, d: int) -> list[list[float]] | None:
    """SI matrix of a property that is the same in every cell of a region; else ``None``.

    ``k I`` for a constant scalar, the ``d x d`` block of a full tensor (the
    ``(r, z)`` block of an axisymmetric ``(r, z, theta)`` one), ``R diag(k) R^T`` for
    constant principal values with a constant orientation (ADR 0048).
    """
    if isinstance(model, ConstantModel):
        k = model.value.si_value
        return [[k if i == j else 0.0 for j in range(d)] for i in range(d)]
    if isinstance(model, TensorModel):
        return [list(row[:d]) for row in model.matrix[:d]]
    if isinstance(model, PrincipalModel) and model.is_constant:
        return [list(row) for row in model.matrix(d)]
    return None
