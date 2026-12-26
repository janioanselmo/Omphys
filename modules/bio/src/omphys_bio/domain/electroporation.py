r"""Conductivity of tissue under electroporation, as laws of the electric field (ADR 0068).

A field above a threshold opens the membranes of the cells and the conductivity of the
tissue rises, from :math:`\sigma_0` (intact) to :math:`\sigma_m` (all of it permeabilized):

.. math::

    \sigma(E) = [\sigma_0 + (\sigma_m - \sigma_0)\, s(E)]\,[1 + \alpha\,(T - T_0)],

with :math:`s` either

- ``electroporation_sigmoid``: :math:`s = 1/(1 + e^{-(E - E_c)/w})`, with :math:`E_c` the field
  at half of the rise (``center``) and :math:`w` its ``width``. The form
  :math:`1/(1 + D\,e^{-(E - A)/B})` of the literature is the same curve, with
  :math:`E_c = A + B \ln D` and :math:`w = B`;
- ``electroporation_linear``: 0 below ``reversible``, 1 above ``irreversible`` and linear
  between them.

:math:`E` is ``field``, the magnitude of the electric field by default; give the name of a
state variable with ``maximum`` for a tissue that remembers the highest field it has had.
The temperature factor is optional. Pure Python.
"""

from __future__ import annotations

from collections.abc import Mapping

from omphys.domain.physics import LawInput, Parameters, ParameterSpec, PropertyLaw
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity

CONDUCTIVITY = Identifier("electrical_conductivity")

_INPUTS = (
    LawInput(
        Identifier("field"),
        "norm(grad(electric_potential))",
        "magnitude of the electric field, or the state variable that keeps its highest value",
    ),
    LawInput(Identifier("temperature"), "temperature", "temperature of the tissue"),
)


def _positive(name: str, unit: str, description: str) -> ParameterSpec:
    return ParameterSpec(
        Identifier(name),
        unit,
        minimum=Quantity.of(0, unit),
        exclusive_minimum=True,
        description=description,
    )


_LEVELS = (
    _positive("initial", "S/m", "conductivity of the intact tissue"),
    _positive("permeabilized", "S/m", "conductivity with all of the tissue electroporated"),
)

_THERMAL = (
    ParameterSpec(
        Identifier("temperature_coefficient"),
        "1/K",
        required=False,
        description="relative change of the conductivity per kelvin",
    ),
    ParameterSpec(
        Identifier("reference_temperature"),
        "K",
        required=False,
        minimum=Quantity.of(0, "K"),
        exclusive_minimum=True,
        description="temperature at which the conductivities hold",
    ),
)


def _law(values: Mapping[str, str], fraction: str) -> str:
    """Text of the conductivity for the permeabilized ``fraction`` of the rise."""
    low, high = values["initial"], values["permeabilized"]
    sigma = f"{low} + ({high} - {low})*({fraction})"
    if "temperature_coefficient" not in values:
        return sigma
    rise = f"{values['temperature']} - {values['reference_temperature']}"
    return f"({sigma})*(1 + {values['temperature_coefficient']}*({rise}))"


def _sigmoid(values: Mapping[str, str]) -> str:
    argument = f"({values['field']} - {values['center']})/{values['width']}"
    return _law(values, f"1/(1 + exp(-{argument}))")


def _linear(values: Mapping[str, str]) -> str:
    low, high = values["reversible"], values["irreversible"]
    return _law(values, f"min(1, max(0, ({values['field']} - {low})/({high} - {low})))")


def _check_thermal(given: Parameters) -> None:
    names = [str(p.name) for p in _THERMAL]
    if sum(name in given for name in map(Identifier, names)) == 1:
        msg = f"give both {names[0]} and {names[1]}, or neither"
        raise InvariantViolationError(msg)


def _check_linear(given: Parameters) -> None:
    _check_thermal(given)
    if given.get("irreversible").si_value <= given.get("reversible").si_value:
        msg = "irreversible must be above reversible"
        raise InvariantViolationError(msg)


SIGMOID = PropertyLaw(
    name=Identifier("electroporation_sigmoid"),
    property=CONDUCTIVITY,
    parameters=(
        *_LEVELS,
        _positive("center", "V/m", "field at half of the rise"),
        _positive("width", "V/m", "width of the transition"),
        *_THERMAL,
    ),
    inputs=_INPUTS,
    expression=_sigmoid,
    description="Conductivity that rises with the electric field as a sigmoid (electroporation).",
    check=_check_thermal,
)

LINEAR = PropertyLaw(
    name=Identifier("electroporation_linear"),
    property=CONDUCTIVITY,
    parameters=(
        *_LEVELS,
        _positive("reversible", "V/m", "field at which the rise starts"),
        _positive("irreversible", "V/m", "field at which it ends"),
        *_THERMAL,
    ),
    inputs=_INPUTS,
    expression=_linear,
    description="Conductivity that rises linearly between two electric fields (electroporation).",
    check=_check_linear,
)
