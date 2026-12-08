"""Write layers.step: an aluminium plate under an insulation layer, as two named solids.

Run it in the FEM environment (it needs Gmsh)::

    python examples/thermal/layered_plate/make_step.py

Gmsh does not write solid names to STEP, so the product names it writes are
replaced in the file text with the names a CAD program would have written
(``AluminiumPlate`` and ``Insulation``). Coordinates are in millimetres.
"""

from __future__ import annotations

import re
from pathlib import Path

import gmsh

HERE = Path(__file__).parent
SOLIDS = [  # CAD name, origin (mm), size (mm)
    ("AluminiumPlate", (0, 0, 0), (100, 100, 5)),
    ("Insulation", (0, 0, 5), (100, 100, 20)),
]


def main(path: Path = HERE / "layers.step") -> None:
    """Write the STEP file."""
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
        for _, origin, size in SOLIDS:
            gmsh.model.occ.addBox(*origin, *size)
        gmsh.model.occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()
    names = {str(n): name for n, (name, _, _) in enumerate(SOLIDS, start=1)}

    def rename(match: re.Match[str]) -> str:
        part = match.group(1)
        return f"'{names[part]}'" if part else "'LayeredPlate'"

    text = path.read_text(encoding="utf-8")
    text = re.sub(r"'Open CASCADE STEP translator [0-9.]+ \d+(?:\.(\d+))?'", rename, text)
    path.write_text(text, encoding="utf-8")
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
