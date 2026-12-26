"""Write the FreeCAD documents of the tests, with FreeCAD (made with 1.1.4)::

    freecadcmd core/tests/data/freecad/make_documents.py

- ``part.FCStd``: a plate with a hole and a foam on it, in a group with the operands of the
  boolean; a body in two containers, both moved; binders to their faces, one of them inside a
  container; the sizes in a Spreadsheet.
- ``part.step``: the solids of the same document where FreeCAD puts them, for comparison.
- ``broken.FCStd``: what FreeCAD saves when it could not compute an object, when the face of a
  binder no longer exists, when an object was not recomputed, and with links.
- ``cells.FCStd``: two Spreadsheets with a repeated alias and cells of each kind; a box and a
  container that they move, and an object of an add-on that no FreeCAD has.

The exit code of ``freecadcmd`` is 0 even after an error: look for ``DOCUMENTS OK``.
"""

import sys
import tempfile
import types
from pathlib import Path

import FreeCAD as App
import Import
import Part
from FreeCAD import Placement, Rotation, Vector

HERE = Path(__file__).resolve().parent


def faces(item, test):
    """Names of the faces of an object that pass a test."""
    return tuple(f"Face{i}" for i, face in enumerate(item.Shape.Faces, 1) if test(face))


def at(axis, value):
    """Test of the faces whose centre has a coordinate."""
    return lambda face: abs(getattr(face.CenterOfMass, axis) - value) < 1e-6


def binder(document, label, support):
    """Add a SubShapeBinder to the faces of some objects."""
    item = document.addObject("PartDesign::SubShapeBinder", label)
    item.Support = support
    return item


def part():
    """Write ``part.FCStd`` and ``part.step``."""
    document = App.newDocument("part")
    sheet = document.addObject("Spreadsheet::Sheet", "Dimensions")
    for row, (alias, value) in enumerate((("width", "40 mm"), ("hole_radius", "3 mm")), 1):
        sheet.set(f"A{row}", alias)
        sheet.set(f"B{row}", value)
        sheet.setAlias(f"B{row}", alias)
    document.recompute()
    block = document.addObject("Part::Box", "Block")
    block.Width, block.Height = 20, 10
    block.setExpression("Length", "Dimensions.width")
    drill = document.addObject("Part::Cylinder", "Drill")
    drill.Height = 10
    drill.Placement.Base = Vector(20, 10, 0)
    drill.setExpression("Radius", "Dimensions.hole_radius")
    plate = document.addObject("Part::Cut", "Cut")
    plate.Label = "Plate"
    plate.Base, plate.Tool = block, drill
    block.Visibility = drill.Visibility = False  # as the graphical interface does
    foam = document.addObject("Part::Box", "Box")
    foam.Label = "Foam"
    foam.Width, foam.Height = 20, 5
    foam.Placement.Base.z = 10
    foam.setExpression("Length", "Dimensions.width")
    group = document.addObject("App::DocumentObjectGroup", "Stack")
    group.addObjects([block, drill, plate, foam])

    holder = document.addObject("App::Part", "Holder")
    holder.Placement = Placement(Vector(80, 5, 3), Rotation(Vector(1, 1, 0), 30))
    arm = document.addObject("App::Part", "Arm")
    holder.addObject(arm)
    arm.Placement = Placement(Vector(0, 20, 0), Rotation(Vector(0, 0, 1), 45))
    pin = document.addObject("PartDesign::Body", "Body")
    pin.Label = "Pin"
    arm.addObject(pin)
    pin.Placement = Placement(Vector(2, 0, 0), Rotation(Vector(1, 0, 0), 10))
    step = pin.newObject("PartDesign::AdditiveCylinder", "Cylinder")
    step.Radius, step.Height = 4, 12
    document.recompute()

    binder(document, "Heated", [(plate, faces(plate, at("x", 0)))])
    binder(
        document,
        "Hole",
        [(plate, faces(plate, lambda face: isinstance(face.Surface, Part.Cylinder)))],
    )
    binder(document, "Cooled", [(foam, faces(foam, at("x", 40)))])
    binder(document, "Contact", [(plate, faces(plate, at("z", 10)))])
    front = [(plate, faces(plate, at("y", 0))), (foam, faces(foam, at("y", 0)))]
    binder(document, "Front", front)
    [bottom] = faces(step, at("z", 0))
    [top] = faces(step, at("z", 12))
    binder(document, "PinBottom", [(holder, (f"Arm.Body.Cylinder.{bottom}",))])  # outside
    arm.addObject(binder(document, "PinTop", [(pin, (f"Cylinder.{top}",))]))  # inside
    document.recompute()
    document.saveAs(str(HERE / "part.FCStd"))

    placed = App.newDocument("placed")
    for label, shape in (
        ("Plate", plate.Shape),
        ("Foam", foam.Shape),
        ("Pin", Part.getShape(holder, "Arm.Body.")),
    ):
        item = placed.addObject("Part::Feature", label)
        item.Shape = shape.Solids[0]
    placed.recompute()
    Import.export(placed.Objects, str(HERE / "part.step"))


def broken(folder):
    """Write ``broken.FCStd``; ``folder`` takes the other document, which is not kept."""
    other = App.newDocument("other")
    far = other.addObject("Part::Box", "Far")
    other.recompute()
    other.saveAs(str(Path(folder) / "other.FCStd"))
    document = App.newDocument("broken")
    document.saveAs(str(Path(folder) / "broken.FCStd"))

    good = document.addObject("Part::Box", "Good")
    block = document.addObject("Part::Box", "Block")
    drill = document.addObject("Part::Cylinder", "Drill")
    drill.Placement.Base = Vector(5, 5, 0)
    plate = document.addObject("Part::Cut", "Plate")
    plate.Base, plate.Tool = block, drill
    through = document.addObject("Part::Cylinder", "Through")
    through.Placement.Base = Vector(5, 5, 0)
    pierced = document.addObject("Part::Cut", "Pierced")
    pierced.Base, pierced.Tool = good, through
    document.recompute()
    hole = faces(pierced, lambda face: isinstance(face.Surface, Part.Cylinder))
    binder(document, "Lost", [(pierced, hole)])
    whole = document.addObject("App::Part", "Sound")  # a binder through a container
    solid = document.addObject("Part::Box", "Solid")
    whole.addObject(solid)
    binder(document, "Side", [(whole, ("Solid.Face1",))])
    frozen = binder(document, "Frozen", [(good, ("Face1",))])
    shifted = binder(document, "Shifted", [(good, ("Face1",))])
    copy = document.addObject("App::Link", "Copy")
    copy.LinkedObject = good
    binder(document, "Elsewhere", [(far, ("Face1",))])
    stale = document.addObject("Part::Box", "Stale")
    document.recompute()
    frozen.BindMode = "Frozen"
    shifted.Offset = 1
    drill.Radius = -1  # keeps its earlier shape, and the plate its hole
    through.Radius = 20  # no hole left: the binder takes the whole object
    document.recompute()
    stale.Length = 20
    document.saveCopy(str(HERE / "broken.FCStd"))


def cells():
    """Write ``cells.FCStd``."""
    document = App.newDocument("cells")
    contents = {
        "Sizes": {
            "size": "=10 mm",
            "double": "=size * 2",
            "turn": "=30 deg",
            "layers": "3",
            "note": "a text",
            "section": "=2 mm^2",
        },
        "Extra": {"size": "=5 mm", "spare": "=1 mm"},
    }
    for label, rows in contents.items():
        sheet = document.addObject("Spreadsheet::Sheet", label)
        for row, (alias, value) in enumerate(rows.items(), 1):
            sheet.setAlias(f"A{row}", alias)
            sheet.set(f"A{row}", value)
        document.recompute()
    block = document.addObject("Part::Box", "Block")
    block.setExpression("Length", "Sizes.size")
    block.setExpression("Width", "Sizes.double")
    block.setExpression("Height", "Sizes.layers * 1 mm")
    block.setExpression("Placement.Rotation.Angle", "Sizes.turn")
    holder = document.addObject("App::Part", "Holder")
    holder.setExpression("Placement.Base.x", "Sizes.size * 10")
    holder.addObject(document.addObject("Part::Box", "Inner"))

    class Maker:
        """Class of the object of the add-on."""

        def execute(self, item):
            item.Shape = Part.makeBox(item.Side, item.Side, item.Side)

    module = types.ModuleType("omphys_no_such_addon")
    module.Maker = Maker
    Maker.__module__, Maker.__qualname__ = module.__name__, "Maker"
    sys.modules[module.__name__] = module
    made = document.addObject("Part::FeaturePython", "Made")
    made.addProperty("App::PropertyLength", "Side")
    made.Proxy = Maker()
    made.setExpression("Side", "Sizes.size")
    document.recompute()
    document.saveCopy(str(HERE / "cells.FCStd"))


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
    part()
    broken(scratch)
cells()
print("DOCUMENTS OK")
