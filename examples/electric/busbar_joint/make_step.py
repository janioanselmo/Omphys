"""Write bars.step: two copper bars joined end to end, as two named solids.

Run it in the FEM environment (it needs Gmsh)::

    python examples/electric/busbar_joint/make_step.py

Gmsh does not write solid names to STEP, so the product names it writes are
replaced in the file text with the names a CAD program would have written
(``LeftBar`` and ``RightBar``). Coordinates are in millimetres.
"""

from __future__ import annotations

import re
from pathlib import Path

import gmsh

HERE = Path(__file__).parent
SOLIDS = [  # CAD name, origin (mm), size (mm)
    ("LeftBar", (0, 0, 0), (50, 10, 5)),
    ("RightBar", (50, 0, 0), (50, 10, 5)),
]


def main(path: Path = HERE / "bars.step") -> None:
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
        return f"'{names[part]}'" if part else "'BusbarJoint'"

    text = path.read_text(encoding="utf-8")
    text = re.sub(r"'Open CASCADE STEP translator [0-9.]+ \d+(?:\.(\d+))?'", rename, text)
    path.write_text(text, encoding="utf-8")
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
