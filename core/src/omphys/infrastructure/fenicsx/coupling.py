"""What a coupling module's FEniCSx terms receive and return (ADR 0018, section 4).

A coupling module publishes, in the entry-point group ``omphys.fenicsx.couplings``
and under the name of its coupling type, an object satisfying
:class:`FenicsxCoupling`. The backend gives it a :class:`CoupledGroup` (by role:
the physics' context, its unknown, test function and space) and adds the
:class:`CouplingTerm` items it returns to the residuals ``a(u) - L + N(u)`` of
the physics they belong to; the module never builds a solver. dolfinx and ufl
are imported by the modules, inside their methods.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from omphys.application.ports.simulation import SimulationError
from omphys.domain.coupling import CouplingSetup
from omphys.domain.shared import Identifier
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.plugins.installed import entry_points

COUPLING_ENTRY_POINT_GROUP = "omphys.fenicsx.couplings"
"""Entry-point group where coupling modules publish their FEniCSx terms, by coupling type."""


@dataclass(slots=True)
class RolePart:
    """What a coupling sees of the physics bound to one of its roles.

    Parameters
    ----------
    label : str
        Label of the physics in the model.
    context : FenicsxContext
        Its context (measures, material properties, the fields of the others).
    u : Any
        dolfinx function of its field: the unknown of its solve for a physics
        solved with the coupling (a UFL expression of it for a mixed space, ADR 0037), its
        result for one solved earlier.
    test : Any
        Test function of its space (terms written into it are linear in it), the mixed one
        for a mixed space.
    space : Any
        dolfinx function space of its field.
    """

    label: str
    context: FenicsxContext
    u: Any
    test: Any
    space: Any


@dataclass(slots=True)
class CoupledGroup:
    """The physics a coupling binds, by role, and every field they can see.

    Parameters
    ----------
    roles : dict of str to RolePart
        The bound physics, by role name; those of a role of several physics by the name
        of their slot, ``species.A`` (see :meth:`members`). A role left out is absent.
    fields : dict of str to Any
        dolfinx functions of every field of the bound physics, by field name
        (what material tables in another physics' field need).
    """

    roles: dict[str, RolePart]
    fields: dict[str, Any] = field(default_factory=dict)

    def __getitem__(self, role: str) -> RolePart:
        """Return the part of a role.

        Raises
        ------
        SimulationError
            If the coupling has no such role.
        """
        try:
            return self.roles[role]
        except KeyError:
            msg = f"no role {role!r}; roles: {', '.join(self.roles)}"
            raise SimulationError(msg) from None

    def members(self, role: str) -> dict[str, RolePart]:
        """Return the parts of a role of several physics, by the key the model gives each."""
        start = f"{role}."
        return {
            name.removeprefix(start): part
            for name, part in self.roles.items()
            if name.startswith(start)
        }


@dataclass(slots=True)
class CouplingTerm:
    """A contribution of a coupling to the residual of one physics.

    Parameters
    ----------
    role : str
        The role whose physics receives it (one the coupling ``writes``), or the slot
        ``role.key`` in a role of several physics. A term for a physics that the step
        does not solve (held at its result of an earlier step) is left out.
    form : Any
        UFL form linear in that physics' test function, *added* to its residual
        ``a(u) - L + N(u)``: a source enters with a minus sign, e.g.
        ``-sigma |grad V|^2 v dx`` for the Joule heat. It may contain the
        unknowns of any bound physics; the backend solves the receiving
        physics with Newton's method, so it need not be linear in them.
    """

    role: str
    form: Any


@dataclass(slots=True)
class CouplingEnergy:
    r"""The energy a coupling's terms store in one physics when its field is zero (ADR 0028).

    A term :math:`g(v)` linear in the test function and independent of the
    receiving field :math:`u` (a thermal stress) is the derivative of the energy
    :math:`E_c(u) = g(u) + c`, where :math:`c` does not depend on :math:`u`; the
    stored energy of the physics is then :math:`\tfrac12 a(u, u) + E_c(u)`. The
    backend forms :math:`g(u)` itself; the coupling gives :math:`c` (for a thermal
    strain :math:`\tfrac12 \int \varepsilon_{th} : C : \varepsilon_{th}\,dx`, the
    energy of the fully restrained strain). Used for the energies of a physics
    solved with inertia; a term whose coupling gives no energy counts as a load
    (its work is reported with the work of the loads).

    Parameters
    ----------
    role : str
        The role whose physics stores it (one the coupling ``writes``).
    form : Any
        UFL functional (a scalar integrand times a measure), in J (J/m on plane
        2D models); it may contain the fields of every bound physics and the time.
    """

    role: str
    form: Any


@dataclass(slots=True)
class RegionIntegrand:
    """A quantity a coupling reports for each of its regions: the integral of a UFL expression.

    The backend integrates it with the receiving physics' ``dx`` over each
    region of the coupling (so with ``2 pi r`` on axisymmetric models), sums
    over the processes and records it in the manifest, with the total.

    Parameters
    ----------
    name : str
        Quantity name, e.g. ``joule_power``.
    unit : str
        SI unit of the integral, e.g. ``W`` (``W/m`` on plane 2D models).
    integrand : Any
        Scalar UFL expression, e.g. ``sigma |grad V|^2``.
    description : str, optional
        What it is, recorded beside the values when given (the equation of a reaction).
    """

    name: str
    unit: str
    integrand: Any
    description: str = ""


@dataclass(slots=True)
class BoundaryIntegrals:
    """A quantity a coupling reports for each of some boundaries: the values of UFL functionals.

    The coupling gives whole functionals, with their measures, since the side an interface is
    seen from is its own affair. The backend sums them over the processes and records them in the
    manifest by ``boundary``, with the total.

    Parameters
    ----------
    name : str
        Quantity name, e.g. ``electromagnetic_wall_power``.
    unit : str
        SI unit, e.g. ``W``.
    forms : dict of str to Any
        UFL functional (a scalar integrand times a measure) by the name of the boundary.
    description : str, optional
        What it is, recorded beside the values when given.
    """

    name: str
    unit: str
    forms: dict[str, Any]
    description: str = ""


@dataclass(frozen=True, slots=True)
class CouplingTable:
    """A table that a coupling's terms read, in the field of one of the bound physics.

    Outside it the terms hold the end values, as material tables do; the backend follows the
    field and the manifest says when it left the table (ADR 0024, section 5).

    Parameters
    ----------
    name : str
        What the table gives, e.g. ``rate_constants``.
    role : str
        The role, or the slot ``role.key``, whose physics solves the field the table is in.
        It must be a scalar field.
    limits : tuple of float
        First and last points of the table, in the SI unit of that field.
    regions : tuple of Identifier, optional
        Where it is read, if not on every region of the coupling (a table of one material).
    constant : bool, optional
        The value is a constant or an expression and ``limits`` its ``valid_for`` range, not a
        table.
    """

    name: str
    role: str
    limits: tuple[float, float]
    regions: tuple[Identifier, ...] = ()
    constant: bool = False


class FenicsxCoupling(Protocol):
    """FEniCSx terms of one coupling type, published by a coupling module.

    A coupling may also define ``region_quantities(group, setup)``, returning
    a list of :class:`RegionIntegrand` evaluated after the solve (at every
    output instant of a transient step), e.g. the Joule power, for the energy
    check ``P = V I``; ``boundary_integrals(group, setup)``, returning a list of
    :class:`BoundaryIntegrals`, evaluated at the same instants; and
    ``zero_field_energy(group, setup)``, returning a list of :class:`CouplingEnergy`,
    asked only when a physics it writes into is solved with inertia (the energy
    balance of ADR 0028).

    ``tables(group, setup)``, also optional, returns a list of :class:`CouplingTable`: the tables
    the terms read in a field of the bound physics. The backend follows the field over the
    coupling's regions, at the start and at every accepted time step, and warns if it left one.

    ``supports_contact = True`` says that the terms take a physics whose field jumps
    across contact interfaces (ADR 0020). As a role that is read, its ``u`` is then the
    broken field on the whole mesh, with ``u('+')`` and ``u('-')`` on an interface; as a
    role that is written, ``terms`` is called once per continuity group, with that
    group's context and test function (its ``regions()`` tell which side of an interface
    it has), and once with the context of the whole field, whose terms are not used (what it
    leaves in that context's ``store`` serves the derived fields). Without it such a physics
    is refused. The coupling's interface declares the same
    (:attr:`~omphys.domain.coupling.CouplingInterface.supports_contact`), so that the
    validation refuses it too.
    """

    def terms(self, group: CoupledGroup, setup: CouplingSetup) -> list[CouplingTerm]:
        """Return the terms the coupling adds to the residuals of the physics it writes into.

        Parameters
        ----------
        group : CoupledGroup
            The bound physics, by role.
        setup : CouplingSetup
            The coupling as the model configures it (regions: see
            ``SimulationModel.coupling_regions``, given here through the
            contexts' ``dx``).

        Raises
        ------
        SimulationError
            If the setup uses a feature the coupling does not support yet.
        """
        ...


def load_coupling(name: str, group: str = COUPLING_ENTRY_POINT_GROUP) -> FenicsxCoupling:
    """Load the FEniCSx terms of a coupling type.

    Raises
    ------
    SimulationError
        If no installed module provides them.
    """
    matches = [ep for ep in entry_points(group=group) if ep.name == name]
    if not matches:
        msg = f"no FEniCSx terms are installed for coupling {name!r}"
        raise SimulationError(msg)
    coupling: FenicsxCoupling = matches[0].load()
    return coupling
