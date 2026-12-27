"""``CouplingCatalog`` adapter: what coupling modules publish as entry points (ADR 0018, 0053)."""

from __future__ import annotations

import hashlib
from importlib.metadata import EntryPoints
from pathlib import Path

from omphys.application.ports.catalogs import CouplingFile
from omphys.application.ports.documents import DocumentError
from omphys.domain.cosimulation import CoSimulationType
from omphys.domain.coupling import CouplingInterface
from omphys.domain.shared import UnknownEntityError
from omphys.infrastructure.io.yaml_reader import YamlDocumentReader
from omphys.infrastructure.plugins.installed import entry_points

COUPLING_ENTRY_POINT_GROUP = "omphys.couplings"
"""Entry-point group where coupling modules publish their :class:`CouplingInterface` objects."""

COSIMULATION_TYPE_ENTRY_POINT_GROUP = "omphys.cosimulation"
"""Entry-point group where modules publish their :class:`CoSimulationType` objects (ADR 0053)."""


class EntryPointCouplingCatalog:
    """Find coupling interfaces in the ``omphys.couplings`` entry-point group.

    Interfaces are loaded on first use. An entry point that fails to load,
    does not point to a ``CouplingInterface`` or whose name differs from the
    interface's name is reported when that coupling is requested.

    Parameters
    ----------
    group : str, optional
        Entry-point group to read (tests use a different one).
    cosimulation_group : str, optional
        The same, for the kinds of co-simulation.
    folder : Path, optional
        The model's folder, where the files of data that couplings name are found; the
        current one by default.
    """

    def __init__(
        self,
        group: str = COUPLING_ENTRY_POINT_GROUP,
        cosimulation_group: str = COSIMULATION_TYPE_ENTRY_POINT_GROUP,
        folder: Path | None = None,
    ) -> None:
        """Store the entry-point groups and the folder."""
        self._folder = folder or Path()
        self._group = group
        self._cosimulation_group = cosimulation_group
        self._found: EntryPoints | None = None

    def _entry_points(self) -> EntryPoints:
        """Entry points of the group, read once: each search opens every installed package."""
        if self._found is None:
            self._found = entry_points(group=self._group)
        return self._found

    def names(self) -> tuple[str, ...]:
        """Return the names of the published couplings, sorted."""
        return tuple(sorted({ep.name for ep in self._entry_points()}))

    def get(self, name: str) -> CouplingInterface:
        """Load a coupling interface by name.

        Raises
        ------
        UnknownEntityError
            If no entry point has this name, or it is broken.
        """
        matches = [ep for ep in self._entry_points() if ep.name == name]
        if not matches:
            available = ", ".join(self.names()) or "(none installed)"
            msg = f"unknown coupling type {name!r}; installed: {available}"
            raise UnknownEntityError(msg)
        entry_point = matches[0]
        try:
            loaded = entry_point.load()
        except Exception as error:
            msg = f"coupling {name!r} failed to load from {entry_point.value}: {error}"
            raise UnknownEntityError(msg) from error
        if not isinstance(loaded, CouplingInterface):
            msg = f"entry point {name!r} does not point to a CouplingInterface"
            raise UnknownEntityError(msg)
        if str(loaded.name) != name:
            msg = f"entry point {name!r} points to coupling {loaded.name}; the names must match"
            raise UnknownEntityError(msg)
        return loaded

    def coupling_file(self, name: str) -> CouplingFile:
        """Read a YAML file of data that a coupling names (ADR 0064).

        Raises
        ------
        DocumentError
            If the file cannot be read or is not valid YAML; the origin is ``name``.
        """
        try:
            content = (self._folder / name).read_bytes()
        except OSError as error:
            raise DocumentError(f"cannot read file: {error.strerror or error}", name) from error
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise DocumentError("the file is not UTF-8 text", name) from error
        document = YamlDocumentReader().parse(text, name)
        return CouplingFile(document, hashlib.sha256(content).hexdigest())

    def cosimulation_names(self) -> tuple[str, ...]:
        """Return the names of the published kinds of co-simulation, sorted."""
        return tuple(sorted({ep.name for ep in entry_points(group=self._cosimulation_group)}))

    def cosimulation(self, name: str) -> CoSimulationType:
        """Load a kind of co-simulation by name (ADR 0053).

        Raises
        ------
        UnknownEntityError
            If no entry point has this name, or it is broken.
        """
        found = {ep.name: ep for ep in entry_points(group=self._cosimulation_group)}
        if name not in found:
            available = ", ".join(sorted(found)) or "(none installed)"
            msg = f"unknown co-simulation type {name!r}; installed: {available}"
            raise UnknownEntityError(msg)
        try:
            loaded = found[name].load()
        except Exception as error:
            msg = f"co-simulation {name!r} failed to load from {found[name].value}: {error}"
            raise UnknownEntityError(msg) from error
        if not isinstance(loaded, CoSimulationType) or loaded.name != name:
            msg = f"entry point {name!r} does not point to a CoSimulationType of that name"
            raise UnknownEntityError(msg)
        return loaded
