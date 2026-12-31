"""Build hook: the example models of the gallery go into the package.

The files live once, in ``examples`` at the root of the repository, outside the folder of this
package. The hook adds those that :data:`EXAMPLES` names as ``omphys_gui/examples/<name>.yaml`` to
the source distribution and to a wheel built from the repository. A wheel built from the source
distribution finds them already in ``src/omphys_gui``. An editable install has no copy: the GUI
reads them where they are (``omphys_gui.model.examples``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

INSIDE = "omphys_gui/examples"

EXAMPLES = (
    "thermal/heated_plate",
    "thermal/steel_wall",
    "thermal/heat_sink",
    "thermal/insulated_wall",
    "thermal/hot_water_pipe",
    "thermal/copper_trace",
    "thermal/circuit_board",
    "thermal/hollow_sphere",
    "thermal/fin_sweep",
    "thermal/reentrant_corner",
    "thermal/oscillating_wall",
    "electric/busbar",
    "electric/capacitor_fringing",
    "multiphysics/joule_wire",
    "solid/bracket_with_hole",
    "solid/cantilever",
    "solid/cantilever_modes",
    "solid/rubber_pad",
    "multiphysics/thermal_stress_pipe",
    "flow/lid_driven_cavity",
    "flow/heated_pipe",
    "flow/heated_cavity",
    "species/reactive_channel",
    "species/consecutive_reactions",
    "bio/muscle_slab",
    "bio/electroporation_needles",
    "bio/electroporation_tumor",
)
"""The folders of ``examples`` that go in; a test keeps them equal to those the page offers."""


class ExamplesHook(BuildHookInterface):  # type: ignore[type-arg]
    """Add the models of :data:`EXAMPLES` to the distribution being built."""

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        """Map each model to its place in the package."""
        if version == "editable":
            return
        root = Path(self.root)
        if (root / "src" / INSIDE).is_dir():  # a source distribution
            return
        prefix = f"src/{INSIDE}" if self.target_name == "sdist" else INSIDE
        for folder in EXAMPLES:
            file = root.parent / "examples" / folder / "model.yaml"
            if not file.is_file():
                msg = f"no example {file}: build from a complete checkout"
                raise FileNotFoundError(msg)
            name = folder.rpartition("/")[2]
            build_data["force_include"][str(file)] = f"{prefix}/{name}.yaml"
