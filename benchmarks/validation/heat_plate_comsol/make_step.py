"""Write plate.step: a steel plate with a copper block in one corner, as two named solids.

Run it in the FEM environment (it needs Gmsh)::

    python benchmarks/validation/heat_plate_comsol/make_step.py

The geometry is the one built in COMSOL by ``reference/comsol/HeatPlate.java``: the plate
[0, 100] x [0, 50] x [0, 10] mm, the copper block [0, 20] x [0, 20] x [0, 10] mm, and the
steel solid is the plate minus the block (the two share the block's two inner faces).
Gmsh does not write solid names to STEP, so the product names it writes are replaced in
the file text with ``Steel`` and ``Copper``, telling the solids apart by their bounding box.
Coordinates are in millimetres.
"""

from __future__ import annotations

import re
from pathlib import Path

import gmsh

HERE = Path(__file__).parent


def main(path: Path = HERE / "plate.step") -> None:
    """Write the STEP file."""
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
        plate = gmsh.model.occ.addBox(0, 0, 0, 100, 50, 10)
        copper = gmsh.model.occ.addBox(0, 0, 0, 20, 20, 10)
        gmsh.model.occ.cut([(3, plate)], [(3, copper)], removeTool=False)
        gmsh.model.occ.synchronize()
        solids = sorted(tag for _, tag in gmsh.model.getEntities(3))
        names = {}
        for index, tag in enumerate(solids, start=1):
            xmax = gmsh.model.getBoundingBox(3, tag)[3]
            names[str(index)] = "Copper" if xmax < 50 else "Steel"
        if sorted(names.values()) != ["Copper", "Steel"]:
            raise RuntimeError(f"unexpected solids: {names}")
        gmsh.write(str(path))
    finally:
        gmsh.finalize()

    def rename(match: re.Match[str]) -> str:
        part = match.group(1)
        return f"'{names[part]}'" if part else "'HeatPlate'"

    text = path.read_text(encoding="utf-8")
    text = re.sub(r"'Open CASCADE STEP translator [0-9.]+ \d+(?:\.(\d+))?'", rename, text)
    path.write_text(text, encoding="utf-8")
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
