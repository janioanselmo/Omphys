"""What a module's FEniCSx formulation receives: mesh, tags, measures and material fields.

Formulations (``<module>/infrastructure/fenicsx/``) build UFL forms from a
:class:`FenicsxContext`, so they never deal with Gmsh tags, units or material
lookups themselves. dolfinx and ufl are imported inside the methods.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any, Protocol

from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.domain.geometry import Space
from omphys.domain.materials import ConstantModel
from omphys.domain.model import SimulationModel
from omphys.domain.physics import PhysicsSetup
from omphys.domain.shared import Identifier, Quantity, UnknownEntityError
from omphys.domain.study import Stationary, Step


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
    """

    field_name: str
    space: Any
    a: Any
    L: Any
    bcs: list[Any] = field(default_factory=list)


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
    """

    form: Any
    guess: float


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

    @cached_property
    def time(self) -> Any:
        """Current time, in s, as a dolfinx constant (0 s until the backend sets it).

        In a transient step it holds the time being solved for; formulations may
        use it in time-dependent data, and the time scheme evaluates their forms
        at the times it needs.
        """
        from dolfinx import default_scalar_type, fem

        return fem.Constant(self.mesh, default_scalar_type(0.0))

    @property
    def axisymmetric(self) -> bool:
        """Whether the model is 2D axisymmetric (mesh ``x`` is the radius ``r``)."""
        return self.model.geometry.space is Space.AXISYMMETRIC

    @cached_property
    def radius(self) -> Any:
        """Radial coordinate ``r``, in m, as a UFL expression (axisymmetric models)."""
        import ufl

        return ufl.SpatialCoordinate(self.mesh)[0]

    def _weighted(self, measure: Any) -> Any:
        """Add the weight ``2 pi r`` to a measure on axisymmetric models."""
        import math

        if not self.axisymmetric:
            return measure
        return WeightedMeasure(measure, 2 * math.pi * self.radius)

    @property
    def dimension(self) -> int:
        """Topological dimension of the mesh."""
        return int(self.mesh.topology.dim)

    def region_tag(self, name: Identifier) -> int:
        """Physical tag of a region."""
        return int(self.meshed.region_tags[str(name)])

    def boundary_tag(self, name: Identifier) -> int:
        """Physical tag of a boundary."""
        return int(self.meshed.boundary_tags[str(name)])

    def regions(self) -> tuple[Identifier, ...]:
        """Regions where the physics applies."""
        return self.model.regions_of(self.setup)

    def check_whole_domain(self) -> None:
        """Raise unless the physics applies to every region (subdomains come later)."""
        if set(self.regions()) != set(self.model.geometry.region_names):
            msg = (
                f"physics {self.setup.label} applies to only part of the geometry; "
                "the FEniCSx backend solves on the whole domain for now"
            )
            raise SimulationError(msg)

    def dx(self, regions: Iterable[Identifier] = ()) -> Any:
        """Volume measure over some regions; all regions of the physics when empty.

        Weighted by ``2 pi r`` on axisymmetric models.
        """
        import ufl

        measure = ufl.Measure("dx", domain=self.mesh, subdomain_data=self.cell_tags)
        tags = tuple(self.region_tag(r) for r in (tuple(regions) or self.regions()))
        return self._weighted(measure(tags))

    def ds(self, boundaries: Iterable[Identifier]) -> Any:
        """Surface measure over some (outer) boundaries; weighted by ``2 pi r`` if axisymmetric."""
        import ufl

        measure = ufl.Measure("ds", domain=self.mesh, subdomain_data=self.facet_tags)
        return self._weighted(measure(tuple(self.boundary_tag(b) for b in boundaries)))

    def constant(self, value: Quantity) -> Any:
        """Return a dolfinx constant holding the SI value of a quantity."""
        from dolfinx import default_scalar_type, fem

        return fem.Constant(self.mesh, default_scalar_type(value.si_value))

    def material_field(self, name: str) -> Any:
        """Cell-wise (DG0) field of a material property over the physics' regions.

        Raises
        ------
        SimulationError
            If a region's material lacks the property, or the property is
            tabulated (not supported by the backend yet).
        """
        from dolfinx import fem

        space = fem.functionspace(self.mesh, ("DG", 0))
        values = fem.Function(space, name=name)
        for region in self.regions():
            material = self.model.material_of(region)
            if material is None:  # pragma: no cover - the model already checks this
                msg = f"region {region} has no material"
                raise SimulationError(msg)
            try:
                prop = material.get_property(name)
            except UnknownEntityError as error:
                kind = "stationary" if isinstance(self.step, Stationary) else "transient"
                msg = f"physics {self.setup.label}: {error} (needed by the {kind} step)"
                raise SimulationError(msg) from error
            if not isinstance(prop.model, ConstantModel):
                msg = (
                    f"material {material.id}: {name} is tabulated; the FEniCSx backend "
                    "supports constant properties for now"
                )
                raise SimulationError(msg)
            cells = self.cell_tags.find(self.region_tag(region))
            values.x.array[cells] = prop.model.value.si_value
        values.x.scatter_forward()
        return values

    def boundary_dofs(self, space: Any, boundaries: Iterable[Identifier]) -> Any:
        """Degrees of freedom of ``space`` on some boundaries."""
        import numpy as np
        from dolfinx import fem

        facets = np.concatenate(
            [self.facet_tags.find(self.boundary_tag(b)) for b in boundaries]
        ).astype(np.int32)
        return fem.locate_dofs_topological(space, self.dimension - 1, facets)
