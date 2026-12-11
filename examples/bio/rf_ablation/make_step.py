"""Write liver.step: the (r, z) section of liver around a needle electrode, one named face.

Run it in the FEM environment (it needs Gmsh)::

    python examples/bio/rf_ablation/make_step.py

The section is the rectangle 0 <= r <= 20 mm, 0 <= z <= 40 mm of liver, minus
the needle, a rod of radius 0.75 mm (a 17 gauge electrode, 1.5 mm across)
entering from the top face z = 40 mm down to its tip at z = 15 mm. The needle
is cut as two parts, the bare active tip (z = 15 mm to 25 mm) and the
insulated shaft above it, so that the face keeps a vertex at z = 25 mm and the
model can select the active edges by a box. Coordinates are in millimetres, in
the plane z = 0 of the file (the model's r is the file's x, its z the file's y).

Gmsh does not write face names to STEP, so the product name it writes is
replaced in the file text with the name a CAD program would have written
(``Liver``).
"""

from __future__ import annotations

import re
from pathlib import Path

import gmsh

HERE = Path(__file__).parent
RADIUS, HEIGHT = 20.0, 40.0  # mm, tissue section
NEEDLE, TIP, ACTIVE = 0.75, 15.0, 10.0  # mm: needle radius, tip height, active length


def main(path: Path = HERE / "liver.step") -> None:
    """Write the STEP file."""
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
        occ = gmsh.model.occ
        tissue = occ.addRectangle(0, 0, 0, RADIUS, HEIGHT)
        tip = occ.addRectangle(0, TIP, 0, NEEDLE, ACTIVE)
        shaft = occ.addRectangle(0, TIP + ACTIVE, 0, NEEDLE, HEIGHT - TIP - ACTIVE)
        occ.cut([(2, tissue)], [(2, tip), (2, shaft)])
        occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"'Open CASCADE STEP translator [0-9.]+ \d+(?:\.\d+)?'", "'Liver'", text)
    path.write_text(text, encoding="utf-8")
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
