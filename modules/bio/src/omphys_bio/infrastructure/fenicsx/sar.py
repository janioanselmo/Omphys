r"""Specific absorption rate for ``bioheat``: a source per unit mass, and the SAR of Joule heating.

**Source** ``specific_absorption_rate`` (ADR 0032 item 5.3): the heat generated
per unit volume is :math:`Q = \rho \, SAR`, with :math:`\rho` the ``density`` of
each region's material (constant; a DG0 field over the source's regions) and
:math:`SAR` in W/kg a constant or an expression in space, time and fields. When
it depends on the temperature the term goes to Newton's residual, as heat does
for ``heat_source``.

**Derived field** ``specific_absorption_rate`` (W/kg): with a ``joule_heating``
coupling into the physics (ADR 0018; RF ablation in the quasi-static
approximation, Berjano 2006), :math:`SAR = \sigma |\nabla V|^2 / \rho` over the
coupling's regions and zero elsewhere, with :math:`\sigma` the
``electrical_conductivity`` read as the coupling reads it (constant or tabulated
in the potential or the temperature) and :math:`V` the solved potential. It is
interpolated into discontinuous Lagrange elements of degree
:math:`2(p_V - 1)`, the degree of :math:`|\nabla V_h|^2`: exact cell by cell for
a conductivity constant in each cell. It is skipped when the potential lives on
another mesh (a sub-domain physics, ADR 0025) and, with a note, when a region of the coupling
has no constant ``density``, which the equation itself does not need. dolfinx and ufl are imported
inside the functions.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.materials import ConstantModel
from omphys.domain.physics import PhysicsSetup
from omphys.domain.shared import Identifier
from omphys.infrastructure.fenicsx import DerivedField, FenicsxContext

SOURCE = "specific_absorption_rate"
"""Name of the source type and of its parameter (W/kg)."""
POTENTIAL = "electric_potential"
CONDUCTIVITY = "electrical_conductivity"
JOULE = "joule_heating"


def density_on(context: FenicsxContext, regions: Iterable[Identifier]) -> Any:
    """Cell-wise (DG0) density in kg/m^3 over ``regions`` (zero elsewhere).

    Raises
    ------
    SimulationError
        If a region's material lacks ``density`` or tabulates it.
    """
    from dolfinx import fem

    space = fem.functionspace(context.mesh, ("DG", 0))
    values = fem.Function(space, name="density")
    for region in regions:
        material = context.model.material_of(region)
        if material is None or not material.has_property("density"):
            msg = f"region {region}: {SOURCE} needs the density of its material"
            raise SimulationError(msg)
        model = material.get_property("density").model
        if not isinstance(model, ConstantModel):
            msg = f"material {material.id}: {SOURCE} needs a constant density"
            raise SimulationError(msg)
        values.x.array[context.cell_tags.find(context.region_tag(region))] = model.value.si_value
    values.x.scatter_forward()
    return values


def sar_sources(setup: PhysicsSetup) -> list[Any]:
    """Return the ``specific_absorption_rate`` sources of the setup."""
    return [s for s in setup.sources if str(s.type) == SOURCE]


def source_regions(context: FenicsxContext, source: Any) -> tuple[Identifier, ...]:
    """Regions of a source: its own, or else every region of the physics."""
    return tuple(source.regions) if source.regions else context.regions()


def power_density(context: FenicsxContext, source: Any, fields: Any = None) -> Any:
    """``rho * SAR`` in W/m^3 for one source, as a UFL expression."""
    rho = density_on(context, source_regions(context, source))
    return rho * context.value(source.parameters.value(SOURCE), fields)


def _conductivity(
    context: FenicsxContext, regions: tuple[Identifier, ...], potential: Any, u: Any
) -> Any:
    """Return the conductivity over ``regions``: DG0 if constant there, else the expression."""
    from dolfinx import fem

    models = []
    for region in regions:
        material = context.model.material_of(region)
        if material is None or not material.has_property(CONDUCTIVITY):
            msg = f"region {region}: the specific absorption rate needs its {CONDUCTIVITY}"
            raise SimulationError(msg)
        models.append((region, material.get_property(CONDUCTIVITY).model))
    if not all(isinstance(m, ConstantModel) for _, m in models):
        fields = {POTENTIAL: potential, "temperature": u}
        return context.material_tensor_expression(CONDUCTIVITY, fields)  # or a tensor
    sigma = fem.Function(fem.functionspace(context.mesh, ("DG", 0)))
    for region, model in models:
        assert isinstance(model, ConstantModel)
        sigma.x.array[context.cell_tags.find(context.region_tag(region))] = model.value.si_value
    sigma.x.scatter_forward()
    return sigma


def _without_density(context: FenicsxContext, regions: Iterable[Identifier]) -> list[str]:
    """Return the regions whose material has no constant density."""
    missing = []
    for region in regions:
        material = context.model.material_of(region)
        if (
            material is None
            or not material.has_property("density")
            or not isinstance(material.get_property("density").model, ConstantModel)
        ):
            missing.append(str(region))
    return missing


def joule_sar(context: FenicsxContext, setup: PhysicsSetup, u: Any) -> list[DerivedField]:
    """Return the SAR of the Joule heating into this physics, or ``[]`` (see the module).

    Raises
    ------
    SimulationError
        If a region of the coupling lacks the conductivity.
    """
    import ufl
    from dolfinx import fem

    couplings = [
        c for c in context.model.couplings_into(setup.label) if str(c.interface.name) == JOULE
    ]
    potential = context.fields.get(POTENTIAL)
    if not couplings or potential is None or potential.function_space.mesh is not context.mesh:
        return []
    regions = tuple(dict.fromkeys(r for c in couplings for r in context.model.coupling_regions(c)))
    if missing := _without_density(context, regions):
        note = (
            f"physics {setup.label}: {SOURCE} of the Joule heating is not written: it needs a "
            f"constant density in the material of every heated region, and there is none in "
            f"{', '.join(missing)}"
        )
        if note not in context.notes:
            context.notes.append(note)
        return []
    indicator = fem.Function(fem.functionspace(context.mesh, ("DG", 0)))
    for region in regions:
        indicator.x.array[context.cell_tags.find(context.region_tag(region))] = 1.0
    indicator.x.scatter_forward()
    sigma = _conductivity(context, regions, potential, u)
    rho = density_on(context, regions)
    safe = rho + (1.0 - indicator)  # 1 outside the coupling: no division by zero there
    sar = indicator * ufl.inner(sigma * ufl.grad(potential), ufl.grad(potential)) / safe
    degree = 2 * (potential.function_space.ufl_element().embedded_superdegree - 1)
    space = fem.functionspace(context.mesh, ("DG", degree))
    field = fem.Function(space, name=SOURCE)
    field.interpolate(fem.Expression(sar, space.element.interpolation_points))
    field.x.scatter_forward()
    return [DerivedField(SOURCE, "W/kg", field)]
