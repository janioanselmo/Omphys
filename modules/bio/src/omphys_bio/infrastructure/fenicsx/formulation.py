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
flows, storage, perfusion and sources balance to round-off. With an ``advection`` source
these terms, and the SAR sources, are also in the residual that SUPG tests (ADR 0040), which
keeps the method consistent. A transient step
adds the heat formulation's :math:`\rho c_p \partial_t T` storage.

With the option ``thermal_damage: arrhenius``, :meth:`BioheatFenicsxFormulation.state_variables`
returns the Arrhenius damage :math:`\Omega` (``thermal_damage``), which the
backend accumulates in transient steps (ADR 0038; see
:mod:`~omphys_bio.infrastructure.fenicsx.damage`).

A perfusion tabulated in temperature, :math:`\omega_b(T)` (ADR 0032 item 5.1;
a ``table`` of the material property in ``temperature``, linear between its
points and held at its end values outside), makes the exchange nonlinear: its
term leaves the linear forms and :meth:`BioheatFenicsxFormulation.nonlinear`
returns

.. math::

    N(T; v) \mathrel{+}= \int_{\Omega} \omega_b(T) \rho_b c_b \, (T - T_a) \, v \, dx,

which the backend solves with Newton's method (stationary and transient steps),
as heat does with :math:`k(T)`; the range of the temperature against the table
is reported like any other material table. Regions with a constant perfusion
keep their DG0 value in the same term. A perfusion tabulated in another
physics' field is linear in :math:`T` and stays in the bilinear form.

**Damage feeding back into the perfusion** (vascular stasis; option
``perfusion_damage``, which needs ``thermal_damage: arrhenius``): the
perfusion becomes :math:`\omega_b = \omega_{b,0}(T) \, f(\Omega)`, with
:math:`f = e^{-\Omega}` (``exponential``) or :math:`f = [\Omega < \Omega_c]`
(``stasis``, :math:`\Omega_c` the parameter ``stasis_damage``), see
:func:`omphys_bio.domain.damage.perfusion_factor`. The linear stepper
factorises its matrix once, so the term goes to Newton's residual (ADR 0038
point 4; note of 11/12/2026), whose forms are reassembled at every iteration:

.. math::

    N(T; v) \mathrel{+}= \int_{\Omega} \omega_{b,0}(T) \rho_b c_b \,
    f(\Omega^*(t)) \, (T - T_a) \, v \, dx, \qquad
    \Omega^*(t) = \Omega^n + (t - t_n) \, k(T^n),

with :math:`\Omega^n`, :math:`k(T^n)` and :math:`t_n` the damage, its rate
and the instant of the last accepted step (the state variable keeps them). The
time scheme evaluates :math:`N` at both of its levels: at :math:`t_n` the
predictor is the stored :math:`\Omega^n`, at :math:`t_{n+1}` the forward Euler
predictor of :math:`\Omega^{n+1}`, wrong by :math:`O(\Delta t^2)`; the damage
itself is still advanced by the trapezoid after the step. The coupling is
therefore explicit in :math:`\Omega` (no damage term in the Jacobian; the
stasis step is no obstacle to Newton) and keeps the order of the scheme:
backward Euler 1, Crank-Nicolson 2 (measured, see the tests). A rejected
adaptive attempt leaves the recorded values untouched. In a stationary step
there is no damage history: :math:`\Omega` is its initial value, 0.
dolfinx and ufl are imported inside the methods.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any
from weakref import WeakKeyDictionary

from omphys.application.ports.simulation import SimulationError
from omphys.domain.expressions import Dependence
from omphys.domain.materials import ConstantModel, TabulatedModel
from omphys.domain.physics import PhysicsSetup
from omphys.infrastructure.fenicsx import (
    DerivedField,
    FenicsxContext,
    LinearForms,
    NonlinearTerms,
    StateVariable,
)
from omphys.infrastructure.fenicsx.user_state import reaction_measure
from omphys_bio.domain.bioheat import damage_needs, tissue_modes, tissue_needs
from omphys_bio.domain.damage import EXPONENTIAL, NO_FEEDBACK, STASIS
from omphys_bio.infrastructure.fenicsx.damage import (
    ArrheniusDamageField,
    arrhenius_damage,
    check_damage,
)
from omphys_bio.infrastructure.fenicsx.sar import joule_sar, power_density, sar_sources
from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation

PERFUSION = "blood_perfusion_rate"
METABOLIC_HEAT = "metabolic_heat"
FIELD = "temperature"
BLOOD = ("blood_density", "blood_heat_capacity")
ARTERIAL_TEMPERATURE = "arterial_temperature"
THERMAL_DAMAGE = "thermal_damage"
ARRHENIUS = "arrhenius"
PERFUSION_DAMAGE = "perfusion_damage"
STASIS_DAMAGE = "stasis_damage"

_DAMAGE_FIELDS: WeakKeyDictionary[FenicsxContext, ArrheniusDamageField] = WeakKeyDictionary()
"""The damage field of each context whose perfusion reads it (built by ``nonlinear``)."""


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
            If a region's material lacks ``blood_perfusion_rate``, tabulates
            ``metabolic_heat``, or a blood parameter is missing.
        """
        import ufl

        for rule in (damage_needs, tissue_needs, tissue_modes):  # the validation says them too
            for finding in rule(context.model, setup, context.step):
                raise SimulationError(finding.message, finding.path)
        forms = super().stationary(context, setup)
        t, v = ufl.TrialFunction(forms.space), ufl.TestFunction(forms.space)
        dx = context.dx()
        q_met = metabolic_heat(context)
        a = forms.a
        rhs = forms.L + q_met * v * dx
        exchange, given = [], [(q_met, ())]  # the same terms in the SUPG residual
        if not _perfusion_in_residual(context, setup):  # else in :meth:`nonlinear`
            h_v = perfusion_coefficient(context, setup)
            t_a = context.value(_parameter(setup, ARTERIAL_TEMPERATURE))
            a = a + h_v * t * v * dx
            rhs = rhs + h_v * t_a * v * dx
            exchange.append((h_v * t, ()))
            given.append((h_v * t_a, ()))
        for source in sar_sources(setup):
            if not _on_temperature(source):
                dx_s = reaction_measure(context, source, setup.sources, source.regions)
                power = power_density(context, source)
                rhs += power * v * dx_s
                given.append((power, source.regions))
        if setup.option(THERMAL_DAMAGE) == ARRHENIUS:
            check_damage(context, setup)  # note undamaged regions
        a = self.stabilised(context, setup, v, exchange, a)
        rhs = self.stabilised(context, setup, v, given, rhs)
        return replace(forms, a=a, L=rhs)

    def nonlinear(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> NonlinearTerms | None:
        """Return heat's nonlinear terms, the perfusion if in T or damaged, and SAR(T).

        A perfusion tabulated in temperature gives ``h_v(T) (T - T_a) v dx``
        (constant regions included), times ``f(Omega*)`` with ``perfusion_damage``;
        a SAR that reads a field gives ``-rho SAR v dx``. Without heat's own
        terms, Newton starts as heat's would, with the perfusion tables in
        place of the conductivity's.
        """
        import ufl

        terms = super().nonlinear(context, setup, u)
        v = ufl.TestFunction(u.function_space)
        extra, parts = [], []
        for source in sar_sources(setup):
            if _on_temperature(source):
                power = power_density(context, source, {FIELD: u})
                measure = reaction_measure(context, source, setup.sources, source.regions)
                extra.append(-power * v * measure)
                parts.append((-power, source.regions))
        tables = perfusion_tables(context)
        if _perfusion_in_residual(context, setup):
            h_v = perfusion_coefficient(context, setup, u)
            if _feedback(setup):
                h_v = h_v * damage_factor(context, setup, u)
            t_a = context.value(_parameter(setup, ARTERIAL_TEMPERATURE), {FIELD: u})
            extra.append(h_v * (u - t_a) * v * context.dx())
            parts.append((h_v * (u - t_a), ()))
        if not extra:
            return terms
        form = extra[0] if terms is None else terms.form + extra[0]
        for term in extra[1:]:
            form = form + term
        form = self.stabilised(context, setup, v, parts, form)
        guess = terms.guess if terms is not None else self._guess(context, setup, tables)
        return NonlinearTerms(form, guess)

    def _residual_parts(
        self, context: FenicsxContext, setup: PhysicsSetup, advection: Any, v: Any
    ) -> list[Any]:
        """Heat's parts of the strong residual, the perfusion, the metabolism and the SAR."""
        import ufl

        t = ufl.Coefficient(v.ufl_function_space())
        h_v = perfusion_coefficient(context, setup, t)
        powers = [power_density(context, s, {FIELD: t}) for s in sar_sources(setup)]
        parts = super()._residual_parts(context, setup, advection, v)
        return [*parts, h_v * t, metabolic_heat(context), *powers]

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
        known = _DAMAGE_FIELDS.get(context)
        if known is not None and known.function.function_space == u.function_space:
            return [known]  # the one the perfusion reads (see :meth:`nonlinear`)
        if known is not None and _feedback(setup):  # pragma: no cover - same space by design
            msg = f"physics {setup.label}: {PERFUSION_DAMAGE} needs the damage on the field"
            raise SimulationError(msg)
        return [arrhenius_damage(context, setup, u)]


def _feedback(setup: PhysicsSetup) -> bool:
    """Whether the damage feeds back into the perfusion (option ``perfusion_damage``)."""
    return setup.option(PERFUSION_DAMAGE) != NO_FEEDBACK


def _perfusion_in_residual(context: FenicsxContext, setup: PhysicsSetup) -> bool:
    """Whether the perfusion goes to Newton's residual: tabulated in T, or damaged."""
    return bool(perfusion_tables(context)) or _feedback(setup)


def damage_factor(context: FenicsxContext, setup: PhysicsSetup, u: Any) -> Any:
    r"""UFL of :math:`f(\Omega^*)`, the fraction of the perfusion the damage leaves.

    Builds the damage field on ``u``'s space (kept for
    :meth:`BioheatFenicsxFormulation.state_variables`, so the backend advances
    the very function the forms read) and returns :math:`e^{-\Omega^*}` or
    :math:`[\Omega^* < \Omega_c]`, :math:`\Omega^*` its predictor at the
    forms' time (:meth:`ArrheniusDamageField.predicted`).
    """
    import ufl

    damage = _DAMAGE_FIELDS.get(context)
    if damage is None:
        damage = arrhenius_damage(context, setup, u)
        _DAMAGE_FIELDS[context] = damage
    omega = damage.predicted(context.time)
    model = setup.option(PERFUSION_DAMAGE)
    if model == EXPONENTIAL:
        return ufl.exp(-omega)
    if model == STASIS:
        critical = context.value(_parameter(setup, STASIS_DAMAGE))
        return ufl.conditional(ufl.lt(omega, critical), 1.0, 0.0)
    msg = f"physics {setup.label}: unknown {PERFUSION_DAMAGE} model {model!r}"  # pragma: no cover
    raise SimulationError(msg)  # pragma: no cover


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


def perfusion_tables(context: FenicsxContext) -> tuple[TabulatedModel, ...]:
    """Return the perfusion tables in the temperature itself (they make the problem nonlinear)."""
    tables = context.material_tables(PERFUSION)
    return tuple(table for table in tables if str(table.variable) == FIELD)


def perfusion_coefficient(context: FenicsxContext, setup: PhysicsSetup, u: Any = None) -> Any:
    """``h_v = omega_b rho_b c_b`` in W/(m^3*K): the perfusion times the blood constants.

    The perfusion is a DG0 field where every material gives it constant;
    otherwise the UFL expression of its tables, in the temperature ``u`` (a
    dolfinx function, for :meth:`BioheatFenicsxFormulation.nonlinear`) or in
    another physics' field.
    """
    if context.material_tables(PERFUSION):
        fields = {} if u is None else {FIELD: u}
        omega = context.material_expression(PERFUSION, fields)
    else:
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
                f"material {material.id}: {METABOLIC_HEAT} varies; the bioheat physics needs "
                "it constant"
            )
            raise SimulationError(msg)
        cells = context.cell_tags.find(context.region_tag(region))
        values.x.array[cells] = model.value.si_value
    values.x.scatter_forward()
    return values


BIOHEAT_FENICSX = BioheatFenicsxFormulation()
"""Formulation published in the ``omphys.fenicsx`` entry-point group; the model sets the degree."""
