"""Tabulate the properties of a real fluid as a library material (ADR 0059)."""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

from omphys.application.ports.fluids import (
    FLUID_PROPERTIES,
    FluidPropertyError,
    FluidPropertySource,
    IsobaricFluid,
)
from omphys.domain.materials import (
    Material,
    MaterialId,
    Property,
    Reference,
    TabulatedModel,
    ValidityRange,
)
from omphys.domain.materials.tabulation import (
    CHECKS,
    POINT_DECIMALS,
    SampledTable,
    adaptive_table,
)
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity, did_you_mean

DEFAULT_TOLERANCE = 1e-3
"""Relative interpolation error asked for by default."""

TOLERANCE_LIMITS = (1e-6, 0.1)
"""Tolerances accepted: the values keep 8 digits, and beyond 10 % a table means little."""

MAX_POINTS = 200
"""Points of one table; the assembled forms grow with them."""

CRITICAL_TEMPERATURES = (0.98, 1.05)
"""Critical region, as fractions of the critical temperature (ADR 0059, §4)."""

CRITICAL_DENSITIES = (0.7, 1.4)
"""Critical region, as fractions of the critical density (ADR 0059, §4)."""

TEMPERATURE = Identifier("temperature")
PRESSURE = Identifier("pressure")


@dataclass(frozen=True, slots=True)
class FluidMaterial:
    """A tabulated fluid: the material and how it was made.

    Parameters
    ----------
    material : Material
        The library material.
    errors : tuple of (str, int, float)
        For each property: its name, the points of its table and the largest
        relative interpolation error measured.
    notes : tuple of str
        What the reader must know (a property left out, freezing not checked).
    comments : tuple of str
        The record that goes at the top of the material's file.
    """

    material: Material
    errors: tuple[tuple[str, int, float], ...]
    notes: tuple[str, ...]
    comments: tuple[str, ...]


def tabulate_fluid(
    fluid: str,
    pressure: Quantity,
    temperatures: tuple[Quantity, Quantity],
    *,
    source: FluidPropertySource,
    tolerance: float = DEFAULT_TOLERANCE,
    properties: Iterable[str] = (),
    material_id: str | None = None,
) -> FluidMaterial:
    """Tabulate a fluid's properties over a temperature range at one pressure.

    Parameters
    ----------
    fluid : str
        Name of the fluid, as the source knows it (e.g. ``Water``).
    pressure : Quantity
        Absolute pressure.
    temperatures : tuple of Quantity
        Lowest and highest temperature of the tables.
    source : FluidPropertySource
        Where the values come from.
    tolerance : float, optional
        Largest relative error of the linear interpolation.
    properties : iterable of str, optional
        Names of :data:`FLUID_PROPERTIES`; by default every one the source has
        for the fluid, with a note for those it lacks.
    material_id : str, optional
        Library id; by default ``fluids/<name of the fluid>``.

    Returns
    -------
    FluidMaterial
        The material and the record of how it was made.

    Raises
    ------
    DomainError
        If an input is malformed, or the range freezes, boils or crosses the
        critical region, or a table cannot reach the tolerance.
    """
    pressure.require_dimension("Pa", name="pressure")
    low, high = (
        round(t.require_dimension("K", name="temperature").si_value, POINT_DECIMALS)
        for t in temperatures
    )
    # The numbers the file holds, so that it reads back as this very material.
    pressure = Quantity(float(f"{pressure.si_value:.10g}"), pressure.si_unit)
    if pressure.si_value <= 0:
        raise FluidPropertyError(f"the pressure must be positive and absolute, got {pressure}")
    if not low < high:
        raise FluidPropertyError(f"the temperature range is empty: {low:g} K to {high:g} K")
    if not TOLERANCE_LIMITS[0] <= tolerance <= TOLERANCE_LIMITS[1]:
        limits = " to ".join(f"{t:g}" for t in TOLERANCE_LIMITS)
        raise FluidPropertyError(f"the tolerance must be within {limits}, got {tolerance:g}")
    asked = tuple(dict.fromkeys(properties))
    for name in asked:
        if name not in FLUID_PROPERTIES:
            hint = did_you_mean(name, FLUID_PROPERTIES) or f"use {', '.join(FLUID_PROPERTIES)}"
            raise FluidPropertyError(f"unknown fluid property {name!r}; {hint}")

    state = source.fluid(fluid, pressure)
    _check_range(state, low, high, pressure)
    phase = _phase(state, low)
    chosen_id = MaterialId(material_id or f"fluids/{_identifier(state.name)}")

    notes: list[str] = []
    if not state.freezing_known and phase != "gas":
        notes.append(f"{state.source} does not say where this fluid freezes: check the range")
    tables: dict[str, SampledTable] = {}
    references: dict[str, Reference] = {}
    for name in asked or FLUID_PROPERTIES:
        reference = state.reference(name)
        if reference is None:
            if asked:
                raise FluidPropertyError(f"{state.source} has no {name} for {state.name}")
            notes.append(f"no {name}: {state.source} has none for this fluid")
            continue

        def value(temperature: float, name: str = name) -> float:
            return state.evaluate(name, temperature)

        try:
            tables[name] = adaptive_table(value, low, high, tolerance, max_points=MAX_POINTS)
        except FluidPropertyError as error:
            if asked:
                raise
            msg = f"{error}; to leave {name} out, name the other properties (--property)"
            raise FluidPropertyError(msg) from error
        except InvariantViolationError as error:
            raise FluidPropertyError(f"{name} of {state.name}: {error}") from error
        references[name] = reference

    valid_for = (
        ValidityRange(TEMPERATURE, Quantity(low, "K"), Quantity(high, "K")),
        ValidityRange(PRESSURE, pressure, pressure),
    )
    where = f"at {pressure.to('Pa'):.10g} Pa, {low:.10g} K to {high:.10g} K"
    material = Material(
        id=chosen_id,
        name=f"{state.name} ({phase}, {pressure.to('kPa'):.10g} kPa)",
        description=(
            f"{state.name}, {phase}, {where}; tables from {state.source} with a relative "
            f"interpolation error of at most {tolerance:g}."
        ),
        properties=tuple(
            _property(name, table, references[name], valid_for) for name, table in tables.items()
        ),
        references=tuple({r.key: r for r in references.values()}.values()),
    )
    errors = tuple((name, len(t.points), t.error) for name, t in tables.items())
    command = [
        f'omphys fluid "{state.name}" --pressure "{pressure.to("Pa"):.10g} Pa"',
        f'  --temperature "{low:.10g} K" "{high:.10g} K" --tolerance {tolerance:g}',
        f"  --id {chosen_id}" + "".join(f" --property {name}" for name in asked),
    ]
    comments = (
        f"{state.name}, {phase}, {where}.",
        f"Values: {state.source}. Generated by the command below; edit the command, not the file.",
        *(line + " \\" for line in command[:-1]),
        command[-1],
        f"Largest relative error of the linear interpolation (asked for: {tolerance:g}), measured",
        f"at {CHECKS} points inside each interval; the equations' own uncertainty comes on top:",
        *(f"  {name}: {error:.2e} with {count} points" for name, count, error in errors),
        *(f"Note: {note}." for note in notes),
    )
    return FluidMaterial(material, errors, tuple(notes), comments)


def _identifier(name: str) -> str:
    """Library name of a fluid: lower case, only the characters an identifier may have."""
    kept = "".join(c if c.isascii() and c.isalnum() else "_" for c in name.lower()).strip("_")
    return kept if kept[:1].isalpha() else f"fluid_{kept}"


def _property(
    name: str, table: SampledTable, reference: Reference, valid_for: tuple[ValidityRange, ...]
) -> Property:
    unit = Quantity.of(1, FLUID_PROPERTIES[name]).si_unit
    model = TabulatedModel(
        TEMPERATURE,
        tuple(Quantity(x, "K") for x in table.points),
        tuple(Quantity(y, unit) for y in table.values),
    )
    return Property(Identifier(name), model, reference.key, valid_for)


def _phase(state: IsobaricFluid, low: float) -> str:
    if state.saturation is None:
        return "supercritical pressure"
    return "liquid" if low < state.saturation[0] else "gas"


def _below(temperature: float) -> float:
    """Return the largest hundredth of a kelvin under a temperature."""
    return (math.ceil(round(temperature * 100, 6)) - 1) / 100


def _above(temperature: float) -> float:
    """Return the smallest hundredth of a kelvin over a temperature."""
    return (math.floor(round(temperature * 100, 6)) + 1) / 100


def _alternatives(low: float, high: float, start: float, end: float) -> str:
    """Return the parts of ``[low, high]`` on each side of ``[start, end]``, as advice."""
    parts = []
    if low < _below(start):
        parts.append(f"{low:.10g} K to {_below(start):.10g} K")
    if _above(end) < high:
        parts.append(f"{_above(end):.10g} K to {high:.10g} K")
    if not parts:
        return "ask for another range or pressure"
    return f"ask for {' or '.join(parts)}" + (", one file each" if len(parts) > 1 else "")


def _check_range(state: IsobaricFluid, low: float, high: float, pressure: Quantity) -> None:
    """Refuse a range that leaves the fluid's formulation, boils or is near-critical."""
    first, last = state.temperature_limits
    if low < first or high > last:
        msg = (
            f"{state.name} at {pressure} is given from {first:.10g} K"
            f"{' (freezing included)' if state.freezing_known else ''} to {last:.10g} K; "
            f"asked for {low:.10g} K to {high:.10g} K"
        )
        raise FluidPropertyError(msg)
    if state.saturation is not None:
        bubble, dew = state.saturation
        if low <= dew and high >= bubble:
            at = f"{bubble:.6g} K" if bubble == dew else f"{bubble:.6g} K to {dew:.6g} K"
            msg = (
                f"{state.name} changes phase at {at} at {pressure}, inside {low:.10g} K to "
                f"{high:.10g} K, and a table may not cross it; "
                f"{_alternatives(low, high, bubble, dew)}"
            )
            raise FluidPropertyError(msg)
    critical_t, critical_rho = state.critical_point
    start, end = (f * critical_t for f in CRITICAL_TEMPERATURES)
    inner_low, inner_high = max(low, start), min(high, end)
    if inner_low > inner_high:
        return
    # At constant pressure and in one phase the density only falls with temperature here, so
    # the range meets the region's densities if and only if its ends do not lie on one side.
    dense, thin = state.evaluate("density", inner_low), state.evaluate("density", inner_high)
    if dense >= CRITICAL_DENSITIES[0] * critical_rho and thin <= (
        CRITICAL_DENSITIES[1] * critical_rho
    ):
        msg = (
            f"{state.name} at {pressure} is in its critical region between {start:.6g} K and "
            f"{end:.6g} K (critical point: {critical_t:.6g} K, {critical_rho:.6g} kg/m^3), where "
            f"properties change too sharply for a table; {_alternatives(low, high, start, end)}"
        )
        raise FluidPropertyError(msg)
