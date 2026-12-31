"""What a solved field may not look like: rules a physics declares about its result (ADR 0086).

A solver that converges gives an answer to the equations as they were written. Whether the
equations still describe anything (a temperature below absolute zero, a linear solid that
bends by its own length) is a question about the numbers. A physics answers it with a
:data:`ResultRule`, listed in :attr:`PhysicsInterface.result_rules
<omphys.domain.physics.PhysicsInterface.result_rules>`: a function of the model, the setup, the
step and the :class:`SolvedField`, that returns the texts of its notes. The run goes on, and the
notes go to the terminal and to the manifest.

A note that is wrong teaches a person to ignore the next one, so a rule says nothing where it
cannot be sure, and its limit has a margin over what a good model reaches.

The rules of this module are about units and equations that several physics share: a field in
kelvin (:func:`below_absolute_zero`) and a field that diffuses without sources
(:func:`outside_the_data`). Those of one physics are in its module.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from typing import TYPE_CHECKING

from omphys.domain.expressions import Expression
from omphys.domain.geometry import Space
from omphys.domain.physics.interface import (
    Finding,
    PhysicsSetup,
    ResultRule,
    SetupValue,
    Severity,
)
from omphys.domain.physics.parameters import Parameters, ParameterSpec
from omphys.domain.physics.solved import SolvedField
from omphys.domain.shared import Quantity
from omphys.domain.study import Step, Transient

if TYPE_CHECKING:  # the model imports this package
    from omphys.domain.model import SimulationModel

KELVIN = "K"

ZERO_MARGIN = 1e-3
"""How far below 0 K a computed temperature is reported, as a fraction of the field's range.

Below it, it is the round-off of a body that is really at 0 K.
"""

RANGE_MARGIN = 0.05
"""How far out of its data a field is reported, as a fraction of the range of the data.

A quadratic element that resolves a thermal shock passes the data by one or two per cent for a
few steps; 5 % is a mesh too coarse for the layer it has to hold.
"""


# --------------------------------------------------------------------------- temperatures


def bounds_of(value: Quantity | Expression) -> tuple[float, float] | None:
    """Return the smallest and largest values, in SI, of a constant or a table.

    ``None`` for an expression, whose range is not known without its place and time.
    """
    if isinstance(value, Quantity):
        return value.si_value, value.si_value
    if value.table is None:
        return None
    values = [v.si_value for v in value.table.values]
    return min(values), max(values)


def temperatures_above_zero(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Warn of a temperature given below absolute zero (``PhysicsInterface.rules``).

    Every value in kelvin of the setup, a constant or the points of a table: of its conditions,
    its sources, its parameters and its initial values.
    """
    del space
    for item in setup.values():
        if _unit_of(setup, item) != KELVIN:
            continue
        bounds = bounds_of(item.value)
        if bounds is not None and bounds[0] < 0:
            text = f"{item.owner}, {item.name}: {below_zero(bounds[0])}"
            yield Finding(text, item.path, Severity.WARNING)


def below_zero(kelvin: float) -> str:
    """Say that a temperature that was given is below absolute zero."""
    return (
        f"{kelvin:.6g} K is below absolute zero (0 K, -273.15 degC); check the value and its unit"
    )


def _unit_of(setup: PhysicsSetup, item: SetupValue) -> str | None:
    """Return the unit that the interface declares for a value of the setup."""
    interface = setup.interface
    key = item.path[0]
    specs: tuple[ParameterSpec, ...] = interface.parameters
    if key == "boundary_conditions":
        condition = setup.boundary_conditions[int(item.path[1])]
        specs = interface.boundary_condition_type(condition.type).parameters
    elif key == "sources":
        specs = interface.source_type(setup.sources[int(item.path[1])].type).parameters
    elif key == "initial":
        return next((v.unit for v in interface.variables if v.name == item.name), None)
    return next((s.unit for s in specs if s.name == item.name), None)


def below_absolute_zero(
    model: SimulationModel, setup: PhysicsSetup, step: Step, solved: SolvedField
) -> Iterator[str]:
    """Say that a computed temperature is below absolute zero (a :data:`ResultRule`).

    Not with a periodic condition of the opposite sign, which has a meaning only for a
    difference of temperature.
    """
    del step
    if _changes_sign(model, setup):
        return
    if setup.interface.variable(solved.name).unit != KELVIN:
        return
    if solved.minimum < -ZERO_MARGIN * (solved.maximum - solved.minimum):
        yield (
            f"{solved.name} goes down to {solved.minimum:.6g} K, below absolute zero: the result "
            "is not physical. Check the sign and the unit of the temperatures, fluxes and "
            "sources given, and refine the mesh if the field oscillates"
        )


# --------------------------------------------------------------------------- the maximum principle


def outside_the_data(
    ambient: Mapping[str, str],
    *,
    neutral: Iterable[str] = (),
    carried_by: Iterable[str] = (),
) -> ResultRule:
    """Return the rule of a field that diffuses: without sources, it stays within its data.

    The largest and the smallest values of such a field are on the boundary or at the start (the
    maximum principle). What passes them comes from the mesh: a layer thinner than a cell, a
    thermal shock faster than the first step, a flow that carries more than the cells diffuse.

    The rule is silent where the principle does not hold or the range is not known: a flux, a
    source or a coupling that is not zero, a condition that is not listed, an expression, a
    periodic side with the opposite sign, a co-simulation.

    Parameters
    ----------
    ambient : mapping of str to str
        For each condition that pulls the field to a value, the parameter with that value:
        ``{"temperature": "temperature", "convection": "external_temperature"}``.
    neutral : iterable of str, optional
        Conditions that add nothing, such as an outflow.
    carried_by : iterable of str, optional
        Sources that carry the field without adding to it, ``u . grad T``. The transport of a
        species is not one: in ``div(c u)`` what the flow brings to a wall stays there.
    """
    silent = frozenset(neutral)
    carriers = frozenset(carried_by)

    def rule(
        model: SimulationModel, setup: PhysicsSetup, step: Step, solved: SolvedField
    ) -> Iterator[str]:
        data = _data_range(model, setup, step, solved)
        if data is None:
            return
        low, high = data
        if high <= low:  # one value everywhere: only the round-off is left
            return
        margin = RANGE_MARGIN * (high - low)
        if low - solved.minimum <= margin and solved.maximum - high <= margin:
            return
        unit = setup.interface.variable(solved.name).si_symbol
        yield (
            f"{solved.name} goes from {solved.minimum:.6g} to {solved.maximum:.6g} {unit}, out of "
            f"its data ({low:.6g} to {high:.6g} {unit}), and without sources it cannot: the mesh "
            f"is too coarse for how fast the field changes. Refine it there"
        )

    def _data_range(
        model: SimulationModel, setup: PhysicsSetup, step: Step, solved: SolvedField
    ) -> tuple[float, float] | None:
        label = str(setup.label)
        if (
            model.co_simulation is not None
            or tuple(model.couplings_into(label))
            or _changes_sign(model, setup)
        ):
            return None
        found = [solved.start] if isinstance(step, Transient) else []
        for condition in setup.boundary_conditions:
            name = str(condition.type)
            if name in silent:
                continue
            if name in ambient:
                bounds = bounds_of(condition.parameters.value(ambient[name]))
                if bounds is None:
                    return None
                found.append(bounds)
            elif not _all_zero(condition.parameters):
                return None
        for source in setup.sources:
            if str(source.type) not in carriers and not _all_zero(source.parameters):
                return None
        if not found:
            return None
        return min(low for low, _ in found), max(high for _, high in found)

    return rule


def _changes_sign(model: SimulationModel, setup: PhysicsSetup) -> bool:
    """Whether a periodic condition repeats the field of the setup with the opposite sign."""
    return any(c.antiperiodic for c in model.constraints_of(str(setup.label)))


def _all_zero(parameters: Parameters) -> bool:
    """Whether every value is the constant zero: a flux or a source that adds nothing."""
    return all(isinstance(v, Quantity) and v.si_value == 0 for _, v in parameters.items)
