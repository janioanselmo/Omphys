"""The example models that come with the interface, for the start page.

They are models of the ``examples`` folder of the repository: the build copies them into the
package (``gui/hatch_build.py``), and an editable install reads them where they are.
"""

from __future__ import annotations

from pathlib import Path

from omphys_gui.model.document import ModelDocument

EXAMPLES = {
    "heated_plate": "thermal/heated_plate",
    "joule_wire": "multiphysics/joule_wire",
    "cantilever": "solid/cantilever",
    "lid_driven_cavity": "flow/lid_driven_cavity",
}
"""The name of each example and its folder in ``examples``, in the order of the page."""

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
