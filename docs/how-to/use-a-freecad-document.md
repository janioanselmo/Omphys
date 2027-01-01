# Use a FreeCAD document

A model can read the solids of a FreeCAD document (`.FCStd`) directly. FreeCAD is not needed to
run it, except to change the sizes of the part: Omphys reads the file. The regions have the labels
of the tree, and the faces have names that follow the part when its sizes change. Field by field, see
[FreeCAD document](../reference/model-geometry.md#freecad-document).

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

In the [interface](use-the-gui.md#use-a-freecad-document), import the document and choose the regions and
the boundaries from its lists. In the YAML file:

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

## Change the sizes of the part

The sizes that the model changes are cells of a Spreadsheet in the document:

1. In the *Spreadsheet* workbench, write each size in a cell, with its unit: `40 mm`.
2. Give the cell an alias (right click, *Properties*, *Alias*), for example `width`. FreeCAD
   refuses the names of units, such as `L`.
3. Use the alias in the part: the expression `Dimensions.width` in a sketch or in a property, where
   `Dimensions` is the label of the Spreadsheet.
4. Recompute the document and save it.

In the model, `cells` gives values to the aliases:

```yaml
parameters: {width: 40 mm, hole_radius: 3 mm}
sweep:
  parameters: {hole_radius: [2 mm, 3 mm, 4 mm]}
geometry:
  source:
    freecad: part.FCStd
    cells: {width: $width, hole_radius: $hole_radius}
```

`omphys run model.yaml --set hole_radius=2.5mm` solves one size, and `omphys sweep model.yaml` all
of them. While the values are those of the file, FreeCAD is not called. For others, it has to be
installed: Omphys runs `freecadcmd`, without a window, on a temporary copy. It takes some seconds for each
new set of sizes. Your document does not change.

Omphys finds FreeCAD in `PATH` or in the installation folder of Windows, also from WSL. If it does not,
or to choose one of several, give the full path:

```bash
export OMPHYS_FREECADCMD="/opt/freecad/bin/freecadcmd"
```

For a part that takes more than 10 minutes to recompute, set `OMPHYS_FREECAD_TIMEOUT`, in seconds.

```{warning}
Changing cells opens the document in FreeCAD, with the same risk as opening it yourself: do it only
with documents that you trust. A document holds no Python code and Omphys runs no macro, but objects of
FreeCAD's workbenches and of your add-ons run the code of those, with the data of the document.
FreeCAD 1.1.4 loads such code only from its own modules and the installed add-ons; earlier
versions were not checked. Reading a document without changing cells runs nothing.
```

## If the document is refused

| Message | What to do |
|---|---|
| ... could not be computed by FreeCAD | FreeCAD keeps the earlier shape of an object that fails. Correct it, recompute and save |
| ... was changed and not recomputed | Recompute the document (*Edit*, *Refresh*) and save |
| the binder ... must refer to faces only | The face no longer exists, and FreeCAD took the whole object. Create the binder again |
| ... has a face that is not on the solids of the model | The binder refers to an object that no region uses, or to an operand |
| ... is a link | Replace the link by a copy of the object |
| ... refers to ... in another file | Copy that object into the document |
| ... has the formula ... | Set the cells that the formula reads, or write a number with a unit in the cell |
| with ... = ...: ... | FreeCAD could not make the part with these sizes. Try them in FreeCAD |
| FreeCAD did not load the add-on | Install, in the FreeCAD that Omphys calls, the add-on that made the object |
| ... is hidden | Show the solid, or take it out of the group |

A document with 2D sections is not read yet: export the section to STEP and use
[`cad`](../reference/model-geometry.md#cad-file).
