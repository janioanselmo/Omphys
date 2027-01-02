# Use the Omphys GUI (preview)

`omphys-gui` (import `omphys_gui`) is the desktop interface of Omphys planned in
[ADR 0036](../adr/0036-own-graphical-interface.md): PySide6 (Qt) and PyVista. To learn it, start
with the tutorial [First model in the interface](../tutorials/first-model-in-the-gui.md). It is a
**preview**: milestone M1 of that ADR (build, validate and run a model) and most of M2 (the
fields of a run, plots, probes and animations) are in, and it is published to try it and to
collect problems; M2, the first full release of the GUI, is nearly complete. See
[Known limitations](#known-limitations) and [Report a problem](#report-a-problem).

What it does now:

- opens and saves a model file (`model.yaml`), keeping its comments, the order of its keys
  and its indentation; a model nobody edited is saved byte for byte. A file is saved whole or not at
  all: if the disk is full or the computer stops in the middle, the one you had is still there;
- **keeps a copy of the changes not saved**, and offers it after a crash
  (see [After a crash](#after-a-crash));
- **starts** with a page that offers a new model by its space, a file, four examples that run and
  the models opened last, which are also in *File → Open recent* (*File → Start page* comes back to it);
- makes a complete model from **three questions** (the wide card of the start page): what you want
  to know (how hot a part gets, how much it bends, how much current flows), its shape (a bar, a
  round rod, a pipe) and its material. The model comes ready to run; its sizes and values have
  names, under *Parameters*;
- has a **gallery of examples** (*See all the examples* on the start page, or *File → Examples*):
  each with the picture of its result, its subject, its level and how long its first run took on the
  computer where it was measured. A click opens it as a new model, so the example itself never
  changes; a line over the model says that it is complete, with the button that runs it. The
  pictures of bodies of revolution show the whole body; the results view shows the half section
  that is solved;
- leads through the model in **six steps**, each with a sign of what it still lacks
  (see [The window](#the-window));
- shows the model as a tree: the sections of the file, each material, physics, coupling,
  study and probe, each boundary condition, source and study step; the type of what you named
  is in grey beside the name, and so is the place of a condition, a source or a material (`hot + 2`:
  three places, the first one is `hot`);
- **adds, renames, moves and removes** materials, physics, boundary conditions, sources, studies,
  steps, couplings, constraints, probes, variables, events, parameters, and the output,
  verification and co-simulation blocks, without writing YAML
  (see [Build the model](#build-the-model));
- shows the selected node's **form**, generated from the schema of the installed modules
  (no form is written per physics): every physics, boundary condition, source, material,
  study step, mesh and geometry setting, with help on every field (tooltip);
- edits the whole model as text in the **YAML** tab; the tree follows 0.3 s after the last
  keystroke;
- **checks the model as you edit** (as `omphys validate`, 0.3 s after the last edit, in the
  background): each error, warning and note appears in the **Problems** list with its place
  and line (double-click it to go there), on its node of the tree and on every node above it
  (✖ error, an amber dot with the word *missing*, ⚠ warning, ℹ note), and on its field in the form (sign on the label, the message
  in its tooltip and accessible description); a problem of the node itself shows on top of
  the form; the status bar sums up (`1 error (0.12 s)`); the markers go when it is fixed.
  What is not there yet is *missing*, not an error, and says what to do (*Add at least one
  physics*, *Fill in "Boundaries"*); its tooltip has the words of `omphys validate`.
  What only building the geometry finds (a CAD solid that is not in the file, a selector that
  takes no face) appears there too, once the 3D view was updated;
- **runs the model in the engine** (*Run → Run model*, F5): the model must have no error and lack nothing
  (a material that is missing is asked for on the spot);
  a changed model is saved first; `omphys run` (or `omphys sweep`, for a model with a
  `sweep:` block) `--progress jsonl` starts as a separate process, natively, in the `Omphys`
  WSL distribution or in Docker; the status bar shows the phase (meshing, step, time,
  sweep point, Newton residual) and a progress bar; the engine's output goes to the log;
  *Abort run* (Shift+F5) stops the whole process tree, MPI ranks included;
- **shows the geometry in 3D** with the names the solver uses, coloured by region, boundary
  or interface, and **picks** faces and regions by click or from a list into the form being
  edited; an unnamed CAD face gets a selector that takes exactly that face (see
  [The geometry and the 3D view](#the-geometry-and-the-3d-view));
- **shows the results** when a run ends, or those of an earlier run: each field at each step,
  clipped, sliced or deformed by the displacement, with its unit on the colour bar; plots
  over a line and of the probes, tables of the flows, reactions and modes, all exported as
  CSV; and animations of the steps and of the mode shapes, saved as a GIF, an MP4 or pictures
  (see [The results](#the-results));
- **checks the mesh**: runs the model again on a finer one and says how much each number changed
  (see [Check the mesh](#guide-mesh-check));
- edits and runs **sensitivity studies**, and draws their indices (see
  [Sensitivity studies](#sensitivity-studies));
- **undoes and redoes** any change of the model (*Edit → Undo*, Ctrl+Z), made in a form, the
  3D view or the YAML tab, one step each; the steps start again when another model is opened;
- keeps a **Log** of what it did.

## The window

The steps are in the bar under the actions: **Geometry, Materials, Physics, Mesh, Study, Results**
(Ctrl+1 to Ctrl+6, or *View*). Any step can be opened at any time.

| Sign of a step | What it says |
| --- | --- |
| a number | so many things are wrong or missing in it |
| – | nothing was filled in and nothing is asked for, or nothing was run yet |
| ✓ | filled in and accepted by the check; in *Mesh*, also when you leave it as it is, for the mesh is made by itself when you run; in *Results*, there are results to see |
| … | the check is running |

The **tree** on the left shows the sections of the step you are in, with buttons for what goes there.
*View → Whole model tree* shows them all, and the choice is kept. The **view** of the geometry and of
the results is in the middle, and the **settings** of what you select, or the whole file in the
*YAML* tab, are on the right. In the step *Results* they fold into a thin tab while nothing is
selected, so that the picture has the room: a saved view or a probe opens them, and so does a click on
the tab. A click on the view, a result of the search or a problem opens the
step it belongs to.

The **foot** of the window always counts the problems and says the first one, with *Go there*. The
count opens the *Problems* list, which opens by itself when you check the model (F7) or when it
cannot run; the *Log* opens by itself only when a run fails, and closes again with the next run.
*View* opens and closes both.

Events, state variables and global variables are in the step *Physics*; those that a study reads can
also be added in *Study*, under *More*.

Up to version 1.4 the window had other menus. Where each command is now:

| Before | Now |
| --- | --- |
| *Model → Search...* | *Add* in the bar of actions, or *Edit → Add → Search...* (Ctrl+K) |
| *Model → Material, Physics, Study...* | the buttons of the step, or *Edit → Add* |
| *Model → Move up, Move down, Rename..., Remove* | above the tree, *Edit*, or a right click on the item |
| *Geometry → Import, Primitive, Add shape...* | *Create*, above the view in the step *Geometry*, or *Edit → Geometry* |
| *Geometry → Update preview* | *Edit → Geometry* (F6) |
| the whole tree | *View → Whole model tree* |
| the *Problems* and *Log* panels, always open | the count at the foot, or *View → Problems*, *View → Log* |
| *File*, *Run* and *Help* | the same places; *Help* has this guide too |
| *View → Units* and *Language*, *Run → Write VTK files*, *Help → Check for new versions once a day* | *Edit → Preferences...* (Ctrl+,) |

## Step by step

What to do in each step, in short. *Help → Guide in the browser* (F1) opens this page at the step
where the window is, and the first tutorial from the start page. Nothing is opened, or looked for on the network,
without that command.

(guide-geometry)=
### Step 1: Geometry

Say what the body is. *Create*, above the view, offers a simple shape (rectangle, box, cylinder...)
or imports a file from a CAD program; several shapes can be combined. Then give its size in the form, on the right. The
other tools above the view draw shapes, join and cut them, and move, rotate, mirror and repeat them.

- A **region** is a part of the body, with a material. A simple shape has one.
- A **boundary** is a face (in 2D, an edge) where something happens: heat enters, a support holds
  it. Name only those; the others are left alone.
- The *Sides* table gives each face of a simple shape to a boundary, by lists.
- An **interface** is the face between two regions. Name it only if something happens there, such as a
  contact resistance.

The view shows the geometry a second or two after each change. More:
[The geometry and the 3D view](#the-geometry-and-the-3d-view) and
[Build the geometry from shapes](#build-the-geometry-from-shapes).

(guide-materials)=
### Step 2: Materials

Say what each region is made of. *Add material → From the library...* has materials with their
values and references ([list](../reference/materials.md)); *With its own properties* starts an empty
one, whose form asks for the values that the physics reads. The library is listed by subject; type
in the box on top to find a material by its name, in English or in the language of the window. The
line *For* says what each one has the properties for, such as heat or flow. Every region needs one material.

The form of a material of the library says on top which one it is. Its values are in grey in the fields: type over one to
change it in this model, and clear the field to have that of the library back. *Change...* opens the library again and puts another material in its place, on the
same regions; a name that you gave stays, and the values that you typed over the other one go (*Undo* brings them back).
A value that changes with the temperature, in a model where no physics calculates it, is that of 20 °C, or of the
*Temperature of the materials* in the form of the physics. Where the model cannot use a value, as one whose table does
not reach that temperature, a box says so, with *Give a value* and *Change material...*, which lists only those that
have a value at 20 °C.

If you run a model with a region that has no material, the same list opens and asks what the region is made of, with only the
materials that this model can have. The run goes on when you choose, if nothing else is missing.

(guide-physics)=
### Step 3: Physics

Choose what is to be calculated: heat transfer, solid mechanics, electric currents and others. Then
add what acts on it:

- a **boundary condition** says what happens on a named boundary: a temperature, a heat flux, a fixed
  support. Click on the face in the view to put its name in the form. A vector asks only for the axes that the model has (x and y in 2D, r and z in an axisymmetric model);
- a **source** acts inside a region: heat generated, a body force;
- a **coupling** joins two physics, such as the heat of an electric current. Add the physics first.

A boundary without a condition is insulated or free, as each physics says in its
[theory page](../theory/index.md). More: [Build the model](#build-the-model).

(guide-mesh)=
### Step 4: Mesh

**There is nothing you must do here:** the mesh is made by itself when you run. Come to this step to see it, or to make it finer.

The body is cut into small cells, where the solution is calculated. Above the view, choose how
fine: *Coarse*, *Normal*, *Fine* or *Very fine*. Omphys takes the sizes from the shape, smaller in thin parts
and around small holes. A new model starts at *Normal*.

*See the mesh* makes the mesh that a run would have and shows it, with the number of cells and
their quality. Choose another level while you see it and it is made again; *See the shape* goes back.

**A level is a starting point, not a promise of accuracy.** Omphys knows the shape, not what happens
inside it. After the run, *Check mesh...* in the results runs the model on a finer mesh and says how much the
numbers change ([Check the mesh](#guide-mesh-check)).

A solid that bends also needs elements of degree 2, whatever the level. A solid has them by itself; in
a model that asks for degree 1, the line above the view says to change it: *Discretization* in its physics.

*By hand* gives the sizes to you: *Max size* is the largest cell. Typing one in the settings does the same.

*Refinements* is a table of the zones with smaller cells: regions, boundaries or a box, the size there, and the length
over which the cells grow. A zone with a `distance` is shown as YAML. More:
[Automatic levels](../reference/model-mesh.md#mesh-level) and
[Mesh size](../reference/model-mesh.md#mesh-size).

(guide-study)=
### Step 5: Study

Say what kind of answer you want. *Stationary* is the final state, when nothing changes any more.
*Transient* follows the changes in time, and asks for the end and the time step. *Eigenvalue* gives
natural frequencies and buckling loads. More: [Time stepping](../reference/model-studies.md#time-stepping).

(guide-results)=
### Step 6: Results

*Run model*, in the middle of the window, or F5, solves the model. If the button is off, the reason is
under it, and *Go there*, at the foot of the window, leads to the first thing to correct. When the run ends, choose here the field, the instant and a cut, and read the plots and the tables.
*Save view...* keeps what is shown, to see it again after the next run, and *Report...* writes a
report with the views you saved. More:
[The results](#the-results).

## Build the model

The buttons above the tree offer, for the step you are in, what the installed modules have for the
model as it is; *Edit → Add* offers everything that fits the model. A right-click on an item of the tree (or the menu
key) offers only what fits it: a condition or a source for a physics, a step for a study, and to
duplicate, rename, move or remove the item. What you add gets a free name, its form opens, and the first field that must be filled in has the keyboard.

*Add*, in the bar of actions (Ctrl+K), finds the same by typing: the title, the name in the model file, a usual
word for it (`voltage`, `fan`, `stress`), the area of science (`heat`, `electromagnetics`...), the kind
(`coupling`) or a word of the description. The arrows choose in the list and Enter adds, all with the keyboard. The conditions of every physics of
the model are there, whatever is selected. What the model cannot take comes last, in italics, with
the reason (*needs an interface between two regions, in Geometry*).

Menus, tree, forms and lists say the names of the model file in words: `heat_transfer` reads *Heat
transfer*. The tooltip ends with what the file calls it (*In the file: heat_transfer*). The names you
give, to regions, materials or a physics, are shown as you wrote them.

- **Material:** *From the library...* lists the materials of `materials/` and `data/materials/`,
  beside the model or in the folder the interface was started from, and those that come with
  Omphys ([list](../reference/materials.md)), with their values and the reference of each; the
  model keeps only the name (`library: metals/copper`). *With its own properties* starts an empty
  one. It goes to the region without a material, when there is one only.
- **Physics:** those that fit the model's `space`: no solid mechanics in 1D.
- **Boundary condition, Source:** those that the selected physics has, or the only physics of the
  model, and that fit its space. One for interfaces is offered when the model has interfaces. For
  a PDE, write its `equation` first: the conditions follow it.
- **Study** starts one with a step of the type you choose; **Step** adds one at the end of the
  selected study, or of the only one. A type is offered when a physics of the model can be solved
  in it; if others cannot, the step names those that can.
- **Coupling:** those whose roles the physics of the model can have, so add the physics first. A
  role that only one physics can have is filled in; one that several can is left to choose. A role
  that takes several physics (the species of `reactions`) starts with all that fit, each under its
  own name: change the names before the colons to those of the reaction file. A role that is
  optional is left empty.
- **Constraint** (periodic boundaries), **Probe** (a point, or a line), **State variable** (from its
  rate, or a maximum over time), **Global variable** and **Event:** what each one is, is in the
  [model file](../reference/model-file.md). Coordinates are typed with commas:
  `10 mm, 10 mm, 0 mm`.
- **Output (results to write):** each key that the model does not have yet. *Boundary series* and
  *Acceleration* are turned on; *Formats* and *Region aggregates* start empty, to be filled in;
  *Region integrals* adds one named expression, as many times as you need, and *Boundary integrals* one on
  faces (the mean temperature of a face, its largest value). With several physics,
  an integral names the selected one.
- **Compare with an expected value** starts the block that `omphys verify` reads, with the manufactured solution to
  write. With several physics it names the selected one, or leaves it to choose. A model has one.
- **Co-simulation** offers the types of the installed modules when a transient step solves a physics
  that the type can take, and the model has no sweep. It names the study and the step when there
  is only one possible, and starts with an interface and the keys the type needs, empty (preCICE:
  `participant`, `configuration` and the `mesh` of the interface). After that, the menu adds another
  *Interface* and the optional keys of the type (`exchange`, `at_limit` and `initial_soc` of a
  battery cell).
  The form of an interface has the data it **reads** and **writes**, one box for each, with *Add*
  and *Remove* (the last one removed takes the key with it). *Data* is the name in the other
  program. For what is read, give the name that the expressions of the model use and the unit; for
  what is written, choose a `field` of the physics or a `flux`, whose names are offered
  (`heat_flow`, `reaction_force`), and whether a flux is given as a `density` or `nodal`. An
  interface of regions has the short form, a name and its unit. **Exchange** shows the
  tolerance and the number of iterations once its scheme is `implicit`: `exchange: implicit` stays a
  word in the file until one of them is filled in. Expressions that read a name do not follow it when
  it is changed here: *Problems* says which.
- **Parameter...** asks for a name and a value, `k = 14.9 W/(m*K)`, to be used in the model as `$k`.

Values that the modules give a default for come filled in, with their unit. The others are left
empty and listed in *Problems*: the interface does not make up a physical value.

A temperature starts in °C, which the model file writes `degC`; other quantities start in their SI unit.

**The unit box** lists the few units of everyday use. *More units...* shows the others, metric and then
imperial and technical (bar, psi, atm, mmHg, kgf/cm², in, lbf, kWh, BTU, hp...), and typing finds one in the
list: `Hg` gives mmHg and inHg. A name that means more than one unit says which one it is: `hp · mechanical, 745.7 W`.
Any other unit that Omphys understands can be typed; one of another quantity is marked in *Problems*.

- Changing the unit converts the number, also while a unit is typed: 1 kPa becomes 0.001 MPa.
- A tolerance is a difference of temperature: 5 K is 5 °C or 9 °F, never -268.15 °C.
- A frequency takes no rpm nor rad/s, which are 2π apart from Hz.
- Gauge and absolute pressures are not converted: the field says which one it takes, where it matters.

*Units*, in *Edit → Preferences...*, chooses what is offered first and shown: *Everyday* (°C, mm, MPa), *SI only* (K, m, Pa) or
*Imperial* (°F, in, psi). It changes no model, and a unit chosen beside a value stays.

A field of one number takes a decimal comma: `1,5` becomes `1.5`, as the model file writes it, in every language
of the system. `1,500` could be two different numbers: it stays as typed and its field is marked.
Between values on one line goes a comma, best with a space after it: `10 cm, 2.5 cm`. Without spaces, `1,1,0` and `0.5,1.5` are
lists too, but `0,5` could be one number or two: it stays as typed, and the message asks for `0.5` or `0, 5`.

- **Move up, Move down** (Alt+Up, Alt+Down, or the arrows above the tree) change the place of a
  condition, a source or a study step. Steps are solved in their order. The comments at its lines
  go with it.
- **Duplicate** (Ctrl+Shift+D) adds another like the item selected, with its values. The copy of a condition,
  a source or a material has no boundary or region yet: choose where it goes.
- **Rename** (F2, or the pencil above the tree) renames a material, a physics, a study, a coupling, a constraint, an event, a
  region integral or an interface of a co-simulation, and the steps, couplings, events and
  other places that name it, but not the patterns in
  `sweep.results`. It also renames a **parameter**, a **state** or **global variable** and a
  **probe**, wherever the model reads them: `$k` and `$(k*L)`, expressions, tables, the sweep,
  events, `region_aggregates` and results asked for by name (`probe.tip.*`). In an expression only
  the whole name changes, not a unit (`5[m]`) or a longer name. A name is refused, and nothing
  changes, when it is taken, when expressions give it a meaning (`x`, `t`, `pi`, `sin`...), when the
  model already reads something else by it, or when the check finds a problem that was not there.
  What stays as it is: comments and descriptions, a pattern that holds only part of a name
  (`probe.ti*`), and other files, such as a sensitivity study (the log says if the open one names
  it) or a material of the library.
- **Remove** (Delete, or the bin above the tree) takes out any of these. What names a removed physics or parameter stays, and
  *Problems* says where.

The buttons work on the shapes, regions and boundaries of the geometry too. Each action is one
*Undo*, and the comments of the file stay; those inside what is removed go with it.

## The geometry and the 3D view

*Edit → Geometry → Import geometry file...* (Ctrl+I) makes a CAD file (STEP, IGES, BREP), STL files
or a Gmsh mesh file the model's `geometry.source`; the path is written relative to the model
when the file is in its folder. A BREP or STL file has no unit: `unit: mm` is written, to be
checked. A CAD file that replaces another keeps the names' mapping (`regions`, `boundaries`,
`interfaces`). *Create*, above the view, starts a geometry of shapes; only those
that fit the model's `space` are offered. For a geometry from a file, its menu has
*Remove this geometry and build another*. See
[Build the geometry from shapes](#build-the-geometry-from-shapes). A FreeCAD document (`.FCStd`) is
imported in the same way: see [Use a FreeCAD document](#use-a-freecad-document).

The **3D view** shows the geometry as the solver will name it: Gmsh builds it with
`omphys mesh --preview` (`api.preview`) in a separate process, 0.8 s after the geometry, the
mesh or the parameters change, or with *Update preview* (F6). It takes a second or two. A
model that does not validate yet (no material, physics or study, or a wrong one) is shown
from its `geometry` and `mesh` alone (`omphys mesh --geometry-only`), and the view says
*geometry only*; when the geometry itself is wrong, the view says why there is no preview,
with the place in the file in the *Problems* list. A preview that takes more than 300 s, on a computer
that is busy, is given up with a warning: the model can run all the same. *Colour by*
shows the regions, the materials, the boundaries or the interfaces; cells without a name are grey. With *Materials*,
the name of each one is written on its regions, and the line above the view says which regions are of it and which have
none yet, in grey. *Names in the geometry*, under
the view, opens the list of names; the line says how many faces have none. The list has every region, boundary and interface, and the outer faces (2D: edges) without a
boundary name: selecting a name shows it in the view (in 3D the whole face is coloured, with a wide line round it), and Enter with several selected (Ctrl or
Shift) adds them all to the form, as a rectangle on the view does. The lines of the mesh are drawn only in the step *Mesh*.

**The mesh.** In the *Mesh* step, *See the mesh* shows the cells of a run in place of the shape. It is
made in a process of its own, and *Stop* gives it up. The line under the buttons tells:

- how many cells there are;
- the quality of the worst one, from 0 (flat) to 1 (ideal): good from 0.3, poor under 0.1. A few flat
  cells may slow a run down or spoil the result near them;
- whether the smallest details would need more cells than the level allows.

With sizes by hand it tells about how many cells they ask for before any is made. Above a million,
usually a wrong unit, the interface asks before it makes the mesh or runs. The view goes back to
the shape when the model changes, or in the *Geometry* step.

**Looking round.** *Frame*, above the view, shows all of the geometry again, from the side it is seen from.
At the left of the foot are the axes of the model, turned as it is; in 3D, click the letter of one to look along it, and again to
look from the other end. At the right is a scale with its length; in 3D, what is nearer is drawn larger, so
it holds for the depth of the middle of the view. With the keyboard in the view, F frames, and X, Y and Z look along an axis.
The pictures of the results have the same three. The pictures of a report and the videos do not have the axes and the scale.

**Picking.** A click on the view (without dragging, which rotates) picks the face under the
mouse; in the list, double-click or Enter does the same. When the form shown has a field of
names (the `boundaries` of a condition, the `regions` of a material or a physics), the
picked name is added to it, or taken out if it was there; a face gives its boundary (or its
interface), a region cell or a face of a region gives the region. The field that has the
keyboard focus is filled first. The names a form holds are outlined in the view.
In a flat geometry a click near a side is enough, and a wide pale line shows, under the mouse, the side it would
take. With a field of regions alone, the click gives the region and no side shows.

**All of them, or those left.** The *…* menu beside a field of names starts with *All boundaries* (or regions,
or interfaces) and *Boundaries left*: those that no other condition of the same physics has. For a material they are the
regions without one, and for a source, those that no other source of the physics has. A physics that is solved in some
regions is offered only what is of them. What goes into the field is the list of the names there are at that moment: a face without a name is not in
it, nor is one named later.

**Right-click on the geometry.** On a face, the right button offers the conditions that the physics of the
model have for it (a temperature, a fixed support, a voltage); on a region of a flat geometry, the
sources. In 3D the sources are under *In the region*. What is there already is offered to be
edited, and a face without a name gets one on the way; one *Undo* takes both back. With the keyboard, choose
the name in the list under the view and press the menu key (or Shift+F10). Held and moved, the right button
looks closer, as before.

**The material of a region.** The same menu has *Material*: on a region of a flat geometry, and in 3D under *In the
region*. It is also in the menu of a region in the model tree and in the list of names. It ticks the material that the
region is of, and offers the others of the model, one of the library or one with its own properties. The region leaves
the material it had; one that is left without any region goes away, and the foot of the window says so. One *Undo* takes
it all back.

**Reach what is inside.** In 3D the menu of a region, in the view, in the list of names or in the model tree, has
*Hide* and *See-through*. Without a region the faces of those it touches are there to see and to click; a see-through one
still shows its shape, and a click or a rectangle goes through it to what is inside. A line above the view says what
is hidden or see-through, and its button *Show all* brings everything back, the shapes hidden by their ticks in the tree
too; the right-click menu has it as well. It is only of the view: the model file and a run do not change.

**Where the conditions are.** In the *Physics* and *Study* steps, each face with a condition has a line round
it and a symbol: a support, a thermometer, a bolt for a voltage... The line above the view says what each symbol is,
and its tip which boundaries it is on. A force, a pressure and a velocity are arrows that point the way they act:
one that pushes ends at the face, one that pulls starts there. Where the value is zero, missing or changes with the
place or the time, a letter stands for the arrow: F, p or v. A condition on many faces has its symbol on the
largest ones, and in 3D the body hides those behind it. *Conditions*, at the start of that line, hides and shows them
all.

**Several faces.** With *Select rectangle* pressed, a drag draws a rectangle instead of turning
the view. The faces (2D: edges) that lie wholly inside and are not hidden behind others are
added to the field; none is taken out. For a field of regions, the regions of those faces are added. Press the button
again to turn the view.

**A face without a name.** Picking an outer face that has no boundary name, with a
condition's form open, proposes a new boundary. Its name has letters without accents, digits, `_`, `-` and
`.`, and starts with a letter. For a straight side of a flat geometry that is alone at one of its ends, the name offered
is that of the place, in the language of the window (`top_side`, `right_side`...); the others get
the side of the shape or a number. What is written with it:

- in a CAD or STL file, a `plane` (3D; `line` in 2D) through the face when no other outer
  face lies in it, else a `box` around it; the GUI checks the selector against the file's
  inventory (`omphys cad`) with the rule the mesher applies, so it takes exactly the picked
  face. If neither does (a curved face inside another's box), nothing is written and the log
  says what each would take: name the face in the CAD file, or write a selector by hand;
- for a box, rectangle or interval, its side (`xmin` ... `zmax`) under `sides`;
- for shapes combined by booleans, the side of the shape the face lies on (`plate.xmax`): see
  [Build the geometry from shapes](#build-the-geometry-from-shapes);
- the faces of a Gmsh mesh file are named in that file, and those of a FreeCAD document by its
  `SubShapeBinder` objects.

A dialog asks the boundary's name (`face_<n>` by default); `geometry.boundaries` and the
selector are written, with the file's comments kept, and the name goes into the field. A face
between two solids is an interface, not a boundary: it is not proposed as one.

**Naming several faces.** Select them with a rectangle, or in the list under the view (*Unnamed
faces*, with Ctrl or Shift), and press *Name faces...*. The dialog offers:

- **one boundary with all of them**, when one plane or box takes exactly those faces, or for the
  sides of a primitive. Otherwise it says which other faces would come along: a boundary of a CAD
  or STL file has a single selector;
- **a boundary for each**, numbered after the name you type (`side_1`, `side_2`...). Any name can
  be changed in the table, and a face left out.

The names go into the form's field of boundaries, if it has one. A single *Undo* takes everything
back.

**Interfaces.** The list under the view also has the *regions that touch, without an
interface*: selecting a pair outlines the faces they share (2D: edges); double-click, or
*Edit → Geometry → Name interfaces...* for all of them at once, offers names (`plate_insulation`) and
writes `interfaces: {<name>: {between: [plate, insulation]}}`. A flow through an interface
counts from the first region to the second. An interface is needed only for a condition or a
result there, such as a contact resistance: without one a field goes on through the shared
faces. Regions that do not share their faces (a gap, or solids that only lie against each other
in a mesh file) are not in the list.

### Name the sides and the interfaces

The form of the geometry has a table for each, so no YAML is needed.

- **Sides** (of an interval, rectangle, box, disk, annulus, cylinder or sphere): each row has a boundary and the
  side it takes, `ymin (bottom)`. The list of sides has those of that shape. *Add side* starts a row with the
  first free side, for a boundary that still has none or for a new one. A boundary on two sides has two rows.
- **Interfaces:** each row has a name and two regions. A flow counts from the first to the second;
  choosing in one place the region of the other makes them change places. *Add interface* needs two regions
  without one between them.

In the column of the names, choose a boundary of the list or type another name. A new name renames the
boundary, or the interface, everywhere in the model; if the boundary has other sides, only this one goes to the new
name. The ✕ of a row takes it out; what still names it in the physics is listed in *Problems*. Each change is one
*Undo*, and the comments of the file stay.

What a table cannot hold, such as a YAML anchor, is shown as a text, as it is in the file.

### Use a FreeCAD document

*Edit → Geometry → Import geometry file...* also takes a `.FCStd`. FreeCAD is not needed to read it.
[Use a FreeCAD document](use-a-freecad-document.md) says how to prepare one. Once it is read, a
dialog lists what it has:

- the **solids and groups**, for the regions. The solids are marked at first; the groups and the
  parts of another solid (a block that a hole was cut from) are not;
- the **named faces** (`SubShapeBinder`), for the boundaries.

Double-click a name to change it. The same name in two rows puts them together. A label that a run
would refuse is listed with the reason, and cannot be marked. For faces between two regions, name the
interface first (*Edit → Geometry → Name interfaces...*), then give its name to the faces. *Edit → Geometry →
Choose from FreeCAD document...* opens the dialog again, with what the model does not use yet.

The form of *Geometry* then has a field for each region, boundary and interface, whose *…* menu has
the labels of the document, and one for each **cell** with an alias that a model can set. Left empty,
a cell keeps the value of the file, shown in grey; a parameter (`$width`) can be written too. The
cells that cannot be set are in the *Log*, with the reason.

With a value in a cell, the 3D view waits for *Update preview* (F6), because FreeCAD may have to
recompute the part: it takes some seconds, and opens the document. Do it only with documents that
you trust. After saving the document again in FreeCAD, F6 reads it again.

### Build the geometry from shapes

The **tools above the view**, in the step *Geometry*, work on what is selected:

| Tool | What it does |
| --- | --- |
| *Create* | adds a shape that fits the model's `space`, with a starting size, and goes to its first size |
| *Draw* | draws the outline of a new shape with the mouse: [see below](#draw-an-outline-with-the-mouse) |
| *Join*, *Cut*, *Common* | combine two or more shapes or regions (union, difference, intersection); a new shape selected alone is combined with the only region of the model |
| *Move*, *Rotate*, *Mirror*, *Repeat* | turn that on for the shape selected and go to its first value in the form |

A tool that cannot be used is grey, and its tooltip says what is missing. A plate with a hole that
is moved and repeated: *Create → Box*, *Create → Cylinder*, *Move*, *Repeat*, *Cut*, typing each value where the
cursor is. In a geometry that is one primitive, the first tool used turns it into a shape, with its
region, boundaries and comments.

(draw-an-outline-with-the-mouse)=
**Drawing an outline with the mouse.** Press *Draw* and the view becomes a squared sheet, with the
geometry that there is under it. Click the corners one after the other, and the first one again to close:
the outline is a new shape, in one *Undo*. The mouse goes to the grid, to the corners that exist
and in line with them. The length and the place of the next point are beside it, as in `6 cm (6, 1)`,
with at most three decimals or so: the model keeps the exact value.

- **An exact size:** just type, the field over the sheet has the keyboard. `6` and Enter is a line of 6 the
  way the mouse points, in steps of 15 degrees; `6, 1` and Enter is the point x = 6, y = 1. `25 mm` and `2,5` are read too.
  Two values need a space between them (`2, 5`), since `2,5` is one number.
- **Backspace** (or *Back*) takes the last point back; **Esc** clears what is typed and then gives the
  drawing up; **Enter** with nothing typed closes the outline.
- The wheel looks closer, with a finer grid; the right button drags the sheet.
- A line that would cross another is red and is not accepted; the text over the sheet says why.
- In a `2d_axisymmetric` model the axis is drawn, and nothing goes to r < 0.
- In 3D *Draw* asks which solid: *Extrude* (the base, seen from above; its height comes next) or
  *Revolve* (half a section, turned about the axis).
- Without the mouse: the arrows move the point on the grid (Shift: five steps), Space puts it, and an
  arrow also gives the way of a length.

The sides are straight. To correct a corner or make a side an arc, use the table in the form of the shape.
To make a hole, draw it over the plate and press *Cut*.

**Moving and turning with the mouse.** The shape selected has handles in the view: an arrow for each
axis of the model and an orange arc. Drag one and an outline of the shape follows, with the value beside the
mouse; release the button and the value is written in `move` or `rotate`, in one *Undo*, and the
geometry is built again. The values go in round steps, finer when the view is closer, in the unit that the shape
has in the file. **Esc** gives the drag up. The row above the view has the same values, to type an exact one
(`12.5`, or `12.5 mm`). There a decimal comma is read too: `2,5` is `2.5`. Only `1,500` stays as typed,
because it could be two different numbers.

- A click without dragging still takes the face, and a drag anywhere else still turns the view.
- A shape that was not turned yet turns about its middle, which is written as `center`; one that
  was, about the centre and the axis that it has. To turn about another axis, change *Axis* in *Rotate*, in the form.
- The arrows follow the axes of the model, also for a shape turned or mirrored, since *Move* comes after both.
- A value that is a parameter (`$d`) is not changed: its handle is grey and says so. A disk or a
  sphere has no arc, as turning it changes nothing.
- In a repeated shape the handles are of the first copy; the others follow when the geometry is built.
- Without the mouse, use the row above the view or the form.

The model tree lists the **shapes**, **regions** and **boundaries** of the geometry
([ADR 0066](../adr/0066-geometry-builder.md)), with what each is made of. The tick of a shape shows or hides it
in the view, and changes nothing in the file. Ctrl or Shift and a click select several, in the order that the
tools use. All that the tools do is written in `geometry` in the model file, which stays the
only source: the same can be written by hand, as in
[Build a geometry from shapes](build-a-geometry-from-shapes.md).

- **Create** offers the shapes that fit the model's `space`, with a starting size to edit
  in the form (*Edit → Geometry → Add shape* does the same). Lengths take parameters (`$L`, `$(L/2)`); a size or a position is a line with
  commas: `4 cm, $w, 1 cm`. The first shape of a model is also its first region. The next ones
  are marked with a warning, *not used by any region*, until one uses them: the view shows them
  translucent, in orange, and the list under it as *Shapes in no region*. They have no faces to
  name, and a run leaves them out. A geometry that is
  one primitive turns into a shape with its region and sides; one that comes from a file, or has
  layers, is left as it is.
- **Shapes from an outline** (`polygon`, `profile`, `extrude`, `revolve`) have a table in their
  form, with a drawing under it. Each row is a corner and the side that leaves it to the next one;
  the last side goes back to the first corner. Write a point in *Arc through* (`5 cm, 1 cm`) and the
  side is an arc; write a *Side name* to use it instead of `side1`, `side2`... The drawing follows
  the typing, before anything is written in the model: it shows the area, or what is wrong, with the
  side at fault dashed in red. *Add corner* splits the side that leaves the chosen corner in two;
  *Remove* takes the corner out. The boundaries follow: a side that was split is two sides in its
  boundary, a new name is changed there too, and no boundary comes to mean another face. An arc or a
  name in a `polygon` makes it a `profile`. What the kinds are is in
  [Draw an outline of lines and arcs](build-a-geometry-from-shapes.md#draw-an-outline-of-lines-and-arcs).
- **Join, Cut, Common** (union, difference, intersection): select two or more shapes or regions
  (Ctrl or Shift). A new region asks for a name; the result of combining a region keeps its name,
  and *Rename* changes it. *Cut* takes the others from the *first one selected*. A region
  that takes part goes into the result, and the materials and physics that used it follow; the
  regions a difference takes away stay, so a plate minus a pin leaves both. The expression can be
  edited in the region's form (`{difference: [block, hole]}`).
- **Rotate, Mirror, Move, Repeat** are at the end of a shape's form, in the order they are applied,
  which is always this one. Tick one to turn it on, with a starting value to edit; untick it to take
  it out of the model. An angle has its unit box; an axis is `x`, `y`, `z` or a vector (`1, 1, 0`);
  *Mirror* replaces the shape by its image. *Repeat* makes copies *along a line* or *around an
  axis*, the count including the shape itself, and two *Directions* make a grid. There is no scaling:
  change the sizes. What each field means is in
  [Turn, mirror, move and repeat a shape](build-a-geometry-from-shapes.md#turn-mirror-move-and-repeat-a-shape).
- **Copies** are seen in the view and counted in the list (`cylinder ×4`). A click on one gives its own side,
  `hole[2].outer`; `hole.outer`, that side of every copy, is in the *…* menu of a boundary's sides,
  and is what a rectangle around all of them writes. A click on a copy of a boundary that has
  `hole.outer` takes that copy out and leaves the others by name. Changing the number of *Directions*
  changes the numbers of the copies (`hole[2]` becomes `hole[2,1]`): the names already written
  stay, and the check marks them.
- **Hiding a shape.** Untick a shape in the list and the view stops drawing the faces that are of
  that shape alone, so what is behind can be seen and picked. A face that also lies on a shape
  shown stays; in 2D the inside of a region goes when all the shapes around it are hidden. It is only of the view: the
  model, the file and the run do not change, and another model opens with everything shown.
- **Naming by click.** With the geometry, a shape or a region selected, a click on an outer face
  without a boundary asks for a name, or for the boundary to add it to. With a boundary selected,
  each click adds a face to it or takes it out, and *Select rectangle* adds several. What is
  written is the side of the shape (`hole.outer`), so the name stays when sizes change. A side
  brings all the faces that lie on it, and the message says how many. A face between two regions
  is an interface, not a boundary.
- **Rename** (F2) changes the name wherever the model uses it: expressions, sides, conditions,
  materials, probes, and the copies of a shape (`hole[2].outer`). It does not reach text that only mentions it, such as a description or an
  expression, nor a study in another file.
- **Remove** (Delete) takes a shape, and its copies, out of the regions and boundaries that use it; one that has
  nothing left goes too, and the log says so. A condition on a removed boundary stays, marked.

Each operation is one *Undo*. An error of the geometry (regions that overlap, a side with no
face left) shows at its shape, region or boundary, in the list, the tree and the form.

**OpenGL.** The 3D view (VTK) needs OpenGL 3.2 or later. Before it draws for the first
time, the GUI checks that in a separate process (`python -m omphys_gui.view3d.glprobe`), so
that a driver offering less (a remote desktop, a virtual machine, *Microsoft Basic Display
Adapter*, a very old driver) cannot end the GUI. If the check fails, the view stays off and
says why (the OpenGL version and renderer found), and the list of names still picks; the
*Log* names the OpenGL found either way. `python -m omphys_gui --check-graphics` runs the
same check from a terminal (exit code 0 when the view can draw). The environment variable
`OMPHYS_GUI_3D` overrides it: `off` keeps the view off, `on` draws without checking.

## The results

When a run ends well, the window passes to the **Results** step, which shows the first field at its last
instant, in the place of the geometry: the step alone decides what is in the middle. If you changed the model
meanwhile, or the cursor is now in a field of the form, the step stays, and the foot of the window says that the
results are ready; after an error, nothing moves. *Run → Open results...* (Ctrl+R) opens those of an earlier run: choose the
`manifest.json` in its results folder (`results/<model>` beside the model). A folder copied from
another machine opens too, and so does the folder of one point of a sweep; a
`sweep.json` opens the [sweep](#sweeps) as a whole. With no model open, a line over the results offers
*Open its model*: the file, or, if it is not there any more, the copy that the run keeps, without its comments
and parameters.

Before the first run there is only a message, with *Run model* (the same as F5) and *Open results...*. If
the model cannot run yet, the button is off and the reason is under it. While the model runs, the message says
how far it is; if the run fails, it says so, and the *Log* has the reason.

(guide-results-page)=
**The page.** The picture has most of it. Over it stay the field, its unit and the step, and the tabs of the
picture, the line plot, the probes and the quantities. The other controls are in groups, under the buttons of one
bar: *Section*, *Deformed*, *Arrows and lines*, *Read values* and *Animation*. Click one to open it, and again to fold it; opening
one folds the other.

- **Only what makes sense is there:** no *Deformed* without a displacement, no *Animation* with a single step.
- **A ✓ on a folded group** says that something in it is in use, and its tooltip says what.
- **The group left open** is open again the next time, on this computer.
- **With the keyboard:** Tab goes to the buttons and Space opens; the next Tab after them is in the group.

| Control | What it does |
| --- | --- |
| *Field* | the fields each physics wrote, derived ones included (a stress, a current density) |
| magnitude, x, y, z | the component of a vector to colour by. The colour bar says the name of the field alone for its magnitude (*displacement*; for a velocity, *speed*), and the component after it (*displacement x*) |
| the unit | the one the values are shown in: any unit of its quantity, or *Automatic*. See [Units](#units-of-the-results) |
| the colours | exactly those of the scale beside the picture: no light shades them. The edges, in a line, show the shape |
| *Step* | the instant of a transient step, or the mode of an eigenvalue step, with its frequency |
| *Section* | *Whole* cuts nothing, *Clip* keeps the part below a plane, *Slice* only what lies in it; the plane's normal is x, y or z and the slider moves it through the geometry (its position is written beside it). In a 2D axisymmetric model there are two more: *Section and its mirror image*, and *Whole body, cut open*, the section turned about its axis with a quarter left out |
| *Deformed* | *Deformed, scale* moves the geometry by the displacement times the scale, whatever the field shown: a temperature or a stress is drawn on the deformed body when a displacement of the same step was written. *Auto* chooses a round scale that makes it visible; 1 is the true size. The gray lines are the original geometry |
| *Arrows and lines*: *Arrows* | a vector field's arrows, at 400 points at most |
| *Streamlines* | lines that follow the direction of a vector field (a velocity, a heat flux) from side to side, spread evenly. In a solid they are seen inside it, coloured by the field; with *Slice* they are those that cross the plane, and with *Clip* the part below it. How close they are says nothing of how strong the field is: the colour does. A line ends within a fraction of a cell of the side, and a closed one after three diagonals of the geometry |
| *Equal values*, and how many | where the field has each of that many values, evenly spread over the colours: lines in a flat geometry or in a slice, surfaces in a solid. The line under the view says how far apart they are. A closed surface hides those inside it: *Clip* shows them |
| *Read values*: *Largest and smallest* | marks where the field is largest and smallest at that instant, in what the section leaves. See [Read a value](#read-a-value) |
| *Point* | the place whose value is read: click the picture, or type it (`12 mm, 5 mm`) and press Enter |

*Streamlines* and *Equal values* are found in the values at the mesh vertices. A field with one value for each cell is first averaged at the
vertices. In a large mesh they take some seconds, and the window can be used meanwhile. They are not
drawn in a 1D model nor while a mode swings.

The colours span the whole field at that step, also when it is cut. The line under the view says in words how high and
how low the field is and where, and never whether that is safe or right. With *Clip* or *Slice* it speaks of the part
shown, and says so when the colour bar has other numbers. A value that many places have is told as such, and not by one
of them.

The place has the name of the boundary that holds it or, away from the named boundaries, of the region, when the
geometry has two or more. Where two boundaries meet, both names are given with the coordinates; where two regions meet, only
the coordinates. Results of Omphys 1.6 and before do not have the names: there, only the sides of an interval, a rectangle or
a box are told.

In a transient run a second line gives the highest and the lowest value over all the steps saved, and when. Up to about
20 MB of files are read for that by themselves, in the background; for more, the line says that only this step was
read, and *Same colours at all steps* reads them all.

The tip of the line has the rest: the model, the step and the range in the run's manifest, which holds for the last
instant and, for a vector, over all its components. The two are equal for elements of degree 1. The files hold the
values at the mesh vertices, so a field of degree 2 may have a slightly larger range in the manifest, reached between
them. A mode shape has no unit: the line says where it is largest, and gives no value.

The **colour bar** has round numbers over it, each with a mark at its place, and the least and the largest
value beside its ends, as they are.

(read-a-value)=
**Read a value.** Click the picture: the value is written there, and under the picture with its place. A drag still
turns the view. The place stays while you change the step, the field, the component or the unit; empty *Point* to take
it away. Typing the place needs no picture and no mouse, and reaches the inside of a solid.

- **The value is interpolated in the element**, between the values that the files hold at the mesh vertices; it is
  not read from the colour. For a field solved with degree 2 or more that is not the whole solution between
  the vertices, and the text says so: a [probe](../reference/model-results.md#probes) of the model is more exact. The same holds
  for the von Mises stress: near a place where it is zero, in a coarse mesh, the two may be far apart.
- **The place is that of the geometry as built**, also on the deformed shape. On a clip or a slice it is that of the cut;
  with *Streamlines* or *Equal values* in a solid, that of the line or surface under the mouse.
- **A field that jumps** between elements (a flux, a stress kept cell by cell) has the value of the element that was
  clicked, which is outlined. On the border of two, the text says which side it is and what the other has.
- **A vector** has its magnitude or the component chosen, and all its components.
- **A mode shape** has no unit, and nothing is read while it swings.
- In a 2D axisymmetric model x is the radius r, and y is z. The whole body is the same result, turned: a click on it
  reads the place of the section that it comes from, and the marks are on the section.

*Largest and smallest* looks at the mesh vertices, and says when other places have the same value. For a stress, a flux or another
field that comes from the slopes of the solution, it warns when a corner is there: at an inner corner, or
where a support ends at a corner, the value may keep growing as the mesh is refined. Compare two meshes
before you use it.

Saved views, videos and reports do not keep these marks.

(units-of-the-results)=
**Units.** Results are shown in everyday units, always written beside the values: a temperature in °C, a
displacement, a stress or a flow in the unit that suits the largest value of the run (0.16 mm, not 0.00016 m).
The box beside the field changes it, and the picture, the line under it, the plots, the tables, their CSV files, the
videos and the report follow. In a CSV file °C is written `degC` and µm is `um`, as in a model file. The unit chosen
is kept on this computer, for the quantity of that name in every model, until *Automatic* is chosen; a saved view does
not keep it.

- The files of the run stay in SI units, and so does what `omphys report` writes.
- Only what is known to be a temperature is shown in °C. A field in K that may be a difference, such as one with another
  name or the unknown of an equation of your own, stays in K.
- *Quantities* has a box for the quantity and one for its unit; the *Sweep* page has one for the result and one for
  the parameter, and a screening study one for the effects, which are differences: 5 K are 9 °F.
- The files that the engine writes (`sweep.csv`, `uq.csv`) stay in SI units; *Export CSV...* writes what the window shows.

**Pages.** Beside the *Picture* there are three more pages, which need no OpenGL:

| Page | What it shows |
| --- | --- |
| *Line plot* | the field, component and step chosen above, along a segment: an axis through the middle of the geometry, a line probe of the model, or any two points (`0, 50 mm, 0`; m when no unit is given). It is interpolated between the values at the mesh vertices, so it is not exact between them, least of all for a field of degree 2; points outside the geometry leave a gap |
| *Probes* | the model's `probes`, from the CSV files the solver wrote: its own values, whatever the degree. Point probes are drawn over time, one curve each; a line probe along its length, at the instant chosen |
| *Quantities* | the tables of the run's `manifest.json`: flows, reactions and other boundary quantities, region quantities, modes, with what the physics reports of each one, such as the quality factor of a cavity (*not available* where a mode does not have it; double-click a mode to see its shape), the effective mass of each natural mode with its cumulative share of the total mass (*not available*, with the reason, where the run could not give it) and the range of each probe. A cell shows six digits, its tooltip all of them. With the window in Portuguese the names of the modules are told in words, the tooltip has the name of the file, and the exported CSV keeps the names of the file |

The mouse over a plot reads its values; *Table* lists them instead; *Export CSV...* writes that
table with every digit and the units in its header. A single instant is shown as a table.

(guide-saved-views)=
**Saved views.** *Save view...*, at the right above the picture (Ctrl+D), keeps what is shown with a name:
the field, the instant, the cut, the speed and colours of the animation and the point of view, or the
line plot, the probes or the table. A view opens still, at its instant: press *Play* to see it move.
The views are listed at the left, under *Saved views*. Choose one to draw it. After each run the
one chosen, or the first, is drawn again with the new results.

- Change anything, and the panel at the right says that it is no longer the saved view: *Update
  the view* keeps the change, *Back to the saved view* drops it. *Duplicate* makes another to change.
- Rename, remove and move a view as any other item of the tree (F2, Delete, Alt+Up, Alt+Down); Ctrl+Z undoes it.
- A view of the last instant stays at the last instant, also when the next run is longer. If
  the run has no result at the time of a view, the closest is shown and the time is said.
- If the results no longer have the field, the probe or the table, the view says so and stays in the list.

The views are part of the model file ([`views`](../reference/model-results.md#views)): save the model to
keep them. Omphys 1.5.0 and older do not open a model that has them.

(guide-mesh-check)=
**Check the mesh.** *Check mesh...*, beside *Report...* (or *Run → Check the mesh...*), runs the model of these results
again on a finer mesh and says how much each number changed. First it says about how many cells, how long
and how much memory that takes; *Start* begins, and *Cancel* stops it at any moment and leaves nothing behind. Your
model file and its results are not touched.

The answer is one sentence and a table with the largest and smallest value of each field, the probes, the flows and
forces, the region quantities and the frequencies of the modes, in the units of the results and with the largest
change first:

| It says | It means |
| --- | --- |
| *The numbers hardly changed* (1 % at most) | the mesh is probably not the main source of error |
| *The numbers changed by up to...* (5 % at most) | if that is too much for you, use a finer mesh |
| *The numbers still depend on the mesh* | do not rely on them yet |
| *Only the extreme values depend on the mesh* | the rest hardly changed; see *grew with the finer mesh*, below |
| *This check says nothing* | the second mesh came out almost the same, so there is nothing to compare |

**It never says that a result is right.** Two meshes that agree say nothing of the materials, the loads or the supports.
With elements of degree 1, both can also be far from the solution in the same way: in one of the examples, a circuit
board one cell thick in places, most numbers changed by less than 0.1 % and are still some percent away. Degree 2 shows it.

- **The second mesh** is one level finer. Sizes given by hand are divided by 2, or by 1.6 in 3D, where half the size
  would be eight times the cells. From *Very fine* there is no finer level: the check compares with *Fine*, one below.
- **A value that grew with the finer mesh** may never settle: at a sharp inner corner, or where a load or a support ends, the
  exact stress has no limit. *Check again, finer* compares the second mesh with a finer one still, and says when the value
  grew as much again. Round the corner in the geometry, or put a probe a little away from it.
- **The percentages** are of the value itself, with three exceptions. A temperature is compared with the range of temperatures
  in the model, since 1 °C is little of 300 K and much of a rise of 10 °C. Each end of a field is compared with the one farther from
  zero. A value under 1 % of the largest of its kind counts as *almost zero*, and is compared with that largest.
- **In a transient**, each point probe is compared at the instant when it changed most. The time step is the same in both
  runs, so it is not checked: run the model with half the step too.
- **A mesh that comes ready from a file** cannot be made finer here. Make a finer one in the program that made it, run
  the model with it and compare.
- **The second results** stay in `results/<model>_finer_mesh` (`_2`, `_3` when you check again, finer), and the button at the foot opens them. The next check of the same
  results replaces them. While the mesh is made there is a copy of the model beside yours, `omphys-mesh-check-....yaml`; it is
  removed as soon as it is read. If the program is killed before that, the next check removes it, unless you changed it.

(guide-compare-runs)=
**Compare with the run before.** Change a value and run again: a line over the results says what changed, and
*See side by side* puts the previous run beside the one of now. *See only the latest*, or Esc, goes back.

- **One scale for both.** The colours go from the lowest to the highest value of the two, and a larger part is
  drawn larger. Turning one turns the other. The field, the unit, the step and the section hold for both. A
  long part has one picture over the other.
- **Under the pictures** is how much the highest and the lowest value changed; the tooltip says where they are.
  A temperature has no percentage.
- **The same time** is shown, not the same step number. If the previous run has no such time, the nearest is
  shown, and both times are in the titles.
- **Different meshes** also change the numbers a little: the text says when they differ.
- **Not in both:** exporting, reports, saved views, reading values and the animation are of one run, and come
  back when you leave. Mode shapes are not compared, nor is a 2D run with a 3D one.
- **Only one run is kept**, in `results/<model>_previous`. Running the same calculation again, or changing only
  probes, outputs or views, does not replace it. Without room on the disk it is not kept, and the line says so.
- **A run that fails or is stopped** leaves the results as they were, and the line says that they are from
  before the last change. The exception is a run that had no room for a folder of its own: it writes over the
  results.

(guide-report)=
**Make a report.** *Report...*, at the right above the picture, asks where to save and writes one
HTML file, then opens it in the browser. It has:

- what was modelled: the geometry with its named regions and boundaries, the materials with the
  sources of their values, the physics and conditions in words, the study and the mesh;
- the saved views, in the order of the list, each with its name;
- the range of each field, the tables of quantities, and the checks: quality of the mesh, and
  fields that went outside the range where a material is known;
- the version of Omphys, the date of the run and the fingerprint of the model.

The pictures are inside the file, so it can be sent by mail. For a PDF, print it from the
browser (Ctrl+P) and choose *Save as PDF*; the page is made for A4.

- **Without saved views**, the report has what is on the screen and one picture of each main field,
  six at most. To choose, save views first.
- **A view that these results cannot show** keeps its place, with a sentence that says why.
- **The report is of the model as it was run.** If the model was changed since, the report says so at the
  top and describes the one that was run. Results of Omphys 1.5.0 and older did not keep the
  model: if it has changed, the report says that it cannot describe it.
- **The language** is that of the window. Numbers have a decimal point in every language.
- **Your name, your folders and your computer are not in it.** Files are named without their
  folder, and a solver note that may still name one is left out and counted. What you wrote yourself, such as the description of the model and the names of
  the views, is there as you wrote it: read the report before you send it.

It is made by another process, in about half a minute for a small model; a bar shows how far
it is and *Cancel* stops it, leaving nothing.

**Animation.** The group is there when the field has more than one step, or is a mode shape. The slider goes through the steps, and *Play* shows them one after another and
starts again at the end. First it reads every step once to find the range of the field over all
of them, which the colours (and the vertical axis of a line plot) then keep, so a colour means
the same at every step: *Same colours at all steps* does this without playing. The manifest
cannot give that range, it has the last instant only. A large model plays slower than the speed
asked for, since each step must be read and drawn; steps are kept in memory up to 512 MB. For a
mode of vibration or buckling, *Play* swings the shape to both sides instead; its colours stay
those of the largest displacement, and neither its size nor its speed is the real one.

**Save a picture or a video.** *Export...*, over the picture, writes what is shown
to a file: a picture of it or, for a field with an animation, that animation. Component, section,
deformation, arrows, streamlines, equal values and point of view are those on the screen. The look and the format are those of the last
one that you saved:

| Setting | What it does |
| --- | --- |
| *Look* | *Plain* is what the window shows, on white, for a paper. *Presentation* is for slides and videos (below) |
| *Format* | *PNG, the picture shown* is one picture. *GIF* plays anywhere but has 256 colours: smooth fields show bands. *MP4* keeps the colours and is smaller, and needs `ffmpeg` (below). *PNG, a folder* has a numbered picture for each step, exact, for a paper or another program |
| *Steps*, *One in each* | the first and the last step, and one in each 2, 3... of them |
| *Pictures per second* | the speed, up to 30 |
| *Speed* | for a mode shape: *Slow motion* makes the same oscillation last two or four times longer, with as many more pictures, so it stays smooth |
| *Turn slowly around the body* | for a solid, in the presentation look: the camera goes 15 degrees to each side of the point of view and ends where it started, while the light and the floor stand still. It is how a steady result makes a video; with an animation or a mode shape, both move |
| *Duration* | how long the camera takes around a steady result; for a mode shape in an MP4, it swings again until about this time, a whole number of times, so that the video can start again without a jump |
| *Size* | horizontal (1920 × 1080), square (1080 × 1080), vertical (1080 × 1920), the usual one (1280 × 720), or your own (even numbers for an MP4). A picture has twice as many pixels each way |
| *Texts* | *Large* doubles the label and the colour bar, to be read on a phone (*Vertical* chooses it); *None* leaves both out |
| *File* | where it goes; the results folder is proposed |

The time is written in the unit that suits the whole step: *12 min*, *1 h 05 min*, *t = 0.5 s*. In a
step of minutes or more it is said to the nearest second at best. Over
the colour bar of a saved picture stand round numbers, each with a mark at its place; the least and
the largest value, where the colours end, are written beside its two ends as they are, not rounded
to the next round number.

**The presentation look** has a dark ground, and a solid stands in a pool of light with its shadow
under it. If you have not turned the view, it is seen from where it best fills the shape of the
picture; if you have, the direction is yours and the body still fills the picture; and if part of
it was out of the window, the view is kept as it is. The colours are others than in the window, and
the colour bar in the picture is theirs: dark violet to pale yellow for a temperature, blue to
orange for the rest. A displacement near zero shows bare metal, and so does that end of the bar.

A shade changes a colour, and here the colour is the value. So the shade only darkens, to 78 % at
most, without bright spots, and the bar shows each colour in the light (its upper edge) and in the
darkest shade (its lower edge). A value read in the darkest shade against the upper edge alone would
be wrong by up to 9 % of the range, 4 % or less on average. On the metal the reflections say
nothing: under a quarter of the range, read it as "small". A 2D result and a slice have no
shade, so their colours are exactly those of the bar. For a number, use *Read values* in the
window.

Of a 2D axisymmetric model that is shown as a section, this look draws the whole body, turned about
its axis with a quarter left out: a solid, with its shade. For the exact colours choose *Section and
its mirror image* before.

The same picture can be made again by a script, with the Python that the GUI runs in:

```python
from omphys_gui.model.video import VideoJob, export_video

job = VideoJob(
    results="results",  # the folder with manifest.json
    field="steady_heat",  # the name of the .pvd file
    target="plate.png",
    format="picture",
    frames=(0,),  # the first step or mode
    width=3840,
    height=2160,
    look="presentation",
)
print(export_video(job))
```

`section=("turn", 0, 0.5)` draws the whole body of an axisymmetric section and `("mirror", 0, 0.5)` its
mirror image; `swing_pictures=60` gives an oscillation 60 pictures; `text=2.0` doubles the letters;
`label=False` and `bar=False` leave out the label and the colour bar, one or both. `arc=30.0` turns the
camera around a solid by that many degrees, in `arc_pictures=240` pictures where nothing else moves, and
`arc_back=False` goes one way only. `head=0.33` leaves the upper third of the picture free for a text.

Each step is one picture, with its time written in the corner: steps of different lengths take
the same time in the video. The colours keep the range over **all** the steps, also those left
out, so a colour means the same in every picture. For a mode of vibration or buckling the file
holds one oscillation of the mode shown, 24 pictures (48 or 96 in slow motion), or as many as fit
the *Duration* asked. A step whose file cannot be read is left out, and the message at the end names
it.

The pictures are drawn by another process, so the window can be used meanwhile; a bar shows how
far it is and *Cancel* stops it. The file appears only when it is complete: a cancelled or
failed video leaves nothing, and a file it would replace stays as it was.

Omphys does not install `ffmpeg`, a separate program most of whose builds have the GPL licence.
Install it from <https://ffmpeg.org/download.html> or with the system's package manager and
start the GUI again; if it is not on the `PATH`, set the environment variable `OMPHYS_FFMPEG`
to its file. A GIF is built in memory, about a byte for each pixel of each picture: hundreds of
large pictures are better as an MP4.

**The files it reads.** The view reads the VTK files (`.pvd`), not XDMF, the engine's default:
the VTK library installed with the GUI has no reader for the XDMF files Omphys writes. So,
before a run, the GUI adds `vtk` to the model's `output.formats`, keeps the formats already
there, saves the model and says so in the log. The box *Write VTK files for the results view*, in
*Edit → Preferences...*, turns this off; the model is then left as it is. An empty list (`formats: []`, no field files)
is always left alone, and so is a model with a `sweep:` block: write `output: {formats: [vtk]}`
in it to look at its points.

**Without OpenGL** the picture is missing, but the plots, the tables, the steps and the values
under the view still work. A report is written with a sentence in place of each picture of a field.

## Sweeps

*Sweep* in the tree edits the model's `sweep:` block ([Run a parametric
sweep](run-a-parameter-sweep.md)); it is there also when the model has none.

- **Parameters:** *Add* lists the parameters the model declares and does not sweep yet;
  *New parameter...* declares one (`k = 14.9 W/(m*K)`), to be used in the model as `$k`. The
  arrows change the order: the last parameter varies fastest. Without any parameter left the
  `sweep:` block goes.
- **Values:** of the chosen parameter, as a list, or as a range by the number of values (equal
  steps or equal ratios) or by the step. Each is written with its unit, and may be `$L` or
  `$(L/10)`. Changing between a list and a range keeps the values where it can. A range becomes
  the list of all its values only while the model is valid; otherwise only its two ends stay.
- The size of the sweep shows below while the model is valid; a wrong value is marked at its
  parameter. Only the lines you edit change in the file: comments and order stay, and a
  comment at the end of a line moves with its parameter.

F5 runs the whole sweep, several points at once: by default a fourth of the machine's logical
processors (2 of 8), at most half of them, which is about its cores. *Run → Engine settings...*
→ *Sweep points at once* changes it (`omphys sweep --jobs`); choose 1 for large models, since
each point takes its own memory. When MPI processes are set and the points are left on
*automatic*, the points are solved with MPI, one after another. The window passes to the step *Results*, where the *Sweep* tab lists its points from the start (waiting, running, done,
skipped because solved before, failed), and a solved point opens while the others run. With
several points at once, a point shows only when it ends. At the end:

- **the table** has the columns of the engine's `sweep.csv`, in the units that the page shows (points
  count from 0, as in their folders and in the status bar). A failed point stays, with its message in the last
  column; click on it to read it below the table. *Export CSV...* writes the table.
- **the plot** shows one result against one parameter, with a curve for each value of another.
  With more parameters, choose the value kept for each. Where a point failed the curve has a
  gap. *Table* and *Export CSV...* give the values drawn.
- **a double click** on a row or on a point of the plot (or *Open point*) opens that point's own
  results in the *Results* tab beside it. Without a sweep or a study there are no tabs here.

A sweep never adds `vtk` to the model by itself, as every point would write its fields. Without
them a point shows its tables and probe plots; to see the fields, write
`output: {formats: [xdmf, vtk]}` in the model and run the sweep again.

## Sensitivity studies

A [sensitivity study](run-a-sensitivity-study.md) solves the model for random values of its
uncertain parameters and says how much each one matters. *Run → New sensitivity study* writes a
file beside the model (`uq.yaml`) and opens the *Sensitivity* tab, in the step *Results*; *Open sensitivity study...*
opens one of the same model. The model file does not change.

- **Study:** the method, the number of samples (the arrows go through the powers of 2 that Sobol
  needs), the seed, the results analysed and the uncertain parameters. *Add* lists those the
  model declares, each starting 10 % to either side of its value: that is only a start, write the
  range you know. The values have units, and may be `$k` or `$(0.1*k)`. Changing the distribution
  keeps about the same range. Comments and entries the form does not show (`confidence`,
  `resamples`) stay in the file.
- **Runs:** the number of runs shows above the form and on the *Run study* button before
  anything starts. Problems show there too, in place of the number, and beside the parameter's
  name. The button saves the study and the model; as many samples are solved at once as points
  of a sweep. An interrupted study goes on where it stopped when it is run again.
- **Samples:** the points of a sweep, with their states, table and plot (without lines, since the
  samples are random).
- **Indices:** for each result, bars for each parameter, the most important first: `S1` and `ST`
  for Sobol, `mu*` and `sigma` for Morris, with the confidence intervals the engine gives. *Table*
  lists all the indices, those of pairs included, and *Export CSV...* writes them; `uq.csv` in the
  results folder has those of every result. *Run → Open results...* opens a `uq.json`.

The engine needs SALib. Without it the study ends at once and the *Indices* page shows the engine's
message, with the command that installs it: run that where the engine is (in WSL, for the engine
in WSL).

## The engine

*Run → Engine settings...* (the same as *Edit → Preferences...*, *Engine*) says how to reach the engine: the engine file an installer
wrote (`%APPDATA%\Omphys\engine.json` on Windows, see
[Use Omphys on Windows](use-on-windows.md)), or by hand the mode (`native`, `wsl`, `docker`),
the `omphys` command, the WSL distribution and micromamba environment, or the Docker image;
and the number of MPI processes (`mpirun -n N`). *Check engine* runs `omphys --version` in
the engine and warns when its version differs from the GUI's (the forms and the live
validation follow the GUI's own modules). The settings are kept between sessions. The
results are written by the engine next to the model, as `omphys run` does.

## The forms

The schema is read from the installed modules when the GUI starts (a few seconds, in the
background; the log says *Forms ready.*). Until then the node's YAML is shown.

| Field | Widget |
| --- | --- |
| a value with a unit | the number and a unit box; changing the unit converts the number (25 °C → 298.15 K) |
| a value that may vary in space, time or a field | also *expression* (`20[degC] + 5[K/min]*t`) or *table* ([below](#a-table-of-values)) |
| an axis or a normal of a shape | a list of the axes, where a vector can be typed (`1, 1, 0`) |
| a transformation of a shape | a group with a box to turn it on and off |
| names of regions, boundaries, interfaces, physics | typed with commas, or ticked in the *…* menu from those the geometry declares (for a FreeCAD document, from its labels), or [all of them, or those left](#the-geometry-and-the-3d-view) |
| the sides of a simple shape (`sides`), the interfaces | a table with lists: see [Name the sides and the interfaces](#name-the-sides-and-the-interfaces) |
| a choice (`options`, degree, scheme) | a list; *default (x)* leaves the key out |
| coordinates, instants | typed with commas: `10 mm, 0 mm, $h` |
| `type` of a condition, source or study step | changing it changes the form; keys the new type does not know go away, the others (`boundaries`) stay |
| a PDE's `equation`, tables, point lists, anything else | a YAML block, read when it loses focus or with *Apply* |

Settings that most models leave alone (*Discretization*, *Damping*, the solver of a step) are under
**Advanced**, at the end of the form. A material's form lists the properties that a physics or a
coupling of the model reads and those it already has; **Show all** has the others. Either opens by
itself where something in it is filled in or has a problem and, closed, names what is filled in.
Edits are written into the YAML at once, with the file's comments
kept; the YAML tab shows them.

A text that cannot be read, whatever it has, stays in the YAML tab as it is: *Problems* says what
is wrong, with the line and the column, and the forms come back when it is corrected. The forms
cannot keep a comment written after a key whose value is on the next line (`name: # note`, then the
value, then an empty line): move it to the line above the key. The file itself is valid.

### A table of values

Choose *table* in the box before the value: for a property of a material, against a field that the model solves, such
as the temperature; for a value of the physics, against what it may vary in. Each column has one unit, in the box
over it, and another unit converts its numbers.

- **Type** the points in the rows; the empty row at the end adds one, and a row with both cells empty goes away.
- ***Paste*** (or Ctrl+V in the table) takes two columns copied from a spreadsheet, in the place of the rows that are
  there.
- ***Read file...*** takes two columns of a CSV or text file, separated by commas, semicolons, tabs or spaces.

A line of names over the numbers may say the units in brackets, `T (°C)` and `k (W/(m*K))`, or a second line may have
them alone; the boxes then follow it. Where nothing says them, the numbers are taken in the units of the boxes, and a
line under the table says so: choose others and paste again if they are not those. Decimals have a comma or a point,
the same in all the numbers.

What cannot be read for certain is not taken, and the message says in which line: a text, a missing value, a unit of
another quantity, points that do not increase, more than two columns, thousands that are separated, or `1,500` where
nothing tells 1.5 from 1500. The rows that were there stay. A table that is not whole yet is not written in the model.

The form keeps the `interpolation`, the `extrapolation` and the `reference` of the file; to change them, choose *YAML*.
A table with different units in one column is shown there too.

## Install and start

The GUI is a Python package (Python 3.12 or later) with the modules whose forms it shows; it
imports Omphys and its modules but never the FEM engine: runs go to the engine as a separate
process, through [`omphys-runner`](run-the-engine-from-python.md).

**On Windows, with the installer:** [install the interface](use-on-windows.md#install-omphys), open it, and press
*Install the engine* in the bar at the top. The rest of this section is for the other ways: install the engine
first ([Windows: WSL](use-on-windows.md), [Linux](install-on-linux.md), or Docker), then the
GUI on the desktop, with pip in a virtual environment:

```console
$ python -m venv omphys-gui-env
$ omphys-gui-env\Scripts\activate          # Linux and macOS: source omphys-gui-env/bin/activate
$ pip install omphys-gui omphys-heat omphys-electric omphys-solid omphys-species omphys-pde omphys-multiphysics omphys-bio
$ omphys-gui
```

or with [uv](https://docs.astral.sh/uv/), as a tool of its own:

```console
$ uv tool install omphys-gui --with omphys-heat --with omphys-bio   # and the other modules
$ omphys-gui model.yaml
```

The GUI's modules should be the engine's version: *Check engine* warns when they differ.
On Windows `omphys-gui` opens no console; `python -m omphys_gui [model.yaml]` does the same
with one (useful to see errors), and `python -m omphys_gui --version` prints the version.

**Point it at the engine.** *Run → Engine settings...*:

- **Windows, engine in WSL** (the [installer](use-on-windows.md) made the
  distribution `Omphys-<version>`): the installer wrote `%APPDATA%\Omphys\engine.json`, and the GUI reads it;
  nothing to type. Without the installer, choose the mode `wsl` and give the distribution
  (`Ubuntu-24.04`, say) and, if Omphys is in a micromamba environment there, its name.
- **Linux, native engine:** the [Linux installer](install-on-linux.md) writes the engine file
  too; or mode `native` and the `omphys` command (its full path if it is not on `PATH`).
- **Docker:** mode `docker` and the image (`ghcr.io/janioanselmo/omphys:<version>`).

Then *Check engine*: it runs `omphys --version` there and says the engine's version.

From the repository, with the development environment: `uv sync`, then
`uv run omphys-gui examples/bio/muscle_slab/model.yaml`.

### After a crash

While a model has changes not saved, Omphys keeps a copy of it, written some seconds after you stop
changing it. If Omphys or the computer stops, the next start says over the window which model it was
and when it last changed:

- ***Recover*** opens it as it was, changed and not saved. Your file stays as it is until you save.
  If the file changed or went away since then, the line says so.
- ***Discard*** removes the copy when Omphys closes; until then there is *Undo*.
- **No answer:** it is offered again at the next start, for 30 days.

A sensitivity study has a copy and a line of its own; *Recover* opens its model too, if it is not open.

The copies are in `%LOCALAPPDATA%\Omphys\unsaved`, and those of studies in `unsaved-studies` beside it
(`~/.local/share/Omphys` on Linux). They stay on the computer, go into no report, and are removed when you
save or close the model.

## New versions

The second time it opens, Omphys asks, in a bar under the actions, whether to check for new versions.
Until you say yes, nothing is sent. If you close it without an answer, it asks once more the next time, and then never
again, without checking; *Edit → Preferences...* turns the checks on and off at any time.

- **When:** at most once a day, after the window opened, without holding it. If there is no network or
  the answer is not right, nothing appears.
- **What is sent:** a request to GitHub for the list of files of the latest release, with the
  name `Omphys`: nothing about the version you have, you or your models. GitHub sees your network address,
  as in any visit.
- **What is trusted:** a list signed with the key of the project
  ([ADR 0074](../adr/0074-updates-of-the-installed-program.md)). Without a valid signature it is refused.
- **What appears:** a bar with the new version and how to update what you have: the button *Update* on Windows
  ([below](#update-with-the-button)), the installer to download, or the command of pip, uv, pipx, conda or Docker to
  copy. It says so when earlier versions gave wrong
  results that this one does not. *Later* closes it until the next check; *Skip this version* does not show that version
  again. Nothing is installed until you ask.

*Help → Check for updates* checks at once, whatever you chose before, and says what failed if there is
no answer.

**On all the computers of a laboratory:** the environment variable `OMPHYS_NO_UPDATE_CHECK=1` turns
everything off: no question, no check, and the menu says why. An Omphys that runs from a checkout of the
repository never checks.

### Update with the button

On Windows, in an Omphys that its installer made, *Update* does everything: it downloads the new version, installs it beside
this one, tries it, opens it, and then removes this one.

- **Meanwhile** you can go on working. The bar shows the step, and *Cancel* gives up: an installer that began ends first,
  and is then removed.
- **Before the new version opens,** it waits for a run to end, and *Save and open* asks about changes that are not saved.
  The new window opens with the same model, and this one closes only when the new one works. Until then nothing can
  be changed here.
- **If something fails,** the bar says what, and this version goes on as it was. The Log (*View → Log*) has the details.
- **If you close Omphys, or the power goes,** the next start finishes the update or undoes it.
- **Files of yours** in the folder of the old version, or in the old engine, are first copied to
  `Documents\Omphys\from-<version>`; the bar says so. Something still in use is not removed: Omphys tries again
  the next two times it opens, then says so once and leaves it to *Help → Remove older versions...*.
- **Room on the disk:** both versions are there for some minutes. If there is not enough, nothing begins, and the bar says how
  much to free.

The bar shows the installer to download, and not the button, if the engine in use is not the one that `Install-Omphys.ps1`
made, if you chose the engine by hand in *Run → Engine settings*, or if Omphys was installed for all the users of the computer.

## Install the engine

Where the Windows installer made this Omphys and there is no engine, a bar at the top offers it: *Install the engine* does it all,
and says each step ([what it needs, and what to do if it stops](use-on-windows.md#install-omphys)). Without an engine you can build and
check a model, and see its geometry and mesh; *Run* shows the bar again. It does not appear if you chose an engine by hand in *Run →
Engine settings*.

## Known limitations

What the preview does not do yet (ADR 0036, milestones M2 and M3):

- **Building the model:** a role of a coupling that takes several physics is edited as a small YAML
  block in its form. The names of the flows that a physics reports for its boundaries are typed,
  not chosen. A type of co-simulation of another author has what it writes as a YAML block and, if it
  does not declare its keys, those too; the menu offers the ones that *Problems* asks for.
- **Results:** a point read after the run is not kept with the model nor drawn over time (put it in the
  model's `probes`), no plot of a region quantity over time (its table,
  `*_regions.csv`, is in the results folder), and a video holds the picture only, not the plots.
  XDMF files open in [ParaView](https://www.paraview.org) (reader *XDMF3*). Large
  results take a while to appear: the files are text (some 15 s for 400 000 cells).
- **Sweeps:** the number of points at once follows this machine's processors, not the memory a
  point needs nor what else is running.
- **Picking:** one name for several faces of a CAD or STL file needs a plane or a box that takes
  only them; otherwise each gets its own.
- **FreeCAD documents:** a click on a face without a name proposes no selector: name it in the
  document, or write a plane or a box in the YAML tab. A label with a comma is edited as YAML.
- **Building from shapes:** no fillets yet (a later stage of ADR 0066); while a shape waits for a
  region, the view keeps the geometry before it.
- **Sensitivity studies:** *Undo* is for the model, not for the study's form.
- **Small screens:** at 1366 × 768 the forms fit without scrolling sideways, up to 125 %
  scaling; at 150 % the widest ones (a list of materials) still scroll, and the *Results* and
  *Sweep* tabs scroll down with the window. The panels can be closed (*View*) or made narrower.
- **Language:** the interface follows the language of the system, English, Spanish or Portuguese; *Edit → Preferences...* chooses
  one, from the next start, and also light or dark colours. In Spanish and Portuguese, the guide and a few messages of *Problems* are still in English; the tooltip of a translated one has what
  the check said in English, the same as in `omphys validate`. The YAML text, the units and the way
  of writing numbers are the same in every language. The search finds a title in both.
- **Installer:** the Windows `.exe` comes with 1.3.0, unsigned for now
  ([how to install it](use-on-windows.md#install-the-desktop-interface)); until then, pip or uv.
- **Accessibility:** names, labels, the order of the Tab key and the contrast are checked by tests;
  no one has tried the interface with a screen reader yet. In a plot, the values are read in its
  *Table*.
- **Tried on:** Windows 11 and Ubuntu 24.04 in CI (offscreen Qt, no real display). A machine
  without a dedicated GPU (Intel UHD) has OpenGL 4.5 or 4.6, enough for the 3D view; please
  report what you see.

## Report a problem

Open a bug report at <https://github.com/janioanselmo/Omphys/issues/new/choose> with a title
starting `[GUI]`, and give: the GUI's version (`python -m omphys_gui --version`); the system
(Windows 11, Ubuntu ...); the engine mode (WSL, native, Docker) and *Check engine*'s
answer; the first lines of the *Log* panel (they name the OpenGL found); what you did and
what happened, with a screenshot if it is about the window; the model file if you can share
it. If the GUI closes by itself, start it with `python -m omphys_gui` in a terminal and copy
the last lines it printed.

## Try the preview: a short manual check

About 20 minutes, on the machine where the GUI will be used (a notebook with integrated
graphics included). Each step says what to expect; a step that does not do that is a
problem to report.

1. **Install** as in [Install and start](#install-and-start), with all the modules.
   `python -m omphys_gui --version` prints `omphys-gui X.Y.Z (preview)`.
2. **OpenGL:** `python -m omphys_gui --check-graphics` prints `3D view: OpenGL 4.x, <your
   graphics>` and ends with exit code 0 (on an Intel UHD: OpenGL 4.5 or 4.6, about 10 s the
   first time). If it says *No 3D view*, keep going: the rest must work without the view.
3. **Open:** get the examples (`git clone https://github.com/janioanselmo/Omphys` or the
   source archive of the release) and open `examples/bio/muscle_slab/model.yaml` (Ctrl+O).
   The step *Geometry* shows its part of the tree; the log (*View → Log*) says *Forms ready.* after
   a few seconds. Go through the six steps: each has its sign, and nothing is missing.
4. **Forms:** select a boundary condition in the tree, change a value with a unit (25 degC
   → K converts it); the YAML tab shows the change with the comments kept.
5. **Validation:** in the YAML tab, misspell a boundary name. Within a second the foot
   of the window counts an error; the count opens the *Problems* list, with its line, and *Go there*
   leads to the field. Undo the change: it goes.
6. **3D view:** the geometry appears coloured by region (two seconds or so); *Colour by →
   Boundaries*; rotate with a drag; click a face: the status line says what was picked.
   With a boundary condition's form open, the click adds its boundary to the field. Press
   *Select rectangle* and drag around the geometry: a rectangle shows while you drag, the
   geometry does not turn, and the visible faces are added. The
   first log lines name the OpenGL found.
7. **Engine:** *Run → Engine settings...*, then *Check engine*: the engine's version, and a
   warning only if it differs from the GUI's.
8. **Run:** F5. The status bar shows the phase and a progress bar, the log the engine's
   output; it ends with the run's result. Run again and abort it (Shift+F5): it stops in a
   few seconds and nothing of the run is left in the Task Manager (`omphys`, `mpirun`,
   `python`).
9. **Results:** the window passed to the *Results* step by itself, with the temperature and a colour bar in K.
   Choose another field and another step; open *Section*, choose *Clip* and move the slider. Then open and run
   `examples/solid/cantilever/model.yaml`, open *Deformed* and tick *Deformed, scale*: the beam bends down. The
   log says that `vtk` was added to the model's output formats. In *Line plot* the
   displacement grows along the beam; in *Probes*, *displacement y along axis* is the same
   curve pointing down; in *Quantities* the `reaction_force_y` at `clamped` is 1000 N/m. *Export CSV...* opens in a spreadsheet. Run
   `examples/thermal/ramped_wall/model.yaml`, open *Animation* and press *Play*: the wall warms up and the colour
   bar does not change. Press *Export...*, then *Save*: a GIF of the same animation is in the
   results folder. Run `examples/solid/cantilever_modes/model.yaml` and press *Play*: the
   beam swings. Save a view or two and press *Report...*: the browser opens a page with the
   model in words and those pictures.
10. **Sweep:** open `examples/thermal/wall_sweep/model.yaml` and select *Sweep*: two parameters,
    12 points. Change a value, move `L` above `k`: the YAML tab keeps the comments. Undo both
    and press F5: the points turn to *done*, two or more at a time, then the plot shows the temperature
    against `L` with three curves. Double-click on a row: that point's results open.
11. **Interfaces:** open `examples/thermal/layered_plate/model.yaml`; under the 3D view, *plate |
    insulation* is among the regions that touch: double-click, accept the name, and the YAML tab
    has the interface.
12. **Several faces:** in the same model press *Select rectangle*, drag around the whole geometry
    and press *Name faces...*: choose the numbered series and accept. The list under the view
    has the new boundaries. Ctrl+Z once: all of them go.
13. **Sensitivity study** (the engine needs SALib): open `examples/thermal/wall_sweep/model.yaml`,
    *Run → New sensitivity study*, *Add* `k` and `h`: 30 runs. Press *Run study*: the samples turn
    to *done*, then the bars show `h` above `k` for the temperature.
14. **Copies of a shape:** *File → New*, select *Geometry*, *Create → Box*, then *Cylinder*; in its
    form set the radius to 5 mm, the height to 1 cm and the origin to `2 cm, 2 cm, 0 cm`, tick *Repeat*
    and set the count to 4 and the step to `2 cm, 0 cm, 0 cm`. Select the box and the cylinder (Ctrl)
    and press *Cut*, above the view: four holes. Click the wall of the second: the name offered is
    `cylinder_2_outer`. Untick *box* in the list: only the walls of the holes stay. Tick it again.
15. **Outline:** *File → New*, select *Geometry*, *Create → Extrude*. In the table write
    `12 cm, 3 cm` in *Arc through* of row 2: the drawing shows the arc at once, and the 3D view a few
    seconds later. Write `top` in *Side name* of the same row and click that face in the view: the
    name offered comes from `top`. Write `0 cm` in the *y* of row 3, on top of the first
    corner: the line under the drawing says what is wrong. Ctrl+Z takes back one change at a time.
    **Handles:** in the model of item 14 select the cylinder and drag the red arrow: the outline follows and,
    released, the holes move. Drag again and press Esc before releasing: nothing changes. Drag the arc
    of the box. Ctrl+Z once for each.
16. **Add without YAML:** do the tutorial
    [First model in the interface](../tutorials/first-model-in-the-gui.md) with the mouse. Then
    rename the physics (F2): the YAML tab has the new name, with the comments kept. Select a
    condition and press Delete: it goes; Ctrl+Z once and it is back. *Edit → Add → Material → From the
    library...* shows the values with their references. Repeat one with the keyboard alone (Tab
    to a button above the tree, Space, arrows, Enter), and another with Ctrl+K, a word, arrows and Enter.
    Then open `examples/multiphysics/thermal_stress_bar/model.yaml`: *Edit → Add → Probe → Point* and type
    `5 mm, 5 mm, 5 mm`; *Edit → Add → Parameter...*, `k = 2`; remove the coupling and add it again: its two
    physics come filled in. Select a boundary condition and press Alt+Down: it changes place, with its
    comments. Open `examples/thermal/fin_sweep/model.yaml`, select the parameter `h` and press F2: the
    sweep and the convection have the new name, and one Ctrl+Z brings the old one back everywhere.
    Open `examples/species/sorption_in_a_slab/model.yaml`, select *Output* and press Delete; then
    *Edit → Add → Output → Region integrals* and type `c + sorbed` in *Expression*: *Problems* has no error,
    and Ctrl+Z goes back one action at a time.
17. **FreeCAD document:** *File → New*, *Edit → Geometry → Import geometry file...* and choose
    `core/tests/data/freecad/part.FCStd` of the source: a dialog lists its solids and faces. Unmark `Pin`,
    `Contact`, `PinBottom` and `PinTop`, and accept: the form has a field for each name, and the 3D
    view shows a plate with a hole and a foam on it. Click the end of the plate at x = 0: it is
    `Heated`. In the menu *…* of the region `Plate`, the other labels are there. With FreeCAD
    installed, write 60 in the cell `width` and press F6: the part is longer after some
    seconds. Import `broken.FCStd` of the same folder: the labels refused have the reason.
18. **Colour bar:** with a result shown, make the window small and large: the title, the numbers
    and the geometry stay apart.
19. **Screen:** nothing of the window is outside the screen, and the forms do not scroll
    sideways (say which resolution and scaling you use).
20. **Without the mouse:** open a model and go through the window with Tab and Shift+Tab: tree,
    view, settings, problems. Ctrl+1 to Ctrl+6 change the step. The focus is always seen and leaves every table and the YAML tab. If you can,
    turn on the Windows Narrator (Ctrl+Win+Enter): it says the name of each field.
21. **Theme and letters:** in the settings of Windows choose the dark theme, then a text size of
    150 %: the marks of the tree, the plots and the forms can still be read, and nothing is cut.
22. **Save** (Ctrl+S), close, open again: the file is as you left it, comments included.

Write down for each step: works, works with a remark, or fails (with the log lines).

## Keyboard

The common actions have a key (Ctrl+N, Ctrl+O, Ctrl+S, Ctrl+Shift+S, Ctrl+Z, Ctrl+Q, and F2,
Delete, Alt+Up and Alt+Down in the tree), Ctrl+1 to
Ctrl+6 for the steps, Ctrl+D to save the view of the results, Ctrl+Shift+D to duplicate what is selected, F in a 3D view to see all of it, F1 for this guide, F7 to check and F5 to run, and the menus open with Alt. Tab goes through the window in
the order it is read: the model tree, the view, the settings, the problems or the log. It also leaves
tables and texts: inside them, use the arrows. In the YAML tab it leaves the editor too; indent with
spaces. A tab bar takes the arrows. Esc leaves the comparison of two runs.

Every field has a name for screen readers, and what is wrong with it as its description. Problems
carry an icon and the word `error`, `missing`, `warning` or `note`; curves differ by their marks and bars by
their fill: never by colour alone. The colours follow the light or dark theme, and the letters, those
of the plots too, the size set in the system.

## One change a rewrite may make

When a form changes the model, the file is written again by
`ruamel.yaml`: comments, key order and indentation stay, but a flow list that the file had
folded over two lines (`boundaries: [a, b,` / `c]`) is written on one line. The YAML means
the same.
