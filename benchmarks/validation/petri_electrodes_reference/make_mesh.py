"""Build the Petri dish geometry of the reference case with Gmsh/OCC and mesh it.

The dimensions are the ``geometry`` block of ``parameters.local.yaml`` (git-ignored: the
author's values stay out of the repository, decision of 2026-12-12; see
``parameters.example.yaml``, whose values are fictitious), converted to mm; origin at the
dish centre, z = 0 at the bottom of the slide. As decided by the author (Jânio,
2026-12-09): no lid, no bubbles.

Tapes. By default the validation case has **taped edges** (Jânio, 2026-12-11): the four
tape boxes of each electrode enclose the metal and the film edges (top: from the outer
tape to the film's gap face, over the +-y tapes; outer: over the +-y tapes; +-y: from the
outer face of the metal to the film's gap face), so the only face of metal or film open
to the electrolyte is the film's gap face and the current has to cross the film.
``--open-edges`` rebuilds the first version, with the tapes as the blocks of the
author's reference model (``tapeE1_top``: W_e x L_e x t_tape on the electrode top;
``tapeE1_outer``: t_tape x L_e x t_e on the outer face; ``ypos`` / ``yneg``:
W_e x t_tape x t_e on the +-y faces), where the edges of the metal | film face touch the
electrolyte and the Joule power depends on the mesh.

Regions (physical groups of dimension 3): ``electrolyte``, ``glass`` (dish bottom, wall
and slide), ``electrode1``, ``electrode2``, ``film1``, ``film2``, ``tape``. Interfaces are
found by Omphys from the regions; no boundary group is needed (every outer face is
insulated), but ``top`` (the free liquid surface) is written for probes and reports.

Usage::

    python make_mesh.py OUTPUT.msh [--parameters FILE] [--liquid-height MM] [--near 0.4]
                        [--far 6] [--open-edges]

``--liquid-height`` overrides the z of the liquid surface (mm; ``h_liq`` of the file, the
author's model value holding for the validation case, Jânio, 2026-12-11).
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, replace
from pathlib import Path

CASE_DIR = Path(__file__).resolve().parent
LOCAL = CASE_DIR / "parameters.local.yaml"
MM_PER = {"m": 1000.0, "cm": 10.0, "mm": 1.0, "um": 1e-3}


@dataclass(frozen=True, slots=True)
class Dimensions:
    """The dimensions of the case (mm), the ``geometry`` keys of ``parameters.example.yaml``.

    Field ``r_dish`` is key ``R_dish``, and so on (the key in lower case).
    """

    r_dish: float
    r_inner: float
    t_bottom: float
    wall_top: float
    slide: tuple[float, float, float]
    w_e: float
    l_e: float
    t_e: float
    gap: float
    t_film: float
    t_tape: float
    h_liq: float


KEYS = ("R_dish", "R_inner", "t_bottom", "wall_top", "W_e", "L_e", "t_e", "gap")
KEYS += ("t_film", "t_tape", "h_liq")


def to_mm(value: object) -> float:
    """Return a length such as ``"0.05 mm"`` in mm."""
    number, _, unit = str(value).strip().partition(" ")
    if unit.strip() not in MM_PER:
        msg = f"length {value!r}: give a number and one of {', '.join(MM_PER)}"
        raise ValueError(msg)
    return float(number) * MM_PER[unit.strip()]


def read_dimensions(path: Path) -> Dimensions:
    """Read the ``geometry`` block of a parameter file; stop with a hint if missing."""
    import yaml

    if not path.exists():
        sys.exit(f"{path.name} not found: copy parameters.example.yaml and fill it in")
    block = yaml.safe_load(path.read_text(encoding="utf-8"))["geometry"]
    x, y, z = (to_mm(v) for v in block["slide"])
    return Dimensions(slide=(x, y, z), **{key.lower(): to_mm(block[key]) for key in KEYS})


def build(path: Path, dims: Dimensions, near: float, far: float, open_edges: bool) -> None:
    """Build, mesh and write the geometry (lengths in mm)."""
    import gmsh

    r_dish, r_inner, t_bottom, wall_top = dims.r_dish, dims.r_inner, dims.t_bottom, dims.wall_top
    slide = dims.slide
    w_e, l_e, t_e, gap = dims.w_e, dims.l_e, dims.t_e, dims.gap
    t_film, t_tape = dims.t_film, dims.t_tape
    liquid = dims.h_liq

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("petri")
        occ = gmsh.model.occ
        z_slide = slide[2]
        glass = [
            occ.addCylinder(0, 0, -t_bottom, 0, 0, t_bottom, r_dish),
            occ.addCylinder(0, 0, 0, 0, 0, wall_top, r_dish),
            occ.addBox(-slide[0] / 2, -slide[1] / 2, 0, slide[0], slide[1], z_slide),
        ]
        hole = occ.addCylinder(0, 0, 0, 0, 0, wall_top, r_inner)
        wall, _ = occ.cut([(3, glass[1])], [(3, hole)])
        liquid_body = occ.addCylinder(0, 0, 0, 0, 0, liquid, r_inner)
        parts: dict[str, list[int]] = {"tape": []}
        for sign, name in ((-1, "1"), (1, "2")):
            inner = sign * gap / 2  # the metal face towards the gap
            outer = sign * (gap / 2 + w_e)
            x0 = min(inner, outer)
            parts[f"electrode{name}"] = [occ.addBox(x0, -l_e / 2, z_slide, w_e, l_e, t_e)]
            # The film lies on the gap side of the metal face: [-g/2, -g/2 + t] and
            # [g/2 - t, g/2].
            film_x0 = inner if sign < 0 else inner - t_film
            parts[f"film{name}"] = [occ.addBox(film_x0, -l_e / 2, z_slide, t_film, l_e, t_e)]
            tape_outer_x = outer - t_tape if sign < 0 else outer
            if open_edges:
                # First version, as the reference blocks: the tapes cover the metal only.
                top = (x0, -l_e / 2, w_e, l_e)
                outer_y, outer_len = -l_e / 2, l_e
                side_x0, side_w = x0, w_e
            else:
                # Taped edges (Jânio, 2026-12-11): the tapes enclose the metal and the film
                # edges; only the film's gap face is open to the electrolyte.
                top_x0 = tape_outer_x if sign < 0 else film_x0
                top = (top_x0, -l_e / 2 - t_tape, w_e + t_tape + t_film, l_e + 2 * t_tape)
                outer_y, outer_len = -l_e / 2 - t_tape, l_e + 2 * t_tape
                side_x0, side_w = min(x0, film_x0), w_e + t_film
            parts["tape"].extend(
                [
                    occ.addBox(top[0], top[1], z_slide + t_e, top[2], top[3], t_tape),
                    occ.addBox(tape_outer_x, outer_y, z_slide, t_tape, outer_len, t_e),
                    occ.addBox(side_x0, l_e / 2, z_slide, side_w, t_tape, t_e),
                    occ.addBox(side_x0, -l_e / 2 - t_tape, z_slide, side_w, t_tape, t_e),
                ]
            )
        # Later inputs win where they overlap (as in the reference model, where the material
        # assigned last wins): the liquid first, then the glass (the slide inside the liquid),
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
    parser.add_argument(
        "--parameters", type=Path, default=LOCAL, help="parameter file (geometry block)"
    )
    parser.add_argument(
        "--liquid-height", type=float, default=None, help="mm (default: h_liq of the file)"
    )
    parser.add_argument("--near", type=float, default=0.4, help="mesh size at the films, mm")
    parser.add_argument("--far", type=float, default=6.0, help="largest mesh size, mm")
    parser.add_argument(
        "--open-edges",
        action="store_true",
        help="first version: tapes on the metal only, the film edges touch the electrolyte",
    )
    args = parser.parse_args()
    dims = read_dimensions(args.parameters)
    if args.liquid_height is not None:
        dims = replace(dims, h_liq=args.liquid_height)
    build(args.output, dims, args.near, args.far, args.open_edges)


if __name__ == "__main__":
    main()
