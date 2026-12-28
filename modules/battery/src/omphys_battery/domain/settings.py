"""Settings of the battery cells of a model and of their exchange with it."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from omphys.domain.cosimulation import (
    CoSimulationKeys,
    ExchangePlace,
    SettingKind,
    SettingSpec,
)
from omphys.domain.expressions import Dependence, Interpolation, Table
from omphys.domain.materials import Extrapolation
from omphys.domain.physics import ParameterSpec
from omphys.domain.physics.discretization import SettingsError
from omphys.domain.shared import DomainError, Identifier, Quantity
from omphys_battery.domain.current import Current

MODELS = ("SPM", "SPMe", "DFN")
"""Electrochemical models: single particle, the same with electrolyte, Doyle-Fuller-Newman."""

KIND = "co_simulation of type battery_cell"

LIMITS = ("error", "stop")
"""What a cell that reaches a limit does to the run."""

SCHEMES = ("explicit", "implicit")
"""How the cells and the heat equation agree in each time window."""

SCHEME = SettingSpec(Identifier("scheme"), "how each time window is solved", choices=SCHEMES)
MAX_ITERATIONS = SettingSpec(
    Identifier("max_iterations"),
    "solutions of a window after which the run gives up",
    required=False,
    kind=SettingKind.INTEGER,
    minimum=2,
    default=20,
)
IMPLICIT = (
    ParameterSpec(
        Identifier("tolerance"),
        "K",
        required=False,
        minimum=Quantity.of(0, "K"),
        exclusive_minimum=True,
        description="largest difference of temperature between two solutions of a window",
    ),
    MAX_ITERATIONS,
)
"""The keys of an implicit exchange only."""

MODEL = SettingSpec(Identifier("model"), f"one of {', '.join(MODELS)}", choices=MODELS)
PARAMETERS = SettingSpec(Identifier("parameters"), "the name of a parameter set")
CURRENT = ParameterSpec(
    Identifier("current"),
    "A",
    varies_in=frozenset({Dependence.TIME}),
    description="a constant or a table in time, positive on discharge",
)
INITIAL_SOC = SettingSpec(
    Identifier("initial_soc"),
    "state of charge at the start, from 0 (empty) to 1 (full)",
    required=False,
    kind=SettingKind.NUMBER,
    minimum=0.0,
    maximum=1.0,
    default=1.0,
    title="Initial state of charge",
)
KEYS = CoSimulationKeys(
    block=(
        SettingSpec(
            Identifier("exchange"),
            "implicit repeats each time window until the cells and the heat equation agree",
            required=False,
            choices=SCHEMES,
            default="explicit",
            settings=(SCHEME, *IMPLICIT),
        ),
        SettingSpec(
            Identifier("at_limit"),
            "what a cell that reaches a voltage limit is: an error, or the end of the run",
            required=False,
            choices=LIMITS,
            default="error",
        ),
    ),
    interface=(MODEL, PARAMETERS, CURRENT, INITIAL_SOC),
    place=ExchangePlace.REGIONS,
    writes=False,
)
"""The keys of the type ``battery_cell``, which :func:`read_settings` checks with."""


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
    current : Current
        Its current, positive on discharge.
    initial_soc : float, optional
        State of charge at the start, from 0 to 1.
    """

    name: str
    model: str
    parameters: str
    current: Current
    initial_soc: float = 1.0


@dataclass(frozen=True, slots=True)
class Exchange:
    """How the cells and the heat equation agree in each time window.

    Parameters
    ----------
    implicit : bool, optional
        Repeat each window until the cells were solved at the temperatures of its end.
        Otherwise they are solved once, at those of its start.
    tolerance : float, optional
        Largest difference (K) between the two temperatures of a cell in an implicit window.
    max_iterations : int, optional
        Solutions of an implicit window after which the run gives up.
    """

    implicit: bool = False
    tolerance: float = 1e-3
    max_iterations: int = 20


@dataclass(frozen=True, slots=True)
class BatterySettings:
    """The cells of a model, in the order of the interfaces, and their exchange.

    Parameters
    ----------
    cells : tuple of CellSettings
        One per interface.
    exchange : Exchange, optional
        Explicit by default.
    stop_at_limit : bool, optional
        End the step, as a finished run, when a cell reaches a limit; otherwise that is an
        error.
    """

    cells: tuple[CellSettings, ...]
    exchange: Exchange = Exchange()
    stop_at_limit: bool = False


def _quantity(value: object, unit: str, name: str, *, difference: bool = False) -> Quantity:
    text = str(value)
    return Quantity.parse(text, difference=difference).require_dimension(unit, name=name)


def _current(value: object, path: tuple[str, ...]) -> Current:
    """Read a current: a constant or a table in time."""
    try:
        if not isinstance(value, Mapping):
            return Current.constant(_quantity(value, CURRENT.unit, "current").si_value)
        return Current(_table(value))
    except DomainError as error:
        raise SettingsError(str(error), path) from error


def _table(value: Mapping[str, Any]) -> Table:
    """Read ``{table: {time: [...], value: [...]}}``, as the tables of the parameters are."""
    options = {
        "interpolation": [i.value for i in Interpolation],
        "extrapolation": [e.value for e in Extrapolation],
    }
    given = value.get("table")
    if (
        not isinstance(given, Mapping)
        or set(given) != {"time", "value"}
        or not all(isinstance(column, list) for column in given.values())
    ):
        msg = (
            "current: expected a constant, such as '5 A', or a table in time, "
            "{table: {time: [0 s, 60 s], value: [5 A, 0 A]}}"
        )
        raise DomainError(msg)
    for key, item in value.items():
        if key != "table" and item not in options.get(key, ()):
            known = "; ".join(f"{k}: {' or '.join(v)}" for k, v in options.items())
            msg = f"current: unknown {key}: {item}; a table takes {known}"
            raise DomainError(msg)
    return Table(
        "time",
        tuple(_quantity(t, "s", "current, time") for t in given["time"]),
        tuple(_quantity(i, CURRENT.unit, "current, value") for i in given["value"]),
        Interpolation(value.get("interpolation", Interpolation.LINEAR.value)),
        Extrapolation(value.get("extrapolation", Extrapolation.CONSTANT.value)),
    )


def _exchange(value: object) -> Exchange:
    """Read ``exchange``: a scheme, or a mapping with it and its settings."""
    path = ("exchange",)
    block = value if isinstance(value, Mapping) else {"scheme": value}
    scheme = block.get("scheme")
    if scheme not in SCHEMES:
        msg = f"exchange: expected the scheme explicit or implicit, got {scheme!r}"
        raise SettingsError(msg, path)
    known = {"scheme"} | ({str(k.name) for k in IMPLICIT} if scheme == "implicit" else set())
    for key in block:
        if key not in known:
            msg = f"unknown key {key!r}; keys of an {scheme} exchange: {', '.join(sorted(known))}"
            raise SettingsError(msg, (*path, str(key)))
    found = Exchange(scheme == "implicit")
    tolerance, most = found.tolerance, block.get("max_iterations", found.max_iterations)
    if "tolerance" in block:
        where = (*path, "tolerance")
        try:
            given = _quantity(block["tolerance"], "K", "tolerance", difference=True)
        except DomainError as error:
            raise SettingsError(str(error), where) from error
        tolerance = given.si_value
        if not tolerance > 0:
            msg = "tolerance: expected a temperature difference above zero"
            raise SettingsError(msg, where)
    if not MAX_ITERATIONS.takes(most):
        msg = f"max_iterations: expected a whole number from 2, got {most!r}"
        raise SettingsError(msg, (*path, "max_iterations"))
    assert isinstance(most, int)
    return Exchange(found.implicit, tolerance, most)


def _charge(value: object, path: tuple[str, ...]) -> float:
    if not isinstance(value, int | float) or not INITIAL_SOC.takes(value):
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


def read_settings(raw: object) -> BatterySettings:
    """Read the ``co_simulation`` block of type ``battery_cell``.

    Raises
    ------
    SettingsError
        With the path of the wrong key.
    """
    assert isinstance(raw, Mapping)  # the core has read the block
    for key in raw:
        if key not in ("interfaces", *(str(k.name) for k in KEYS.block)):
            msg = (
                f"unknown key {key!r}; a {KIND} takes 'exchange' and 'at_limit', and each cell is "
                "described in its interface"
            )
            raise SettingsError(msg, (str(key),))
    at_limit = raw.get("at_limit", "error")
    if at_limit not in LIMITS:
        msg = f"at_limit: expected error or stop, got {at_limit!r}"
        raise SettingsError(msg, ("at_limit",))
    cells = tuple(_cell(name, block) for name, block in raw["interfaces"].items())
    exchange = _exchange(raw.get("exchange", "explicit"))
    return BatterySettings(cells, exchange, at_limit == "stop")


def _cell(name: str, block: Mapping[str, Any]) -> CellSettings:
    """Read the interface of a cell."""
    path = ("interfaces", name)
    known = ("regions", "physics", "read", *(str(k.name) for k in KEYS.interface))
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
    model = _name(block, "model", MODEL.description, path)
    if model not in MODELS:
        msg = f"unknown model {model!r}; models: {listed}"
        raise SettingsError(msg, (*path, "model"))
    parameters = _name(block, "parameters", PARAMETERS.description, path)
    if block.get("current") is None:
        msg = f"a {KIND} needs 'current': {CURRENT.description}"
        raise SettingsError(msg, path)
    return CellSettings(
        name,
        model,
        parameters,
        _current(block["current"], (*path, "current")),
        _charge(block.get("initial_soc", 1.0), (*path, "initial_soc")),
    )
