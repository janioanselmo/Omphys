"""Settings of a battery cell: its model, parameters, current and initial charge."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from omphys.domain.physics.discretization import SettingsError
from omphys.domain.shared import DomainError, Quantity

MODELS = ("SPM", "SPMe", "DFN")
"""Electrochemical models: single particle, the same with electrolyte, Doyle-Fuller-Newman."""

KIND = "co_simulation of type battery_cell"


@dataclass(frozen=True, slots=True)
class CellSettings:
    """A cell and what is imposed on it.

    Parameters
    ----------
    name : str
        Name of its interface in the model.
    model : str
        One of :data:`MODELS`.
    parameters : str
        Name of a published parameter set.
    current : float
        Constant current in A, positive on discharge.
    initial_soc : float, optional
        State of charge at the start, from 0 to 1.
    """

    name: str
    model: str
    parameters: str
    current: float
    initial_soc: float = 1.0


def _current(value: object, path: tuple[str, ...]) -> float:
    """Read a constant current in A."""
    if isinstance(value, Mapping):
        msg = "current: only a constant, such as '5 A', is available yet"
        raise SettingsError(msg, path)
    try:
        return Quantity.parse(str(value)).require_dimension("A", name="current").si_value
    except DomainError as error:
        raise SettingsError(str(error), path) from error


def _charge(value: object, path: tuple[str, ...]) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 1:
        msg = f"initial_soc: expected a number from 0 (empty) to 1 (full), got {value!r}"
        raise SettingsError(msg, path)
    return float(value)


def _name(block: Mapping[str, Any], key: str, what: str, path: tuple[str, ...]) -> str:
    value = block.get(key)
    if value is None:
        msg = f"a {KIND} needs '{key}': {what}"
        raise SettingsError(msg, path)
    if not isinstance(value, str) or not value.strip():
        msg = f"{key}: expected {what}, got {value!r}"
        raise SettingsError(msg, (*path, key))
    return value


def _one_heat(block: Mapping[str, Any], path: tuple[str, ...]) -> None:
    """Check that the interface reads one power density."""
    reads = block["read"]
    if len(reads) != 1:
        msg = (
            f"a {KIND} gives one quantity, the heat of the cell: "
            "read: {<name for the source>: W/m^3}"
        )
        raise SettingsError(msg, (*path, "read"))
    [(key, given)] = reads.items()
    unit = given if isinstance(given, str) else given["unit"]
    if not Quantity.of(1, unit).has_dimension_of("W/m^3"):
        msg = f"{key}: the heat of the cell is read as a power density (W/m^3), not in {unit}"
        raise SettingsError(msg, (*path, "read", key))


def read_settings(raw: object) -> CellSettings:
    """Read the ``co_simulation`` block of type ``battery_cell``.

    Raises
    ------
    SettingsError
        With the path of the wrong key.
    """
    assert isinstance(raw, Mapping)  # the core has read the block
    for key in raw:
        if key != "interfaces":
            msg = f"unknown key {key!r}; a {KIND} is described in its interface"
            raise SettingsError(msg, (str(key),))
    if len(raw["interfaces"]) != 1:
        msg = f"a {KIND} has one interface: several cells are not available yet"
        raise SettingsError(msg, ("interfaces",))
    [(name, block)] = raw["interfaces"].items()
    path = ("interfaces", name)
    known = ("regions", "physics", "read", "model", "parameters", "current", "initial_soc")
    for key, value in block.items():
        if key == "boundaries" and value:
            msg = "a cell heats regions: name regions, not boundaries"
            raise SettingsError(msg, (*path, key))
        if key == "write" and value:
            msg = "a cell takes the mean temperature of its regions; nothing else is written"
            raise SettingsError(msg, (*path, key))
        if key not in (*known, "boundaries", "write"):
            msg = f"unknown key {key!r}; keys: {', '.join(known)}"
            raise SettingsError(msg, (*path, str(key)))
    if not block["regions"]:
        msg = "a cell heats regions: name them in 'regions'"
        raise SettingsError(msg, path)
    _one_heat(block, path)
    listed = ", ".join(MODELS)
    model = _name(block, "model", f"one of {listed}", path)
    if model not in MODELS:
        msg = f"unknown model {model!r}; models: {listed}"
        raise SettingsError(msg, (*path, "model"))
    parameters = _name(block, "parameters", "the name of a parameter set", path)
    if block.get("current") is None:
        msg = f"a {KIND} needs 'current': a constant, positive on discharge"
        raise SettingsError(msg, path)
    return CellSettings(
        name,
        model,
        parameters,
        _current(block["current"], (*path, "current")),
        _charge(block.get("initial_soc", 1.0), (*path, "initial_soc")),
    )
