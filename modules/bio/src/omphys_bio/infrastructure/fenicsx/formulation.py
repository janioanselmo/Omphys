r"""Pennes bioheat for FEniCSx: the heat formulation plus perfusion and metabolism.

The forms are those of :class:`~omphys_heat.infrastructure.fenicsx.HeatFenicsxFormulation`
(conduction, every boundary condition, sources, radiation, contact, transient
storage), to which :meth:`BioheatFenicsxFormulation.stationary` adds, over the
physics' regions,

.. math::

    a \mathrel{+}= \int_\Omega h_v \, T v \, dx, \qquad
    L \mathrel{+}= \int_\Omega (h_v T_a + Q_{met}) \, v \, dx, \qquad
    h_v = \omega_b \rho_b c_b,

with :math:`\omega_b` (``blood_perfusion_rate``, 1/s) and :math:`Q_{met}`
(``metabolic_heat``, W/m³; zero in materials that do not give it) cell-wise
constants of each region's material, and :math:`\rho_b`, :math:`c_b`,
:math:`T_a` the physics parameters (ADR 0027 section 2). The perfusion term is
part of the bilinear form, so the backend's consistent boundary heat flow
(``heat_flow``, from the residual) and its time schemes see it unchanged:
flows, storage, perfusion and sources balance to round-off. A transient step
adds the heat formulation's :math:`\rho c_p \partial_t T` storage.

With the option ``thermal_damage: arrhenius``, :meth:`BioheatFenicsxFormulation.state_variables`
returns the Arrhenius damage :math:`\Omega` (``thermal_damage``), which the
backend accumulates in transient steps (ADR 0038; see
:mod:`~omphys_bio.infrastructure.fenicsx.damage`).

The perfusion is constant per material in this first piece (ADR 0032); a
perfusion tabulated in temperature (item 5.1 of the ADR) is refused with a
clear message. dolfinx and ufl are imported inside the methods.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.expressions import Dependence
from omphys.domain.materials import ConstantModel
from omphys.domain.physics import PhysicsSetup
from omphys.infrastructure.fenicsx import (
    DerivedField,
    FenicsxContext,
    LinearForms,
    NonlinearTerms,
    StateVariable,
)
from omphys_bio.infrastructure.fenicsx.damage import arrhenius_damage, check_damage
from omphys_bio.infrastructure.fenicsx.sar import joule_sar, power_density, sar_sources
from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation

PERFUSION = "blood_perfusion_rate"
METABOLIC_HEAT = "metabolic_heat"
FIELD = "temperature"
BLOOD = ("blood_density", "blood_heat_capacity")
ARTERIAL_TEMPERATURE = "arterial_temperature"
THERMAL_DAMAGE = "thermal_damage"
ARRHENIUS = "arrhenius"


class BioheatFenicsxFormulation(HeatFenicsxFormulation):
    """Lagrange finite elements for Pennes bioheat transfer (ADR 0032).

    A heat formulation whose stationary forms also carry the perfusion and
    metabolic terms; every other method is the heat formulation's.

    Parameters
    ----------
    degree : int or None, optional
        As in :class:`HeatFenicsxFormulation`: a fixed degree, or ``None`` to
        follow the model's.
    """

    def stationary(self, context: FenicsxContext, setup: PhysicsSetup) -> LinearForms:
        """Build the heat forms plus ``h_v T v dx`` in ``a``, ``(h_v T_a + Q_met) v dx`` in ``L``.

        Raises
        ------
        SimulationError
            If a region's material lacks ``blood_perfusion_rate`` or tabulates
            it or ``metabolic_heat``, or a blood parameter is missing.
        """
        import ufl

        forms = super().stationary(context, _heat_only(setup))
        t, v = ufl.TrialFunction(forms.space), ufl.TestFunction(forms.space)
        dx = context.dx()
        h_v = perfusion_coefficient(context, setup)
        t_a = context.value(_parameter(setup, ARTERIAL_TEMPERATURE))
        q_met = metabolic_heat(context)
        a = forms.a + h_v * t * v * dx
        rhs = forms.L + (h_v * t_a + q_met) * v * dx
        for source in sar_sources(setup):
            if not _on_temperature(source):
                rhs += power_density(context, source) * v * context.dx(source.regions)
        if setup.option(THERMAL_DAMAGE) == ARRHENIUS:
            check_damage(context, setup)  # fail before the solve, note undamaged regions
        return replace(forms, a=a, L=rhs)

    def nonlinear(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> NonlinearTerms | None:
        """Return heat's nonlinear terms plus ``-rho SAR v dx`` for a SAR that reads a field."""
        import ufl

        terms = super().nonlinear(context, _heat_only(setup), u)
        v = ufl.TestFunction(u.function_space)
        extra = [
            -power_density(context, source, {FIELD: u}) * v * context.dx(source.regions)
            for source in sar_sources(setup)
            if _on_temperature(source)
        ]
        if not extra:
            return terms
        form = extra[0] if terms is None else terms.form + extra[0]
        for term in extra[1:]:
            form = form + term
        guess = terms.guess if terms is not None else self._guess(context, setup, ())
        return NonlinearTerms(form, guess)

    def derived_fields(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[DerivedField]:
        """Return ``specific_absorption_rate`` (W/kg) of a Joule heating into the physics, if any.

        See :func:`~omphys_bio.infrastructure.fenicsx.sar.joule_sar`.
        """
        return joule_sar(context, setup, u)

    def state_variables(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[StateVariable]:
        """Return the Arrhenius damage ``thermal_damage`` if the setup asks for it, else ``[]``.

        Raises
        ------
        SimulationError
            If no material gives the damage parameters, or one gives only one of them.
        """
        if setup.option(THERMAL_DAMAGE) != ARRHENIUS:
            return []
        return [arrhenius_damage(context, setup, u)]


def _heat_only(setup: PhysicsSetup) -> PhysicsSetup:
    """Return the setup without its SAR sources: what the heat formulation understands."""
    sar = sar_sources(setup)
    if not sar:
        return setup
    return replace(setup, sources=tuple(s for s in setup.sources if s not in sar))


def _on_temperature(source: Any) -> bool:
    """Whether a SAR source reads a field (then it goes to Newton's residual, as in heat)."""
    value = source.parameters.value("specific_absorption_rate")
    return Dependence.FIELD in FenicsxContext.depends_on(value)


def _parameter(setup: PhysicsSetup, name: str) -> Any:
    value = setup.parameter(name)
    if value is None:  # pragma: no cover - required parameters are checked by the model
        msg = f"physics {setup.label}: parameter {name} is missing"
        raise SimulationError(msg)
    return value


def perfusion_coefficient(context: FenicsxContext, setup: PhysicsSetup) -> Any:
    """``h_v = omega_b rho_b c_b`` in W/(m^3*K): a DG0 field times the blood constants."""
    omega = context.material_field(PERFUSION)
    rho_b, c_b = (context.value(_parameter(setup, name)) for name in BLOOD)
    return omega * rho_b * c_b


def metabolic_heat(context: FenicsxContext) -> Any:
    """Cell-wise (DG0) metabolic heat in W/m^3: each region's material value, 0 where absent.

    Raises
    ------
    SimulationError
        If a material tabulates it (constant values only, for now).
    """
    from dolfinx import fem

    space = fem.functionspace(context.mesh, ("DG", 0))
    values = fem.Function(space, name=METABOLIC_HEAT)
    for region in context.regions():
        material = context.model.material_of(region)
        if material is None or not material.has_property(METABOLIC_HEAT):
            continue
        model = material.get_property(METABOLIC_HEAT).model
        if not isinstance(model, ConstantModel):
            msg = (
                f"material {material.id}: {METABOLIC_HEAT} is tabulated; the bioheat physics "
                "needs it constant"
            )
            raise SimulationError(msg)
        cells = context.cell_tags.find(context.region_tag(region))
        values.x.array[cells] = model.value.si_value
    values.x.scatter_forward()
    return values


BIOHEAT_FENICSX = BioheatFenicsxFormulation()
"""Formulation published in the ``omphys.fenicsx`` entry-point group; the model sets the degree."""
