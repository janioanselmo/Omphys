"""Build the Petri dish geometry of the COMSOL case with Gmsh/OCC and mesh it (first version).

Dimensions from ``README.md`` (mm, origin at the dish centre, z = 0 at the bottom of
the slide). First version, as decided by the author (Jânio, 2026-12-09): no lid, no
bubbles. The tape boxes follow the COMSOL blocks (``tapeE1_top``: W_e x L_e x t_tape on
the electrode top; ``tapeE1_outer``: t_tape x L_e x t_e on the outer face; ``ypos`` /
``yneg``: W_e x t_tape x t_e on the +-y faces) [assumption: their exact corners].

Regions (physical groups of dimension 3): ``electrolyte``, ``glass`` (dish bottom, wall
and slide), ``electrode1``, ``electrode2``, ``film1``, ``film2``, ``tape``. Interfaces are
found by Omphys from the regions; no boundary group is needed (every outer face is
insulated), but ``top`` (the free liquid surface) is written for probes and reports.

Usage::

    python make_mesh.py OUTPUT.msh [--liquid-height 5] [--near 0.4] [--far 6]

``--liquid-height`` is the z of the liquid surface in mm (5 mm in the COMSOL model,
``h_liq``; still a question to the author whether it should be 5 mm above the slide).
"""

from __future__ import annotations

import argparse
from pathlib import Path

# Dimensions (mm), from README.md.
R_DISH, R_INNER, T_BOTTOM, WALL_TOP = 50.0, 48.5, 1.5, 18.5
SLIDE = (76.0, 26.0, 1.0)
W_E, L_E, T_E, GAP = 15.0, 25.0, 1.0, 5.0
T_FILM, T_TAPE = 0.05, 0.1


def build(path: Path, liquid: float, near: float, far: float) -> None:
    """Build, mesh and write the geometry (lengths in mm)."""
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("petri")
        occ = gmsh.model.occ
        z_slide = SLIDE[2]
        glass = [
            occ.addCylinder(0, 0, -T_BOTTOM, 0, 0, T_BOTTOM, R_DISH),
            occ.addCylinder(0, 0, 0, 0, 0, WALL_TOP, R_DISH),
            occ.addBox(-SLIDE[0] / 2, -SLIDE[1] / 2, 0, SLIDE[0], SLIDE[1], z_slide),
        ]
        hole = occ.addCylinder(0, 0, 0, 0, 0, WALL_TOP, R_INNER)
        wall, _ = occ.cut([(3, glass[1])], [(3, hole)])
        liquid_body = occ.addCylinder(0, 0, 0, 0, 0, liquid, R_INNER)
        parts: dict[str, list[int]] = {"tape": []}
        for sign, name in ((-1, "1"), (1, "2")):
            inner = sign * GAP / 2  # the metal face towards the gap
            outer = sign * (GAP / 2 + W_E)
            x0 = min(inner, outer)
            parts[f"electrode{name}"] = [occ.addBox(x0, -L_E / 2, z_slide, W_E, L_E, T_E)]
            # The film lies on the gap side of the metal face: [-g/2, -g/2 + t] and
            # [g/2 - t, g/2].
            film_x0 = inner if sign < 0 else inner - T_FILM
            parts[f"film{name}"] = [occ.addBox(film_x0, -L_E / 2, z_slide, T_FILM, L_E, T_E)]
            tape_outer_x = outer - T_TAPE if sign < 0 else outer
            parts["tape"].extend(
                [
                    occ.addBox(x0, -L_E / 2, z_slide + T_E, W_E, L_E, T_TAPE),
                    occ.addBox(tape_outer_x, -L_E / 2, z_slide, T_TAPE, L_E, T_E),
                    occ.addBox(x0, L_E / 2, z_slide, W_E, T_TAPE, T_E),
                    occ.addBox(x0, -L_E / 2 - T_TAPE, z_slide, W_E, T_TAPE, T_E),
                ]
            )
        # Later inputs win where they overlap (as in COMSOL, where the material assigned
        # last wins): the liquid first, then the glass (the slide inside the liquid),
        # then the electrodes, films and tapes.
        solids = [(3, liquid_body), (3, glass[0]), *wall, (3, glass[2])]
        names = ["electrolyte", "glass", *["glass"] * len(wall), "glass"]
        for name, tags in parts.items():
            solids.extend((3, t) for t in tags)
            names.extend([name] * len(tags))
        out, mapping = occ.fragment(solids, [])
        occ.synchronize()
        owner: dict[int, str] = {}
        for pieces, name in zip(mapping, names, strict=True):
            for _, tag in pieces:
                owner[tag] = name
        groups: dict[str, list[int]] = {}
        for _, tag in out:
            groups.setdefault(owner[tag], []).append(tag)
        for name in ("electrolyte", "glass", "electrode1", "electrode2", "film1", "film2", "tape"):
            gmsh.model.addPhysicalGroup(3, sorted(groups[name]), name=name)
        top = [
            t
            for _, t in gmsh.model.getBoundary(
                [(3, v) for v in groups["electrolyte"]], False, False
            )
            if abs(occ.getCenterOfMass(2, t)[2] - liquid) < 1e-6
        ]
        gmsh.model.addPhysicalGroup(2, top, name="top")
        # Sizes: fine on the films and the gap, growing away from the electrodes.
        film_faces = [
            t
            for name in ("film1", "film2")
            for _, t in gmsh.model.getBoundary([(3, v) for v in groups[name]], False, False)
        ]
        field = gmsh.model.mesh.field
        distance = field.add("Distance")
        field.setNumbers(distance, "FacesList", film_faces)
        threshold = field.add("Threshold")
        field.setNumber(threshold, "InField", distance)
        field.setNumber(threshold, "SizeMin", near)
        field.setNumber(threshold, "SizeMax", far)
        field.setNumber(threshold, "DistMin", 0.5)
        field.setNumber(threshold, "DistMax", 30.0)
        field.setAsBackgroundMesh(threshold)
        gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
        gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 0)
        gmsh.option.setNumber("Mesh.MeshSizeMax", far)
        gmsh.model.mesh.generate(3)
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def main() -> None:
    """Parse the arguments and build the mesh."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("output", type=Path)
    parser.add_argument("--liquid-height", type=float, default=5.0, help="mm (COMSOL h_liq)")
    parser.add_argument("--near", type=float, default=0.4, help="mesh size at the films, mm")
    parser.add_argument("--far", type=float, default=6.0, help="largest mesh size, mm")
    args = parser.parse_args()
    build(args.output, args.liquid_height, args.near, args.far)


if __name__ == "__main__":
    main()
