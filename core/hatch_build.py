"""Build hook: the material library of the repository goes into the package.

The files live once, in ``data/materials`` at the root of the repository, outside the folder of
this package. The hook adds them as ``omphys/data/materials`` to the source distribution and to a
wheel built from the repository. A wheel built from the source distribution finds them already in
``src/omphys``. An editable install has no copy: ``omphys`` reads them where they are
(``omphys.infrastructure.material_db.folders``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

INSIDE = "omphys/data/materials"


class MaterialLibraryHook(BuildHookInterface):  # type: ignore[type-arg]
    """Add ``data/materials`` to the distribution being built."""

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        """Map each material file to its place in the package."""
        if version == "editable":
            return
        root = Path(self.root)
        if (root / "src" / INSIDE).is_dir():  # a source distribution
            return
        library = root.parent / "data" / "materials"
        files = [f for f in sorted(library.rglob("*.yaml")) if not f.name.startswith("_")]
        if not files:
            msg = f"no material library in {library}: build from a complete checkout"
            raise FileNotFoundError(msg)
        prefix = f"src/{INSIDE}" if self.target_name == "sdist" else INSIDE
        for file in files:
            inside = file.relative_to(library).as_posix()
            build_data["force_include"][str(file)] = f"{prefix}/{inside}"
