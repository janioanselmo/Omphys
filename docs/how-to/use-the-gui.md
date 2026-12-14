# Use the Omphys GUI (preview)

`omphys-gui` (import `omphys_gui`) is the desktop interface of Omphys planned in
[ADR 0036](../adr/0036-own-graphical-interface.md): PySide6 (Qt) and PyVista. It is being built in the milestones of that ADR and is a **preview**:
this page grows with each step of milestone M1 (build, validate and run a model).

What it does now (the steps of milestone M1: build, validate and run):

- opens and saves a model file (`model.yaml`), keeping its comments, the order of its keys
  and its indentation; a model nobody edited is saved byte for byte;
- shows the model as a tree: the sections of the file, each material, physics, coupling,
  study and probe, each boundary condition, source and study step;
- shows the selected node's **form**, generated from the schema of the installed modules
  (no form is written per physics): every physics, boundary condition, source, material,
  study step, mesh and geometry setting, with help on every field (tooltip);
- edits the whole model as text in the **YAML** tab; the tree follows 0.3 s after the last
  keystroke;
- **checks the model as you edit** (as `omphys validate`, 0.3 s after the last edit, in the
  background): each error, warning and note appears in the **Problems** panel with its place
  and line (double-click it to go there), on its node of the tree and on every node above it
  (✖ error, ⚠ warning, ℹ note), and on its field in the form (sign on the label, the message
  in its tooltip and accessible description); a problem of the node itself shows on top of
  the form; the status bar sums up (`1 error (0.12 s)`); the markers go when it is fixed;
- **runs the model in the engine** (*Run → Run model*, F5): the model must have no error;
  a changed model is saved first; `omphys run` (or `omphys sweep`, for a model with a
  `sweep:` block) `--progress jsonl` starts as a separate process, natively, in the `Omphys`
  WSL distribution or in Docker; the status bar shows the phase (meshing, step, time,
  sweep point, Newton residual) and a progress bar; the engine's output goes to the log;
  *Abort run* (Shift+F5) stops the whole process tree, MPI ranks included;
- **shows the geometry in 3D** with the names the solver uses, coloured by region, boundary
  or interface, and **picks** faces and regions by click or from a list into the form being
  edited; an unnamed CAD face gets a selector that takes exactly that face (see
  [The geometry and the 3D view](#the-geometry-and-the-3d-view));
- keeps a **Log** of what it did.

## The geometry and the 3D view

*Geometry → Import geometry file...* (Ctrl+I) makes a CAD file (STEP, IGES, BREP), STL files
or a Gmsh mesh file the model's `geometry.source`; the path is written relative to the model
when the file is in its folder. A BREP or STL file has no unit: `unit: mm` is written, to be
checked. A CAD file that replaces another keeps the names' mapping (`regions`, `boundaries`,
`interfaces`). *Geometry → Primitive* starts a Gmsh primitive (interval, rectangle, disk,
annulus, box, cylinder, sphere) with a size to edit in its form; only those that fit the
model's `space` are accepted.

The **3D view** shows the geometry as the solver will name it: Gmsh builds it with
`omphys mesh --preview` (`api.preview`) in a separate process, 0.8 s after the geometry, the
mesh or the parameters change, or with *Update preview* (F6). It takes a second or two. A
model that does not validate yet (no material, physics or study, or a wrong one) is shown
from its `geometry` and `mesh` alone (`omphys mesh --geometry-only`), and the view says
*geometry only*; when the geometry itself is wrong, the view says why there is no preview,
with the place in the file in the log. *Colour by*
shows the regions, boundaries or interfaces; cells without a name are grey. The list under
the view has every region, boundary and interface, and the outer faces (2D: edges) without a
boundary name: selecting a name outlines its cells.

**Picking.** A click on the view (without dragging, which rotates) picks the face under the
mouse; in the list, double-click or Enter does the same. When the form shown has a field of
names (the `boundaries` of a condition, the `regions` of a material or a physics), the
picked name is added to it, or taken out if it was there; a face gives its boundary (or its
interface), a region cell or a face of a region gives the region. The field that has the
keyboard focus is filled first. The names a form holds are outlined in the view.

**A face without a name.** Picking an outer face that has no boundary name, with a
condition's form open, proposes a new boundary:

- in a CAD or STL file, a `plane` (3D; `line` in 2D) through the face when no other outer
  face lies in it, else a `box` around it; the GUI checks the selector against the file's
  inventory (`omphys cad`) with the rule the mesher applies, so it takes exactly the picked
  face. If neither does (a curved face inside another's box), nothing is written and the log
  says what each would take: name the face in the CAD file, or write a selector by hand;
- for a box, rectangle or interval, its side (`xmin` ... `zmax`) under `sides`;
- the faces of a Gmsh mesh file and of shapes combined by booleans are named in that source.

A dialog asks the boundary's name (`face_<n>` by default); `geometry.boundaries` and the
selector are written, with the file's comments kept, and the name goes into the field. A face
between two solids is an interface, not a boundary: it is not proposed.

If the 3D view cannot start (no OpenGL, a remote desktop without it), the view says so and the
list of names still picks.

## The engine

*Run → Engine settings...* says how to reach the engine: the engine file an installer
wrote (`%APPDATA%\Omphys\engine.json` on Windows, see
[Use Omphys on Windows](use-on-windows.md)), or by hand the mode (`native`, `wsl`, `docker`),
the `omphys` command, the WSL distribution and micromamba environment, or the Docker image;
and the number of MPI processes (`mpirun -n N`). *Check engine* runs `omphys --version` in
the engine and warns when its version differs from the GUI's (the forms and the live
validation follow the GUI's own modules). The settings are kept between sessions. The
results are written by the engine next to the model, as `omphys run` does; opening them in
the GUI comes with milestone M2 (until then, ParaView).

## The forms

The schema is read from the installed modules when the GUI starts (a few seconds, in the
background; the log says *Forms ready.*). Until then the node's YAML is shown.

| Field | Widget |
| --- | --- |
| a value with a unit | the number and a unit box; changing the unit converts the number (25 degC → 298.15 K) |
| a value that may vary in space, time or a field | also *expression* (`20[degC] + 5[K/min]*t`) or *YAML* (a table) |
| names of regions, boundaries, interfaces, physics | typed with commas, or ticked in the *…* menu from those the geometry declares |
| a choice (`options`, degree, scheme) | a list; *default (x)* leaves the key out |
| `type` of a condition, source or study step | changing it changes the form; keys the new type does not know go away, the others (`boundaries`) stay |
| a PDE's `equation`, tables, point lists, anything else | a YAML block, read when it loses focus or with *Apply* |

A material's form lists only the properties a physics of the model reads (all of them while
the model has no physics). Edits are written into the YAML at once, with the file's comments
kept; the YAML tab shows them.

## Install and start

From the repository (it is not on PyPI yet), with the development environment:

```console
$ uv sync
$ uv run omphys-gui examples/bio/muscle_slab/model.yaml
```

or `python -m omphys_gui [model.yaml]` in an environment where `pip install -e core -e runner
-e gui` (and the modules) ran. The GUI imports Omphys and its modules but never the FEM engine:
runs will go to the engine as a separate process, through
[`omphys-runner`](run-the-engine-from-python.md).

## Keyboard

Every action has a key (Ctrl+N, Ctrl+O, Ctrl+S, Ctrl+Shift+S, Ctrl+Q), the panels can be
reached with Tab, and every widget has an accessible name. Problems carry an icon and the
word `error`, `warning` or `note`, never a colour alone.

## One change a rewrite may make

When a form changes the model, the file is written again by
`ruamel.yaml`: comments, key order and indentation stay, but a flow list that the file had
folded over two lines (`boundaries: [a, b,` / `c]`) is written on one line. The YAML means
the same.
