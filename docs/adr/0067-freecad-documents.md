# ADR 0067: FreeCAD documents are read from the file, and FreeCAD runs only to change its parameters

- **Status:** Accepted (Jânio, 2026-12-26)
- **Date:** 2026-12-26
- **Tickets:** `FCSTD_READER` (RF-32), `FREECAD_SPREADSHEET_PARAMS` (RF-33)
- **Relates to:** ADR 0009 (geometry sources), ADR 0014 (CAD files), ADR 0021 (the FreeCAD add-on;
  its answer 9 put the reader at low priority), ADR 0031 (parameters and sweeps), ADR 0050
  (third-party tools)
- **Changes:** the plan of ADR 0009, item 3, where the reader imported FreeCAD

## Context

A FreeCAD user reaches Omphys today through the add-on, from inside FreeCAD, or by exporting a STEP
file. A STEP file has no names of faces and no parameters: the faces are selected by plane or box in the
YAML, and a sweep over a dimension needs one exported file per value.

Two requirements remain: read a `.FCStd` file with its labels and groups (RF-32), and use the cells of its
Spreadsheet as parameters of a sweep (RF-33). The author decided on 2026-12-26 that every requirement
of the first list will be done, so the low priority of ADR 0021 no longer holds.

### What was tried (2026-12-26)

A document made with FreeCAD 1.1.4: a plate with a hole and a second solid on it, their sizes in a
Spreadsheet, and three faces named by a `SubShapeBinder` each. Read with Gmsh 4.15.2 of the
`omphys` environment.

- **A `.FCStd` is a ZIP file.** It holds `Document.xml` (objects, labels, groups, cells) and the shape of each
  object in OpenCASCADE's BREP format, faces of the binders included. **Gmsh read them without FreeCAD:**
  volumes and areas equal to those of FreeCAD, and a conforming mesh across the two solids.
- **A named face can be found after the fragmentation.** The binder's face goes into the same `fragment`
  as the solids, and Gmsh says which faces of the solids it became. No comparison of coordinates.
- **New sizes need FreeCAD**, which has the constraints and the features. `freecadcmd` opened the
  document, changed two cells, recomputed and exported in about 3 s, most of it to start. The named
  faces followed the solid. The same script ran from WSL with the FreeCAD of Windows, in 11 s.
- **FreeCAD fails in silence, in four ways:**
  1. The exit code is 0 even when the script raises an exception.
  2. A feature that cannot be recomputed keeps its **previous shape**. With a radius of -1 mm, the
     plate still had the hole of 3 mm. Only the state of the object says so; the saved file keeps it
     (`Invalid="1" Error="Radius of cylinder too small"`), so the reader can refuse the file.
  3. A binder whose face no longer exists becomes a copy of the **whole object** (a hole as wide as the
     plate: 12 faces instead of 1), with one line in the log and no invalid object.
  4. A cell set to `-1 mm` becomes text; it has to be written as a formula, `=-1 mm`.
- The shape of a solid inside a moved `App::Part` is saved **without** the position of the container,
  while a binder to its face has it. The reader has to add the positions of the containers.
- An alias of a cell cannot be the name of a unit: FreeCAD refuses `L` and `H`.

## Decision

### 1. A new kind of source, read without FreeCAD

```yaml
geometry:
  space: 3d
  regions: [plate, foam]
  boundaries: [heated, cooled]
  source:
    freecad: part.FCStd
    regions: {plate: Plate, foam: [Foam, Cover]}   # labels of objects; the region's name by default
    boundaries:
      heated: Heated                      # label of an object that refers to faces
      cooled: {plane: {x: 40 mm}}         # or the selectors of CAD files
```

- The labels are those of FreeCAD's tree. A label may be a solid, a body, or a **group**, which stands for the
  solids in it. A label found twice, or not found, is an error that lists the labels of the file.
- A boundary or an interface names an object made of faces: a `SubShapeBinder` in this first version.
- From the shapes on, the path is that of the CAD files (ADR 0014): fragments, tags, the report of the
  mapping, 2D and axisymmetric sections. The positions of the `App::Part` containers are applied, and an
  object saved as invalid, or that depends on one, is refused with the message of FreeCAD. FreeCAD writes millimetres; no `unit` is needed.
- The file is read, never written and never extracted to a path it names. Links to other files are refused, with
  the advice to bring the object into the document.
- The code goes in `infrastructure/freecad/`; the domain and the application do not change.

### 2. The cells of a Spreadsheet as parameters

```yaml
parameters: {width: 40 mm, hole_radius: 3 mm}
sweep:
  parameters: {hole_radius: [2 mm, 3 mm, 4 mm]}
geometry:
  source:
    freecad: part.FCStd
    cells: {hole_r: $hole_radius, length: $width}   # alias of the cell: value
```

- The key is the alias of a cell, or `Label.alias` when two sheets have it. The value is a quantity, so the
  parameters, `--set`, sweeps and sensitivity studies (ADR 0058) work with no change in them.
- **FreeCAD runs only if a value differs from the one in the file.** Without `cells`, or with equal values,
  nothing has to be installed.
- It runs `freecadcmd` as a separate process with a script of ours, on a temporary copy of the file. The script
  sets the cells, recomputes and saves the copy, which is then read as in item 1: one reader for both cases.
- The four silent failures become errors of Omphys. The script writes a result file, and its absence is a
  failure. Every object that the model uses, and what it depends on, must be valid. A binder must
  have exactly the faces it refers to. The cells are read back and compared, with their units.
- A cell that has a formula which reads other cells is refused, as setting it would erase the formula.
- One process, on rank 0, with a time limit. The recomputed copy is kept for the points of a sweep with
  equal values. The manifest has the version of FreeCAD, the hash of the file and the cells used.
- The executable is that of the environment variable `OMPHYS_FREECADCMD`, or is found in `PATH` or, on
  Windows, in the installation folder. In WSL that includes the one of Windows, with the paths converted.

### 3. What `omphys validate` checks

Without Gmsh or FreeCAD: the file opens, the labels and the aliases exist, the values have the dimension of
their cells, and the objects were valid when saved. It says when the run will need FreeCAD.

### 4. Pull requests

1. The reader without parameters: 3D, labels, groups and binders; a small document of our own as the test file.
   Tests against the same geometry from STEP. Closes RF-32.
2. `cells` and the call to FreeCAD, with one test for each silent failure in the weekly FreeCAD job.
   Closes RF-33.
3. The graphical interface: choose the file, list labels and cells.

## Alternatives considered

- **FreeCAD as a Python library** (the plan of ADR 0009): its Python and OpenCASCADE would have to be those of the
  FEM environment. Every user of a `.FCStd` would install it, also when nothing changes in the file.
- **Always run `freecadcmd`:** simpler to explain, but 3 to 11 s more in each run and an installation that the
  first requirement does not need.
- **Export STEP from FreeCAD and use the CAD source:** what exists today; it loses the faces and the
  parameters.
- **Name faces as `Plate.Face7`:** nothing to prepare in the document, but the numbers change when the part
  changes, and a condition would move to another face in silence.
- **Rebuild the features ourselves from `Document.xml`:** that is a CAD kernel.

## Consequences

- A user gives the FreeCAD file itself, with names that follow the part when its sizes change.
- The user has to create a binder for each face to be named, once. The guide must show how.
- We depend on the layout of the file, which FreeCAD does not promise to keep. The weekly job with a
  new FreeCAD will show a change; files are refused, not guessed, when something expected is missing.
- FreeCAD (LGPL) stays a separate program, not distributed with Omphys (ADR 0050).

## Not confirmed

- Files of FreeCAD 26.3 (only 1.1.4 was tried), and those of 0.21 and earlier.
- Links (`App::Link`) and nested containers, whose positions add up.
- Large documents: the time to recompute and the size of the shapes.

## Questions to the author

1. **Read the file without FreeCAD, and call it only to change cells?** Suggestion: yes.
2. **Faces named only by a `SubShapeBinder`**, and not by `Face7`? Suggestion: yes. The selectors by plane and
   box remain for a document without binders.
3. **`cells` inside the source**, joined to `parameters` by `$name`, instead of importing every cell as a
   parameter? Suggestion: yes; the model file then shows what the sweep changes.
4. **A geometry that FreeCAD could not rebuild stops the run**, and in a sweep only that point fails?
   Suggestion: yes.

## Answers of the author (2026-12-26)

Jânio, 2026-12-26: "aceito as escolhas do .xdmf, do omphys migrate e do FreeCAD". Yes to the four
questions, as suggested.

## Note (2026-12-26): what PR 2 found

`cells` and the call to FreeCAD, as in §2. Measured with FreeCAD 1.1.4:

- **A fifth silent failure.** An object of an add-on that is not installed loses its class when the
  document is opened. It then counts as recomputed, and keeps its earlier shape. The script lists
  these objects, and a model that uses one is refused.
- FreeCAD runs a script again after an exception in it, and then waits for commands. The script
  catches every exception and ends the process itself.
- `=1 / 2 in` is `1 / (2 in)` to FreeCAD. Only a number with a unit of length or angle, or without
  one, is taken from a cell: every formula is refused, also one that reads no other cell.
- The position of a container (`App::Part`) may depend on a cell. An object is now refused also when a
  container around it could not be computed.
- A Spreadsheet that no solid of the model depends on is refused: its cells would change nothing.
- **Time limit.** The process and its children are stopped. The script also ends by itself at the
  limit, from C code, and when Omphys is gone, because a process of Windows started
  from WSL may not be stopped from there. The default is 600 s.
- **Security.** Names and values reach the script as data (JSON). A document holds no Python code, but
  names the class of each object made by a workbench or an add-on, and FreeCAD runs that class with the
  data of the document. FreeCAD 1.1.4 refused a module that is neither its own nor of an installed
  add-on; earlier versions were not tried. A document that refers to another file is not opened,
  because FreeCAD would open that file too, anywhere. The guide says to change cells only in
  documents that one trusts.
- The copies are kept for the processes of a sweep (`--jobs`) in a temporary folder, removed at the
  end. Points that start together with equal sizes may each recompute them.

The FreeCAD job ran the same tests with FreeCAD 26.3 on Linux: it recomputes the documents saved by
1.1.4, and Omphys reads the copies that it saves.

**Decision (Jânio, 2026-12-26):** "aceito as cinco escolhas da planilha do FreeCAD": only numbers with a unit of
length or angle, or without one; a Spreadsheet that moves no solid of the model is an error; a document that
refers to another file is not recomputed; what is inside a container that could not be computed is
refused; the add-ons of the user stay active in `freecadcmd`.

## Note (2026-12-27): PR 3, the graphical interface

- `api.freecad_document` lists the labels and cells, each refused one with the reason of a run. It
  reads the file only.
- The interface offers them after the import, and gives each region, boundary, interface and cell a
  field. It reads the document again when the file changes.
- A model that sets cells is not previewed by itself: FreeCAD opens the document, which runs the
  code of its add-ons, so the user asks for it (F6).
- A click on a face without a name does not propose a plane or a box yet: the inventory of faces
  behind that check is for CAD files.

Still not confirmed: documents first saved by 26.3 or by versions before 1.1, those made by hand,
large ones, and those with add-ons.
