# Use a FreeCAD document

A model can read the solids of a FreeCAD document (`.FCStd`) directly. FreeCAD is not needed to
run it: Omphys reads the file. The regions have the labels of the tree, and the
faces have names that follow the part when its sizes change. Field by field, see
[FreeCAD document](../reference/model-file.md#freecad-document).

To run Omphys from inside FreeCAD instead, see
[Use Omphys in FreeCAD](use-omphys-in-freecad.md).

## Name the solids

Give each solid or body a label of its own in the tree (select it and press F2). To make one region
of several solids, put them in a group, or list their labels in the model.

Hide the operands of a boolean if they are in the group; FreeCAD does it when it creates the
boolean.

## Name the faces

FreeCAD numbers the faces, and the numbers change when the part changes. A `SubShapeBinder` is an
object that refers to faces and follows them. For each boundary:

1. Select the face in the 3D view; hold Ctrl to select several.
2. In the *Part Design* workbench, create a *Sub-Shape Binder*.
3. Change its label in the tree to the name of the boundary, for example `Heated`.

Or in FreeCAD's Python console:

```python
plate = App.ActiveDocument.getObjectsByLabel("Plate")[0]
binder = App.ActiveDocument.addObject("PartDesign::SubShapeBinder", "Heated")
binder.Support = [(plate, ("Face1",))]
App.ActiveDocument.recompute()
```

Refer to a face of the object that the model uses (the result of a boolean, not one of
its operands). Keep *Bind Mode* as `Synchronized` and *Offset* as 0.

Recompute the document and save it.

## Write the model

```yaml
geometry:
  space: 3d
  regions: [plate, foam]
  boundaries: [heated, cooled]
  interfaces:
    contact: {between: [plate, foam]}
  source:
    freecad: part.FCStd
    regions: {plate: Plate, foam: Foam}
    boundaries:
      heated: Heated
      cooled: {plane: {x: 40 mm}}     # a face without a binder
```

`omphys validate model.yaml` checks the labels and the state of the document, and lists the
labels of the file when one is wrong. `omphys mesh model.yaml --preview part.vtu` shows the
regions and boundaries before the run.

## If the document is refused

| Message | What to do |
|---|---|
| ... could not be computed by FreeCAD | FreeCAD keeps the earlier shape of an object that fails. Correct it, recompute and save |
| ... was changed and not recomputed | Recompute the document (*Edit*, *Refresh*) and save |
| the binder ... must refer to faces only | The face no longer exists, and FreeCAD took the whole object. Create the binder again |
| ... has a face that is not on the solids of the model | The binder refers to an object that no region uses, or to an operand |
| ... is a link | Replace the link by a copy of the object |
| ... refers to ... in another file | Copy that object into the document |
| ... is hidden | Show the solid, or take it out of the group |

A document with 2D sections is not read yet: export the section to STEP and use
[`cad`](../reference/model-file.md#cad-file).
