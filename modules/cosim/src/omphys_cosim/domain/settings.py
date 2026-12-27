"""Settings of a co-simulation through preCICE: who takes part and which data go where."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from omphys.domain.cosimulation import CoSimulationKeys, FlagSpec, SettingSpec
from omphys.domain.physics.discretization import SettingsError
from omphys.domain.shared import Identifier

Path = tuple[str | int, ...]

KEYS = CoSimulationKeys(
    block=(
        SettingSpec(Identifier("participant"), "this model's name in the preCICE configuration"),
        SettingSpec(Identifier("configuration"), "the path of the preCICE configuration file"),
    ),
    interface=(
        SettingSpec(Identifier("mesh"), "the name of a mesh in the preCICE configuration"),
    ),
    read_flags=(
        FlagSpec(
            Identifier("nodal"),
            "The data are per node (a force in N, from a conservative mapping): the condition "
            "gets them as a density, which is what the unit is of.",
        ),
    ),
    flux_forms=(
        FlagSpec(Identifier("density"), "per unit of area, for a consistent mapping"),
        FlagSpec(Identifier("nodal"), "what leaves through each node, for a conservative one"),
    ),
)
"""The keys of the type ``precice``, which :func:`read_settings` reads one by one."""


@dataclass(frozen=True, slots=True)
class ReadData:
    """Data read from preCICE into an external field of the model.

    Parameters
    ----------
    data : str
        Name in the preCICE configuration.
    name : str
        Name of the external field.
    vector : bool, optional
        Whether the data are vectors, read into one field per axis (``t_x``, ``t_y``...).
    nodal : bool, optional
        Whether the data are per node (a force in N, from a *conservative* mapping); they
        are divided by the area of the nodes, so that the field is a density (Pa).
    """

    data: str
    name: str
    vector: bool = False
    nodal: bool = False

    def names(self, axes: tuple[str, ...]) -> tuple[str, ...]:
        """Names of the external fields, one per component."""
        return tuple(f"{self.name}_{a}" for a in axes) if self.vector else (self.name,)


@dataclass(frozen=True, slots=True)
class WrittenData:
    """Data written to preCICE.

    Parameters
    ----------
    data : str
        Name in the preCICE configuration.
    source : str
        Name of the solved field, or of the boundary flow of the physics (``heat_flow``;
        ``reaction_force`` for the vector of ``reaction_force_x``, ``reaction_force_y``...).
    flow : bool, optional
        Whether ``source`` is a boundary flow, with the sign the physics reports it.
    nodal : bool, optional
        For a flow: write what leaves through each node (W for heat in 3D), for a
        *conservative* mapping, instead of its density (W/m^2), for a *consistent* one.
    """

    data: str
    source: str
    flow: bool = False
    nodal: bool = False


@dataclass(frozen=True, slots=True)
class InterfaceSettings:
    """The coupling mesh of an interface and its data.

    Parameters
    ----------
    name : str
        Name of the interface in the model.
    mesh : str
        Name of the mesh in the preCICE configuration.
    reads : tuple of ReadData, optional
        Data read.
    writes : tuple of WrittenData, optional
        Data written.
    """

    name: str
    mesh: str
    reads: tuple[ReadData, ...] = ()
    writes: tuple[WrittenData, ...] = ()


@dataclass(frozen=True, slots=True)
class PreciceSettings:
    """The part of a model in a preCICE coupling.

    Parameters
    ----------
    participant : str
        Its name in the preCICE configuration.
    configuration : str
        Path of the configuration file, relative to the folder of the model file.
    interfaces : tuple of InterfaceSettings
        Its coupling meshes.
    """

    participant: str
    configuration: str
    interfaces: tuple[InterfaceSettings, ...]


def _text(block: Mapping[str, Any], key: str, what: str, path: Path = ()) -> str:
    value = block.get(key)
    if value is None:
        msg = f"co_simulation of type precice needs '{key}': {what}"
        raise SettingsError(msg, path)
    if not isinstance(value, str) or not value.strip():
        msg = f"{key}: expected {what}, got {value!r}"
        raise SettingsError(msg, (*path, key))
    return value


def _only(block: Mapping[str, Any], known: tuple[str, ...], path: Path = ()) -> None:
    for key in block:
        if key not in known:
            msg = f"unknown key {key!r}; keys: {', '.join(known)}"
            raise SettingsError(msg, (*path, str(key)))


def _read(data: str, block: Mapping[str, Any], path: Path) -> ReadData:
    """Read one entry of ``read``: ``{name, unit, vector, nodal}``."""
    flags = (str(flag.name) for flag in KEYS.read_flags)
    _only(block, ("name", "unit", "vector", *flags), path)
    nodal = block.get("nodal", False)
    if not isinstance(nodal, bool):
        msg = f"nodal: expected true or false, got {nodal!r}"
        raise SettingsError(msg, (*path, "nodal"))
    return ReadData(data, block["name"], block["vector"], nodal)


def _written(data: str, block: Mapping[str, Any], path: Path) -> WrittenData:
    """Read one entry of ``write``: ``{field: ...}`` or ``{flux: ..., density or nodal: true}``."""
    forms = tuple(str(form.name) for form in KEYS.flux_forms)
    _only(block, ("field", "flux", *forms), path)
    if ("field" in block) == ("flux" in block):
        msg = f"{data}: give 'field' (a solved field) or 'flux' (a boundary flow)"
        raise SettingsError(msg, path)
    for key in forms:
        if not isinstance(block.get(key, False), bool):
            msg = f"{key}: expected true or false, got {block[key]!r}"
            raise SettingsError(msg, (*path, key))
    density, nodal = block.get("density", False), block.get("nodal", False)
    if "field" in block:
        if density or nodal:
            msg = f"{data}: 'density' and 'nodal' are for a flux"
            raise SettingsError(msg, path)
        return WrittenData(data, _text(block, "field", "the name of a solved field", path))
    if density == nodal:
        msg = (
            f"{data}: a flux needs 'density: true' (per unit of area, for a consistent mapping) "
            "or 'nodal: true' (per node, for a conservative mapping)"
        )
        raise SettingsError(msg, path)
    source = _text(block, "flux", "the name of a boundary flow, such as heat_flow", path)
    return WrittenData(data, source, flow=True, nodal=nodal)


def read_settings(raw: object) -> PreciceSettings:
    """Read the ``co_simulation`` block of type ``precice``.

    Raises
    ------
    SettingsError
        With the path of the wrong key.
    """
    assert isinstance(raw, Mapping)  # the core has read the block
    _only(raw, (*(str(key.name) for key in KEYS.block), "interfaces"))
    given = {str(key.name): _text(raw, str(key.name), key.description) for key in KEYS.block}
    interfaces = []
    meshes: dict[str, str] = {}
    for name, block in raw["interfaces"].items():
        path: Path = ("interfaces", name)
        own = tuple(str(key.name) for key in KEYS.interface)
        _only(block, (*own, "physics", "boundaries", "regions", "read", "write"), path)
        if block.get("regions"):  # ADR 0065: one number per region, for programs without space
            msg = (
                "a co_simulation of type precice exchanges fields on boundaries, not on "
                "regions; name boundaries"
            )
            raise SettingsError(msg, (*path, "regions"))
        [mesh] = (_text(block, str(key.name), key.description, path) for key in KEYS.interface)
        if mesh in meshes:
            msg = f"mesh {mesh} is already used by interface {meshes[mesh]}; list both boundaries"
            raise SettingsError(msg, (*path, "mesh"))
        meshes[mesh] = name
        reads = tuple(
            _read(data, item, (*path, "read", data)) for data, item in block["read"].items()
        )
        writes = tuple(
            _written(data, item, (*path, "write", data)) for data, item in block["write"].items()
        )
        if not reads and not writes:
            msg = f"interface {name} reads and writes nothing"
            raise SettingsError(msg, path)
        interfaces.append(InterfaceSettings(name, mesh, reads, writes))
    return PreciceSettings(**given, interfaces=tuple(interfaces))
