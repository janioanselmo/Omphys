"""Settings of a co-simulation through preCICE: who takes part and which data go where."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from omphys.domain.physics.discretization import SettingsError

Path = tuple[str | int, ...]


@dataclass(frozen=True, slots=True)
class ReadData:
    """Data read from preCICE into an external field of the model.

    Parameters
    ----------
    data : str
        Name in the preCICE configuration.
    name : str
        Name of the external field.
    """

    data: str
    name: str


@dataclass(frozen=True, slots=True)
class WrittenData:
    """Data written to preCICE.

    Parameters
    ----------
    data : str
        Name in the preCICE configuration.
    source : str
        Name of the solved field, or of the boundary flow of the physics (``heat_flow``).
    flow : bool, optional
        Whether ``source`` is a boundary flow, outward positive.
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


def _written(data: str, block: Mapping[str, Any], path: Path) -> WrittenData:
    """Read one entry of ``write``: ``{field: ...}`` or ``{flux: ..., density or nodal: true}``."""
    _only(block, ("field", "flux", "density", "nodal"), path)
    if ("field" in block) == ("flux" in block):
        msg = f"{data}: give 'field' (a solved field) or 'flux' (a boundary flow)"
        raise SettingsError(msg, path)
    for key in ("density", "nodal"):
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
    _only(raw, ("participant", "configuration", "interfaces"))
    participant = _text(raw, "participant", "this model's name in the preCICE configuration")
    configuration = _text(raw, "configuration", "the path of the preCICE configuration file")
    interfaces = []
    meshes: dict[str, str] = {}
    for name, block in raw["interfaces"].items():
        path: Path = ("interfaces", name)
        _only(block, ("mesh", "physics", "boundaries", "read", "write"), path)
        mesh = _text(block, "mesh", "the name of a mesh in the preCICE configuration", path)
        if mesh in meshes:
            msg = f"mesh {mesh} is already used by interface {meshes[mesh]}; list both boundaries"
            raise SettingsError(msg, (*path, "mesh"))
        meshes[mesh] = name
        reads = tuple(ReadData(data, item["name"]) for data, item in block["read"].items())
        writes = tuple(
            _written(data, item, (*path, "write", data)) for data, item in block["write"].items()
        )
        if not reads and not writes:
            msg = f"interface {name} reads and writes nothing"
            raise SettingsError(msg, path)
        interfaces.append(InterfaceSettings(name, mesh, reads, writes))
    return PreciceSettings(participant, configuration, tuple(interfaces))
