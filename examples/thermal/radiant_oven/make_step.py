"""Write oven.step: the cross-section of a small oven, its heater and its load (planar faces).

Run it in the FEM environment (it needs Gmsh)::

    python examples/thermal/radiant_oven/make_step.py

Three faces in the plane z = 0, in millimetres: the walls (a square ring, cavity 400 mm,
walls 20 mm thick), a heater plate near the top and a load near the bottom, apart from
each other (they exchange heat by radiation only). Gmsh does not write face names to
STEP, so the product names it writes are replaced with ``Walls``, ``Heater`` and
``Load``, as a CAD program would have written them.
"""

from __future__ import annotations

import re
from pathlib import Path

import gmsh

HERE = Path(__file__).parent
NAMES = ["Walls", "Heater", "Load"]


def main(path: Path = HERE / "oven.step") -> None:
    """Write the STEP file."""
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
        occ = gmsh.model.occ
        outer = occ.addRectangle(-220, -220, 0, 440, 440)
        inner = occ.addRectangle(-200, -200, 0, 400, 400)
        occ.cut([(2, outer)], [(2, inner)])
        occ.addRectangle(-100, 120, 0, 200, 20)  # heater
        occ.addRectangle(-80, -150, 0, 160, 60)  # load
        occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()

    def rename(match: re.Match[str]) -> str:
        part = match.group(1)
        return f"'{NAMES[int(part) - 1]}'" if part else "'RadiantOven'"

    text = path.read_text(encoding="utf-8")
    text = re.sub(r"'Open CASCADE STEP translator [0-9.]+ \d+(?:\.(\d+))?'", rename, text)
    path.write_text(text, encoding="utf-8")
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
