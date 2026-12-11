r"""A property linear in the temperature, such as the tissue conductivity :math:`\sigma(T)`.

In radiofrequency (RF) ablation the electrical conductivity of tissue rises with
the temperature, and most models write it as a straight line (Berjano 2006,
doi 10.1186/1475-925X-5-24: "+2 %/°C", measured below 42 °C):

.. math::

    \sigma(T) = \sigma_0 \, [1 + \alpha \, (T - T_0)]

with :math:`\sigma_0` the value at the reference temperature :math:`T_0` and
:math:`\alpha` the temperature coefficient (1/K). Omphys reads a material
property that depends on the temperature as a table, linearly interpolated
(``TabulatedModel``); a line needs only its two end points, so the two-point
table is exact between them and holds the end value outside them. The
function here builds that table; a model file writes the same two points::

    electrical_conductivity:
      table:
        temperature: [37 degC, 100 degC]
        value: [0.134 S/m, 0.30284 S/m]    # 0.134 * (1 + 0.02 * 63)

Nothing here is specific to the conductivity: any property linear in the
temperature (a thermal conductivity, a perfusion) is built the same way, with
its own unit. Pure Python; quantities in SI.
"""

from __future__ import annotations

from omphys.domain.materials import Extrapolation, TabulatedModel
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity

TEMPERATURE = Identifier("temperature")
"""The variable of the table."""


def linear_in_temperature(
    reference_value: Quantity,
    coefficient: Quantity,
    reference_temperature: Quantity,
    up_to: Quantity,
    *,
    extrapolation: Extrapolation = Extrapolation.CONSTANT,
) -> TabulatedModel:
    r"""Table of :math:`p(T) = p_0 [1 + \alpha (T - T_0)]` from :math:`T_0` to ``up_to``.

    Parameters
    ----------
    reference_value : Quantity
        :math:`p_0`, the property at ``reference_temperature``, in its own unit
        (S/m for an electrical conductivity), positive.
    coefficient : Quantity
        :math:`\alpha`, in a unit of 1/K (``"0.02 1/K"``; pint also reads
        ``"2 percent/K"``). It may be negative.
    reference_temperature : Quantity
        :math:`T_0`, an absolute temperature (K or °C).
    up_to : Quantity
        Highest temperature of the line, above :math:`T_0`; the table's second point.
    extrapolation : Extrapolation, optional
        Outside :math:`[T_0, T_{max}]`: hold the end value (default) or refuse.

    Returns
    -------
    TabulatedModel
        Two points in ``temperature``, :math:`(T_0, p_0)` and
        :math:`(T_{max}, p_0 [1 + \alpha (T_{max} - T_0)])`.

    Raises
    ------
    UnitError
        If ``coefficient`` is not in 1/K or a temperature is not in K.
    InvariantViolationError
        If :math:`p_0 \le 0`, ``up_to`` is not above :math:`T_0`, or the line
        reaches zero or below by ``up_to``.

    Examples
    --------
    >>> table = linear_in_temperature(
    ...     Quantity.parse("0.134 S/m"),
    ...     Quantity.parse("0.02 1/K"),
    ...     Quantity.parse("37 degC"),
    ...     Quantity.parse("100 degC"),
    ... )
    >>> round(table.evaluate(Quantity.parse("100 degC")).si_value, 6)
    0.30284
    """
    p_0 = reference_value.si_value
    alpha = coefficient.to("1/K")
    t_0 = reference_temperature.to("K")
    t_max = up_to.to("K")
    if p_0 <= 0:
        msg = f"a property linear in the temperature needs a positive value at T_0, got {p_0}"
        raise InvariantViolationError(msg)
    if t_max <= t_0:
        msg = f"the line must end above its reference temperature: {t_max} K <= {t_0} K"
        raise InvariantViolationError(msg)
    factor = 1.0 + alpha * (t_max - t_0)
    if factor <= 0:
        msg = (
            f"p_0 (1 + alpha (T - T_0)) reaches zero before {t_max} K "
            f"(alpha = {alpha} 1/K, T_0 = {t_0} K)"
        )
        raise InvariantViolationError(msg)
    unit = reference_value.si_unit
    return TabulatedModel(
        variable=TEMPERATURE,
        points=(Quantity(t_0, "K"), Quantity(t_max, "K")),
        values=(reference_value, Quantity(p_0 * factor, unit)),
        extrapolation=extrapolation,
    )
