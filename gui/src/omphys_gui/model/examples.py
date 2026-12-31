"""The example models that come with the interface, for the start page and the gallery.

They are models of the ``examples`` folder of the repository: the build copies them into the
package (``gui/hatch_build.py``), and an editable install reads them where they are.
"""

from __future__ import annotations

from pathlib import Path

from omphys_gui.model.document import ModelDocument

EXAMPLES = {
    "heated_plate": "thermal/heated_plate",
    "steel_wall": "thermal/steel_wall",
    "heat_sink": "thermal/heat_sink",
    "insulated_wall": "thermal/insulated_wall",
    "hot_water_pipe": "thermal/hot_water_pipe",
    "copper_trace": "thermal/copper_trace",
    "circuit_board": "thermal/circuit_board",
    "hollow_sphere": "thermal/hollow_sphere",
    "fin_sweep": "thermal/fin_sweep",
    "reentrant_corner": "thermal/reentrant_corner",
    "oscillating_wall": "thermal/oscillating_wall",
    "busbar": "electric/busbar",
    "capacitor_fringing": "electric/capacitor_fringing",
    "joule_wire": "multiphysics/joule_wire",
    "bracket_with_hole": "solid/bracket_with_hole",
    "cantilever": "solid/cantilever",
    "cantilever_modes": "solid/cantilever_modes",
    "rubber_pad": "solid/rubber_pad",
    "thermal_stress_pipe": "multiphysics/thermal_stress_pipe",
    "lid_driven_cavity": "flow/lid_driven_cavity",
    "heated_pipe": "flow/heated_pipe",
    "heated_cavity": "flow/heated_cavity",
    "reactive_channel": "species/reactive_channel",
    "consecutive_reactions": "species/consecutive_reactions",
    "muscle_slab": "bio/muscle_slab",
    "electroporation_needles": "bio/electroporation_needles",
    "electroporation_tumor": "bio/electroporation_tumor",
}
"""The name of each example and its folder in ``examples``.

Each is one file that runs with what the installers have: an example with files beside it (a CAD
file, a table) or with a program to install has no place here, for it opens as a new model.
"""

_PACKAGE = Path(__file__).resolve().parent.parent


def example_file(name: str) -> Path:
    """Return the file of an example: the copy in the package, else the one of the repository."""
    packaged = _PACKAGE / "examples" / f"{name}.yaml"
    if packaged.is_file():
        return packaged
    return _PACKAGE.parents[2] / "examples" / EXAMPLES[name] / "model.yaml"


def open_example(name: str) -> ModelDocument:
    """Return an example as a new model, without a file: saving it never writes over the example.

    Raises
    ------
    OSError
        If the file of the example cannot be read.
    """
    return ModelDocument.starting_from(example_file(name).read_text(encoding="utf-8"))
