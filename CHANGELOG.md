# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- A total force, power or current on a boundary: `total_force` (N, by component), `total_power` (W) and `total_current` (A).
  Omphys measures the area of the boundaries together on the mesh and spreads the total evenly over it; a note of the run says
  the area. In plane 2D the total is per metre of depth. The total and the value per unit area are refused on the same
  boundary (ADR 0092, #838).
- `output.boundary_integrals`: mean, maximum, minimum and integral of an expression on a boundary, in the manifest, a CSV file
  and the window. On an interface between two regions, `side` says which one is read. An integral cannot take the name of a
  quantity that the physics reports on its boundaries, as `heat_flow` (ADR 0093, #843).
- GUI: the window, its forms and the messages of a run in Spanish, in *Edit → Preferences...* (ADR 0073).
- GUI: the menu of a field of names gives all the boundaries or regions at once, or those that nothing else has yet.
- GUI: a region takes its material from its right-click menu, and *Colour by* shows the geometry by material, with a legend.
- GUI: a region is hidden, or made see-through, from its right-click menu, to reach the faces inside; *Show all* brings back
  everything.
- GUI: a property that changes with a quantity is a table: typed, pasted from a spreadsheet or read from a CSV file.
- `rotation.angle` of periodic sides takes a constant expression of the parameters, as `{expression: 2*pi/n}` (#823).
- A migrator of a module may say with which version of the core it was released (`Migrator(core=...)`, #823).

### Changed

- **Breaking:** model files are at `schema_version: 2`. A solid without `discretization.degree` has elements of degree 2 (it had
  1), and an angle without a unit is refused: in `orientation` and in the `rotation` of periodic sides (it was read in
  radians), and in the `feature_angle` of an STL file (it was read in degrees). Files of 1.x keep their results: they are read
  with a warning, and `omphys migrate` writes `degree: 1`, `rad` and `deg` in them. Omphys 1.x does not read files of version
  2. Material files stay at version 1 (ADR 0091, #823).
- GUI: a model of an earlier version is brought to the present format when it is opened. A line over the model says so, and
  where saving keeps the file as it was (`<name>.bak`). A model that uses a module that is not installed stays in its version,
  and the line says which type is missing (#823).
- For a monolithic group without a flow or a mixed solid, `linear_solver: iterative` is now the field split with its defaults. The
  manifest says `fgmres` and lists the blocks (#842).
- The FreeCAD add-on writes `schema_version: 2`, always with the element degree of a solid. A new solver object has
  `ElementDegree` 2; a saved document keeps its own. It warns of a solid in `ExtraYaml` without an element degree (#823).

### Fixed

- `linear_solver: fieldsplit` solves each physics of a monolithic group on its own scale. The equations of a small field could
  stay unsolved, with only a warning: the potential was wrong by 4 % in one case (ADR 0018, #842).
- A coupled group, monolithic or segregated, no longer stops when a field is zero or goes back to zero and another physics
  reads it: nothing drives it, and it is set to zero (ADR 0018, #842).
- The iterative solver of a monolithic group reports loads that are not finite as a failed solve (#842).
- Runs with MPI give back the communicators of every solver. A process that ran many models ended without a message: after some
  90 flows with `linear_solver: iterative`, later with coupled groups, eigenvalue steps and the multigrid of a solid (#840).
- `omphys migrate` accepts a map taken with `<<` that is empty or that a migration changes (#823).

## [1.7.0] - 2027-01-02

A window that is easier to start with, and results that are never wrong in silence. Model files of 1.6 open as they are.

- **Easier:** three questions make a complete model; a right-click on a face adds what fits there; the conditions show on the
  geometry; a click on a result reads its value; two runs side by side; pictures and animations ready for a presentation.
- **More reliable:** a run says when a result is out of its model, when the mesh is too coarse for a flow and when a property
  falls below its least value; a solve that did not solve the equations stops, and says when, where and what to do.
- **Results that change**, all told under *Changed* and *Fixed*: linear buckling and natural frequencies under a `pressure`, which
  now turns with the surface (`options: {pressure_direction: fixed}` gives the earlier numbers); the von Mises stress, by less
  than 1 % in our examples but for sharp corners; heat and species carried by a flow with the heat of a current, of a wave or
  of reactions. Models with no single solution are now refused, and so is an angle added to a number without a unit.

### Added

- Accuracy page: what was verified from 1 nm to 1 km with loads from 1e-12 to 1e12, and the limits (#834).
- A flow with inertia whose mesh is too coarse for it gets a note, with the share of the volume, the region, a place and what
  to do; and one when fluid comes back in through an outlet, where the equations may have more than one solution
  (ADR 0086, addendum, #826).
- Every example is solved weekly and the numbers of its README are checked (`scripts/example_numbers.py`,
  `benchmarks/example_numbers.yaml`, #817).
- Release candidates (`2.0.0rc1`): built, signed and published as pre-releases, and offered to nobody; who has one is offered
  the final version (#825). When it opens, it does not offer to remove the final version installed beside it; *Help → Remove
  older versions...* still does.
- A run warns when a property given by an expression falls below the least value it may have, such as a conductivity
  that becomes negative in the solution, where the equations may have another solution. The warning gives the
  property, the regions, the lowest value, where it is and, in a transient step, when. It is in the terminal, in
  `manifest.json` (`below_minimum`), in the report and in the window (ADR 0090, #815).
- The text under the results tells by name where the highest and the lowest value are, on any geometry: "everywhere on
  hot_wall", "at x = 20 mm (in steel)". With VTK among the formats, a run writes the mesh nodes of each named boundary,
  interface and region to `<model>_names.npz`, with the entry `names` in `manifest.json`. Results of earlier versions open as
  before.
- GUI: *Edit → Preferences...* (Ctrl+,) has the language, the units, the appearance (new: as the system, light or dark), the
  daily check for versions, the VTK files of the results and the engine, on one page. The choices made before stay.
- GUI: the form of the mesh has a table of the zones with smaller cells: where, the size and the transition.
- GUI: after a run, a line over the results says what changed in the model since the run before ("height 25 mm → 40 mm"), and
  *See side by side* shows both: the same field, time, section and point of view, one range of colours, and how much the
  highest and the lowest value changed. The run before is kept in `results/<model>_previous` (ADR 0088).
- `scripts/fuzz_models.py` spoils the example models at random and checks that the reader always
  ends with a valid model or with located problems; a short run with fixed seeds is part of the
  tests.
- A run with adaptive steps warns, while it goes on, when it hardly moves: at least a third of the
  last 200 attempts were refused and, at that pace, the rest of the span would take more than
  100 000 attempts. At most once in each step of a study; the run does not stop (ADR 0023).
- GUI: *Keep as a probe*, beside a value read in the results, adds the place to the probes of the model, with a name of its
  own and one step to undo; from the next run on, its values are saved at every step.
- `manifest.json` has the space of the geometry under `model.space` (`1d`, `2d`, `2d_axisymmetric`, `3d`).
- `linear_solver: iterative` takes a monolithic group of a flow with heat and species, as in natural convection: half a heated
  cube with 273 666 unknowns took 1.7 GB, where the direct solver does not fit 152 247 in 6 GB. For low and moderate Rayleigh
  numbers; a system that does not reach its tolerance stops the run (ADR 0080, #755).
- A run says when a 3D flow with 40 000 unknowns or more, or a 3D monolithic group with a flow and 80 000 or more, was solved
  with the direct solver where `linear_solver: iterative` is available (ADR 0077 and ADR 0080, #751).
- `thermal_expansion_coefficient` takes an expression of the temperature, the position and the fields of other physics. As in
  a table, it is the secant coefficient from `reference_temperature`.
- A run warns when a state variable of the model file, positive at the nodes of its elements, is negative between them
  (elements of degree 2 or more on a mesh too coarse for a steep variable, such as an Arrhenius dose): which variable, how
  much, when and what to do. Results do not change (ADR 0042).
- GUI: *Change...* puts another material of the library in the place of one, on the same regions; the form shows the values
  of the library in grey, and says what to do when the model cannot use one.
- GUI: the axes of the model, a scale and *Frame* (F) in the 3D views of the geometry and of the results.
- GUI: *File > Open recent*, and *Duplicate* (Ctrl+Shift+D) in the menu of an item of the model.
- GUI: results opened without their model offer to open it: its file, or the copy that the run keeps.
- GUI: *New here? Start with three questions*, on the start page: what to calculate (how hot a part gets, how much it bends,
  how much current it carries), its shape (bar, rod or pipe) and its material make a complete model, ready to run, with its
  sizes and loads as named parameters.
- GUI: a run without a material opens the library, with only the materials that the model can have, and goes on after the
  choice. An example says that it is complete, with the button that runs it, and the *Mesh* step says that the mesh is made by
  itself.
- GUI: the geometry view shows where the conditions are, with a symbol, a colour and, for a force, a pressure or a velocity,
  arrows in the direction they act. One click hides them.
- GUI: a right-click on a face or a region of the geometry (or the menu key on its name in the list) adds the conditions and
  sources that fit there, or edits those there are. A face without a name gets one on the way.
- GUI: a click on the picture of a result reads the value there, from the shape functions of the element and not from the
  colour; the place can be typed too. *Largest and smallest* marks where they are (#733).
- GUI: *Check mesh...* runs the same model again on a finer mesh and says how much each number changed. It never says that a
  result is right (ADR 0078, #731).
- GUI: a model with changes not saved comes back after a crash: the next start offers to recover it. The copy stays on the
  computer, away from the user's file (#729).
- GUI: a sensitivity study with changes not saved comes back after a crash too, with its model.
- GUI: *Export...* writes the picture shown or the animation, plain or for a presentation, horizontal, square or vertical.
  The shade of a presentation only darkens the colours, and the bar shows by how much (#756).
- GUI: the whole body of an axisymmetric result, cut open; slow motion for a mode shape; a camera that goes around a solid;
  round numbers on the colour bar of a saved picture, with the true least and largest value (#758).
- GUI: a saved view keeps the speed of its animation, `pictures_per_second` (ADR 0082, #753).
- Example `bio/electroporation_tumor`, also in the gallery: a tumor under the skin between two plates, in 3D, with four
  tissues whose conductivities rise with the field, next to a published curve.
- Modules can declare the `symbol` of a boundary condition (`x-omphys-symbol` in the schema), and `api.constant_in` reads a
  constant value of a model file in a unit.
- A unit that does not exist is refused with the one it resembles: `Mpa` (`MPa`), `kg/m3` (`kg/m^3`), `J/kgK` (`J/(kg*K)`),
  `ºC` (`degC`). `200 C`, which is 200 coulombs, and `5 W/mK` or `5 W/m^2 K` say what was read and what to write. Nothing is
  corrected in silence.
- `omphys run` and `omphys mesh` warn about a shape that a `difference` takes away and that removes nothing, with its name
  and region: a hole in the wrong place or unit passed without a word.
- When Newton's method fails and ends the run, its error names a state variable of the model file that is negative between its
  nodes or not finite, if the equations read it: how much, when and what to do (ADR 0042).
- A run notes a result that is out of its model: a temperature below absolute zero, a field out of the range of its data on a
  coarse mesh, an internal flow above a Reynolds number of 2300, a large displacement or strain in a `linear_elastic` solid,
  and a solid with elements of degree 1. `omphys validate` warns of temperatures given below absolute zero (ADR 0086).
- `omphys validate` and the run warn of an angle without a unit that looks like degrees (`angle: 45` is read as 45 rad).
- `omphys run` warns before the mesh is made when its sizes ask for more than about 1,000,000 cells, with the number and what
  to check; the run goes on. The same warning is in the `--progress jsonl` stream, and `omphys.interfaces.api.run` takes
  `on_warning`.
- GUI: the line under the picture of the results says in words how high and how low the field is, and where: the
  coordinates, and the name of the boundary where the model tells it (an interval, a rectangle or a box). In a transient
  run it also says when, over all the steps saved; a large run is read for that only with *Same colours at all steps*.
  With a section it speaks of the part shown, and a mode shape has no values.
- `solver.picard_iterations` starts a stationary flow solved on its own with Picard iterations before Newton's method (none by
  default). In the lid-driven cavity with 40 cells a side they take 24 iterations instead of 338 at Re 5000. If they do not
  settle, or Newton's method does not converge from their result, the solve starts again without them and a note says so
  (ADR 0033).

### Changed

- GUI: the model tree says where each condition, source and material is (`hot + 2`) (#836).
- GUI: a new model is saved in the last folder used, or in Documents; *Export...* keeps the last look and format (#836).
- The READMEs of nine examples give the number of the run, beside the closed form or the published value where there is one.
- The two solutions behind a step at Re 400 come from an outlet that cuts the eddies, not from the mesh: the page of the
  theory of the flow said otherwise (#826).
- The FreeCAD add-on follows the branch `stable`, the last final version, instead of `main` (#828).
- A material value given at one temperature warns only when the field goes more than 10 K from it (#829).
- Docs: the reference of the model file, one page of 35 000 words, is now an entry page with a table of every key and seven
  pages by subject: geometry, mesh, materials and values, physics and conditions, studies and solvers, couplings and
  co-simulation, results and checks. The old addresses lead to the new places (#819).
- `omphys run` renames the `manifest.json` of the run before to `manifest_old.json` when the solution begins, and removes it
  at the end. A run that fails or is stopped no longer leaves the old manifest beside new, incomplete fields, and a point of a
  sweep left like that is solved again (ADR 0088).
- GUI: the model tree is the only list of shapes, regions and boundaries: it says what each is made of, its ticks show or hide
  a shape, and Ctrl or Shift selects several for the tools above the view. *Create* also imports a file, and *Names in the
  geometry* folds into a line.
- GUI: *View → Units*, *View → Language*, *Run → Write VTK files for the results view* and *Help → Check for new versions once
  a day* are now in *Edit → Preferences...*. *Run → Engine settings...* opens it at the engine.
- GUI: the forms no longer show the version of the file, the level of the mesh (the buttons above the view choose it), nor the
  source of a geometry that is empty or made of shapes.
- **Behaviour change:** a transient step of a physics that stores nothing in time (electric
  currents, a `pde` without a time derivative) is refused, as a stationary one, where nothing fixes
  the value of the field in a connected part of the domain. A condition that the time, an event or
  a co-simulation may turn on counts as one that fixes it (ADR 0086).
- Long tables in time no longer take most of the run to compile: with 2000 points a small model
  takes 16 s instead of 45 s. Results do not change (ADR 0015).
- GUI: the results of a `2d_axisymmetric` model are read in r and z: the place, the components and the cut.
- **Behaviour change:** a stationary step of heat, bioheat, electric currents, species or `pde` is refused where fluxes and
  sources alone act on a connected part of the domain, a piece left loose by a gap included. It has no single solution, and
  the run used to end with a meaningless value such as 1e14 K. The message names the region and what to give (ADR 0086).
- **Behaviour change: linear buckling under a `pressure`** (ADR 0081, #754). In a `buckling` step of `linear_elastic` the
  pressure now turns with the surface, as that of a fluid, unless the model says otherwise. Versions 1.1.0 to 1.6.3 kept its
  direction, which is on the unsafe side for a wall under a fluid: a long thin pipe pressed from outside got 4 E'I/R³ instead
  of 3 E'I/R³, a third too much load. The validation and the run note it. A pressure on a surface with a free edge, or one
  that varies, now stops the buckling step with advice. To get the earlier factors: `options: {pressure_direction: fixed}`;
  for a force on a free end, `traction`.
- **Behaviour change: natural frequencies under a `pressure`** (ADR 0081). In an `eigenfrequency` step with
  `prestress: previous` of `linear_elastic` the pressure now turns with the surface too, as in a `buckling` step. Versions up
  to 1.6.3 kept its direction: the first frequency of a long thin pipe pressed from outside reached zero at 4 E'I/R³ instead
  of 3 E'I/R³. The validation and the run note it. A pressure on a surface with a free edge, or one that varies, now stops the
  step with advice. To get the earlier frequencies: `options: {pressure_direction: fixed}`. Nothing changes without a
  `pressure`, without `prestress: previous` or for a hyperelastic solid.
- **The von Mises stress moves a little.** It is taken from the components of the stress where it is read, in place of a
  projection of its root (ADR 0079, #736). In our examples the largest value changes by less than 1 %, but for a corner where
  the exact stress has no limit.
- The example `bio/rf_ablation` uses a finer mesh and elements of degree 2: its peak temperature is 0.1 °C from the converged
  answer of an independent program, and its lesion within about 0.5 %; it was 9.2 % too large (#745).
- In a `$(...)`, an angle added to or compared with a number without a unit (`a + 30`), or converted by hand (`a*pi/180`), is
  refused with what to write instead. The same holds in an expression that uses a parameter that is an angle.
- GUI: the step alone decides what is in the middle of the window. The tabs *Geometry view* and *Results* are gone, and the
  sweep and the sensitivity study are pages of the results.
- GUI: the settings fold in the results while nothing is selected, and the log opens by itself only when a run fails.
- GUI and report: the colour bar has round numbers, and the smallest and the largest value at its ends.
- GUI: a face chosen in 3D is coloured whole, and the lines of the mesh show only in the step *Mesh*.
- GUI: a vector asks only for the axes that the space of the model has; the menu of an item offers only what fits it; *Update
  preview* is in the menu and F6 only.
- GUI: the page of the results has two rows of controls in place of five, with groups that open one at a time, so the picture
  is larger (#743).
- GUI: a flat geometry is framed with room round it for the symbols.

### Removed

- GUI: the button *Add geometry* and the menu *Edit → Geometry → Primitive*: *Create*, above the view, makes the same shapes.

### Fixed

- The flow or the force reported on a boundary one element wide between two fixed ones, with elements of degree 1, had a part
  of the reaction of its neighbours, without a word: 0.5 W/m where 1 W/m was prescribed. Since 0.1.0. The fields and the sum
  over the boundaries were right and do not change (#841).
- A physics on part of the regions, with a contact and a condition on an interface at its edge, no longer ends the run in a
  ValueError (#841).
- GUI: the window tells everything that a model lacks at once, also while it has no study: the values left empty in the
  conditions were not told (#836).
- GUI: opening another model no longer shows the shape, the state of the run or the saved files of the one before (#836).
- GUI: a condition that accepts interfaces, such as a temperature, offers them in its list and takes them from a click on the
  view (#836).
- GUI: a preview of the geometry that takes too long is a warning, not an error of the model (#836).
- GUI: the chosen answers of the three questions can be read in every style of Windows; the line of a run is in the language
  of the window; the materials show °C; the last column of the table of an outline is no longer cut (#836).
- GUI: the presentation look no longer turns a flat metal face white, and a deformed body stays over the colour bar (#836).
- Parts of some micrometres: each side of a hole or a cylinder of 1 um is found alone (the `bottom` of a cylinder also took
  its other faces, and the result was wrong), and a probe reads the cell that holds its point. A cavity that the CAD kernel
  loses is now an error, and shapes too small for it, or too large for Gmsh, say what to do (#834).
- Periodic sides work in meshes of nanometres; the energy density of weak electric fields in small parts is no longer 0;
  events in steps shorter than 1e-12 s come at their time (#834).
- An `external_temperature` that reads the temperature or a global variable no longer stops the run with a traceback (#834).
- A run no longer ends in PETSc's own error (code 101) after a matrix that the direct solver finds singular: the next solve
  starts with a new factorisation, an adaptive step is tried again, smaller, and a run that cannot go on says when, which
  physics and what to do (ADR 0029, #831).
- When a coupled group fails, the message says that only far weaker surroundings hold a region only if that physics is the one
  whose solve failed; in a monolithic group, any of its physics (#831).
- Updating from a release candidate to its release removes only the engine of a candidate: the engine of a final version that
  the candidate was using stays. `Install-Omphys.ps1 -Uninstall -Version` of the engine in use now goes back to the newest
  final engine that stays, instead of leaving none set (#832).
- An eigenvalue, buckling or damped step whose solver fails always gives the error of that failure. Now and then, mostly under
  MPI, a body without supports gave instead a raw PETSc error 58, from freeing the solver (ADR 0051, #830).
- Updating: an uninstaller of the old version that stands still is given up after 1 minute instead of 10, and tried again at
  the next start; one that never ran no longer holds the folder until Windows restarts (#825).
- `formulation: mixed` with `dynamics: dynamic`: a stiff part held by a soft compressible one started the motion from a wrong
  shape, with no message. Off by 1.6 % of the motion where the stiff part had 10⁴ times the modulus, and by far more above
  that. It now starts as the displacement form does (ADR 0037, note of 2027-01-01, #824).
- A run no longer ends "ok" with a field that is no solution. With a source or a rate so steep that it is huge between the
  nodes of an element, every step of Newton's method could become tiny far from the solution: a segregated group, or one
  physics on its own, ended without a warning at temperatures such as -2.5e9 K. Such a solve now fails, with the instant,
  the physics and what to do, and an adaptive step is retried smaller (ADR 0029, #821).
- A stiff block at the end of a slender soft arm is right with `formulation: mixed` and with `dynamics: dynamic` too, solved
  on its own: the mixed form was off by 0.1 % at a contrast of stiffness of 1e7 and 16 % at 1e9, and 100 steps of 0.1 s by
  4.3 % and 34 %, with no sign of it. A linear problem is corrected and a note says so; with Newton's method there is a note,
  and from 1 % the run stops. Steps with inertia take about twice as long where stiffnesses differ by more than 1e3, and more
  where they are corrected (ADR 0089, second addendum, #818).
- The notes of a run with inertia reach its manifest (#818).
- A solve in which Newton's method made no step is no longer accepted. After one that ended by its step, as at a
  steady state, PETSc could accept the next one without an iteration, and the run went on with the field of the
  previous instant, with a warning at most. An adaptive step is now retried smaller; otherwise the run tries the
  continuation and, if that fails, stops and says at which time and what to do. Where a few very large equations hid
  that the others were not solved, which gave no warning, the field is now solved (ADR 0029, #812).
- A stiff solid that only something far softer holds, such as a steel block at the end of a slender arm of silicone or
  gel, could come out at a wrong place, with wrong stresses in the arm and no sign of it: off by 1.4 % at a contrast
  of stiffness of 1e7 and by more than its own motion at 1e9, for an arm 10 times longer than thick. Linear solutions
  are now measured and corrected, with a note; a solid in a coupled group gets a note, and the run stops from 1 % on.
  `formulation: mixed` and `dynamics: dynamic` are not checked yet (ADR 0089, #813).
- A model file with odd content no longer ends `omphys validate` or `omphys migrate` in a Python
  error, an endless wait or full memory: impossible dates, numbers too large, files that are not
  UTF-8, control characters, a list inside itself, very deep nesting, aliases of aliases, units
  with a huge power, sweeps and line probes of a billion points, and names that no field can have
  are refused with a message; YAML problems give the line and column. The model tree of the window
  shows names that YAML reads as numbers.
- GUI: removing or renaming a field of a shape that another repeats with `<<: *name` raised an error. A field that comes
  from another entry is no longer left there without a word: the message says where to change it.
- GUI: removing the only field of a block with a comment above it wrote a file that could not be read, and removing a field
  lost the comment of the next one. An edit that would leave an unreadable file is not made.
- `omphys migrate` failed on entries repeated with `<<: *name`, or wrote their fields out, and moved or lost the comments
  after an alias. Only the lines that a migration changes are written again.
- Editing a model in the window keeps the comments after YAML anchors and aliases in their place, and the anchors that no
  alias names; removing or moving an alias of a list no longer takes the lines of its anchor. When a file has other comments
  that an edit may move or lose, the window says which lines at opening.
- A stationary solid without gravity accepts a material whose density is tabulated in temperature, which nothing reads there.
  Gravity, inertia, modes and couplings still refuse it.
- In the window in Portuguese, the errors, warnings and notes of a run are in Portuguese too: in the log, the check of the
  mesh, the sweeps and the uncertainty studies. The terminal and the manifest stay in English.
- `linear_solver: iterative` solves matrices that are not symmetric (an advection, a partition, a coefficient that depends on
  the unknown, most equations of one's own): it measures the symmetry and takes GMRES instead of conjugate gradients, which
  gave up with "did not converge". Symmetric problems keep their iterations and results. A system that is given up now says
  to use `linear_solver: direct` (ADR 0084).
- The von Mises stress of a solid is no longer negative, nor wrong, where it passes through zero, as at the neutral axis of a
  beam (ADR 0079, #736).
- A parameter that is an angle (`a: 30 deg`) can be used in a calculation, `$(2*a)` or `$(sin(a))`, and in an expression; it
  stopped with "empty unit brackets". So did a count. The result keeps the angle, and sweeps and manifests write its unit,
  `rad`.
- The `feature_angle` of an STL file given by a calculation, as `$(40[deg])`, was read as 0.698 degrees. It is now 40 degrees,
  and a number in radians, as `$(pi/4)`, is refused there.
- GUI: results opened alone no longer say that a model is missing parts.
- GUI: a library material whose property changes with a quantity that the model does not calculate (AISI 1020 steel, Inconel
  625 and 718, alumina 99.5 %) was reported as missing a value. The message now says why, and what to do.
- GUI: a solid coloured by a field that jumps between cells no longer has the lines of its mesh drawn over it.
- GUI: a cut written by hand in a saved view is drawn exactly where the file says; it was rounded to 1 % (#753).
- GUI: a check of the mesh that is killed leaves no copy of the model behind (#753).
- `omphys validate` checks the places of regions, boundaries and interfaces taken from a CAD, STL, FreeCAD or mesh file: a
  coordinate that is not a length (`{line: {r: 20 K}}`), an unknown way to select, one solid, name or place in two regions or
  boundaries, and a name that a STEP file does not have were only found by the run.
- `omphys validate` refuses a probe outside a geometry described in the model file, a line probe with more than 1 000 000
  points, an empty `reference` and `true` where a whole number goes. It warns of a `mesh.max_size` or a time step far too
  small for the model, and of a pattern of `sweep.results` that matches no result.
- A run warns when Newton's method ends a solve that is not solved. PETSc accepts a solve whose last step is small, whatever
  its residual: a source that switches within 1e-6 K left 1 % of the residual, and a line search that failed on a huge step
  was taken for a small one, with the field left where it was. The warning comes once in each step of a study and says what
  to look for. Solves at round-off are not told of, and no result changes (ADR 0029).
- GUI: a run that fails or is stopped leaves the results as they were. Before, the old manifest stayed beside new, incomplete
  fields, which looked whole when opened again. The window now keeps the run before the latest in `results/<model>_previous`
  (ADR 0088). `omphys run` still writes over the results that are there.
- GUI: an update stopped at the instant it starts to remove a version could leave the uninstaller held, without running, and
  that version on the computer until Windows restarted, with a wait of 10 minutes at the next start.
- `omphys validate` warns of a parameter set of a battery cell that PyBaMM does not have, with the closest name; only the run
  found it.
- Problems of the model file: a wrong name in `regions` or `boundaries` has its own place, a key that is not text (`null:`,
  `1:`) has a plain message, and a location has only keys of the file.
- GUI: a model file with a number or a date that cannot be read, thousands of digits or of brackets, or a comment that the
  forms cannot keep opens with the problem, its line and its column, and its text as it was; before, it ended in an error or
  held the window for seconds. A file that is not UTF-8 says the line where it stops being so.
- GUI: a screen reader is told when a group of controls of the results is in use ("Read values, in use"), and that the button
  that plays the steps now pauses them.
- Heat and species carried by a flow: the streamline stabilisation now takes the heat and the species that `joule_heating`,
  `electromagnetic_heating` and `reactions` add. They were left out, without a message, and the error was of order 2 with any
  element degree: up to 3.5 % of the temperature rise for Joule heat on a coarse mesh, and 13 % in a test with the heat of a
  wave. Since 1.0.0. Models without advection, or with `streamline_stabilization: 0`, do not change (ADR 0040).
- With MPI, runs of a flow with no open boundary, repeated in one Python process (a sweep), kept 3 MPI communicators each, and
  MPICH ended the process without a word once its 2048 were used, after some 700 runs. They are given back now. The iterative
  solver of the flow still keeps some 20 per run.

### Tests

- `scripts/random_solutions.py` writes random valid models whose solution is known, solves them with every solver and reduces
  each wrong one to the fewest choices that show it; a short run with fixed seeds is an integration test (#837).
- More of the physics is verified outside 2D: manufactured solutions for `bioheat` and the coupling `reactions` in 3D and
  `2d_axisymmetric`, for heat and a species carried by a solved flow in both, and for `heat_transfer` in 3D. With adaptive
  time steps, the errors of `bioheat`, its thermal damage and `reactions` follow the tolerance as the theory says. No result
  of the program changes.

## [1.6.3] - 2027-01-01

Two corrections of results that were wrong without a word. Results that were right change by no more than about the tolerance
of the solver. See whether your models are among these, and run them again.

### Fixed

- A monolithic group could leave one physics unsolved when its equations are far smaller than its prescribed values:
  electrostatics (any permittivity), species with the diffusivity of a liquid, currents in an insulator (1e-8 S/m and below),
  next to heat. Fields were 0.4 to 4 % off in our cases, and 11 % in one. The equations of each physics are now also judged
  without the prescribed values, and solved on where needed; a run warns if they do not get there. Since 0.1.0. Segregated
  groups, a physics on its own and the groups with a flow that we measured were right (ADR 0029).
- A region that only far weaker surroundings hold, such as a piece of metal inside an insulator that touches no electrode,
  came out at a wrong level: 2.5 % off with a contrast of 1e12 in our 1D case, and a metal at 0 V for 0.67 V with 1e17
  (copper in PDMS or in glass is there). Currents, electrostatics, heat, species and `pde`, with the direct and the iterative
  solver, since 1.0.0. A linear problem is now corrected, with a note that says by how much. With Newton's method and in
  coupled groups the run leaves a note from 0.01 % of the range, and stops from 1 % in one solve (ADR 0089).

## [1.6.2] - 2026-12-31

Only security corrections; results do not change. Who opens models from other people should update.

### Security

- A model from somebody else could run a program when it was opened, previewed or run (0.1.0 to 1.6.1). Now:
  - a `.msh` file that is not a mesh is refused, where Gmsh would read it as a script; a file of Gmsh options beside a mesh
    (`part.msh.opt`) is not run;
  - Python modules in the folder of the model are not loaded by the preview, the reports, the videos and the sweeps with
    `--jobs`;
  - files of options of PETSc, dolfinx and FFCx in the folder of the run are not read. Those in the home of the user, and the
    variables such as `PETSC_OPTIONS`, count as before;
  - `solver.options` of an eigenvalue step takes only options that start with `eps_`, `pep_` or `st_`, whose values are numbers
    or words, and none that writes or loads a file (ADR 0051).

### Fixed

- A model file with odd content is refused with a message, and its line and column, where it ended in a Python error, an endless
  wait or full memory: impossible dates, numbers too large, files that are not UTF-8, a list inside itself, very deep nesting,
  aliases of aliases, units with a huge power and sweeps of a billion points.

## [1.6.1] - 2026-12-31

Only corrections of results. Who has small fields, monolithic groups or data that change in time should update.

### Fixed

- **Small fields were wrong with `linear_solver: iterative`, without a warning (0.1.0 to 1.6.0).** The solver stopped at an
  absolute 1e-10 in the unit of the field: a steel beam of 10 x 2 mm under 10 Pa was 30 % off, and coupled species at
  1 mol/m³ were wrong or failed. In a monolithic group the check of each physics had the same floor, with the direct solver
  too: 1 nV across a heated body was not solved. Without `absolute_tolerance` neither has a floor now. Ordinary problems take
  a few more iterations (ADR 0029).
- **Adaptive time steps end where the data bend or jump in time** (tables, `if`, `abs`, `min`, `max`), at most 200 times for
  each value: a pulse shorter than the step was lost, with no message. Fixed steps do not move, and `omphys validate` and
  `omphys run` now warn when they miss a stretch of the data or count it more than once. A note tells when the clock of a
  transient step starts again. Adaptive results of models with such data change (ADR 0023).
- Adaptive steps grow again after a small step late in the span. The rounding of the time made the controller take such a step
  for one cut to land on an output instant, and it stayed that small to the end: a slow run, with no message (ADR 0023).
- An adaptive step is never shorter than the digits of the time can tell (8 units in the last one). The error of a run that
  stops at `min_step` says where that limit comes from and, when the error estimate is the cause, what to look for.
- A property given by a table of about 200 points or more no longer fails; values and derivatives are the same.
- A field whose data go back to zero, such as the potential after a voltage pulse, no longer stops the run with a failed line
  search.

## [1.6.0] - 2026-12-31

### Added

- Nine everyday examples made of Omphys's own shapes, with nothing to download: a tuning fork, a glockenspiel bar, a connecting
  rod, a circuit board with a processor, a boiled egg, a cup of coffee, a heated floor, a copper coil and a vortex street.
  Each says next to the result what the sum by hand or the published value is.
- GUI: easier for those who are starting. *Help > Guide in the browser* (F1) opens the page of the guide for the current step;
  the results view says what to do while there are no results, with buttons to run the model and to open earlier results; the
  sides of a primitive and the interfaces are tables with lists of names, sides and regions, in place of YAML texts. Changing
  the primitive shows the fields of the new one at once (#690).
- GUI: a toolbar above the geometry view creates, combines, moves, turns, mirrors and repeats shapes; a disabled button says
  what to select first (#691).
- GUI: the shape selected can be moved and turned with the mouse, by an arrow for each axis and an arc, or by typing the values
  above the view. One drag is one step to undo, Esc gives it up, and parameters are never overwritten (#693).
- GUI: *Draw* makes the outline of a shape with the mouse, on a squared sheet in the place of the view. Lengths and places can
  be typed, a line that crosses another is refused with the reason, and in 3D the outline is extruded or revolved (ADR 0066,
  #708).
- GUI: a gallery of examples (*See all the examples* on the start page, *File > Examples*), each with the picture of its
  result, a sentence, the subject, the level and the measured time of a first run; filter by subject and search; one click
  opens it as a new model (#696).
- Examples: a heat sink, a wall with and without insulation, a hot-water pipe, a copper trace on a board and a metal bracket
  with a hole, each checked against a sum by hand in its README (#694).
- Material library: 64 new materials (80 in all): metals and alloys, silicon, FR-4, glasses and ceramics, building materials,
  plastics, fluids and tissues, each value with its source and validity range. *From the library...* now lists them by
  subject, with a search in English and in the language of the window, and says what each one has the properties for (#694).
- Named views of the results: *Save view...* (Ctrl+D) keeps a picture, a line plot, the probes or a table in the model file
  (optional block `views`, ADR 0076), and it is drawn again after each run. Omphys 1.5.0 and older do not open a model that
  has them (#699).
- Streamlines of a vector field, and lines or surfaces of equal value, in the results, the saved views and the videos (#701).
- Mesh: `mesh.level` (`coarse`, `normal`, `fine`, `very_fine`) chooses the cell sizes from the geometry: thickness, curvature
  and small details, with a limit of cells. A level is a starting point, not a promise of accuracy: compare with a finer one
  (ADR 0075, #704).
- GUI: the step *Mesh* has the four levels as buttons, sizes by hand, and *See the mesh*, with the number of cells and the
  worst quality. It says when a solid needs elements of degree 2. Sizes that ask for more than about a million cells, as
  one in the wrong unit, are asked about before the mesh or the run. New models start at *Normal* (#705).
- API: `api.preview(path, full_mesh=True)` returns the mesh that a run would have and its quality (#705).
- GUI: *Report...*, in the step *Results*, writes one HTML file with the model in words, the saved views, the tables and the
  checks, ready to send or print. A computer without OpenGL gets it without the pictures of the fields (ADR 0047, #706).
- `manifest.json` keeps the model as it was run, in `model.content` (#706).
- Material library: tantalum, and Young's modulus and Poisson's ratio of gold and platinum (#710).
- A constant property used outside its `valid_for` warns also when another physics solves the temperature, and in the
  coefficient of `thermal_expansion`. Results do not change (#711).
- Benchmark of the steady flow past a cylinder at Re 20 (DFG 2D-1), run in the integration tests, and a study of the mesh and
  the time step at Re 100 (2D-2): the largest lift is 0.003 % from the converged reference (#714).
- `solver: {linear_solver: iterative}` solves a laminar flow on its own, stationary or transient, without factorising the
  matrix: a 3D model of 292 000 unknowns took 1.7 GB, where the direct solver did not fit 119 000 in 6 GB. The direct solver
  stays the default (ADR 0077, #719).
- Windows: the button *Install the engine* downloads, checks and installs the engine of the same version, WSL included, and goes
  on after a restart (ADR 0074, #722).
- `Install-Omphys.ps1 -PrepareWsl` only checks Windows and WSL, and installs WSL if it is missing (#722).
- Documentation: *Accuracy and limits*, what each module was compared with, the difference, the file that proves it and where
  not to use it (#717).
- GUI: results in °C, mm and MPa, with a box to choose the unit: the same in the picture, the plots, the tables, the CSV files,
  the videos and the report. The files of the run stay in SI (#723).
- GUI: the side of a flat geometry under the mouse is outlined before the click, and names by place, such as *top side*, are
  offered for it (#724).
- GUI: every quantity can be typed in all its equivalent units: the usual ones first, the others under *More units...*, found
  by typing (bar, psi, atm, mmHg, kgf/cm², in, lbf, kWh, BTU, hp and more) (#730).
- GUI: results, tables of flows, reactions and modes, sweeps, screening studies, their CSV exports and the report are shown in
  the unit chosen, which is kept for the next runs (#730).
- GUI: *View > Units*: everyday, SI only or imperial units, offered first and shown; no model is changed (#730).
- Validation case `thermal_stress_reference`: thermal stress of two bonded steels, with properties that follow the temperature,
  against exact solutions and NGSolve: a strip, a cylinder, a pipe joint and a 3D pad (#737).
- Validation case `rf_ablation_reference`: the ablation example against an independent open program, NGSolve. On a fine mesh,
  impedance within 7·10⁻⁶, highest temperature within 0.002 K and lesion within 2·10⁻⁴. The example as it ships is coarse and
  its lesion is 9 % too large; its README now says so (#740).
- Validation case `solid_open_reference`: linear buckling, large strains, natural frequencies and motion of solids compared with
  NGSolve and with exact or published answers, in fourteen cases (#747).
- Laminar flow in 3D compared with NGSolve and published values: a cylinder across a square duct at Re 20 (drag to 0.003 %) and
  air in a heated cube, Ra 10³ to 10⁵ (heat flow to 0.14 %). The 0.09 % that the cube showed at Ra 10³ is in the published
  value (#762).

### Changed

- GUI: the table of flows and the page of sweeps use a suitable unit (2 kW/m, not 2000 W/m). The files that the engine writes
  stay in SI (#730).
- The pressure fields of flow and solid say which pressure they take (#730).
- GUI: a new temperature starts in °C, and number fields read a decimal comma (#723).
- GUI: *Rename* and *Remove* are icons; *Problems* say where in words; the name offered for a file comes from that of the
  model (#724).
- The interface follows the language of the system in Portuguese too (#722).
- `omphys-flow`, laminar flow, is no longer a preview. Its limits are in its README (#718).
- GUI: the panel of the geometry keeps only the list, *Rename* and *Remove*; the buttons to add and combine shapes are in the
  toolbar. The kinds of shape are translated (#691).
- GUI: the geometry view keeps its zoom when the outer size of the model does not change (#693).
- GUI: the values above the geometry view read a decimal comma, `2,5` (#705).
- GUI: a solid added in the window has elements of degree 2, written in the model. The default of the model file does not
  change (#715).
- `omphys report --html` writes a single file with the plots inside, and both formats name the model file without its folder
  (#706).
- A value that is not a number in the equations stops the run with the name of the equation and what to look for, not with the
  advice to refine the mesh (#700).

### Fixed

- A `pressure` in a linear `buckling` step, or in modes with `prestress: previous`, keeps its direction, as a dead load. The
  validation and the run now say so: under a fluid, a thin pipe pressed from outside buckles at three quarters of the factor
  given (1.1.0 to 1.5.0 too). Results do not change (#744).
- Thermal damage of `bioheat` with elements of degree 2 or more: between the nodes it could be negative on a coarse mesh, and
  `perfusion_damage: exponential` then cooled the tissue falsely, without a warning, in 1.0.0 to 1.5.0; the lesion volume read
  the same values. Now the logarithm is interpolated. Degree 1, the default, does not change (#738).
- A frequency calculated from an angular one, as `$(2*w)` with `w` in rad/s, was taken as Hz, 2 pi too high and without a
  warning, in 0.1.0 to 1.5.0 (`around` of an eigenfrequency step, Rayleigh damping, the RF frequency). It is now refused, with
  the value to write (#728).
- GUI: a full disk or a crash while saving no longer cuts a model, a study, a table or a report short: the file is replaced
  whole or stays as it was (#726).
- GUI: changing the unit of a tolerance from K to °C turned 5 K into -268.15 °C (#723).
- `omphys report` no longer writes the folders of the computer in the report (#720).
- GUI: numbers have a point everywhere, as in the fields and in the model file; the handles that move a shape are seen over a
  body of any colour; untranslated words, names of the file and cut texts (#720).
- GUI: why a report has no pictures is written in the log (#720).
- `Install-Omphys.ps1` sees that the *Virtual Machine Platform* is off or waits for a restart, instead of failing in the
  import (#722).
- `omphys report` lost the table of fields out of range when the run had no other note (#706).
- Material library: the elastic constants of ten pure metals and of brass C26000, aluminium 6061-T6, Ti-6Al-4V and Poisson's
  ratio of stainless steel 304 come from public sources that can be opened. What changes most: titanium, 120.0 to 116.0 GPa and
  0.361 to 0.318; Ti-6Al-4V, 113.8 to 110.3 GPa, 0.342 to 0.31 and 6.7 to 7.26 W/(m K) (#710, #713).
- GUI: the end of the colour bar shows 0 when it is only round-off beside the other end (#702).
- A closed flow of a slow fluid in a wide domain no longer takes tens of linear solves now and then with several processes. The
  number that holds the level of the pressure is now as large as the equations it joins. The answers were right before (#750).

## [1.5.0] - 2026-12-29

**This version corrects results of earlier ones.** Look at *Fixed* if you used:

- `surface_to_surface` radiation in which something hides part of the view, an obstacle or a cavity that is not convex
  (0.1.0 to 1.4.0). In our tests a view factor was off by up to 14 % in planar 2D models and 1 % in 3D and axisymmetric
  ones, and more `rays` did not help. In closed cavities a correction takes most of it away; open ones
  (`ambient_temperature`) kept all of it. Run these models again;
- a solid with `formulation: mixed` held on every side, with `poissons_ratio: 0.5` and a stiffness that follows a field
  solved with it (1.3.0 to 1.4.0, wrong pressure).

`omphys-rf` (electromagnetic waves and cavity modes) is in the repository, but is not in the packages, the image or the
installers of this version.

### Added

- Radiation between surfaces (`surface_to_surface`) on curved cells, `mesh.geometric_order: 2`, in 2D, axisymmetric and 3D
  models: the view factors are those of the curved facets, a concave facet sees itself, and obstruction follows the curved
  sides. Net radiation between concentric circles, cells of 0.2 m: 1.8e-5 off, against 5.1e-3 with straight cells
  (ADR 0022, #685).
- GUI: on Windows, the button *Update* downloads, installs and tries a new version beside the one in use, opens it with the
  same model and then removes the old one. If something fails, or the program closes in the middle, the next start finishes
  the update or undoes it (ADR 0074, part 5; #680).
- The installation of a new version beside the old one, with a record that lets the next start finish or undo it (ADR 0074,
  part 4). `Install-Omphys.ps1 -EngineFile` installs and tries an engine without using it (#677).
- GUI: tells of a new version. It asks once, on the second opening, whether to check (once more if there is no answer), then
  checks at most once a day a list signed with the project's key, and shows a bar with what is new and how to update;
  *Help → Check for updates* checks at once. `OMPHYS_NO_UPDATE_CHECK=1` turns it off (ADR 0074, #674).
- Windows: *Help → Remove older versions...*, also offered at the start, removes earlier interfaces and engines. It always
  asks, and copies the user's files inside them to `Documents\Omphys\from-X.Y.Z` first (ADR 0074, #675).
- `Install-Omphys.ps1`: `-KeepOld`, `-RemoveOld`, and exit code 12: the new engine is in use, but an older one could not be
  removed (#675).
- Each release carries `omphys-update.json`, the list of its installers signed with Ed25519, and attestations of where its
  files were built. The author's command publishes it, after checking every file (ADR 0074, #668).
- `electromagnetic_waves`: the permittivity, the losses and the conductivity may follow the temperature. With
  `electromagnetic_heating` the wave and the heat are then solved in turns until they agree, in stationary and transient
  steps. Not beside a port, in a `matched_layer` or in `cavity_modes`, which refuse it with a reason (ADR 0072, #671).
- GUI: damped frequency and damping ratio in the table of modes and its CSV file; in Portuguese, the last known messages of
  the check and those about a decimal comma (#667).
- Expressions of material properties, state variables, events and region integrals read the components of a vector field,
  such as `velocity_x` and `diff(velocity_x, y)`; the last three also those of their own physics (#664).
- `pde` with `mass` and `damping`: damped modes about a stationary solution, with `prestress: previous`, for an equation
  that reads its own field (ADR 0051, #663).
- `electromagnetic_waves` warns when the model is under a ten-thousandth of the wavelength, where rounding errors soon spoil
  the field, and points to `electrostatics` and `electric_currents` (#657).
- A solid with `formulation: mixed` is solved in a monolithic group with physics that read it and that it reads, up to
  `poissons_ratio: 0.5`, linear and `incompressible_neo_hookean` (ADR 0037). Not yet with a `linear_solver` other than
  `direct`, with `dynamics: dynamic` or with a flow in the group (#641).
- A species that sites hold (`immobile_exchange`), and any state variable with `coupling: implicit` on heat or on a
  species, can be solved in a transient step with the flow that it drives, with `backward_euler`, a fixed or an adaptive
  step and either `coupling_strategy` (#655).
- GUI: the table of modes shows what the physics reports of each one, such as the quality factor of a cavity, and says
  *not available* where a mode does not have it. In Portuguese the names of the quantities and the marks of the modes
  are told in words, and so are the messages of `pde`, of the co-simulation and of the battery cells; the exported CSV
  keeps the names of the file (#653).
- Tutorial *A window in a waveguide* and the example `examples/rf/waveguide_window`: S11 and S21 of a PTFE plug from
  8 to 12 GHz, against the transmission line (#649).
- GUI in Portuguese: the problems of the model and the names of the fields in the results. What is not translated yet
  stays in English, and the tooltip keeps the original. A module translates its own messages in
  `locales/pt_BR.messages.json` (ADR 0073, #648).
- `cavity_modes`: the quality factor of each mode, from small losses in the materials and in the walls
  (`surface_impedance`), in total and for each kind (ADR 0072, #647).
- Example `examples/flow/thermosolutal_cavity`, how-to and verification of the buoyancy of a dissolved species, alone
  and with that of heat (#646).
- A physics can report quantities of its own for each real mode of an eigenvalue step, in the manifest, the table,
  `omphys run` and sweeps; `cavity_modes` gives the cells per wavelength of each mode, and a note when the mesh is
  too coarse (ADR 0051, #645).
- `manifest.json` has `engine.elements`: the family and the degree of the finite elements each physics
  was solved with, read from its spaces (#642).
- GUI: the whole window in Portuguese (#644).
- `omphys-rf`: physics `cavity_modes`, the natural frequencies and fields of closed cavities without
  losses, in 3D, through the `eigenfrequency` step (#638).
- How-to guide for `omphys-rf` (in development): from the model of a waveguide to its S-parameters,
  with phase and reference planes, metal losses, open ends (`absorbing` and `matched_layer`), heating
  of a load, choice of the mesh and how to check the result (ADR 0072, part 10) (#636).
- `omphys-rf`: `matched_layer`, regions around the others where a wave dies at any angle, for open
  space. With 12 mm and cells of 3 mm it sends back 8.1e-3 of the amplitude or less at angles from
  30 to 70 degrees, where the `absorbing` boundary sends back 0.07 to 0.48 (#634).
- GUI: a start page, with a new model in 2D, 2D axisymmetric or 3D, four examples that run and the
  last models; *File > Start page* brings it back (#629).
- `mesh.adaptive` takes events, global variables and several study steps, stationary and transient:
  one mesh serves every state, each physics has an estimate and a target in each step, and the
  manifest gives them under `steps` in each round (ADR 0071, #625).
- `omphys-multiphysics`: `electromagnetic_heating` gives the heat of the metal walls
  (`surface_impedance`) to the surface, on an outer boundary or on an interface with a metal in
  which only the heat is solved, and reports `electromagnetic_wall_power` (W) per wall; a run note
  says what is left out (ADR 0072, #627).
- GUI: the model is built in six steps (geometry, materials, physics, mesh, study and results), in a
  bar that says how far each one is; the tree shows the sections of the current step, with buttons
  for what goes in it, and *View > Whole model tree* brings the whole tree back (#624).
- Validation: ports and S-parameters of `omphys-rf` against mode matching and NGSolve, on two irises
  in a WR-90 guide from 8.5 to 12 GHz, one with a lossy filling; within 1.9e-3 with 0.2 mm cells at
  the edges, and 3e-5 with the filling and 1.5 mm elsewhere (#626, #632).
- `omphys-rf` (not on PyPI yet): the boundary conditions `absorbing` (first order, with a note on
  the estimated angle and the power sent back) and `surface_impedance` (a metal wall with losses),
  with `outgoing_power` and `wall_dissipated_power` (W) per boundary; a boundary with two conditions
  is refused (ADR 0072, #615).
- The `lu` blocks of a `fieldsplit`, the superposition and Maxwell force solves of electrostatics
  and the first acceleration of a mixed solid with inertia also repeat a factorisation that ran out
  of the memory MUMPS estimated (#616).
- The descriptions of the model file and of the modules in Portuguese, except radio frequency and
  electromagnetic heating, which are still changing (#617, #618, #619).
- The outline, the search, the forms, the results tables and the messages of the interface follow
  its language; a file written from a table keeps the English names of the columns (#622).
- GUI: icons in the menus, the model tree, the search and the bar, which now has new, open, save, undo, redo, add, check, run and stop; the area of science that a module declares chooses the icon of its physics; *Run > Check model* (F7) (#609).
- `mesh.adaptive` in a transient step takes `perfusion_damage: exponential` and `stasis` of `bioheat`. The error it leaves in the accumulated damage is not in the estimate, and `omphys validate` says so (ADR 0071, #613).

### Changed

- Site: titles of ordinary size on every page; they went up to 160 pixels (#678).
- Windows: `Install-Omphys.ps1` installs the new engine beside the old one, as `Omphys-X.Y.Z`, and tries it before using it.
  Only then does it remove the old one, after copying the files kept inside it to `Documents\Omphys\from-X.Y.Z`. If a step
  fails, the old engine is still in use (ADR 0074, #675).
- `Install-Omphys.ps1 -Uninstall` removes every Omphys engine, or the one of `-Version`; `-InstallLocation` gets a folder for
  each engine (#675).
- Windows: the interface has one shortcut, *Omphys*, without the version. It belongs to the version installed last, and an
  icon pinned to the taskbar follows the updates (#631, #675).
- A release is a draft until it is signed, and an installer that fails holds it back. Once published, its files no longer
  change (#668).
- Benchmarks: the hydrogen permeation case gives the whole flow curve in one run
  (`output.boundary_series`), with the same flows as before; the weekly open-reference workflow also
  solves the Petri dish (example parameters) with Gmsh and scikit-fem, on three meshes (#640).
- GUI: after a run that ends well, the window passes to the *Results* step, unless the model was
  edited meanwhile or the cursor was put in a field of the form (#639).
- Monolithic groups of flow and heat in very wide domains no longer stall on poor linear solutions: a
  factorisation that delays many pivots (4 % of the rows or more) is tried with the fields scaled to
  the same size, and stays so if that leaves far fewer. A cavity of 1 km takes 4 linear solves instead
  of 30; ordinary flows keep the same bits. A matrix that is singular only with those scales is now
  factorised as given (#633).
- GUI: the 3D view takes the background of the theme, and the regions have colours that are seen in
  both themes and told apart with colour blindness (#635).
- The validation warns of a field that an interval, a rectangle or a box ignores, such as `radius`
  (#635).
- GUI: a physics folds its options, and its initial values when no step is transient; what is filled
  in stays open (#624).
- GUI: the view is in the middle and the forms on its right. The menus are *File*, *Edit*, *View*,
  *Run* and *Help*; *Add* and *Geometry* are under *Edit*. *Problems* and *Log* start hidden, and the
  foot of the window counts the errors and what is missing. The guide has a table with the new place
  of each command (#629).
- Clearer English descriptions of the geometry sources, the solid, Joule heating, thermal expansion
  and the ambient temperature of an enclosure (#617, #618, #619).

### Fixed

- **Radiation between surfaces with an obstacle in the way gives different results** (`surface_to_surface`, flat
  facets; every version from 0.1.0 to 1.4.0). The two ends of the rays depended on one another, so more `rays` did not bring
  the visible fraction to the exact one, and planar 2D models weighted the rays with the kernel of 3D. Raw view factors with
  16 / 256 rays, one circle around another: 2.3e-3 / 2.1e-3 off, against 9.1e-2 with either. In closed cavities the correction
  of the factors already took most of the error away; open ones kept it. In a few coarse cases the default 16 rays are now a
  little further off: raise `rays`. Some closed cavities were also refused as open. Surfaces with nothing between them do not
  change; stored view factors are computed again once (ADR 0022, #688).
- On Windows, programs started by name are found again after Gmsh was used: Gmsh cut the `PATH` of the process (#683).
- An older version that cannot be removed no longer keeps an update open for ever: after three starts Omphys says so once and
  leaves it to *Help → Remove older versions...* (#683).
- Docker mode (FreeCAD add-on and GUI): a working folder with a colon in its name now works on Linux and macOS (#682).
- `omphys-runner`: `EngineRun.command` is the command that runs; in docker mode it named another container (#682).
- An icon pinned to the taskbar goes back to the version that stays also when the one removed has no uninstaller (#677).
- The value of a `diffusion` source of species and the `enthalpy_flow` of an `advection` of heat, given in part of the
  regions, are read in those regions only. Where the value does not exist in the others, the species did not converge, and
  the heat ended without an error but with an `enthalpy_flow` that was not a number; its temperature was right (#673).
- An axisymmetric solid in a segregated group, and a physics solved on its own by Newton's method, use the Jacobian of their
  own residual, as monolithic groups do since #662: a linear solid with a
  periodic condition or an elastic interface takes 1 iteration where it took up to 14. The field of a
  linear solid in such a group changes by 2e-5 or less, under a hundredth of the error of the mesh (#672).
- A material property given as an expression with no value outside the regions of its material, such as `1 / temperature`
  where the temperature is solved in part of the regions only, stopped the run as if Newton's method did not converge. It is
  now evaluated in the regions of its material only. No wrong result was found: the runs stopped (ADR 0045, #669).
- GUI: `0,5` typed alone in a list of values became 0 and 5. It stays as typed, and the field asks for `0.5` or `0, 5` (#667).
- `omphys validate` refuses `prestress: previous` in a linear `pde` with `mass` and no damping, which the run refused only
  after the stationary step (#670).
- `pde` with `mass`, `damping` and a coefficient that varies in time takes `prestress: previous`, with the modes at the end of
  the step before; the check refused what the run asked for (#670).
- A monolithic group of an axisymmetric model whose data vary in space converges as a plane one: its Jacobian is
  integrated with the quadrature degree of the residual. It took up to 9 iterations where 2 do, or stopped with an error;
  the results were not wrong (#662).
- `omphys validate` refuses a stiffness-proportional Rayleigh damping with `prestress: previous` and a periodic constraint,
  which the run refused only after the stationary step (#663).
- **Wrong pressure without an error** in 1.3.0, 1.3.1 and 1.4.0: a solid with `formulation: mixed`, held by prescribed
  displacements on every side and solved in the same step as a field that its elastic constants read, with
  `poissons_ratio: 0.5` and a stiffness that is zero where that field is zero (such as one proportional to the temperature).
  With a ratio that is 0.5 only there the displacement was wrong too. Whether the pressure has a free level is now decided
  with values the field may have and confirmed with the solution; the run stops where it cannot be told (#658).
- `tanh` of an argument above 710 has a derivative: a monolithic group with a flow at a cell Péclet number above that, or a
  steep `tanh(...)` of a field written in the model, no longer stops Newton's method (#659).
- A state variable whose rate or maximum reads a field solved on other regions is refused by `omphys validate`, with the
  place in the file. Such a transient run used to stop with an error of the finite element library (#655).
- GUI: the list of steps of the results no longer cuts a mode with its frequency (#653).
- In `eigenvalue`, `eigenfrequency` and `buckling` steps the notes of every physics reach the run. In `eigenvalue` steps
  one says that the mesh is too coarse for the velocity that carries the field, where the decay rates may be far off
  (25 % at a cell Péclet number of 2 and 81 % at 4 in a 1D case with elements of degree 1); 1.3.0 to 1.4.0 dropped it.
  `species_transport` has the note too (#650).
- `omphys run` and the run report name all the elements of a flow and of a mixed solid, those of the
  pressure too, and the right family for `omphys-rf` (#642).
- A coupled group with a flow whose sources cancel at every point (equal and opposite buoyancies of
  heat and of a species) converges in two iterations: each source is now a term of its own in the
  size its residual is judged by. It took hundreds of iterations with
  `coupling_strategy: monolithic`, or stopped with an error (#643).
- GUI: 3D results are drawn in exactly the colours of their scale, in the view, saved pictures and
  videos; a light darkened the faces, in 1.1.0 to 1.4.0 at least. The numbers were right. The edges
  now show the shape (#639).
- GUI: messages write units as the fields do, `W/(m^2*K)` (#639).
- GUI: a fine mesh no longer hides the colour of its region, and the form of a primitive shows only
  the fields it takes (#635).
- `mesh.adaptive` in a transient step: the solution of a quasi-static physics at the start of the
  span now counts in the estimate. In 1.4.0 a state that is on only at the start, such as the first
  pair of switched electrodes, got no small cells near it. The estimated errors of quasi-static
  physics change a little (#625).
- GUI: a description of several lines in a form was drawn at the height of the previous one, which
  cut its letters (#624).

## [1.4.0] - 2026-12-28

### Added

- Interface in other languages: *View > Language*, with the titles of the core and the modules in Portuguese; the rest is in progress. A module brings its own translations (`ModuleManifest.locales`), and `model_schema(modules=True, language=...)` returns them (ADR 0073, #612).
- The documentation address opens an official page, in English and Portuguese, with features, gallery, validation, download and contact; the index of the documentation is now `documentation.html` and the other addresses are the same (#582).
- Damped modes take `around` and bodies that nothing holds, whose rigid motions come at zero, for a `pde` with `mass` and `damping` and for a prestressed solid: `damped: true` takes `prestress: previous`, with the stiffness-proportional damping of the unloaded body, as in transient steps (ADR 0051, #604).
- `omphys-multiphysics`: coupling `electromagnetic_heating`, the losses of a time-harmonic wave as a source of heat, with an optional `duty_factor`. It needs the physics of `omphys-rf`, which is in development and in no release, and reports `electromagnetic_power` per region. `omphys-rf` gives `dissipated_power_density` and `dissipated_power` (ADR 0072, #607).
- For module authors: a coupling role may carry a `hint`, said when the physics bound to it does not solve its fields (#607).
- GUI: the search of *Add* also finds by the words an engineer uses ("voltage", "fan", "clamped"). A module declares them as `synonyms` of a physics, a boundary condition, a source or a coupling, in the schema as `x-omphys-synonyms` (#608).
- GUI: *Add → Search...* (Ctrl+K) finds what to add by title, name in the file, area of science, kind or description, for every physics and study of the model. What the model cannot take is listed with the reason (#606).
- The complete JSON Schema has the description of each physics, and its form shows it (#606).
- The direct solver scales the fields of a system to the same size when its factorisation outgrows the memory estimated for it, before it asks for more memory. Flows in wide domains with a low viscosity now solve on finer meshes. The solution, its residual and the tolerances are those of the system as given, and `engine.notes` says when it was done (#591).
- Titles for what a person reads: a module may give a `title` to what it declares, `choice_titles` to an option and an `area` to a physics; without them they are made from the name. The complete schema has them in `x-omphys-title`, `x-omphys-titles` and `x-omphys-areas`, and the GUI shows them, with the type in grey beside the name the user gave. The names of the model file do not change (ADR 0036, #596 and #597, merged with #599).
- The table of a parameter sweep has the region quantities (integrals and aggregates over regions, energy, force on a body, lesion volume): `region.<physics>.<quantity>.<region>`, and `total.<physics>.<quantity>` for one of the whole physics (#595).
- `mesh.geometric_order: 2` together with `mesh.adaptive`: the mesh is refined with straight cells and each round is solved on cells that follow the curved sides. With elements of degree 2 the error was 2.4 to 3.7 times smaller with about as many unknowns; a note suggests the option where it helps (ADR 0062, #592).
- `damped: true` in an `eigenfrequency` step uses the Rayleigh damping of the physics: each undamped mode also gets its damped frequency, damping ratio and complex eigenvalue. The default is `false`, the undamped modes as before; a note says that the damping is not used, and names the key (ADR 0051, #589).
- `omphys-rf`, in development and in no release: the physics `electromagnetic_waves`, the electric field at one frequency in 3D (Nédélec elements, materials with losses, perfect electric and magnetic conductors, impressed currents). A run notes the cells per wavelength and says when the mesh is too coarse. Ports of a rectangular guide in its TE10 mode give the S-parameters and the power in other modes (ADR 0072, #583, #594, #598).
- Damped modes: an `eigenfrequency` step of a `pde` with `mass` and `damping` gives the complex eigenvalues, damped frequencies and damping ratios, with the shapes as real and imaginary parts (ADR 0051, #584).
- A direct factorisation that runs out of the memory MUMPS estimated is repeated with twice as much, at most three times, and `engine.notes` says so; the pivoting and the tolerances do not change. It happened to a slow flow of low viscosity in a wide domain. If it is not enough, the error says what happened (#581). Linear time steps and the first acceleration are repeated too (#590).
- `formulation: mixed` takes `dynamics: dynamic`, for `linear_elastic` and `incompressible_neo_hookean`, up to `poissons_ratio: 0.5`, alone and in a segregated group with `thermal_expansion`: second order in time for the displacement and the pressure. `omphys validate` refuses `spectral_radius: 1` where the constraint changes in time, and stiffness-proportional damping. It warns, and so does the manifest, that with a support that moves or a coupling the pressure of the first steps, and with it the normal stresses and the reaction forces, may be wrong (ADR 0037, #579).
- The Windows installer of the interface also puts a shortcut on the desktop; the uninstaller removes it (#576).
- `mesh.adaptive` in a transient step (ADR 0071) takes `bioheat`, `species_transport`, `pde` (first order in time or quasi-static), `electric_currents`, `electrostatics` and the quasi-static linear solids, alone or together, also through `joule_heating` and `thermal_expansion`, one way and both ways. Each physics has its own error and has to reach the target. `formulation: electroquasistatic` and `perfusion_damage` are refused there (#577).
- Omphys has its own icon, an O crossed by a wave: on the windows of the GUI and in the taskbar of Windows (which showed Python's icon), on the Start menu shortcut, the installer and the uninstaller, in the documentation, and on the solver of the FreeCAD add-on (#573).
- For module authors: forms with a real and an imaginary part (`ComplexPair`, `complex_blocks`) solved as two real fields, and `FieldForms(symmetric=True)`, which factorises a symmetric block matrix as LDL^T without its stored zeros (898 to 376 MB of factors in an H(curl) case with 41 060 complex unknowns). For the high-frequency module of ADR 0072 (#575).
- Fields in H(curl) and H(div) (Nédélec and Raviart-Thomas elements) are written to XDMF, VTX and VTK through a discontinuous Lagrange copy of their degree, exact on straight cells; on curved ones a note says that it is interpolated. No physics uses them yet: they are for the high-frequency module of ADR 0072 (#572).
- A flow with periodic sides is solved in a segregated coupled group with the heat or the species it carries, stationary or transient (buoyancy or one way). A `monolithic` group with periodic constraints is still refused (ADR 0052, #569).
- `mesh.optimize: true` improves the worst tetrahedra of a 3D mesh once it is made, with the Netgen optimiser that comes in Gmsh. The surface mesh does not change, so boundaries, interfaces and periodic sides stay as they were. Off by default: meshing takes 3 to 6 times the CPU, and the number of cells may change. 1D and 2D models and ready-made meshes are refused. The `poor mesh` warning names the key where it would act (#570).
- GUI: what an interface of a co-simulation reads and writes, and the details of an implicit `exchange`, have fields of their own, with buttons to add and remove data; no YAML is needed (#565).
- Energy balance: `prescribed_work_J` (`prescribed_work` in a `pde`), the work of the prescribed values that move, and `work_of`, what the work counts, in `engine.dynamics` of the manifest (#560).
- Adaptive mesh in a transient step (ADR 0071, proposed): `mesh.adaptive` takes a model with one transient step of `heat_transfer`. One mesh serves the whole step, refined where the error of the mesh, summed over the time, is. The error of the time steps is not estimated, and `omphys validate`, the run and `manifest.json` say so. It pays for layers, corners and sources that stay in place; a source that moves gains little or nothing. Example: `examples/thermal/oscillating_wall` (#564).
- A hyperelastic solid with inertia (with `thermal_expansion`) and a `pde` with `mass` and terms nonlinear in its own field are solved in a coupled group, `segregated` or `monolithic` (ADR 0028). The manifest says `nonlinear` and `energy_conserving` for coupled members too (#556).
- `laminar_flow` takes periodic constraints on its own, in stationary and transient steps, by a translation or a rotation: the velocity and the pressure are the same on the two sides, and a `body_force` stands for the mean pressure gradient. Verified against exact flows, a manufactured solution and the published permeability of an array of cylinders. Antiperiodic sides, coupled groups and sides without the same nodes are refused (ADR 0052, #554).
- `thermal_expansion` of a solid with `material_model: incompressible_neo_hookean` (`formulation: mixed`), up to `poissons_ratio: 0.5`, in 3D, axisymmetric and plane strain, with the temperature of an earlier step, of the same step or of a segregated group (ADR 0037, #555).

### Changed

- Eigenvalue steps repeat a factorisation that ran out of the memory estimated, as the other steps do (#604).
- `mesh.optimize: true` with `mesh.adaptive` now improves every refined 3D mesh, not only the first one, between the same boundaries and interfaces. On eight cases with exact solutions the same true error took 23 to 75 % fewer unknowns, and the estimated error was closer to the true one. With first-order elements it often takes longer than it saves. `engine.adaptive.optimized_meshes` counts the meshes that changed (ADR 0062, #600).
- GUI: menus, the model tree, forms and results show names in words ("Heat transfer"); the tooltip has the name used in the model file (#585, merged with #587).
- GUI: what a model still lacks is "missing", apart from errors, and says what to do; the words of the check are in the tooltip (#586, merged with #587).
- GUI: short forms. Settings most models leave alone are under "Advanced"; a material shows the properties the model reads and those it has, and "Show all" has the others (#587).
- JSON Schema: `x-omphys-advanced` marks the fields a form may fold away; `equation` must be empty for a physics that the model does not configure, as `omphys validate` already required (#587).
- The flows of a physics are offered by name where a co-simulation sends a `flux` in the GUI. A module declares them with `boundary_flows` in `PhysicsInterface` or `ConfigurablePhysics`, and a type of co-simulation declares what its data take with `read_flags` and `flux_forms` in `CoSimulationKeys`. All are optional, `omphys schema --modules` lists them, and what `omphys validate` accepts does not change (ADR 0053, #578).
- `work_J` (`work` in a `pde`) counts the reactions of prescribed values that move and, in hyperelastic solids, the follower pressure, alone and in a coupled group. With `spectral_radius: 1` the energy balance closes in those cases too (#560).
- A linear solve of a flow with periodic sides checks its residual as the other flows do, field by field and relative to the terms of the equations (#561).
- A `.msh` file of the format 4.2, which Gmsh 5 writes by default and the Gmsh 4 of Omphys does not read, is refused by `omphys validate`, the run and `omphys cad` with the way to save it again (#559).
- The reaction forces of a solid with inertia, and the flows of a `pde` with `mass`, are those the time step balanced, at the instant given with them (α_f Δt before the end of the step) (#556).
- `mesh.adaptive` with several physics was measured in 3D and axisymmetric models, and close to a thermal runaway, where the estimate on a coarse mesh may be far below the error; the reference says so. The warning of a run that stops at a limit says when the solution has no positive energy to compare with (ADR 0062, #553).

### Fixed

- Interface: a number typed with a decimal comma, or with a point where the system uses a comma, is no longer written as another number (`1,5` became 15; `0.5` became 5 with the system in Portuguese; 1.1.0 to 1.3.1). The text stays, the field is marked and the message says to use a point, also in `omphys validate` (#610).
- GUI: the list of probes calls a physics by its title unless the user named it (#608).
- GUI: the box of a unit shows the whole unit, whatever the font, and *Field* in the results calls a physics by its title unless the user named it (#606).
- GUI: until the first preview, the geometry view says why it is empty (being built, no geometry source, refused) instead of always asking for a geometry source (#593).
- An `eigenfrequency` step of a solid with Rayleigh damping now says that the damping is not used and that the frequencies are the undamped ones; up to 1.3.1 it did not (#584).
- A step of a solid with `formulation: mixed` that follows another step no longer stops with an internal error (#579).
- `bodies` and `options: {maxwell_force: conductors}` of `electrostatics` with `mesh.adaptive`: the run stopped with an error after the first refinement (1.1.0 to 1.3.0) (#566).
- Floating conductor in a co-simulated transient step: the note of its potential at the first instant was the one for external data equal to zero. The solution was right (1.3.0) (#566).
- GUI: clearing the last optional key of a block no longer drops the blank lines and comments after the block (#565).
- Co-simulation with inertia and adaptive steps: a rejected step left its work, dissipation and internal work in the energies of the manifest. The fields were right (#560).
- `manifest.json`, `sweep.json` and `uq.json` are standard JSON: a number that is not finite (the relative error of an adaptive mesh whose solution has no energy) is `null`, no longer `Infinity` or `NaN`. A sweep's table leaves such a result out, and the GUI, the report and the FreeCAD summary read it (#558).
- The reaction forces of a solid with inertia solved alone left out the inertia and the damping (up to 0.4 % of the peak in a shaken bar) (#556).
- Adaptive steps with `spectral_radius: 1` and a prescribed value that moves in time no longer shrink without end (#556).
- `joule_heating` into `bioheat` no longer stops after solving when a heated material has no constant `density`: the output `specific_absorption_rate` is left out, with a note that names the regions (#553).
- Notes that a physics leaves while computing its derived fields reach the manifest (#553).
- An incompressible body held all around, in a segregated loop, is refused only if its thermal expansion does not fit at the final temperature, not at the first sweep; affects 1.3.0 (#555).

## [1.3.1] - 2026-12-27

### Fixed

- In a coupled group with inertia (`dynamics: dynamic`, or a `pde` with `mass`), a step solved more than once for a state variable with `coupling: implicit` on a physics without a time derivative started again from the velocity, acceleration, work and dissipation of the previous solve, not from those of the start of the step. The motion was wrong, without a warning: up to 3.3 times the displacement and 4.8 times the kinetic energy in the measured case. Affects 1.0.1 to 1.3.0; `coupling: explicit` was right (#560).

## [1.3.0] - 2026-12-27

### Added

- Transient steps of a `pde` with `mass` (second time derivative), by generalized-alpha: with `damping`, `absorption`, convection and nonlinear terms, an initial rate (`<field>_rate`), fixed or adaptive steps, alone or in a coupled group. The manifest lists its energies in the unit of the equation (`energy_unit`) (ADR 0026, ADR 0028, #544).
- `omphys validate` warns of false negative buckling factors of `saint_venant_kirchhoff` from a Poisson's ratio of 0.40 (ADR 0051, #544).
- `thermal_expansion` takes a `linear_elastic` solid with `formulation: mixed`, up to `poissons_ratio: 0.5`, in 3D, axisymmetric and plane strain; such a solid is also solved in segregated groups with other physics. An incompressible body enclosed on all sides is refused with the difference of volumes (ADR 0037, #540).
- `mesh.adaptive` takes several physics in a stationary step, in a chain or coupled both ways, with the couplings `joule_heating` and `thermal_expansion`. Each physics is measured against its own solution and has to reach the target; `manifest.json` lists them in each round. A note says when a physics has richer elements than those of a field it reads, since the estimate leaves out the error it inherits (ADR 0062, #542).
- `mesh.adaptive` takes a Poisson's ratio tabulated in a temperature (#542).
- `omphys validate` warns of a `buckling` step of `neo_hookean` in the displacement form with `poissons_ratio` of 0.33 or more, which may give false negative load factors at finite strains, and points to the mixed form (ADR 0051, #539).
- Periodic conditions on curved cells (`mesh.geometric_order: 2`), also from mesh files of second-order cells, when the two sides have the same nodes. An array of cylinders with P2: relative error 2.7e-7 instead of 4.4e-4 with straight cells. Sides meshed apart, and fields of degree 3 where an edge bulges out, are refused with a message (ADR 0052, #536).
- A flow and the physics it carries can be solved by `coupling_strategy: monolithic`: one Newton's method for the velocity, the pressure and the other fields, in stationary and transient steps (`backward_euler`, `bdf2`), with the direct solver. A side-heated cavity takes 8 iterations at a Rayleigh number of 1e5, where the segregated loop takes 95 sweeps, and is solved at 1e6 (ADR 0033, #534).
- Buckling of `incompressible_neo_hookean` with `formulation: mixed`: a `buckling` step solves the indefinite problem in displacement and pressure, keeps the real load factors and notes the complex pairs left out (ADR 0051, #533).
- Periodic conditions on every geometry that Gmsh builds (ADR 0052, #532): combined shapes, round primitives, CAD files and FreeCAD documents get matching meshes on the two sides, with several faces per side, holes, curved sides, rotations and two or three directions. `geometry.periodic` in `manifest.json` counts the faces that match.
- Decay rates of a field carried by a flow: `eigenvalue` steps of `heat_transfer`, `bioheat`, `species_transport` and a `pde` with `convection` solve the non-symmetric problem. Complex pairs are given as two modes with their oscillation frequency; the manifest and the table have an estimate of the solver's error, and modes beyond double precision are flagged `sensitive` (ADR 0051, #530).
- Verification of the loaded roller, prestressed modes and buckling in 3D and axisymmetry (#530).
- A flow and the heat or species it is coupled with can be solved together in a **transient** step, both ways (buoyancy, viscosity of the temperature) or one way (the readers follow the flow at every instant), with `backward_euler` or `bdf2`, and with `adaptive` steps for `backward_euler`. `bdf2` is available for the other physics only in such a group. `omphys validate` refuses what the scheme does not advance yet: with `bdf2`, state variables, contact interfaces and adaptive steps; implicitly coupled state variables; inertial solids (ADR 0033, #531).
- The run warns when the temperature leaves the table of a material's thermal expansion coefficient in `thermal_expansion` (#528).
- `CouplingInterface.model_rules`: a coupling can check its setup against the whole model, as a physics does. A co-simulation participant may offer `check_files(model, folder)`, which `omphys validate` calls without the coupling library (ADR 0018, ADR 0053, #527).
- A flow may depend on what it carries, in a stationary step: `body_force`, `gravity` and `dynamic_viscosity` of `laminar_flow` read the temperature or a concentration (natural convection, a viscosity that falls with the temperature), solved with the heat and the species as one segregated group. Verified against de Vahl Davis (1983) up to a Rayleigh number of 1e5. New example `flow/heated_cavity` and how-to "Couple a flow with the temperature it carries" (ADR 0033, #526).
- Solid mechanics: Young's modulus and Poisson's ratio may be tables or expressions of the temperature (or another scalar field that another physics solves), in the same step or an earlier one and in quasi-static transient steps, with or without `thermal_expansion`, also with elastic interfaces, hyperelastic and mixed solids, natural frequencies and buckling (#525).
- The run warns when the field of another physics leaves a material table, such as an electrical conductivity in the temperature (#525).
- `elastic_interface` in transient steps without inertia (ADR 0020): the bonded solid is in equilibrium at every instant, with loads and stiffnesses that vary in time, alone or with `thermal_expansion` in the step of the heat, with or without `thermal_contact` on the joint. Joints with inertia are still refused (#519).
- GUI: a FreeCAD document (`.FCStd`) as the geometry, without YAML. After the import, its solids, groups and named faces are listed to become regions and boundaries, those that cannot be used with the reason; the form has a field for each name and for each cell of a Spreadsheet that a model can set. A model that sets cells is shown in the 3D view only when asked (F6), as FreeCAD may have to open the document. New `api.freecad_document` lists what a document has (ADR 0067, PR 3, #522).
- `electrostatics`: `floating_potential` is solved in transient steps, at each instant, alone, with a constant thin dielectric layer and in coupled groups; its `charge` may be an expression or a table of the time (#521).
- FreeCAD add-on: the amplitude of a displacement, force or pressure constraint is a time table in a transient analysis, as for the thermal loads, so that large loads can be applied little by little (#517).
- A type of co-simulation can declare its keys (`CoSimulationKeys`, with `SettingSpec` for a text, a choice or a number and `ParameterSpec` for a quantity). `omphys schema --modules` lists the installed types and the keys of `precice` and `battery_cell`, and the GUI shows them as fields with lists and units, with the optional ones in the *Add* menu. A type that declares nothing works as before; `schema_version` and what `omphys validate` accepts do not change (ADR 0053, #515).
- FreeCAD add-on: the solver object offers the solid's `Formulation` (displacement, mixed), for nearly incompressible and incompressible materials; Check names the properties such a material needs (#513).
- Thermal stress across elastic interfaces: a solid with `elastic_interface` takes the `thermal_expansion` coupling in stationary steps, with the heat solved in the same step or in an earlier one. With a `thermal_contact` on the same interface the temperature jumps too, and each side expands with its own. `thermal_expansion` also takes a temperature that jumps under a continuous solid (ADR 0020) (#511).
- For modules: `PhysicsInterface.model_rules`, rules that are given the whole model, the setup and the step, and `CouplingInterface.supports_contact`, which declares whether the terms take a field that jumps on an interface. Both are optional; a module that declares neither works as before (#510).
- GUI: the output, verification and co-simulation blocks are added without YAML: each key of `output` and any number of region integrals, the manufactured solution to verify, and the types of co-simulation that fit the model, with an interface and the keys the type needs. Region integrals and interfaces are nodes of the tree, renamed and removed like the others (#509).
- A run warns when a field leaves a table that a coupling reads, at the start or at any accepted time step, as it does for the tables of materials. The FEniCSx terms of a coupling declare them with the optional method `tables` (`CouplingTable`), and the entry in `warnings` of the manifest has `coupling` in place of `material`. `reactions` declares its tables of rate constants (ADR 0024, ADR 0064; #507).
- FreeCAD add-on: the solver object offers the solid's `MaterialModel` (linear elastic, Saint Venant-Kirchhoff, neo-Hookean, incompressible neo-Hookean) and `StressField` (continuous, discontinuous), with the choices the solid module declares; neither is written when it is the default, so older documents give the same model (#508).
- A solid whose supports leave a rigid motion free is refused with a message that names the parts, the motion and what to add; before, the direct solver could return a meaningless displacement without a warning. `omphys validate` already refuses a stationary or quasi-static solid when no condition holds a translation. A motion held by almost no stiffness, or a free rotation of a hyperelastic solid, gives a note (#502).
- `omphys-chemistry`: rate constants that depend on the pressure or on collision partners (falloff, chemically activated, P-log, Chebyshev, third bodies), taken by `python -m omphys_chemistry` at one `--pressure` and one `--bath` composition. A third body keeps Arrhenius's law; the others become tables of ln k over a `--table-range`, with the interpolation error measured and written in the reaction file (format 2; format 1 is still read). `omphys validate` warns of a constant temperature outside the tables, and a run reports the volume outside them (`outside_rate_tables`) (#504).
- GUI: *Rename...* (F2) also renames parameters, state and global variables and probes, wherever the model reads them: `$name` values, expressions (whole names only, not units), tables, the sweep, events, `region_aggregates` and results asked for by name. Comments and layout stay, and one Undo takes it all back (#499).
- `omphys-battery`, `omphys-chemistry` and `omphys-cosim` are published on PyPI from this release, as previews, and are in the engine image and the installers. The programs they work with stay optional: `pip install "omphys-battery[pybamm]"`, `pip install "omphys-chemistry[cantera]"`, and preCICE from conda-forge (#494).
- `electrostatics`: `thin_dielectric_layer` in transient steps, solved at each instant with the thickness and permittivity of that instant, and together with `floating_potential` and `terminal` (capacitance matrix) (ADR 0049) (#498).
- `omphys-solid`: `elastic_interface` joins two regions by linear springs (`normal_stiffness`, `tangential_stiffness`, N/m³), so the displacement jumps at the interface: a bonded joint that resists tension as it does compression and never opens. Linear elasticity, stationary steps, plane strain, plane stress, axisymmetric and 3D. The core now solves vector fields that a contact condition breaks (ADR 0020) (#495).
- GUI: couplings, constraints, probes, state and global variables, events and parameters are added without YAML; the roles of a coupling are filled where only one physics fits. Conditions, sources and steps move up and down (Alt+Up, Alt+Down). Coordinates are typed with commas (#497).
- GUI: Enter in the list of names picks all the names selected, as a rectangle on the 3D view does (#497).
- The geometry preview (`api.preview`) lists the sides of shapes that hold each face (`GeometryPreview.faces`, `FaceSides`): every outer face, named by a boundary or not, the faces between two regions, and the aligned sides that a union merged (ADR 0066, stage 1). The schema of a shape says which primitives take each field (`x-omphys-primitives`).
- GUI: build the geometry from shapes (ADR 0066, stage 1): add, edit, rename and remove shapes, combine them by union, difference and intersection, and name a boundary by clicking its faces. Everything is written in the model file, one step to undo each. Rename and combine reach every name in the model, the `bodies` of a physics included.
- Geometry from shapes: a shape takes `rotate` (angle, center and, in 3D, axis), `mirror` (normal, point), `move` and `repeat` (count and step, or count and angle around an axis; a list of two makes a grid), applied in this order. The sides go with the shape: `plate.xmax` of a turned plate is the side that was at the highest x. `hole.outer` of a repeated shape is that side of every copy, and `hole[2].outer` of one. Angles carry their unit. A transformation that takes a 2d_axisymmetric section across the axis is refused at its key (ADR 0066, stage 2).
- GUI: a shape can be rotated, mirrored, moved and repeated (along a line, around an axis or in a grid) in its form; a click on a copy names its own side (`hole[2].outer`), and a shape can be hidden in the 3D view (ADR 0066, stage 2, #436).
- `omphys validate` warns when a temperature or concentration has too high a degree for the flow that carries it (degree 2 on a P2-P1 flow), saying what is then only approximate and which degrees make it exact; so far only a note of the run (ADR 0063).
- For module authors: `SourceType.carrier` (`CarryingVelocity`) declares the velocity by which a source carries the field of its physics.
- Co-simulation through regions (ADR 0065, PR 1): an interface of `co_simulation` may name `regions` instead of `boundaries`, for a program without space that exchanges one number per quantity. What it reads is the same in all its regions, and the sources of its physics there read it by name. Allowed on `2d_axisymmetric` models, which are still refused for interfaces of boundaries. For module authors: `ExternalScalar` and `RegionExchange` (volume of the regions in the mesh, mean of a field, uniform density of a total, a call on process 0). The type `precice` refuses `regions`.
- New module `omphys-battery` (ADR 0065, PR 2; not on PyPI yet): a lithium-ion cell heats regions of a transient `heat_transfer` model and follows their mean temperature (`co_simulation` of type `battery_cell`). Models `SPM`, `SPMe` and `DFN` with a published parameter set and a constant current, on `2d_axisymmetric` and `3d` models with backward Euler. Voltage, state of charge, heat and mean temperature go to a CSV file and the manifest; a voltage limit ends the run and keeps the results so far. The cell is solved by PyBaMM (extra `omphys-battery[pybamm]`), with its usage data turned off; `omphys validate` does not need it (#437).
- An interface of regions of `co_simulation` accepts the short `read: {q_cell: W/m^3}`, and the files a co-simulation writes are listed in the manifest (ADR 0065, #437).
- `omphys-chemistry`, reacting models verified in simulations (ADR 0064, PR 2; not on PyPI yet): a closed box against Cantera's reactor, a manufactured solution with two species and the temperature, a reversible reaction with diffusion in a slab, the balances of elements and heat, and Robertson's problem against its published reference. Example `examples/multiphysics/exothermic_slab`, the guide "Use a reaction mechanism" and the theory page "Reaction kinetics", with the cost by number of species (#438).
- `omphys-battery` (ADR 0065): `exchange: implicit` repeats each time window until the cells were solved at the temperature it ends with; `current` may be a table in time; a model may have several independent cells, each with its regions, current and table of results. `omphys validate` refuses a region where the heat of a cell would enter twice (#443).
- `omphys-battery`: `at_limit: stop` ends a run normally when a cell reaches a voltage limit, with the manifest and the instant of the cut; an error stays the default. A co-simulated participant may now end its step before the span (#444).
- `omphys-battery`: the manifest has the largest difference of temperature inside each cell, and the notes of the run give it from 1 K on. Example `examples/multiphysics/battery_discharge` (an LG M50 cell discharged at 1C to its voltage limit), a comparison with the open measurements of Chen et al. (2020) at C/2, 1C and 1.5C, a how-to and a theory page (ADR 0065, PR 4, #448).
- Shapes from an outline (ADR 0066, stage 3): `polygon` and `profile` (lines and arcs, with named sides) in 2D and axisymmetric, `extrude` and `revolve` in 3D. An outline that is open, crosses or touches itself, or crosses the axis of a `revolve`, is refused at the point or segment (#442).
- GUI: the outline of a shape is edited in a table, with a drawing that follows the typing; the boundaries follow the sides when a corner is added or removed, or a side is named (#445).
- `omphys.interfaces.outlines.outline` reads an outline for a drawing, without Gmsh (#445).
- Documentation: a [Performance](docs/explanation/performance.md) page with the measured series of ADR 0055 (6048 runs on a four-core notebook): wall time by phase, what Omphys adds to plain FEniCSx, direct against iterative solver, and MPI scaling. The summary and the plots are in `benchmarks/performance/results/`.
- `geometry.source.mesh` reads XDMF 3 meshes (`.xdmf`), such as dolfinx and meshio write, with the data in HDF5 (needs h5py, optional) or as text. Regions and boundaries are the values of integer cell arrays or the `MeshTags` of dolfinx (ADR 0060, #454).
- Schema migration (ADR 0056): files of an older `schema_version` are read as the current one, in memory, with a warning, and `omphys migrate` rewrites them keeping comments, order, line ends and encoding (`--check`, `--diff`, `-o`, `<file>.bak` by default, `--no-backup`, several files). `omphys run --strict` refuses them instead. `manifest.json` records the version read and the one used (`model.schema_version`). Modules may version their own blocks (`ModuleManifest.schema_version`, entry points `omphys.migrations`, the `schemas:` map). Only version 1 exists, so no file needs migration yet. `ruamel.yaml` is now a dependency of the core (#453).
- FreeCAD documents as a source of geometry (`geometry.source.freecad: part.FCStd`, ADR 0067), read from the file without FreeCAD: regions by the labels of solids, bodies or groups, boundaries and interfaces by `SubShapeBinder`, `plane` or `box`. Objects that FreeCAD could not compute or did not recompute, links, and binders that lost their face are refused, also by `omphys validate`. 3D only for now (#457).
- State variables: `maximum` keeps the highest value an expression has had at each point, the current instant included, without lag (ADR 0068, #456).
- Material properties by a law with a name (`model:`), published by modules in `omphys.property_models`; the manifest records it under `property_models`. `omphys-bio` publishes the electrical conductivity under electroporation, `electroporation_sigmoid` and `electroporation_linear` (ADR 0068).
- Boundaries and interfaces of ready-made meshes (`.msh`, `.inp`, `.bdf`, `.nas`, `.vtk`, `.vtu`, `.xdmf`) can be selected by `plane`, `line` or `box`, as for CAD files; `omphys validate` checks the selectors without opening the mesh, and the report gives the area of each boundary (#460).
- Periodic conditions (`constraints:`) in coupled groups solved `segregated`, stationary and transient, on all the members or only some; two physics may have different ones on the same sides, such as an antiperiodic potential and a periodic temperature. A `monolithic` group with one is refused by `omphys validate` (ADR 0052, #462).
- Electroporation of tissue: example `examples/bio/electroporation_needles` (two needles in banana, against measured currents), guide [Model the electroporation of a tissue](docs/how-to/model-electroporation.md) and theory page (ADR 0068, #461).
- GUI: *Save video...* writes the animation of a field, or one oscillation of a mode, as a GIF, numbered PNG pictures or an MP4 (with `ffmpeg` installed apart), with one colour range over all the steps, a progress bar and a cancel that leaves no file (#465).
- FreeCAD add-on: the solve shows its phase, how far it has gone and the time, in the task panel and in FreeCAD's status bar; an engine without `--progress` still runs (#465).
- `geometry.source.cells`: values for the aliased cells of the Spreadsheets of a FreeCAD document, so that `parameters`, `--set`, sweeps and sensitivity studies change the part (RF-33, ADR 0067). FreeCAD runs as a separate program, on a temporary copy, only when a value is not the one in the file; what it fails in silence is an error. `omphys validate` says when it is needed. `OMPHYS_FREECADCMD` and `OMPHYS_FREECAD_TIMEOUT` set the program and its time limit (#467).
- `omphys-battery`: the comparison of the LG M50 discharges says why the model is too warm at the end, from a second measured discharge (Zeng et al., CC BY 4.0), with a script that repeats the balance of heat (#470), and compares the temperature along and around that cell with the model (#472).
- Electrodes can be switched on and off during a run: a tested recipe with the lead of each needle, in [Model the electroporation of a tissue](docs/how-to/model-electroporation.md) (ADR 0069, #477).
- `h5py` is in the locked environment, the engine image and the Linux installer, for meshes in XDMF with their data in HDF5 (#476).
- Documentation: what to do when an antivirus warns about the launchers of Python environments on Windows (#477).
- `omphys-chemistry`: coupling `reactions` (ADR 0064). The model names a reaction file, written by `python -m omphys_chemistry ... --reactions`, and binds each species to its physics; each reaction is said once, its heat goes to the role `heat` if bound, and the manifest has the rate of each reaction and the heat per region. Running a model does not need Cantera (#485).
- For module authors: a coupling role may take several physics (`several`) or be left out (`optional`), and a coupling may read a data file (`CouplingDataFile`, its hash in the manifest under `coupling_data`) and have its own checks (`rules`). `omphys sweep` solves finished points again when that file changes (#485).
- Guide from a segmented image to a result, from the pixels or with 3D Slicer and Cleaver, and a validation case: the effective conductivity of four published microstructures, within 0.31 % (#482).
- `species_transport`: a boundary `concentration` or `molar_flux` may read the field of another physics (Sieverts' law at a computed temperature), and `molar_flux` the concentration itself (recombination) (#479).
- `species_transport`: a diffusivity of zero where every step is transient and no region diffuses (#479).
- `species_transport`: `partition` on an interface between materials with different solubilities: the flux is continuous and `c_first = K c_second`, or the sides exchange at a finite `transfer_coefficient`; both may read a computed temperature (ADR 0070, #483).
- Electrical contacts (`electrical_contact`, `thin_resistive_layer`) in transient steps of `electric_currents` solved on its own: the potential is solved at each instant with the data of that instant, including a contact resistance that varies in time (#489).
- Windows installer of the desktop interface, `Omphys-GUI-<version>-Windows-x86_64.exe`: per user, without administrator rights, with a Start menu entry and an uninstaller; the engine is still installed in WSL by `Install-Omphys.ps1` (ADR 0036). Not signed yet (#487).
- Installer for macOS with Apple silicon, `Omphys-<version>-MacOSX-arm64.sh`, tried in the CI (#480).
- GUI: add, rename and remove materials (from the library or with their own properties), physics, boundary conditions, sources, studies and steps without writing YAML, from the model tree, the *Model* menu or the keyboard; what is offered follows the installed modules and the space of the model (#486).
- The material library comes inside the `omphys` package: `library: metals/copper` works after `pip install`, in the commands and in the interface. A file of the same id in `materials/`, beside the model, still wins, and `manifest.json` names the file each material was read from (`library_materials`) (#490).
- Tutorial of the first model in the desktop interface, built with clicks and forms (#484, #486).
- A `pde` physics with an `absorption` may have all its sides periodic, without a Dirichlet or Robin condition (#482).

### Changed

- The GUI and the conda recipes ask for Gmsh below version 5, which declares another licence and writes meshes that Gmsh 4 does not read (#559).
- `omphys validate` no longer refuses `mass` in a transient step of a `pde`. It refuses a region without it, `storage` next to it, `dynamics: quasi_static`, co-simulation and, in a coupled group, terms solved by Newton's method (#544).
- In the run manifest, the `term` of `damping` next to `mass` is `c` (it was `none`) (#544).
- `mesh.adaptive` follows curved sides: the nodes it adds on a curved boundary, or on a curved face between two regions, are moved onto the geometry (primitives, `shapes`, CAD files and FreeCAD documents). Before, the mesh kept the polygon of the first round, so the error stopped falling and the estimate did not see it; results on curved geometries change. The manifest has `engine.adaptive.curved_sides` (`nodes_moved`, `nodes_left`, `largest_gap_m`). STL surfaces and mesh files keep their facets (ADR 0062, #538).
- `omphys validate` refuses what only the run refused: `convection` of a `pde` in an `eigenfrequency` or `buckling` step (unless `conservative_convection` equals it), a state variable or immobile concentration read in the same step by a physics on other regions, and a `pde` equation that reads an immobile concentration in the same stationary step (#539).
- `omphys validate` refuses only `normalization: stiffness` in a `buckling` step of `incompressible_neo_hookean`, no longer the step (#533).
- Periodic sides that are not the image of each other stop the meshing of shapes, CAD files and FreeCAD documents, with the name of a face without a counterpart. Give the translation to seven digits or more (#532).
- `omphys validate` no longer refuses a velocity in an `eigenvalue` step, only one that depends on time (#530).
- A solid whose parts touch only at a point or, in 3D, along an edge, and can turn there, is refused before the solve, naming the part, instead of giving an absurd displacement (#528).
- Where only an elastic interface with a stiffness that varies in time stops a rigid motion, the supports are checked at every instant of a transient step (#528).
- `omphys validate` also refuses: an expansion coefficient given as an expression, the heat of an electric contact with the temperature on one side only, a vector where a number is needed, an advection in an eigenvalue step (a warning when the numbers do not tell whether the velocity counts), an immobile concentration read by an equation in a stationary step, a permittivity that `maxwell_force` or `bodies` does not take, a `terminal` inside the regions of the physics, events with an implicit co-simulation, and a preCICE configuration that does not fit the model (#527).
- `omphys validate` adds a note for a model without `geometry.source` and a warning for a CAD, mesh or preCICE file that is not there; both stay valid (#527).
- `omphys validate` refuses a tabulated Poisson's ratio that reaches 0.5 without the mixed formulation (#525).
- `omphys validate` reports, at the line of the file, most of what only `omphys run` refused and that depends on neither the mesh nor the solution: every kind of `geometry.source` (primitives, CAD, STL and mesh files), the properties a step needs and how they may vary, tables with `extrapolation: error`, events and state variables with inertia, nonlinear terms in eigenvalue steps, streamline stabilisation with a time-dependent velocity, and the limits of surface-to-surface radiation. No model that ran is refused. A model without a source, or whose CAD or mesh file is missing, is still valid (#523).
- `omphys validate` refuses, at the value, what a floating conductor or a capacitance matrix cannot take: a permittivity that reads the potential, the time, a state variable or a global variable, and, with a floating conductor, a space charge that reads the potential (before, only the run did) (#521).
- FreeCAD add-on: a transient result opens at its last instant, with the colour scale of that instant, and a saved document reopens at the frame it was saved with (#520).
- `omphys validate` refuses, as the run does, `surface_to_surface` radiation of a temperature solved in a coupled group, and a `pressure_point` next to a boundary without a condition (#518).
- Validating a model with many coupled fields is about four times faster or more (20 species with a full network of reactions written as sources: 20.8 s to 5.0 s; a chain of 30: 7.5 s to 1.1 s): each expression is parsed, walked and checked once. Reports are unchanged (#514).
- `omphys validate` refuses, at the line of the file, what only the run refused: a floating conductor or a capacitance matrix that reads a field solved in its own step and, with a condition that breaks the field on an interface, state variables, `surface_to_surface` radiation, the `thermal_damage` of `bioheat` in a transient step, and a coupling that declares it does not take such a field (#510).
- The first run of coupled models compiles much faster: a residual and its Jacobian blocks are now compiled as one module instead of one per form, and blocks of fields an equation does not read are not compiled. A `monolithic` group of 10 reacting species went from 200 s to 79 s, and one of 30, which had not finished in 50 minutes on a finer mesh, takes 4 to 7 (busy notebook, coarse mesh). Results are unchanged. The forms of nonlinear solves are compiled once more after updating (#505).
- `omphys validate` refuses, before the mesh is made, what only the run refused of a physics with a condition that breaks its field on an interface (thermal and electrical contacts, thin layers, `partition`): an eigenvalue step, the co-simulated step, a `monolithic` coupled group, and reading the field of a physics solved before it (in an earlier step, or a flow solved first in the same stationary step) (#506).
- A static solid without enough supports no longer runs, even if its loads balance: add supports that only stop the free motions, which then carry no force (#502).
- `omphys sweep` and `omphys uq` say which finished points they kept from another version or commit of Omphys or of a module the model uses, in the output, the `warning` event and the `notes` of `sweep.json`; `--restart` solves them again (#496).
- `omphys validate` refuses, at the line at fault, what only the run refused: a `buckling` step of a physics without a geometric stiffness, `formulation: mixed` of a solid that is coupled, periodic or co-simulated, the buckling of `incompressible_neo_hookean`, a co-simulation of a coupled group or of several physics, modes that read a field of other regions, and `pressure_point` next to an `outlet` or a `pressure`. A flow with `linear_solver: fieldsplit` gets one advice instead of two that disagree. Modules declare `PhysicsInterface.buckling` and `PhysicsOption.mixed`; a third-party physics that buckles must now say `buckling=True` (#493).
- In the interface, a material file that cannot be read hides the one of the same name in the folders searched after it, as in `omphys validate` (#490).
- GUI: renaming or removing a shape also reaches the names of its copies in the boundaries (#436).
- A shape of `geometry.source.shapes` that no region uses is a warning, no longer an error. The run goes on without it, and the preview and the GUI show it apart (`GeometryPreview.unused`).
- `omphys validate` refuses, at the step, a physics with several fields (`laminar_flow`) coupled to others: a transient step with the flow and its readers, a flow that depends on what it carries, or one that reads a field solved on another part of the regions. So far only the run refused them.
- `omphys validate` now refuses undeclared region and boundary names in the source of a mesh file; before, only the run did (#460).
- `omphys validate` refuses a periodic condition on a physics with several fields, with a contact condition or with a source on an interface inside it, and on a quasi-static physics known only up to a constant (#462).
- `omphys validate` checks the shapes of `geometry.source` without Gmsh: sizes, outlines and the names of shapes and sides, each at its line; before, only the preview and the run did (#468).
- `omphys-runner`: `RunProgress` sums up the progress events for a status line and a bar (moved from `omphys-gui`) (#465).
- `omphys-gui` is classified as beta; it was alpha.
- A solid of a FreeCAD document inside a container that FreeCAD could not compute is refused (#467).
- `omphys validate` refuses, each at its line, what only the run refused: a physics with several fields (`laminar_flow`) in an eigenvalue step, with events, state variables, a linear solver that is not direct, a scheme it does not take or a co-simulation; and physics on two different parts of the regions that read each other's fields (#475).

### Fixed

- A steady flow without inertia in a fluid with no opening could, on some meshes and processors, come out wrong without a warning (versions 1.1.0 and 1.2.0; up to 2 of 216 measured cases, depending on the processor): the solver did not always see that the level of the pressure is free. One row now holds that level, and every linear solve of a flow is checked: a field that does not satisfy the equations stops the run (#561).
- The model file reference said adaptive steps with inertia were for linear physics only and not available in coupled groups (#544).
- `mesh.adaptive` with a uniform scalar field stops at the first mesh; it used to refine until a limit, comparing round-off with round-off (#542).
- A fluid in separate parts, with a solid between them, gets one pressure level for each part whose boundaries all prescribe the velocity: zero mean over the part, or the value of `pressure_point`. Before, the levels came from the round-off of the solver. Velocities that balance over all the parts but not in each one are now refused (#543).
- With more than one process, the null space of a pressure known up to a constant was given to the solver as a zero vector (#543).
- `mesh.adaptive` raised an `AttributeError` at the first refinement of a model that names no boundary and no interface (#538).
- A periodic source that reached beyond its target was accepted, and the rest of it was insulated without a word; it is now refused, except for a physics on part of the regions (#532).
- Corners that several periodic maps bring back to themselves (a hexagon with alternate sources) were left untied without a word (#532).
- A periodic condition in 1D was refused because of the round-off of a coordinate (#532).
- Two physics with opposite periodic maps on the same sides left those sides without a mesh (#532).
- `bioheat` with an `advection` source left the perfusion, the metabolic heat and the SAR out of the streamline stabilisation, so P2 converged at rate 2 instead of 3. Results of such models change (#530).
- A vector field in a material property or in the rate of a state variable ended the run with an internal error; it is refused with a message (#527).
- An event, a rate or a region integral that reads a component such as `displacement_x` is told to write `norm(displacement)` (#527).
- `electrostatics`: periodic sides together with a floating conductor or a `terminal` are refused; they were left out of the superposition without a warning, which gave a wrong potential or capacitance (#521).
- A stationary `bioheat` step with `perfusion_damage` and a `thermal_contact` stopped with an `IndexError`; it is solved now. A part joined by the contact without damage parameters is no longer refused (#516).
- `omphys-heat`: the note on the largest cell Péclet number of an advection whose velocity or material reads another field is evaluated after the solve. For a field solved in the same coupled step it used that field's provisional zero: the number was wrong and the warning that the solution may oscillate without SUPG could be missing. The solution was not affected (#503).
- `omphys`: an error raised by a formulation keeps its place in the model file when the backend adds the physics' name or the time, so `omphys run` names the line, also for coupled physics (#503).
- `electrostatics`: a `floating_potential` or a `terminal` whose permittivity (or, for the floating conductor, space charge) reads a field solved in the same step gave a wrong potential or capacitance matrix without a message; the run now refuses it and asks for the other physics in an earlier step. Affects 1.0.0 to 1.2.0 (the matrix from 1.0.1) (#500).
- The notes and matrices left by the formulation of a physics with a contact condition, solved alone, are no longer dropped (#498).
- Coupled transients no longer stop with an error as they come to rest when a rate has no value at 0 K (`exp(H/T)`, `1/T`) or a field has no data of its own: with both strategies and with fixed or adaptive steps, such a row is now also measured against its residual linearised at the zero of its own field (#492).
- GUI accessibility (ADR 0036 §8), now checked by tests: Tab leaves tables and the YAML editor and follows the reading order; every field has a name and a label; the marks of the tree can be read in the dark theme; curves and bars differ by mark and fill, not by colour alone; plots follow the system's letter size (#497).
- `omphys sweep` skipped finished points after a geometry file (CAD, STL, FreeCAD document, mesh or the HDF5 data of an `.xdmf`) or a library material had changed under the same name. Their content is now compared; `library_materials` in the manifest records the `sha256` of each file. A point whose manifest lacks a hash is solved again, and the output and the `notes` of `sweep.json` say why (#491).
- `omphys-chemistry`: a transient model with the temperature as a field could fail as its reactions came to rest. The rates now take a temperature field below 100 K as 100 K; at 100 K or more they are the same. Write the fragment again to get it (#438).
- GUI: a list with a single name (`boundaries: [a]`) is no longer rewritten as `a` when its field only loses the focus (#436).
- A parameter that is an angle is written into the model with its unit (`rad`); it lost it, so a key that asks for an angle with its unit could not take a parameter.
- A state variable with `unit: ""` broke the validation with a traceback; it is now dimensionless, like `unit: "1"`.
- A run ended by `at_limit: stop` no longer notes that the step of the span is longer than the time window: that window was cut by the limit.
- `omphys schema --modules` referred to a table form that it did not define, so an editor could not check a parameter written as `table:`; every reference is now defined.
- A BREP file with a `unit` other than the metre gave volumes and areas with an error of up to 1 % in `omphys cad` and in the report of the run, as its curved faces became splines; the scale is now applied on import. The shape itself was right (#466).
- Releases: the modules that are not on PyPI yet (`omphys-battery`, `omphys-chemistry`, `omphys-cosim`) get the new minimum of the core too; they accepted a core without what they use (#471).
- Parameters of a coupling accept expressions in the coordinates, as the reference said of `duty_factor`; they were refused (#485).
- Events of a physics with a contact condition, solved on its own, were ignored without a message; the validation now refuses them (#489).
- The Linux and macOS installers now carry the texts of the LGPL and GPL 3, which the wheels of Qt for Python leave out (#487).
- Periodic sides with matching meshes in cells of micrometres were taken as interpolated, because of round-off in the weights (#482).
- GUI: the colour bar of the results no longer covers the geometry, nor its title the numbers, in small windows and on scaled screens (#486).
- GUI: removing the last entry of a section keeps the YAML valid and its comments (#486).

## [1.2.0] - 2026-12-25

### Added

- `immobile_exchange`, a source of `species_transport` that holds part of a species in traps or sorption sites: capacity, capture and release constants, optional initial concentration and regions, several per species. It adds no global unknown, takes the equilibrium in a stationary step, and reports the mobile, immobile and total amounts per region. The exchange is integrated at the nodes, so that what leaves the species is what the sites gain (ADR 0061) (#410).
- `electrostatics`: `maxwell_force: conductors` accepts a permittivity that varies inside a region: an expression of the coordinates or the time, or a table or expression in the field of another physics, also as a tensor (ADR 0049) (#416).
- `mesh.adaptive` takes linear elasticity (`solid_mechanics` and `solid_mechanics_plane_stress`) and a physics on part of the regions (ADR 0062, note of 2026-12-24). At the corner of an L-shaped elastic body the error falls at the best rate, 0.50 for P1 and 0.94 for P2, against 0.28 and 0.29 with uniform meshes. Hyperelastic models, `formulation: mixed` and, except in plane stress, a Poisson's ratio above 0.45 are refused (#419).
- New module `omphys-chemistry` (ADR 0064, first part; not on PyPI yet): `python -m omphys_chemistry` reads a reaction mechanism with Cantera, once and outside any run, and writes the production rate of each species and, with `--heat`, the heat of reaction as a fragment of a model file. Irreversible and reversible Arrhenius reactions; other rate laws are refused by the name of the reaction. Rates, heat and derivatives agree with Cantera 3.2.0 within 4e-14. Running a model does not need Cantera (#418).
- `electrostatics`: the force on dielectric bodies (ADR 0049). The new key `bodies` of a physics names groups of its regions, `bodies: {particle: [core, coat], rod: rod}`, and the run reports `maxwell_force_x`, `_y`, `_z` of each one among the region quantities, without a total. In an incompressible liquid the force includes the pressure the field sets up around the body. Where a body touches an electrode, the component across the contact is not reported, with a note (#421).
- For module authors: `PhysicsInterface.bodies` says what a physics reports per body, and a formulation may define `scalar_quantities`, numbers computed after the solve and recorded with the region quantities (#421).
- Heat and species carried by a flow, one way: the `advection` of `heat_transfer` and `species_transport` reads the velocity that `laminar_flow` solves, `velocity_x: {expression: velocity_x}`, in the same stationary step or in a later step, also with the flow on part of the regions (ADR 0063, #424).
- Expressions read the components of another physics' vector fields as `<field>_<coordinate>`; a field, a global variable or a state variable with that very name keeps it (#424).
- Example `examples/flow/heated_pipe` (#424).

### Changed

- Geometry from shapes: a listed side with no face left on the result, or that covers only part of an outer face, is an error that names it; the first was ignored if the boundary had other faces. A side that lies only between two regions is still skipped (#425).

### Fixed

- `electrostatics`: `maxwell_force` was wrong, without a warning, next to a dielectric with constant principal values and an `orientation` that varies in space (4.9 % in the test case; 1.1.0 included) (#416).
- State variables with `coupling: implicit` and a rate that is not linear in the field: an exchange written by hand in the sources of `heat_transfer`, `species_transport` or `pde` lost or created matter in every step, also at a steady state, and could do so without a warning (1.1.0 included; 6.7 % of the steady flow through a slab with full traps on ten cells). These terms are now integrated at the nodes that keep the variable, and the exchange is conserved. Results of such models change; with a linear rate, which was conserved already, only by an error that falls with the mesh. Where the rule cannot be used (degree 2 on tetrahedra, weak contributions, a variable of lower degree or on fewer regions than its source), the run warns from 1 % of the variable instead of 5 % (ADR 0061) (#420).
- Geometry from shapes: a boundary could lose, without a word, the sides of a `union` that are aligned (coplanar or coaxial in 3D), or be given more than its side; the lost part got the natural condition. Every listed side now gets its faces, also when the aligned sides belong to different boundaries. **Check models with a `union` whose boundaries list aligned sides**: the run manifest gives the size of each boundary. Affects 1.0.0 to 1.1.0 (#425).
- A boundary load given by an expression that is zero everywhere (`0*x*1[Pa/m]`) no longer fails with `IndexError` (#425).
- CAD and STL selectors: a name in a list that matches nothing is refused; it was ignored (#425).
- The `advection` of `heat_transfer` accepted a velocity that reads a field of another physics in the validation and refused it in the run (#424).

## [1.1.0] - 2026-12-24

### Added

- `omphys-flow` on PyPI as a preview, released in lockstep with the other packages (`Development Status :: 3 - Alpha`); the engine image and the installers hold it (#405).
- The engine image, the WSL distribution and the Linux installer include SALib and CoolProp, so `omphys uq` and `omphys fluid` work there without further installation (#405).
- The `options` of a physics take `true` and `false` without quotes; without `degree`, a physics takes the lowest degree it offers (2 for `laminar_flow`, 1 for all others); a stationary solve that does not converge gives advice for a stationary solve (#388).
- Effective modal mass where results are read: `omphys run` prints each natural mode's share of the total mass per direction, a sweep's table has `mode.<physics>.<n>.effective_mass_<d>`, and the GUI has an *Effective modal mass* table with the cumulative share. With a rotated or antiperiodic constraint the masses are reported as not available, never as zero, with the reason in `modal_mass_note` (manifest) and `notes` (`sweep.json`) (#390).
- How-to and two examples of co-simulation through preCICE: two halves of a wall (`examples/cosim/two_slabs`) and a plate quenched in a tank of water that a small Python program computes (`examples/cosim/stirred_tank`), checked against the exact solution (#389).
- Eigenvalue steps for nearly incompressible and incompressible solids (`formulation: mixed`): natural frequencies, prestressed modes and, for `linear_elastic`, buckling (#392).
- `eigenfrequency` steps of the general equation module (`pde`) with a `mass` coefficient (second order in time) (#397).
- Co-simulation of solids with inertia (`dynamics` with mass, generalized-alpha or Newmark), linear and hyperelastic: two halves of a vibrating bar reproduce the whole one to 1e-11 (linear, rho_inf 1) (#395).
- Adaptive mesh refinement (`mesh.adaptive`) for stationary scalar physics: solve, estimate the error in the energy norm, split the cells with most of it, until the target or a limit (ADR 0062) (#399).
- `output.boundary_series: true` writes the boundary quantities of transient steps (flows, reactions, forces) at every output instant, to `<stem>_boundaries.csv` and the run manifest (#400).
- Transient `laminar_flow`, with backward Euler and the new second-order `scheme: bdf2`, fixed or adaptive steps, and a consistent initial velocity and pressure (ADR 0033, #401).
- Benchmark `cylinder_vortex_shedding`: laminar flow past a cylinder at Re 100 against the published DFG 2D-2 values (#401).
- `joule_heating` deposits the Joule heat of electrical contacts on their interface, half on each side (ADR 0020) (#402).
- A field broken on contact interfaces can read an implicit state variable of another physics of its group (#394).
- New module `omphys-cosim` (preview): co-simulation with other programs through preCICE, exchanging scalars and vectors on the boundaries of one physics; with Crank-Nicolson the flow written is the mean of the step (ADR 0053) (#377, #381, #391).
- `omphys fluid`: writes a material library file with the density, heat capacity, thermal conductivity and viscosity of a real fluid, tabulated in temperature at one pressure, from CoolProp (optional extra `omphys[fluids]`). The table points follow from the interpolation error asked for; the file records the error measured, the source and the references; phase changes and the critical region are refused. From Python: `omphys.interfaces.fluids.fluid_material` (ADR 0059) (#361).
- GUI: problems found only when the geometry is built appear in the *Problems* panel with their line; several sweep points at once (`--jobs`) from the engine settings; regions that touch without an interface are listed and can be named (*Geometry → Name interfaces...*); *Select rectangle*; an integration test runs a model and a sweep in the real engine (#362).
- `mesh.geometric_order: 2`: curved second-order cells for primitives, shapes and CAD files, and second-order Gmsh mesh files. P2 fields recover their orders (3 in L2, 2 in H1) on curved geometries, where straight cells limit them to 2 and 1.5. Cells folded over by a close curved side are repaired or refused with their place. STL files, `constraints` and `surface_to_surface` radiation need order 1, which stays the default (#364).
- Extension point for co-simulation in the core (ADR 0053, PR 1, #367): external fields as expression nodes with their dimension, the time-window participant protocol (entry-point group `omphys.fenicsx.cosimulation`) and a window-aware transient march (fixed, adaptive and quasi-static) with checkpoints for implicit coupling, which include user state variables and the balance of their exchange. No `co_simulation` block in the model file yet: it comes with `omphys-cosim`. Refused with a message: stationary steps, coupled groups, inertia, contact, and events with implicit coupling. Verified with a loopback participant, serial and `mpirun -n 2`: equal to the built-in time-dependent conditions within 1e-12.
- `solver.line_search` in a step: `backtracking` (default, unchanged) or `basic`, which always takes the full Newton step, for problems where the residual cannot fall steadily, such as fast reactions near equilibrium. The run manifest records it in `engine.newton_line_search` (#373).
- `manifest.json`: each entry of `fields` has its `study`, `step` and `files`, as those of `modes` had. The GUI uses them to place each field; for manifests of Omphys 1.0.1 and earlier it still follows the files' names and order (#366).
- `omphys-gui`: sensitivity studies (`omphys uq`): create and edit the study file with its comments kept, see the number of runs before starting, follow the samples, and read the indices as bars with confidence intervals, as a table and as CSV (#374).
- `omphys-gui`: name several faces at once, with one name for all or a numbered series (#374).
- `omphys-gui`: *Edit > Undo* and *Redo* for any change of the model, one step each (#374).
- Meshes of other programs in `geometry.source.mesh`: Abaqus input files (`.inp`) and VTK unstructured grids (`.vtk`, `.vtu`), of first and second order, with regions and boundaries from element sets, surfaces or an integer cell array (`cell_data`). `unit` is required for them. What could change the mesh and is not known is refused with its line. `omphys cad` lists their groups (ADR 0060, #375).
- Laminar flow (`omphys-flow`, ADR 0033): new physics `laminar_flow`, stationary incompressible Navier-Stokes or Stokes in 2D, 3D and axisymmetric models, with Taylor-Hood elements. Conditions `wall`, `inlet_velocity`, `outlet`, `pressure`, `symmetry`, `slip` and `pressure_point`; sources `body_force` and `gravity`; volumetric flow and force on every boundary. Example `examples/flow/lid_driven_cavity`. Coupled flows are refused for now (#372).
- A physics may solve several fields, one block per field, each with its own files, probes and summary (#372).
- Nastran bulk data (`.bdf`, `.nas`) in `geometry.source.mesh`: free, small and large fields, elements of first and second order; regions and boundaries are the property numbers (PID). Grid points in another coordinate system, `INCLUDE` and any card that is not known are refused with their line. Our own reader, since Gmsh's changes nodes and properties in silence in some files (ADR 0060, #379).
- The GUI imports `.inp`, `.bdf`, `.nas`, `.vtk` and `.vtu` meshes; it writes `unit: mm`, to be checked, and has `unit` and `cell_data` in the form (#379).
- `omphys.interfaces.uq.check_study` and `check_study_text`: check a sensitivity study and its values against the model's parameters without running it (no FEM engine or SALib needed). The GUI uses them in place of its own copy of the rules (#378).
- `omphys_runner.progress_arguments` accepts `uq` (#378).
- `omphys.interfaces.units.unit_registry`: a pint registry read from Omphys's cache on disk (#380).
- Eigenvalue steps (`eigenvalue`, `eigenfrequency`, also with `prestress: previous`, and `buckling`) accept periodic constraints: translations and rotations, periodic and antiperiodic. Effective modal masses are given with plain translations only; an antiperiodic constraint with a prestress or in a buckling step is refused (#383).
- NGSolve as the second open, citable reference (ADR 0054, `OPEN_REFERENCE_SOLVERS`): new validation cases `capacitor_fringing_reference` (`electrostatics`, axisymmetric, two dielectrics; capacitances within 1.4e-5 on the finest mesh and 3e-6 extrapolated) and `plate_hole_reference` (plane stress and plane strain; reaction within 1.8e-5 of the circular hole and 1.1e-7 of NGSolve on the same polygonal hole). Test-only uv group `reference-ngsolve` (NGSolve and Netgen 6.2.2608, LGPL-2.1-only) and a second job in the weekly `open-reference.yml` (#344).
- `omphys-gui`: a **Results** view (ADR 0036, M2 PR 11). When a run ends, or from *Run → Open results...*, it shows each field at each step or mode, with clip, slice, the deformed shape and arrows, the unit on the colour bar and the manifest's range beside the one shown. It reads the VTK files, so a run from the GUI adds `vtk` to the model's `output.formats` (*Run → Write VTK files for the results view* turns this off) (#345).
- Local mesh refinement (RF-05): `mesh.refinements` asks for smaller cells by region, by boundary or interface, up to a `distance` from it, and in a `box`, each growing to `max_size` over a `transition`; for primitives, shapes, CAD and STL files, in the preview and under MPI. Unknown names are located validation errors; mesh files and periodic sides refined differently are refused. Without the key, meshes are unchanged. Verified on an L-shaped plate with the exact singular solution (P1): H1 error 1.0e-2 with 4433 unknowns against 2.8e-2 with 5706 on a uniform mesh, falling as N^-0.49 instead of N^-0.34. Example `thermal/reentrant_corner` (#346).
- Periodic constraints: rotations (cyclic sectors) for scalar and vector fields, and `antiperiodic: true`, in stationary and transient steps, linear and nonlinear (ADR 0052, PR 4). Nodes on the rotation axis are handled; a sector reproduces the full circle to round-off. (#348).
- Run notes when prescribed values contradict a periodic constraint (#348).
- Examples `thermal/circuit_board` (orthotropic printed circuit board with a component) and `thermal/angle_ply_laminate` (±45° carbon/epoxy laminate), each checked against a closed form; a test that a model cut by symmetry is valid only on a principal plane of the material (ADR 0048) (#350).
- GUI: the Results tab plots a field along a line and the run's probes over time or along their line, lists the boundary and region quantities, the modes and the probe ranges of the manifest, and exports each as CSV; a slider and *Play* animate the steps with one colour range over all of them, and swing the mode shapes. The plots and tables need no OpenGL (ADR 0036, PR 12, #352).
- Coupled transient steps record what the couplings report per region (`joule_power`) at every output instant: `quantity_series` in the manifest's `coupling` entry, per region and in total, for both strategies and adaptive steps (#342).
- Participation factors and effective modal mass of every natural mode of a displacement field, per direction, with the free and total mass: in `manifest.json`, `<name>_eigenvalues.csv` (new last columns) and `omphys report` (with the cumulative share). ADR 0051, PR 5 (#351).
- Verification of `buckling` steps against the classical plate formula: a wide strip and a square plate under uniaxial compression (#351).
- `omphys verify` accepts models with `mesh.refinements`: the size of each zone is halved at each level, and its place and width (`box`, `distance`, `transition`) stay (#355).
- `electrostatics`: `thin_dielectric_layer`, an unmeshed dielectric layer on an interface (the potential jumps), with its energy as `layer_energy` (ADR 0049) (#356).
- `electrostatics`: `options: {maxwell_force: conductors}` reports the electrostatic force on each conductor (`maxwell_force_x`, `_y`, `_z`), from a volume integral that stays accurate at sharp corners (ADR 0049) (#356).
- Example `examples/electric/capacitor_fringing`: capacitance matrix and force of a disc capacitor with its fringing field (#356).
- GUI (`omphys-gui`, ADR 0036 M2 PR 13): parametric sweeps. *Sweep* in the model tree edits the swept parameters as a table (add, remove, reorder; lists or ranges by number, by step or logarithmic, with units), checked live, comments and order kept. A *Sweep* tab follows each point while the engine solves it, then shows the table of `sweep.csv` and a plot of one result against one parameter, with a curve per value of another, both exported as CSV. A double click on a row or on a point of the plot opens that point's own results. A failed point stays in the table with its message and leaves a gap in the plot. A sweep run from the GUI does not add `vtk` to the model; a point without field files says how to turn them on. `matplotlib`, until now installed through PyVista, is a declared dependency (#357).
- Sensitivity studies, `omphys uq study.yaml` (ADR 0058): Sobol indices (first order, total, optional second order) and Morris screening, with bootstrap confidence intervals, of every scalar result a sweep tabulates, for any physics. A study file next to the model gives uniform, log-uniform or (truncated) normal distributions to its parameters; the samples are solved, resumed and tabulated as a sweep, and the indices go to `uq.csv` and `uq.json`. Needs the optional extra `omphys[uq]` (SALib, MIT). Verified on Ishigami's function, a linear model and a wall with a closed form. Guide: *Run a sensitivity study* (#354).
- Validation: two hydrogen-transport cases compared with FESTIM 1.4.2 (Apache-2.0) as an open reference (ADR 0054): `hydrogen_thermal_diffusivity_reference` reproduces the L2 error published in the FESTIM V&V book (8.33e-5), and `hydrogen_permeation_reference` agrees on the downstream flow to 3.3e-6 of the steady flow without a trap and 2.9e-5 with one (#359).
- Largest and smallest values over regions (addendum of 13/12/2026 to ADR 0041, ticket `THESIS_PEF_BENCHMARK`, #330): `output.region_integrals` takes `operation: max` and `min`, in the unit of the expression, evaluated cell by cell at the interpolation points of a discontinuous Lagrange element of degree `points_degree` (optional; default the degree of the physics' field) over the cells of the region only, so a gradient that jumps at an interface is taken on the region's side; written at every output instant to `<stem>_regions.csv` and to the manifest like the integrals and means. `points_degree` with `integral` or `mean` is refused. Verified, serial and `mpirun -n 2`: two conducting layers in series (1D, P1 and P2), the largest and smallest |∇V| of each layer equal to its own field to 1e-9 and over both layers the larger and the smaller. Docs: model file reference.
- Run provenance (RNF-02, ticket `MANIFEST_PROVENANCE`, #327): `manifest.json` records under `provenance` the core and each installed module that provides a physics or coupling of the model (distribution, version, provides) and, when imported from a git checkout or installed from git (PEP 610), the commit and whether tracked files were dirty; without git only the version. `omphys report` prints a Packages line.
- Mesh quality report (RF-04, ticket `MESH_QUALITY_REPORT`, #332): every run measures the cells with Gmsh (SICN and gamma: min, mean, p1, p5, median, overall and per region; cells below SICN 0.1, inverted cells, the five worst with their centroids) and records it under `mesh.quality`; a poor mesh gives a warning. `omphys mesh --quality` and `api.mesh_quality` measure without solving (Gmsh only); `omphys report` shows it.
- `omphys-gui` ready to publish as a preview (ADR 0036, answer 8; #333): released in lockstep from the next tag (`Development Status :: 3 - Alpha`), in `scripts/release.py` `PACKAGES` and the `pypi-omphys-gui` environment of `release.yml`, with a conda-forge recipe; the 3D view checks OpenGL (≥ 3.2) in a separate process first and stays off with the reason instead of crashing (`OMPHYS_GUI_3D`, `python -m omphys_gui --check-graphics`); the GUI guide covers installing with pip or uv, pointing at the engine, known limitations, reporting problems and a short manual check.
- Performance series (ADR 0055, RNF-07): scripts in `benchmarks/performance/` time each phase (setup, mesh, forms, assembly, solve, output, post-processing) and the peak memory of Omphys and of the equivalent plain FEniCSx script, for heat, electric, solid, Joule and transient heat cases in 2D/3D, P1/P2, direct/iterative, with 1–4 MPI processes; CSV, plots and the machine record; how-to `run-the-performance-study`. (#331)
- A misspelt key says what was meant, at every level of the model file (`materails:` → `Extra inputs are not permitted; did you mean materials?`); a block of at most 10 keys lists them all, and nothing is suggested when no key is close. Unknown names of condition, coupling and physics parameters, options, fields, discretization settings, coupling roles, material properties and the `pde` equation keys get the same hint (RNF-11, #328).
- Schema versions and migration (ADR 0056, ticket `SCHEMA_MIGRATION`, RNF-10): when the model schema version changes (incompatible changes only, released in a minor version), one-step pure migrators chained v1 → v2 → … in the application layer, in-memory migration with a warning on read, `omphys migrate` keeping comments and order (ruamel.yaml round-trip), per-module schema versions and a deprecation policy. Skeleton in `omphys.application.dto.migration`: `Migrator`, `MigrationChain` (checks scope, gaps and duplicates; refuses a version newer than known), the empty `CORE_CHAIN` at version 1 and `check_examples`; no migrator yet, since only `schema_version: 1` exists.
- Solid mechanics: `validate` warns of a `traction` or `pressure` on a boundary whose every displacement component is prescribed (`fixed`, or a `prescribed_displacement` giving all of them): the model stays valid, but the whole load goes into the reaction (ticket `EIGEN_SLEPC`, author's decision of 2026-12-13).
- Periodic conditions, part 3 (ADR 0052 PR 3, ticket `PERIODIC_MPC`): transient steps and vector fields with `constraints:`. The θ steppers (backward Euler, Crank-Nicolson with its start-up, adaptive steps, quasi-static physics) and generalized-alpha (linear and with Newton's method) solve each step on the constrained space: the linear steppers assemble with `dolfinx_mpc` (matrix, vector, lifting, initial acceleration) through `ConstrainedAssembly` and copy each solution, target values set from the source, into the field of the formulation's space; the Newton steppers solve for an unknown on the constrained space (`NewtonSolver` with the constraint) and copy it into the field after every step. Vector fields (a displacement, translations only) are tied component by component, so that Dirichlet conditions on one component (a roller, `displacement_x`) win over the constraint as whole-field ones do (on the whole blocked space `dolfinx_mpc` 0.11 made them slaves too). `copy_field` copies between spaces that differ only in ghosts (owned values, then a ghost update on every process). Eigenvalue steps, coupled physics, mixed fields, rotations and antiperiodic constraints are still refused (PRs 4 and 5). Paths without `constraints:` are unchanged. Verified serial and `mpirun -n 2`: heat MMS exact in space (P3 cubic periodic in x), time rates backward Euler 0.98 and Crank-Nicolson 2.07, the same with k(T) through Newton's method; transient MMS in space, L² rates 2.18 (P1) and 3.13 (P2); a decaying mode of a periodic strip (Crank-Nicolson, P2) to 1.5e-3 K; linear elasticity periodic in x, L² rates 2.13 (P1) and 3.19 (P2), H¹ 1.09 and 2.08, both sides equal to 4e-16 m, two slaves per target node; generalized-alpha MMS exact in space, rate 1.99; a neo-Hookean strip with `rho_inf = 1` keeps `kinetic + strain` to 5e-13. Docs: model file reference, "Periodic conditions".
- Open-source reference solvers (ADR 0054, ticket `OPEN_REFERENCE_SOLVERS`): three validation cases redone with scikit-fem 12.0.2 (BSD-3-Clause; Gustafsson and McBain, JOSS 2020, DOI 10.21105/joss.02369), whose values can be published next to Omphys's: `heat_plate_reference` and `heat_contact_reference` on scikit-fem's own structured meshes (P1 and P2, three or four sizes, stationary and transient), and `petri_electrodes_reference` with the fictitious example parameters on the same Gmsh meshes as Omphys (P2, three sizes). Scripts, both codes' results (`results_skfem.json`, `results_omphys.json`) and the comparison (`comparison_open.md`) in `benchmarks/validation/<case>/reference_open/`, shared helpers in `benchmarks/validation/open_reference_tools.py`. The tools are a `uv` dependency group, `reference` (scikit-fem, meshio, pyamg), never a dependency of a package. New weekly workflow `open-reference.yml` (also by hand and on PRs touching these files; not a required check) reruns the coarse configurations with `open_reference_check.py` against the committed results. Nothing in the core or the modules changed.
- conda-forge recipe of `omphys` (ADR 0052, tickets `PERIODIC_MPC` and `INSTALLER_DISTRIBUTION`): `dolfinx_mpc >=0.11,<0.12` as a run requirement on Linux and macOS only, where conda-forge builds it (no `win-64`). Two noarch variants chosen by the virtual packages `__unix` and `__win`, `noarch_platforms: [linux_64, win_64]` in the new `packaging/conda-forge/omphys/conda-forge.yml` (conda-forge's "noarch packages with OS-specific dependencies"); the recipe test imports `dolfinx_mpc` on unix. The message of `omphys run` when `dolfinx_mpc` is missing now says there is no Windows build and to use WSL or the Docker image.
- Solid mechanics: a loaded roller (ticket `EIGEN_SLEPC`, finding (c), author's decision of 2026-12-13). A `traction` or a `pressure` may now share a boundary with a `prescribed_displacement` (or `fixed`): the load acts on the free components, its part along the fixed ones goes to the support's reaction (`with_essential` on both condition types; the formulation already combined them). Two essential conditions on one boundary are still refused. Verified, serial and `mpirun -n 2`: block in simple shear on a roller with a normal traction the roller takes up, and block in plane strain compression with the top's tangential displacement prescribed to the free Poisson expansion and a tangential traction it takes up, both exact with P1 (displacement to 1e-9, reactions exact; a corner held by two boundaries shares its reaction by the usual convention); MMS with the roller's `u_y` and shear traction as expressions on one boundary, L² rates 1.94 (P1) and 2.96 (P2). The pinned–pinned Euler column of the buckling tests now uses a loaded roller at the pinned end (before: roller and load on split thirds of the edge): the load factor converges at the h⁴ of P2 eigenvalues (observed rate 4.8 over 10, 5 and 2.5 mm cells) to −1.1e-3 from π²EI/L² (shear, the same ratio to Engesser as the fixed–free column), second factor 9× the first; the split edge stayed at −3.3e-3 with no clear convergence (singular points). Docs: solid mechanics theory, model file reference.
- Geometry-only preview (ADR 0036 addendum of 2026-12-13, ticket `OWN_GUI`): `api.preview(..., geometry_only=True)` and `omphys mesh --preview out.vtu --geometry-only` check and build only `parameters`, `geometry` and `mesh` (`name` optional), so a model whose materials, physics or studies are missing or wrong is previewed; problems in the geometry keep their place and line. Periodic constraints are not applied there. The GUI's 3D view uses it when the model does not validate yet and says *geometry only*. New in the core: `GeometryOnlyDoc`, `to_geometry_model`, `validate_geometry` and `SimulationModel.geometry_only` (a model with no physics, for the geometry adapters only).
- Prestressed modes (ADR 0051 PR 4, ticket `EIGEN_SLEPC`): an `eigenfrequency` step with `prestress: previous` solves `(K + K_σ) φ = ω² M φ` about the physics' solution of an earlier step (the solid's geometric stiffness), or `K_T(u₀) φ = ω² M φ` with the tangent at that solution for a nonlinear physics (hyperelastic solid); `omphys validate` requires the earlier step. A negative `ω²` (beyond a buckling load) is reported with no frequency, flag `unstable` and a note. `buckling` steps now take hyperelastic solids too (`K = K_T(0)`, `K_σ = K_T(u₀) − K_T(0)`); a non-symmetric tangent (follower pressure) is refused. Verified on a pinned–pinned beam: `ω²/ω₀² = 1 − P/P_cr` in tension and compression, `ω₁ → 0` at the load factor of the `buckling` step, the `unstable` flag beyond it, and Saint Venant–Kirchhoff equal to the linear path to the order of the prestrain. ADR 0051 gets a note (2026-12-13): test 6 needs the initial-displacement stiffness `K_u` subtracted for `O(ε²)`, and serial equals `mpirun -n 2` to about 1e-8 (not 1e-10) on slender bodies.
- Periodic conditions, part 2 (ADR 0052 PR 2, ticket `PERIODIC_MPC`): stationary solves with `constraints:`. The FEniCSx backend builds one `dolfinx_mpc` multipoint constraint per physics after the formulation returns its space and Dirichlet conditions (Dirichlet wins on shared nodes; several constraints on one physics compose on shared edges and corners, planar targets), solves with the constrained `LinearProblem`, or with `NewtonSolver` on the constrained `NonlinearProblem` (continuation included), sets the target values back after every solve and accepted iterate, and copies the result into a field of the formulation's own space; formulations are unchanged. Before solving it checks that the map sends every target facet midpoint onto the source (largest gap in the message). `manifest.json` gets `engine.constraints` (per physics and step: constraints, `largest_gap_m`, `slave_dofs`, `masters` `matching` or `interpolated`); reaction flows are not reported on periodic sides. Transient and eigenvalue steps, coupled physics, vector and mixed fields, rotations, antiperiodic constraints, non-local terms and broken fields are refused with a message naming the constraint (later PRs). Paths without `constraints:` are unchanged. Verified with heat, serial and `mpirun -n 2`: MMS periodic in x, L² rates 2.18 (P1) and 3.13 (P2), H¹ 1.09 and 2.05, the same with k(T) through Newton's method; 3D periodic in x and y (P2) 3.12 and 1.98, every target node with one master; analytic periodic strip with a `cos` and a `sin` source to 4.2e-3 and 1.2e-3 K (P2); non-matching meshes read from a file, interpolated masters, 2.4e-2 K falling to 4.1e-3 K when the mesh is halved; a wrong translation refused with its gap. Docs: model file reference, "Periodic conditions".
- Periodic conditions, part 1 (ADR 0052, ticket `PERIODIC_MPC`): a model-level `constraints:` block (`type: periodic`, `source`, `target`, exactly one of `translation` or `rotation`, optional `physics` and `antiperiodic`), still `schema_version: 1`. Domain value objects `PeriodicConstraint`, `Translation` and `Rotation` (SI at the boundary, affine 4x4 map) and validation in `SimulationModel`: outer boundaries only, one source per target, the map's dimension against the space (no rotation in 1D or `2d_axisymmetric`, only an axial translation there), listed physics exist, no boundary condition of a constrained physics on a periodic side, no rotation of a vector field yet, and a stationary physics with only natural conditions refused (field known up to a constant; the message suggests a Dirichlet boundary or point). Gmsh `rectangle` and `box` primitives get matching meshes on the paired sides (`mesh.setPeriodic`; a side the map does not send onto the other stops meshing with the largest gap). `omphys validate` does not need `dolfinx_mpc`; `omphys run` stops at the start of the solve: with the install hint when `dolfinx_mpc` is missing, otherwise saying the constrained solve comes next. `dolfinx_mpc=0.11` joins `environment.yml` and `conda-lock.yml` (so the Docker image), not the PyPI wheel; the dolfinx upgrade checklist names it. The GUI outline shows a Constraints section. Docs: model file reference, "Periodic conditions".
- Linear buckling steps (ADR 0051 PR 3, ticket `EIGEN_SLEPC`): `type: buckling` after a step that solves the physics (the reference load) gives the load factors of `K φ = −λ K_σ φ`, solved as `K_σ φ = μ K φ` (SLEPc `GHEP`, `B = K` factorised once by MUMPS, largest `|μ|`); the `modes` smallest positive factors, then the negative ones below them flagged `reversed`; `normalization: max` (default) or `stiffness`. New optional formulation hook `geometric_stiffness(context, setup, space, state)`, implemented by `omphys-solid` for linear elasticity (3D, plane strain, plane stress, axisymmetric with the hoop term); hyperelastic and mixed solids are refused until ADR 0051 PRs 4 and 6. `eigenfrequency` steps take `prestress: none` (default; `previous` is refused until PR 4). Manifest modes and `<name>_eigenvalues.csv` give `load_factor`; `omphys run` prints the factors. Verified, serial and `mpirun -n 2` (equal to 1e-8, the round-off floor of the slender strip's stiffness): Euler columns, plane stress strip L/h = 50, P2: fixed–free −2.8e-4 from π²EI/(4L²) (shear), second factor 9× the first to 0.2 %, pinned–pinned −3.4e-3 from π²EI/L²; factors converging with the mesh (observed rate 2.4, limited by the clamped corners); shift-and-invert on (K, −K_σ) equal to 1.3e-9; tension gives only reversed factors; K_σ consistency: the Saint Venant–Kirchhoff tangent minus K, the initial-displacement stiffness and K_σ falls with slope 2.00 in the prestrain (slope 1.00 without the initial-displacement term). Docs: model file reference ("Buckling steps"), solid mechanics theory.
- Eigenvalue studies, settings and table (ADR 0051 PR 1, ticket `EIGEN_SLEPC`). The `solver` of an `eigenfrequency` or `eigenvalue` step takes `tolerance` (SLEPc `eps_tol`, default 1e-10), `max_iterations` (the eigensolver's, default 1000) and `options`, raw SLEPc/PETSc options without the leading dash set under the step's own prefix (an escape hatch, e.g. `{eps_ncv: 40}`); the settings used are copied to `manifest.json` under `engine.eigensolver`. Every run with eigenvalue steps writes `<name>_eigenvalues.csv`, one row per mode (study, step, physics, field, kind, mode, eigenvalue and unit, frequency, decay rate, time constant, load factor, residual, flag); the manifest's modes gain `flag`. Port: `EigenSolver.solve(a, b, request)`, `EigenRequest` gains `problem` (`EigenProblem`), `max_iterations` and `options`. Verified, serial and `mpirun -n 2` (equal to round-off): eigenvalues of the Laplacian through a generic `pde` (`damping: 1 s/m^2`) on the unit square, rates 1.92–2.01 (P1) and 3.81–3.99 (P2) on the first four, the double eigenvalue (1,2)/(2,1) as an eigenspace (exact modes left outside the computed span by 1.2e-4 to 1.4e-4 at h = 0.1, P2), unit cube 3π² to 4.6e-4 (rate 3.82); raw options that move the target change the modes found; the axial bar and cantilever of ADR 0028 unchanged. Docs: model file reference, "Eigenvalue steps".
- GUI (`omphys-gui`, ADR 0036 M1 PR 9): the geometry and the 3D view. *Geometry → Import geometry file* (STEP, IGES, BREP, STL, Gmsh mesh; path relative to the model; a CAD file replacing another keeps the names' mapping) and *Primitive* (interval, rectangle, disk, annulus, box, cylinder, sphere, as the space allows). The 3D view (PyVista, pyvistaqt) shows the geometry with the solver's names (`api.preview`, run in a separate process because Gmsh starts only in a main thread; about 2 s, rebuilt when the geometry, mesh or parameters change, or with F6), coloured by region, boundary or interface, with the list of names and of the unnamed outer faces beside it. Picking by click or from the list fills the form's field of names (a condition's boundaries, a material's regions); an unnamed outer face of a CAD or STL file gets a `plane` (2D: `line`) or `box` selector checked against the CAD inventory with the mesher's rule, so it takes exactly that face, and a side of a box, rectangle or interval its side name; the new boundary is declared and selected in the model, comments kept. Without OpenGL the list still picks. New dependencies of `omphys-gui`: `pyvista`, `pyvistaqt`, `gmsh`. The core now reports a Gmsh wheel that cannot load a system library (`OSError`, e.g. `libGLU` missing on Linux) as the missing engine, as it did for a missing package. Not yet: a preview of a model that does not validate, rectangle picking, proposing interfaces.

### Changed

- The engine image and the WSL distribution do not hold the desktop GUI (`omphys-gui`) and Qt; the Linux installer does (#408).
- Building the documentation needs Python 3.13 or later (Sphinx 9.2); the packages still support 3.12 (#408).
- A `pde` whose `mass` is a constant zero is treated as first order, and its transient steps are accepted (#397).
- When Newton's method stops because the backtracking line search is stuck, or runs out of iterations with it, the error suggests `solver.line_search: basic` (#373).
- With `linear_solver: iterative`, transient steps and the members of coupled groups also give GAMG the rigid-body motions of a solid: about half the CG iterations or fewer in the tests (18 against 41 in a quasi-static Saint Venant-Kirchhoff step), same results (#370).
- The installed packages are read once per process instead of at every use, and the GUI reads its units from the cache: about 0.1 s less processor time per check in the GUI, 0.9 s less for its units, and about 0.5 s less per run when several run in one process (#380).
- Engine image (`image.yml`): the image is built once and its integration tests run in four parallel jobs, about 19 min instead of 45 to 80; the check "Build and test the engine image" passes only if every part did (#382).
- Faster setup: the unit registry is read from a cache in the user's cache folder (`OMPHYS_UNIT_CACHE` sets the folder, or `off`), the model file is parsed once and the entry points are read once per catalog (#343).
- Solid mechanics with `linear_solver: iterative`: stationary solves (linear and Newton) give GAMG the rigid-body motions as near-null space, through a new optional formulation hook `near_nullspace`. On a clamped bar the CG iterations fall to between a half and a third in 2D and 3D, and barely grow with mesh refinement (3D P2: 66/93/99 to 27/30/30). The direct solver is unchanged; transient and coupled steps still use PETSc's default (#347).
- A periodic target node without a source point at its image is now an error (#348).
- Members of a coupled group whose residual is affine in their own field keep their matrix, its factorisation and their load while nothing in them changes. In a flow chamber with 100 time steps, residual assemblies fell from 408 to 108 and Jacobian assemblies from 102 to 2, with the same temperatures to round-off. Affinity is detected from the forms; the manifest counts evaluations and assemblies under `affine` (#349).
- Heat and species transport with SUPG: all the volume terms of the equation share one quadrature degree, lower than UFL's own estimate (8 instead of 18 for a Poiseuille profile with P1), also on curved cells and when a term reads the field of another physics. Assembly is cheaper where the velocity or the coefficients vary inside the cells; with stiff reaction rates the error of the solution stays within 0.5 % of that of a degree 20 rule in the cases measured. `discretization.quadrature_degree` still sets the degree of every term. (#360, #371, #387)

### Documentation

- `discretization.quadrature_degree`: how the automatic estimate treats a quotient by the unknown, `c / (K + c)`, and when to check it against a higher degree (#398).
- Removed the claim that `coupling: implicit` has no stability limit (#365).
- Theory page "Anisotropic material properties" (ADR 0048 PR 4, ticket `ANISOTROPY_EXTRAS`): symmetric positive definite property tensors and their checks, principal values and orientation (2D angle, 3D axes, Z-Y'-X'' angles, orientation varying in space), the weak form with a tensor and its coercivity, boundary conditions in terms of the normal flux n·K∇u (insulation is not ∂u/∂n = 0; cross flux on fixed faces; continuity at interfaces), axisymmetric models in (r, z, θ), SUPG along the velocity, derived fluxes and Joule heating E·σE, the corner-reaction convention (referenced), and the verification of PRs #259 and #269. Two short complete models (2D full tensor; axisymmetric principal values with an angle) are checked by the documentation model test. Linked from the theory index, the how-to and the model-file reference.
- Architecture document: the requirement tables (RF-01 to RF-34, RNF-01 to RNF-12) gain a status column (Done, Partial, Missing) with the evidence of each item (pull requests, test files, documentation pages), checked in the code on 2026-12-13, and a measured summary: functional requirements 80.9 % met (must 93.8 %, should 64.3 %, could 16.7 %; Partial counted as half), non-functional 75.0 %; unit-test coverage 62.8 % of the statements overall and 98.0 % in the core's domain and application layers (ticket `REQUIREMENTS_STATUS`).

### Fixed

- Solid mechanics, `formulation: mixed` with `poissons_ratio: 0.5`: where the displacement is prescribed on the whole boundary of a body, its pressure, normal stresses and reactions came out with an arbitrary, mesh-dependent constant and no warning. This also affected 1.0.1. The pressure now has zero mean over each such body, with a note in the run and the manifest; prescribed displacements that change its volume are refused; eigenvalue steps fix one constant per separate body (#407).
- With several processes, meshes are split by SCOTCH instead of ParMETIS. With ParMETIS, dolfinx 0.11 leaves a message of its own unfinished, which holds one MPI communicator per mesh on process 0 (corrected in dolfinx 0.12): after about 2000 meshes in one Python process dolfinx aborted, or raised `cannot create std::vector larger than max_size()`. SCOTCH runs with one thread per process, so that the same model gets the same split at every run (`SCOTCH_PTHREAD_NUMBER` changes it). The split differs from earlier versions; results agree to rounding (#406).
- Licence inventory: a section names every copy of Gmsh (GPL-2.0-or-later) with its source, and the Linux installer's inventory lists every wheel it carries. Gmsh is no longer bundled a second time as a PyPI wheel (#405).
- The help of `omphys fluid` and `omphys uq` shows the extra to install, `"omphys[fluids]"` and `"omphys[uq]"`; without CoolProp, `omphys fluid` suggests only `pip`, as conda finds no solution next to dolfinx 0.11 (#408).
- Several runs in one Python process (sweeps, notebooks) no longer hold the meshes of the earlier ones, each with 7 to 28 MPI communicators, of which MPICH has 2048 (#369).
- A sweep (and a sensitivity study) no longer loses results when several steps give the same one: the names of modes, when more than one step gives modes, and of a field's range, when more than one step solves it, end in `@<study>.<step>`, as those of probes do; otherwise they stay as they were. This also affected 1.0.1. A pattern that does not say the step gets a note with the names it leaves out. Buckling load factors are now results: `mode.<physics>.<n>.load_factor` (#393).
- An eigenvalue step of an equation with convection (a non-symmetric matrix) is refused with a message; it used to return wrong rates with no warning (14.46 instead of 16.12 in a 1D case). This also affected 1.0.1 (#397).
- State variables with `coupling: implicit` on a physics with a time derivative conserve an exchange with the field, however fast. In 1.0.1 the exchange was off by the order of the rate constant times the step (3 % at 0.1, 73 % at 2 in a closed box), with no warning. The variable now takes the time scheme of the step: with backward Euler and nothing exchanged it is of order 1, where it was of order 2. Results of such models change (table in ADR 0042). A limit remains: a rate that is not linear in the field loses or gains some matter at every step, by the interpolation's error, which falls with the mesh. In a slab of 99 cells whose traps fill, the flow at 100 s was 2.6 % below that of an independent open-source code, with no warning; compare two meshes (#394).
- The heat of an electrical contact was left out, with no warning, when the electric physics was solved in an earlier step than the heat transfer. This also affected 1.0.1: in two bars in series the heat that left was 31 % below the electric power, exactly the power of the contact (#402).
- Periodic conditions: target nodes that follow a source node with a prescribed value (sides whose meshes do not match, or a condition on the source only) now receive its exact share in linear stationary, θ and generalized-alpha steps, also when the value changes with time. Before, the solution near such a corner was wrong by up to 6 % of the prescribed value, whatever the mesh. The run note about these nodes is gone (ADR 0052) (#358).
- GUI: the window opens inside the screen and the forms fit narrow panes on small and scaled screens (at 150 % on 1366x768 the widest still scroll); sweep points are numbered from 0 everywhere, as their folders (#362).
- A transient run now warns when an exchange between a field that stores and a state variable is not conserved (above 5 % of the variable's largest value), which can still happen with `coupling: explicit`. With backward Euler and a rate constant times step above about 1, the field could stop changing and the run ended without a message. The results themselves are unchanged; see the note of 23/12/2026 in ADR 0042 (#365).
- The rigid-body modes of a field split no longer fail for bodies of about 1 nm (#370).
- `omphys-gui`: an edit made in a form no longer clears the undo history of the YAML tab (#374).
- Eigenvalue steps could miss copies of a repeated eigenvalue (symmetric bodies) and return the next one instead, with no warning. The solver now looks again until none nearer is left; results of symmetric models may gain a mode. This also affected 1.0.1 (`eigenvalue` and `eigenfrequency` steps) (#383).
- Release tooling: each package requires the others from the release's own version on (`omphys>=1.1.2,<2` in 1.1.2), and `release.py check --tag` refuses a tag whose ranges accept older packages (#384).
- A run leaves PETSc's options database as it found it. In one process, a later run with the same study and physics names took the solver options it did not set itself (after a coupled group with `linear_solver: iterative`, a solid alone needed about 50 % more iterations, to another stopping test) (#385).
- `omphys validate`: a misspelt required key is one problem, at the key written, instead of two, and a material property (or any value with alternatives) with a wrong key no longer shows the errors of the other alternatives (#341).
- The message that refuses a separate geometric stiffness for a hyperelastic solid now says that buckling and prestressed steps use the tangent of its nonlinear terms (#347).
- Errors found while the geometry is built or meshed (primitives, shapes, CAD, STL and mesh files, interfaces, refinements, periodic constraints) now give the key and the line of the model file, in `omphys run`, `omphys mesh`, `omphys verify` and both geometry previews. Such messages no longer start with `meshing:` or `geometry:`; `SimulationError` has a `location` (#353).
- `omphys verify` halves `mesh.min_size` together with `mesh.max_size`, instead of stopping when the latter falls below it (#355).
- `omphys-runner`: stopping a run (abort or timeout) ends that run's own process tree and nothing else. The stop went to the process group of any `Popen`, also of one started by an injected `popen` factory without a group of its own, so the signal reached nobody and the run went on; the group is now signalled only when the process really leads one (checked at the start), and otherwise the process is stopped alone. On Windows the tree is ended from the process down (`taskkill /T /F`), so the children of a run stop with it; before, only the program started was ended. Tests reproduce both (Linux and Windows) and check that another process survives; the runner's unit tests now also run in the *GUI* job on Windows. The FreeCAD add-on's vendored copy is updated.
- Tests under `mpirun`: each MPI process now gets its own pytest temporary root, `<tmp>/pytest-mpi-rank<rank>/` (a repository `conftest.py` sets `PYTEST_DEBUG_TEMPROOT` from `PMI_RANK`, `OMPI_COMM_WORLD_RANK` or `PMIX_RANK`; nothing changes outside MPI or with `--basetemp`). Before, the processes shared `pytest-of-<user>/` and each pruned the other's numbered folders (`rm_rf` warnings). Applies to the CI's MPI step and to local `mpirun -n 2` runs alike (ticket `FLAKY_MPI_SOLID_INCOMPRESSIBLE`). The flaky CI failures themselves were aborts inside dolfinx's MPI exchanges, not temporary folders.

### Security

- docutils 0.23.1 for every Python version of the development lock (GHSA-c3cf-rq9c-2hg9, GHSA-v94f-35v7-v735); it only builds the documentation (#408).

## [1.0.1] - 2026-12-13

Two features held back from 1.0.0 (author's decision, 2026-12-12).

### Added

- `coupling: implicit` for user state variables (addendum of 12/12/2026 to ADR 0042, ticket `PEF_STAGE3_GENERIC_GAPS` part 3): the carrier's field and the state solved together in each step, by a fixed point over the step (the forms read the line from `yⁿ` to the estimate of `yⁿ⁺¹`; the ODE integrated with the step's solution by its own scheme; Aitken relaxation; `coupling_tolerance`, relative, default 1e-8; 50 solves at most), in single physics (every step, Crank-Nicolson start-up half-step and adaptive attempt; Newton restarts from the last solution) and in coupled groups; the default `explicit` predictor is unchanged. Converged it is the fully implicit step of the coupled system. The run manifest's notes give the cost (steps, solves, most per step). Verified, serial and `mpirun -n 2`: relaxation through the field (`u = p`, `dp/dt = −k u`) equal to the coupled trapezoidal rule to 1e-9, order 2.00, where the explicit predictor at `kΔt = 2` gives `p = −1` (exact 0.018); MMS in time on a bar with `p` exchanging with `u`: backward Euler order 1.00 in `u` (explicit 0.80–0.91 at the same steps), Crank-Nicolson order 1.97–1.99 in `p` (explicit 1.77–1.88, errors 2.3–2.9 times larger); conductivity fed back by the state through Newton order 2.00; a segregated group gives the single physics' result. Cost: 3 to 6 solves of the field per step in these cases (up to 8 at the coarsest steps of the stiff MMS). Docs: model file reference and how-to "Add an ODE at every point".
- Electrostatics: Maxwell capacitance matrix (ADR 0049, decision 5 and addendum of 12/12/2026; ticket `ELECTROSTATICS_EXTRAS`). The conditions `electric_potential`, `ground` and `floating_potential` take an optional `terminal` name (conditions with the same name form one terminal); when a setup names terminals, the run also reports C_ij, the consistent charge on terminal i with terminal j at 1 V and the others at 0 V (no charges; fixed potentials not named held at 0 V; floating conductors not named left floating and uncharged, eliminated), one solve per terminal with the factorisation already used for floating conductors. Written to `<stem>_capacitance_matrix.csv` and to `manifest.json` under `engine.matrices` with `symmetry_error`, `mutual_capacitance`, `ground_capacitance` (row sums) and, for two terminals, `two_terminal_capacitance`; units F, F/m on plane 2D, F/m² in 1D. Core: `FenicsxContext.matrices` and `MatrixReport` (a formulation's small matrices, written by the backend; single and coupled solves). Verified, serial and `mpirun -n 2`, symmetry error < 1e-12: parallel plates 1D/2D/3D to 1e-15; three dielectric layers in series to 1e-13 (one terminal and both); plane 2D coaxial annulus (P2) 9.2e-3 → 2.4e-3 from 0.4 mm to 0.2 mm cells (polygonal circles, rate 1.9); axisymmetric coaxial 1.8e-6; concentric spheres 3.4e-4; three concentric conductors against the closed form to 4.8e-4 with C_13 = 0 and rows adding up to zero, the middle shell floating giving the series capacitance to 4.2e-4; two equal wires in a grounded box with C_11 = C_22 to 3e-7. How-to "Compute a capacitance matrix". The superposition solves (floating conductors too) now solve into a PETSc vector destroyed at once instead of `Function.x.petsc_vec`, which the garbage collector freed at different times on each process and could hang `mpirun -n 2` in the next collective call.

## [1.0.0] - 2026-12-13

First stable release (author's decision, 2026-12-12). Since 0.1.0 it brings: the mandatory
v1.0 requirements (RF-01 round primitives and boolean shapes, RF-08 anisotropic properties,
RF-14 electrostatics, RF-28 `omphys report` and `omphys bench`); material properties as
expressions, state variables (ODEs per point), global variables and events, the
electroquasistatic formulation and region integrals and aggregates; Pennes bioheat with
Arrhenius damage and vascular stasis (`omphys-bio`, first on PyPI with this release),
advection in heat transfer, hyperelastic dynamics and thermal expansion in solids, the
weak and general forms of `pde`; the engine runner `omphys-runner` (first on PyPI with this
release), progress events, the complete model schema and the first milestones of the own
GUI; the Linux installer; and new validation cases against an independent reference solution. Versioning from here on
follows Semantic Versioning for 1.x: modules require `omphys>=1.0,<2`. conda-forge and the
arXiv preprint come after this release (ADR 0030, answer 4, as amended).

### Added

- Anisotropy, the tests left from ADR 0048 (ticket `ANISOTROPY_EXTRAS`), serial and `mpirun -n 2`: a scalar and a rotated tensor conductivity in one model (layers in series through `omphys run`, P1 and P2: piecewise-linear temperature exact, outer flows and the flows leaving each side of the interface equal and opposite to 1e-9); electroquasistatic MMS with a full σ tensor and a rotated ε_r (L2 fitted: 2D P1 1.98, P2 3.05; axisymmetric 2.08, 2.99); a rotated slab heating from one face against the erfc solution with the normal conductivity k_nn = K_xx (backward Euler 0.97, Crank-Nicolson 1.96); Pennes bioheat in a muscle slab with fibres at 30° against the cosh profile with m² = h_v/K_xx (temperature to 1e-5 K, skin and side flows to 1e-5). The consistent flow of two fixed boundaries that meet at a corner is off by the corner's share, about h(f_a − f_b)/4 per shared node, first order in h (the total is exact): documented in `reaction.py` and "Run a model", with a test on a rotated slab held on every face (each face 6 % to 12 % off on 0.25 m cells, half on 0.125 m, the sum zero to round-off).
- `output.formats: []`: a run that writes no field file (no XDMF, VTX or VTK), for long transient runs read from samples; probes, `<stem>_regions.csv`, region integrals and aggregates, events and `manifest.json` are written as before, at the same instants; an eigenvalue step records no `file` for its modes (with VTK alone it now points to the `.pvd`, not to an `.xdmf` that was not written). Integration test: `modules/pde/tests/integration/test_pde_adaptive_zero.py` (serial and `mpirun -n 2`), `test_heat_output.py`, `test_heat_eigenvalue.py`.
- Verification of the adaptive step's `absolute_tolerance` (ADR 0023, answer 2, already implemented) on a field that starts at zero and crosses it (`u = sin(πx)·4t²(0.5 − t)`): relative to the field alone the step-doubling estimate stays at 1/3 of its size and the step falls to `min_step` at t = 0; with `absolute_tolerance: 1e-5` the run takes 285 steps (the smallest 1.2e-3 s) and follows the exact solution. How-to "Run a model": when to add `absolute_tolerance` (fields at or crossing zero, a voltage between pulses).

- `discretization.quadrature_degree` (optional, every physics): fixes the quadrature degree of all the physics' integrals (`dx`, `ds`, `dS`, also in continuity groups), recorded in `manifest.json`. Without it UFL estimates each integrand's degree, which nested non-polynomial functions push to ~1500 points per cell (a conductivity nesting exponentials of `norm(grad(V))`). Benchmark `pef_flow_chamber_reference` stage 3 fixes it at 8 (about 8 times faster, pole values unchanged to 1e-10), writes the stretches between pulses every 0.5 ms, and `compare_ep.py` takes the pole Nt column of the E5 grid unambiguously and reads a run without memory resets.

- Anisotropic material properties (ADR 0048, RF-08): `thermal_conductivity` (heat, bioheat), `electrical_conductivity` (electric currents, Joule heating), `relative_permittivity` (electroquasistatic and electrostatics) and `diffusivity` (species) may be a symmetric tensor, declared per property by the physics (`ParameterSpec.tensor`). Model file: a full `tensor` (constants, model axes) or `principal` values (each constant, table or expression) with an `orientation` on the material entry or the property (`angle` in 2D/axisymmetric; `axes` or Z-Y'-X'' `angles` in 3D; constants or expressions of space). Checks in `omphys validate`: shape per space, no tensor in 1D, symmetry, eigenvalues within the scalar bounds (closed forms, pure Python), orthogonal constant axes, orientation reads only space, axisymmetric (r, z, θ) without helical terms, library files give `principal` only. Core: domain `TensorModel`, `PrincipalModel`, `Identity`/`Angle2D`/`Axes3D`/`EulerZYX`; `FenicsxContext.material_tensor_field`, `material_tensor_expression`, `material_is_tensor`, `along` (SUPG value along the velocity); the scalar helpers refuse a tensor; a scalar property keeps the old forms. Weak forms, natural fluxes, derived `current_density`/`electric_displacement`/energy density, Joule `E·σE`, bio SAR and SUPG use the tensor; the run manifest lists `anisotropic_materials` (with `matrix_si`). Verified, serial: MMS with principal values rotated 30° (2D: L2 P1 1.84, P2 3.14; H1 1.05, 2.09) and by three Euler angles (3D: L2 P1 2.37, P2 3.27; H1 1.08, 2.13); orientation varying in space with k₁ tabulated in T (Newton: L2 1.86, 3.14); axisymmetric full (r, z) tensor with off-diagonal terms (L2 2.11, 3.13); electric currents with a full σ tensor (2D L2 2.01, 3.13; 3D 2.47, 3.28; current density rates p) and electrostatics with rotated ε_r (L2 1.94, 3.14); species with rotated D, with and without SUPG (L2 2.05/2.09, 3.13); orthotropic plate against its closed form (2.34, 3.15) and the same plate rotated by 30° giving the same errors to 1e-12; rotated slab exact at P1 with consistent heat flows K_xx G H and K_yx G W to 1e-9; Joule power E·σE A to 1e-9. How-to "Model an anisotropic material".

- `electrostatics` physics in `omphys-electric` (ADR 0049, RF-14, first part): −∇·(ε₀ε_r∇V) = ρ_v in dielectrics, `relative_permittivity` required (constant, table or expression; one that reads the potential or the time goes to Newton's residual), source `space_charge_density`, conditions `electric_potential`, `ground`, `zero_charge`, `surface_charge_density` (outer, or the jump of D on an interface) and `floating_potential` with a given `charge` (superposition: n + 1 solves with one LU factorisation, V_f in the run's notes; stationary steps, linear permittivity, a fixed potential elsewhere). Outputs: consistent `charge` per boundary, derived fields `electric_field`, `electric_field_norm`, `electric_displacement`, `electric_energy_density`, region quantity `electric_energy` = ½∫E·D. Core: a formulation may define `region_quantities(context, setup, u)` (integrands reported per region and in total). Verified, serial and `mpirun -n 2`: MMS with ε_r(x) (L2 of V: plane 2D P1 2.00, P2 3.02, P3 3.99; 3D P1 2.01, P2 2.95; axisymmetric P1 2.00, P2 2.98; E rates p); parallel plates 1D/2D/3D P1/P2 (charge, energy, |E|, w to 1e-10); two layers in series and a surface charge on their interface (exact); uniform space charge (exact); coaxial cylinders (charge 1.2e-3 P1, 1.8e-6 P2); concentric spheres (3.4e-4, P2 on a polygonal mesh); floating plate uncharged and charged (V_f to 1e-15) and a charged floating sphere (V_f = Q/C to 3.4e-4). Theory page `docs/theory/electrostatics.md`. Not yet: capacitance matrix, `thin_dielectric_layer`, EQS consistency, tensor permittivity, forces.
- Gmsh round primitives and shapes combined by booleans (ADR 0046, RF-01): `disk`, `annulus` (2d, 2d_axisymmetric; centred on the axis, the half at r ≥ 0), `cylinder` and `sphere` (3d), hollow with `inner_radius`, concentric `layers` on disks and spheres; `geometry.source.shapes` with `regions` built by nested `union`, `difference` and `intersection` (OpenCASCADE, regions fragmented together, conforming) and `boundaries` named `shape.side`, matched geometrically on the result; mapping (expressions, exact sizes, revolved sizes in 2d_axisymmetric) in the run manifest. Verified, serial and `mpirun -n 2`: areas, volumes, lengths and surfaces of disk, annulus, sphere, cylinder, tube, union/difference/intersection of two disks (lens), drilled box, hemisphere, core and shell, rod in a block, layered sphere, hollow sphere and torus (2d_axisymmetric) and 1D intervals against their formulas; a hollow sphere (3d and 2d_axisymmetric, P2) converges to the radial solution at order 2. Example `thermal/hollow_sphere`.
- Material properties as expressions (ADR 0045): `{expression: "..."}` beside `value` and `table`, reading coordinates, `t`, parameters, global and state variables, the fields of every physics and their gradients (the own field included); its dimension checked against the physics'. `electric_currents` (σ), `heat_transfer` (k) and species (D) put a property of the own field, `t`, a state or a global variable in Newton's residual (exact Jacobian by UFL), otherwise in the bilinear form; every other property may vary in space. `norm(v)` has the subgradient 0 at `v = 0`, so Newton starts from a uniform field. Verified, serial and `mpirun -n 2`: MMS with σ(x, V, |∇V|) P1 2.07, P2 3.10; 1D σ(x, |V'|) against its closed form, order 2; σ = σ0 + c·s fed back by a state variable, order 1.92–2.13; heat walls k(x), k(T) exact.
- ADR 0048 (anisotropic material properties, RF-08) and ADR 0049 (electrostatics physics, RF-14), decisions only, no code yet. ADR 0048: a property whose specification allows it (`thermal_conductivity`, `electrical_conductivity`, `relative_permittivity`, `diffusivity`) may be a symmetric positive-definite tensor, given in full (`tensor`) or by principal values (each constant, table or expression) and an `orientation` (2D angle, 3D axes or Z-Y'-X'' angles, constant or varying in space) on the material entry; axisymmetric in (r, z, θ); weak forms take K∇u, fluxes and Joule heating E·σE use the tensor. ADR 0049: physics `electrostatics` in `omphys-electric`, -∇·(ε₀ε_r∇V) = ρ_v, conditions potential, ground, zero charge, surface charge (outer and interface), floating conductor with given charge (by superposition, one factorisation) and thin dielectric layer; outputs consistent `charge`, E, D, energy density, `electric_energy` and an optional Maxwell capacitance matrix; verification plans with MMS and closed forms (parallel plate, layers, coaxial, spheres, floating conductors).
- `omphys report` and `omphys bench` (ADR 0047, RF-28, RF-11, RF-27). `omphys report <results | manifest.json>` writes a self-contained Markdown (or `--html`) report of a run from its manifest, without solving again: model, versions, parameters, mesh, physics, solver statistics, coupled solves, fields, modes, boundary and region quantities, probes, warnings, notes, files; probes and region series plotted with matplotlib when installed (skipped with a note otherwise); `omphys run --report` writes it after the run. A module declares benchmark cases in a YAML file of its package (`ModuleManifest.benchmarks`): `run` cases with checks that select one manifest entry and compare it with a reference within an absolute and/or relative tolerance, `convergence` cases that reuse `omphys verify`; `requires` and private `reference: *.local.yaml` files make a case skip, never fail. `omphys bench [module ...]` prints PASS/FAIL/SKIP with measured value, reference and tolerance and exits 1 on a failure; `--list`, `--quick`, `--file`. First declarations: `heat` (`steel_wall`, P1, and `heated_slab`, P2, exact to 5e-8 K and 2e-11 W/m), `pde` (`manufactured`, L2 3.26, H1 2.13) and `benchmarks/validation/benchmarks.yaml` (`heat_plate_reference` within the reference's mesh spread, `petri_electrodes_reference` skipped without its private data).
- `global_variables` and `events` (ADR 0043): scalars of the model, read by name in every expression, set at instants `start + k·period` (optional `end`) or a list of times of a physics' transient steps to an expression read at a point probe or reduced over a region (`max`, `min`, `mean`); the stepper lands on the instants (fixed and adaptive steps; outputs unchanged), the changes go to the run manifest. Verified, serial and `mpirun -n 2`: an analytical sawtooth reset by events (quasi-static, backward Euler and adaptive carriers, probe and region), exact to 1e-12, and a carrier whose source reads the global, nodally exact.
- `state_variables` (ADR 0042): ODEs per point written in the model file, `dy/dt = rate`, carried by a physics (its transient steps integrate them, quasi-static ones included), restricted to regions, values in DG elements; the rate reads the variable, the fields and their gradients (`norm(grad(V))`), other state variables, `t` and parameters; schemes `exponential` (rates affine in the state, exact for frozen coefficients, stable however stiff), `explicit` (Heun) and `implicit` (trapezoid, Newton per point). Every expression reads them as fields of the carrier; the carrier's forms through the explicit predictor (ADR 0038 note), and the `pde` module sends such terms to Newton's residual. Output as fields, probes and region aggregates per instant. Verified, serial and `mpirun -n 2`: decay exact (exponential), order 2 (explicit, implicit), driven by a solved field and its gradient order 2.00, conductivity fed back by the state order 1.92–2.13, stiff relaxation in one region exact, θ carrier keeps order 1 and 2.
- `electric_currents`: electroquasistatic formulation (ADR 0044), `options: {formulation: electroquasistatic}`: the displacement current −∇·(ε₀ε_r ∇∂V/∂t) is added and transient steps integrate the potential with their scheme (backward Euler, Crank-Nicolson, adaptive), from an initial potential; new material property `relative_permittivity` (dimensionless, constant or tabulated; in the potential through the stored quantity and Newton); the terminal `current` is the total one, derived fields `displacement_current_density` and `total_current_density`; Joule heating stays σ|∇V|². Core: `PhysicsOption.time_dependent` (choices that give a quasi-static physics a time derivative), `FenicsxContext.rate` and `integrate(rate=...)`; coupled groups keep the start of a θ-integrated member without the first instant's Dirichlet values, as single-physics steps do. Verified, serial and `mpirun -n 2`: MMS in space (P1 2.00, P2 3.01; axisymmetric 2.00, 2.98) and time (BE 0.98, CN 2.08), a two-layer lossy capacitor under a step voltage (exact τ; rates 0.99 and 2.00; total current to 3.5e-4), Schwan's single-shell cell (axisymmetric, against the exact Laplace-domain solution to 3.4e-4 V of 1.35 V, Schwan's formula within 2 % from t ≥ τ), Joule power of the relaxing capacitor (segregated and monolithic).
- Benchmark `pef_flow_chamber_reference`, stage 3 prepared: the cell-scale model with electroporation (`model_micro_ep.template.yaml`: electroquasistatic `electric_currents`, ADR 0044; pore density as a state variable of the membrane, ADR 0042; membrane conductivity as an expression of it and of |∇V|, ADR 0045; memory `N_eq` reset at the pole by a periodic event, ADR 0043; the pulse train as one expression), `build_models.py ep_*` (fine steps inside each pulse window, coarse between, steps ending on the event instants; 300 V and 500 V cases) and `compare_ep.py` against the reference export E5 (provisional tolerances; skips without the private data), unit-tested on synthetic data. Runs once ADR 0044 and 0045 are merged.
- Benchmark `pef_flow_chamber_reference`, stage 2b: the cell-scale electric model without pores (layered sphere in a box, 2d_axisymmetric, Gmsh mesh with structured shells from `build_micro_mesh.py`), verified against the exact solution of concentric spheres in a uniform field (`compare_micro.py`, integration test `test_electric_layered_sphere.py`), comparison with the reference export E4 ready.
- How-to guides "Add an ODE at every point" (`state_variables`, ADR 0042: a resin slab whose degree of cure follows an Arrhenius rate of the temperature, with probes, region aggregates and a cured fraction) and "Set a value at given instants" (`global_variables` and `events`, ADR 0043: a thermostat that samples a probe every 30 s and switches a heat flux), each with one complete model checked by `omphys validate`, linked from the model file reference.
- `output.region_integrals` (∫f dx or mean of an expression per region), region aggregates of solved fields at every output instant to `<stem>_regions.csv`, and `norm()` with `grad`/`dot`/`inner` wherever derivatives are allowed (`norm(grad(V))`); ADR 0041.
- Expressions up to 500 000 characters (2000 before), long chains read as balanced trees, and the `pde` boundary flow unit written with the named SI units (`W/m`, not `kg*m/s**3`); ADR 0041.
- `omphys-bio`: RF ablation example `examples/bio/rf_ablation` (needle in liver, Joule heating with σ(T), bioheat, damage), `linear_in_temperature` for σ(T), Arrhenius pairs for muscle and blood with sources.
- `omphys-gui` runs (ADR 0036 M1 PR 10): engine settings from `engine.json` or by hand, engine check (`omphys --version`, version skew warned), `omphys run`/`sweep --progress jsonl` through `omphys-runner` with phase, progress bar, log and abort.
- `omphys-gui` live validation (ADR 0036 M1 PR 8): `api.validate_text` in a worker 0.3 s after each edit, stale results dropped; markers on the tree (up to the root), the form's fields and the problems panel, with sign and word.
- `omphys-gui` forms generated from the complete schema (ADR 0036 M1 PR 7): quantities with a converting unit box, expressions, tables, choices, name pickers, `type` variants, YAML blocks; schema loaded in a worker.
- `omphys-gui` (`gui/`, ADR 0036 M1 PR 6, preview): main window (model tree, settings, YAML tab, problems, log, 3D placeholder), open/save keeping comments with `ruamel.yaml`, CI job *GUI* (pytest-qt offscreen, Linux and Windows).
- `bioheat`: thermal damage feeding back into the blood perfusion (vascular stasis), option
  `perfusion_damage` (needs `thermal_damage: arrhenius`): `exponential`, ω_b = ω_b0 e^(−Ω)
  = ω_b0 (1 − F_d), or `stasis`, ω_b = 0 from Ω ≥ Ω_c (physics parameter `stasis_damage`,
  1 by default); `none` (default) leaves results unchanged. The perfusion term goes to
  Newton's residual with the damage predicted explicitly over the step,
  Ω* = Ωⁿ + (t − tₙ) k(Tⁿ), which keeps the order of the scheme (note of 11/12/2026 in
  ADR 0038, point 4). Verified, serial and `mpirun -n 2`: uniform heating against the coupled
  ODE (RK4), backward Euler 0.98 in T and 1.00 in Ω, Crank-Nicolson 1.95 and 1.96; one step's
  perfusion fraction equals e^(−Ω*) to 2e-14; `stasis` stops the perfusion in the expected
  step and T then rises at Q/(ρc_p) to 1e-8 K.
- `omphys-runner` (`runner/`, import `omphys_runner`; ADR 0036 §5, GUI milestone M0 PR 5): the
  engine runner of the FreeCAD add-on and the future GUI, standard library only (Python ≥
  3.11), no GUI toolkit. Starts `omphys run`/`sweep --progress jsonl`, serial or `mpirun -n N`,
  natively, through WSL or Docker (engine file or settings); reads standard error line by line
  into typed progress events checked against format version 1 (unknown events kept, invalid
  lines reported with the reason, other lines passed on as output); `EngineRun` (iterate,
  `cancel`, `wait`) and `run_engine` (callbacks); cancel and timeout stop the whole process
  tree (process group on POSIX: `mpirun` and its ranks); `RunOutcome` with the `done` event and
  the manifest (or `sweep.json`) as a path the caller can open (`/mnt/f/...` → `F:\...`). The
  add-on's `engine_file.py`, `process.py` and command builder moved there; the add-on keeps a
  byte-identical copy in `omphys_freecad/_runner/` (`scripts/vendor_runner.py`, checked by a
  test). Not on PyPI yet. How-to: *Run the engine from Python*.
- Validation case `benchmarks/validation/pef_flow_chamber_reference` (stages 0 and 1): a plane
  flow chamber between parallel-plate electrodes, with the electric field of
  `electric_currents`, temperature in the `pde` physics (prescribed Poiseuille convection,
  constant duty-averaged Joule source, Robin electrodes) and `omphys sweep` over the cases.
  The reference is the author's unpublished model in a commercial code: values stay in a git-ignored
  `parameters.local.yaml` (template committed) and `compare.py` reads the reference tables
  from `OMPHYS_THESIS_DATA`, skipping cleanly without them.
- `heat_transfer`: advection by a given velocity (ADR 0040), source `advection` with
  `velocity_<coordinate>` (m/s, expressions in x, t or another physics' field) and SUPG on by
  default (`streamline_stabilization`, the 1D optimal τ, as in `species_transport`); the run
  notes the largest cell Péclet number, and `enthalpy_flow` (∫ρc_p T u·n ds) is reported per
  boundary. Verified, serial and `mpirun -n 2`: MMS P1 1.98–2.01, P2 2.92–3.03 (2D, 3D,
  axisymmetric, with and without SUPG), backward Euler 0.98, Crank-Nicolson 2.11; the 1D
  boundary layer exact at the nodes with SUPG (1e-15 at Pe 200); a heated Poiseuille channel
  and pipe close `heat_flow` + `enthalpy_flow` = generated heat to 1e-8.
- `joule_heating`: optional `duty_factor` (dimensionless, [0, 1]; `100 us * 1 kHz` works),
  the cycle-mean source D σ|∇V|² of a pulsed field; `joule_power` is the mean power. The wire
  T(r) checked to 1e-9 K for D = 0.1, 0.25 (an expression in t) and 1.
- `electric_currents`: derived fields `electric_field` (−∇V) and `electric_field_norm` (V/m).
  Derived fields are now also sampled on the probes (`<stem>_<name>_probes.csv`, manifest).
- `output.region_aggregates` (a list of scalar fields, or `all`): minimum, maximum and mean
  (weighted by 2πr on axisymmetric models) per region and in total, in `region_quantities` of
  the manifest. Checked on layers in series (1e-9) and the coaxial |E| mean (5e-8).
- `omphys-bio` joins the release (`scripts/release.py` `PACKAGES`): no longer marked
  `Private :: Do Not Upload`; a `pypi` job in `release.yml` with its own environment
  `pypi-omphys-bio` (reviewer and `v*.*.*` tags, as the others; PyPI pending publisher
  registered by the author on 2026-12-11), a conda-forge recipe, and the engine image now runs
  its integration tests. First upload at the next tag. `update_sha.py` leaves the sha256 of a
  package that is not on PyPI at that version.
- Tissue library: Arrhenius damage parameters `damage_frequency_factor` and
  `damage_activation_energy` for `bio/skin` (Henriques 1947, A = 3.1e98 1/s,
  E_a = 6.27e5 J/mol, read in Ye and De 2017) and `bio/liver` (Kim, Jacques et al. 1996,
  A = 7.39e39 1/s, E_a = 2.577e5 J/mol, read in Chang and Nguyen 2004), so
  `{library: bio/liver}` is enough for `thermal_damage: arrhenius`. Muscle, fat and blood have
  none yet (no primary source could be read).
- Material library: carbon steel AISI 1020 (`metals/carbon_steel_aisi_1020`, ticket
  `MATERIALS_AISI1020`), tabulated in temperature: thermal conductivity (100-700 °C),
  electrical conductivity (100 and 200 °C) and density from the Lucefin C22E technical card
  (AISI/SAE 1020 equivalent); true specific heat, mean thermal expansion about 20 °C and
  dynamic Young's modulus and Poisson's ratio (20/50-600 °C) from Richter's measured
  "100 steels programme" values for unalloyed steels (TU Graz). Test checks the values against
  the sources.
- FreeCAD add-on (ADR 0039, ticket `FREECAD_BIO_PDE`): the physics FreeCAD's solvers lack.
  An *Omphys physics* analysis object, `bioheat` (Pennes: blood parameters, tissue perfusion
  and metabolism, Arrhenius damage options, SAR source; every FEM thermal constraint applies
  to it and the couplings take it as their heat physics) or `pde` (coefficient or general
  form with units, coefficients as quantities, vectors or expressions), with properties
  generated from what the modules declare (`physics_catalog.json`, written by
  `scripts/freecad_catalog.py` from `api.model_schema(modules=True)`); an *Omphys boundary
  condition* (`dirichlet`, `flux`) for a PDE; the solver's `ExtraYaml`, YAML merged over the
  model and checked by `omphys validate`; *Check* asks the engine (`omphys modules`) for the
  module physics and stops with a clear message without them (bioheat needs Omphys after
  0.1.0); the run summary lists the lesion volume (`region_quantities`). Verified through the
  add-on: a Pennes slab against its closed form (2e-5 K, P2), the lesion volume of a
  uniformly heated bar (exact), a PDE quadratic in both forms (1e-6 K), also in a real
  FreeCAD 1.1.4 headless (`freecad_smoke.py bioheat pde`).
- `solid_mechanics` and `solid_mechanics_plane_stress`: hyperelastic dynamics. With
  `dynamics: dynamic`, `neo_hookean` and `saint_venant_kirchhoff` are solved with inertia
  (3D, plane strain, plane stress, axisymmetric): generalized-α with Newton's method at every
  step (`NewtonAlphaStepper`, internal forces at `u_{n+1−α_f}`); with `spectral_radius: 1`
  the step uses a discrete gradient of the strain energy (`F_m S̄`, the stress averaged along
  the path from `C_n` to `C_{n+1}`; Simo–Tarnow for Saint Venant-Kirchhoff), so a free body
  keeps its energy to Newton's tolerance, where the midpoint rule let it grow until it blew
  up. New optional formulation hooks
  `stored_energy` and `discrete_gradient`; the manifest's `dynamics` entry reports
  `strain_J = ∫ψ dX`, `nonlinear` and `energy_conserving`. Verified: MMS in time with a
  homogeneous large deformation, rate 2.03–2.07 (ρ∞ = 1 conserving and midpoint, ρ∞ = 0.5);
  MMS in space of a large displacement in motion, P1 1.98–2.02, P2 2.97; small-amplitude bar
  as the linear one (1.8e-3 of the amplitude over a period at T/100); cantilever swinging its tip about 0.2 m (neo-Hookean, plane stress, P2) for 20 periods at
  T/40: `kinetic + strain` within 1.9e-13 of its start (the midpoint rule's grew 6.3 % in 20
  periods at T/80 and blew up at T/40). Still refused:
  a hyperelastic solid with inertia in a coupled group, the mixed formulation with inertia.
- `pde`: the restricted weak form (ADR 0026, item 8). `form: weak` writes the integrand in
  the usual weak-form sign convention (the contributions sum to zero) under `weak:`, with `test(<field>)`, `grad`,
  `dot` and `inner`, and boundary terms as `weak_contribution` conditions; the time terms are
  `damping`, `storage` and `mass` under `coefficients:`. Parsed by the expression grammar (no
  `eval`): `omphys validate` checks the unit (`source_unit` × `unit`, × m on a boundary), the
  shapes and that every term is linear in the test function, with the column of the problem.
  Verified, serial and `mpirun -n 2`: strong-form MMS of a nonlinear weak form, L2 rates 2.00
  (P1), 3.08 (P2); `omphys verify` (residual MMS) 2.17/1.08 and 3.26/2.13; heat in
  coefficient form against weak form to 1.6e-14 (3e-15 axisymmetric), a nonlinear general
  form against its weak form to 3e-16. The core gains `Scope.tests`, `ParameterSpec.tests`/`derivatives` and
  `PhysicsSetup.value_scope`; `test`, `grad`, `dot` and `inner` are now reserved names.
- Linux installer (ADR 0030, Decision 4 and order of work 5): `Omphys-<version>-Linux-x86_64.sh`,
  built with conda `constructor` from `conda-lock.yml` (as an explicit list: nothing solved,
  the same lock as the engine image) plus the release's wheels and the PyPI dependencies
  pinned by `uv.lock`, bundled and installed offline by its `post_install`. It shows `LICENSE`
  and the licence inventory on its licence page, installs per user into a new prefix
  (`~/omphys-<version>`), creates `<prefix>/launchers/` (`omphys`, `gmsh`, `mpirun`, ...,
  activating the environment first) and writes the engine file in `native` mode with their
  absolute paths. `.github/workflows/installer.yml` builds it on pull requests that touch it
  (run artifact) and in `release.yml`, installs it in batch mode and solves
  `examples/thermal/heated_plate` from a bare `PATH` (1 and 2 MPI processes); the release
  attaches it and its inventory, their SHA-256 added to `Omphys-<version>-SHA256SUMS.txt`.
  `docker/licence_inventory.py --prefix <env> --installer linux-64` writes the installer's
  inventory. macOS waits for an `osx-arm64` lock. How-to: *Install on Linux (and macOS)*.
- `solid_mechanics` and `solid_mechanics_plane_stress`: thermal expansion with the hyperelastic
  models (`neo_hookean`, `saint_venant_kirchhoff`) through `thermal_expansion`, by the
  multiplicative split `F = F_e F_θ`, `F_θ = (1 + αΔT) I` (3D, plane strain, plane stress,
  axisymmetric); MMS with a given thermal strain (P1 ≈ 2, P2 ≈ 3), free expansion and a bar
  held at both ends exact to 1e-13, coupled with heat transfer.
- `solid_mechanics` and `solid_mechanics_plane_stress`: option `stress_field: discontinuous`,
  which writes the von Mises (and Cauchy) stresses in discontinuous Lagrange elements of one
  degree less than the displacement, keeping the stress jump between materials.
- Progress events (ADR 0036, M0 PR 4): `omphys run --progress jsonl` and
  `omphys sweep --progress jsonl` also write one JSON object per line to standard error
  (rank 0 only under MPI, flushed per line): `start`, `validated`, `mesh_start`/`mesh_end`,
  `step_start`/`step_end`, `time_step` (index, count, `t`, `dt`), `newton_iteration`
  (residual), `coupling_iteration`, `warning`, `error`, and `done` last with the manifest;
  sweeps add `sweep_start`, `point_start` and `point_end`. Python: `progress=` on `api.run`
  and `api.sweep`, `api.progress_stream`. The format (version 1) is documented in
  `docs/reference/progress.md`, with its JSON Schema (`omphys schema --progress`). Without
  the flag the output is unchanged.
- `pde`: systems through coupling (ADR 0026, item 7). The coefficients of a `pde` may read
  `diff(<field>, <coordinate>)` of any physics' field (cross-diffusion, chemotaxis, a drift
  along a temperature gradient), checked by `omphys validate` like the own field's; physics
  that read each other are one coupled group, solved segregated or monolithic. A coupling role
  written into now checks the residual unit of the physics bound to it
  (`PhysicsInterface.residual_unit`; a `pde` declares its `source_unit`): a `pde` temperature
  in K/s bound to `joule_heating` is refused. Verified, serial and `mpirun -n 2`: two
  equations reading each other's field and gradient, P1 1.98/2.01, P2 3.02/3.28 with both
  strategies; a Soret equilibrium driven by a `heat_transfer` temperature to 4e-10; Joule
  heating into a `pde` heat equation to 7e-12.

- `pde`: the general form (ADR 0026, item 6): `form: general` with `flux` (Γ, a vector in
  [f]·m), `source` (F) and `storage` (S, [f]·s), as expressions of x, t, the field and its
  `diff`; `storage` makes a transient step difference `S(u)` in time (ADR 0024's protocol,
  Newton per step, `damping` folded in) and is recorded in the manifest with its SI unit and
  `term: storage`. A field-dependent `damping` now points to it. Verified: regularised
  p-Laplacian P1 1.97 / P2 3.07; storage `(2 + x) u` P1 2.00 / P2 3.08; nonlinear storage
  backward Euler 0.98 / Crank-Nicolson 2.02; `c u_t = D u_xx` against `exp(-t/τ)`,
  `τ = cL²/(Dπ²)`, to 4e-5 relative (c = 1 and 4).
- Geometry preview (ADR 0036, M0 PR 3): `api.preview(path, output)` and
  `omphys mesh model.yaml --preview out.vtu` build the geometry with Gmsh alone (no dolfinx,
  MPI or PETSc), named as in a run, and write a coarse tessellation as VTK XML (`.vtu`) with
  the cell data `region`, `boundary`, `interface` (the solver's tags), `entity` (the CAD face
  to pick) and `dimension`, and the names in the field data. The Gmsh meshers now share one
  plan (`GmshPlan`) for the run and the preview; for every example, a mesh file and STL files,
  the tags and the facet counts of each name equal the solver's (serial and `mpirun -n 2`).
- Complete model schema (ADR 0036, M0 PR 1): `api.model_schema(modules=True)` and
  `omphys schema --modules` compose, in JSON Schema 2020-12, the plain schema with what the
  installed modules declare: per physics type, its boundary conditions and sources (a `oneOf`
  by `type`, each parameter with `x-omphys-unit`, `x-omphys-dimension`, `x-omphys-varies-in`,
  bounds and default), options as `enum`s, degrees, discretisation sections, physics
  parameters and initial fields; the couplings' roles and parameters; the material
  properties with the physics that read them (`x-omphys-needed-by`); and `geometry.source` as
  the Gmsh adapters' models (CAD, STL, mesh file, primitives). Every example validates
  against it.
- State variables (ADR 0038, proposed): a formulation may return fields it accumulates in
  time from its solution (`StateVariable`, `state_variables`); the backend starts them, advances
  them after every accepted step (single physics and coupled clusters), writes them to
  `<stem>_<name>`, reports their range and carries them to the next step.
- `bioheat`: Arrhenius thermal damage (ADR 0032 item 5.2), option `thermal_damage: arrhenius`,
  material properties `damage_frequency_factor` (1/s) and `damage_activation_energy` (J/mol),
  field `thermal_damage` (nodal or `damage_field: cellwise`); exact at constant temperature,
  order 2 on a ramp.
- `bioheat`: lesion volume. With `thermal_damage: arrhenius`, the run manifest records under
  the new `region_quantities` the `lesion_volume` ∫[Ω ≥ 1] dx of each damaged region and in
  total, at the end of each transient step (m³; m² on plane 2D, m in 1D), summed over the MPI
  processes; `omphys run` prints it. Core: a state variable may define `region_quantities()`
  (`StateQuantity`), recorded as `RegionQuantity` entries of `SolveResult.region_quantities`;
  `FenicsxContext.volume_measure_unit`. Verified all-or-nothing at uniform temperature and
  within half a cell of the closed form on a linear profile (P1, P2, cellwise), serial and
  `mpirun -n 2`.
- `bioheat`: blood perfusion tabulated in temperature, ω_b(T) (ADR 0032 item 5.1): the exchange
  moves to Newton's residual. MMS with a five-point table (P1 2.11, P2 3.09), a deep-tissue
  closed form with ω_b linear in T (1.2e-7 K, surface flow to 1e-6) and lumped cooling
  (backward Euler order 0.98, Crank-Nicolson 1.93).
- `bioheat`: source `specific_absorption_rate` (W/kg, times each tissue's density) and, with a
  `joule_heating` coupling into it, the derived field `specific_absorption_rate = σ|∇V|²/ρ`
  (ADR 0032 item 5.3).
- Several materials in one solid (ticket `SOLID_MECHANICS_MODULE`, "material por região"):
  verified that each region of `solid_mechanics` / `solid_mechanics_plane_stress` takes its own
  material (E, ν, ρ are cell-wise fields), with `test_solid_multimaterial.py`, serially and with
  `mpirun -n 2`: a bar of two materials in series (plane stress, 3D, axisymmetric; P1 and the
  mixed P2-P1 form) exact to 1e-9, and two layers in parallel in plane strain (linear,
  neo-Hookean, Saint Venant-Kirchhoff at a 30 % stretch) to 1e-9. Documented the limits: the
  projected stresses and the mixed form's pressure are continuous, so they smear a jump at an
  interface (1.4 % in the reaction of mixed layers in parallel). No code change was needed.
- FreeCAD add-on (ticket `FREECAD_FEM_SOLVER`): thermal stress and current density checked
  through the interface. Analytic cases `test_thermal_stress_of_a_bar_held_at_both_ends`
  (heat + solid + `thermal_expansion`, bar heated by 100 K and held in x at both ends:
  σ_xx = −E α ΔT = −240 MPa; displacement below 1e-19 m, von Mises below 1e-14 relative,
  reactions ±96 kN to 1e-6) and `test_current_density_into_a_bar` (a `ConstraintCurrentDensity`
  in *Normal* mode against 0 V: potential below 1e-14 V, the `current_density` field back in
  FreeCAD as (1e7, 0, 0) A/m² to 2e-14 relative, 4000 A). `freecad_smoke.py` gains the cases
  `thermal_stress` and `current` (passed in FreeCAD 1.1.4 headless, which also confirms the
  sign of FreeCAD's normal current density: positive enters the body), and
  `freecad_gui_smoke.py` takes `OMPHYS_GUI_SMOKE_CASES` and checks that every pipeline is
  coloured by its own field (passed with `heat,thermal_stress,current` in FreeCAD 1.1.4 with
  its GUI, *Run solver* and task panel). Docs: a worked thermal stress example in
  `docs/how-to/use-omphys-in-freecad.md`; the add-on README no longer says the current
  density field is missing, and explains why the *Custom* (vector) mode is ignored.
- `api.validate_text(text, base_folder)` (ADR 0036, M0 PR 2): the checks of `validate` on a
  model given as text, for an editor's live validation; library materials are searched from
  `base_folder` as next to a model file. About 0.06-0.12 s on the largest examples.

### Changed

- Validation cases (author's decision, 2026-12-12): the cases in `benchmarks/validation/` and their heat integration tests take the suffix `_reference` (`heat_plate_reference`, `test_heat_contact_reference.py`, ...), and the reference code is no longer named. The reference tables and the scripts that built the reference models are no longer distributed: each case reads private `reference/*.local.csv` tables (git-ignored) and publishes only the differences from the reference, not its values; the integration tests skip without the private tables.
- Benchmark `petri_electrodes_reference`: no values of the author's model in git (author's decision, 2026-12-12; ticket `PETRI_FOLLOWUPS`), as in `pef_flow_chamber_reference`. `model.yaml` becomes `model.template.yaml` (every value a `$parameter`); `build_model.py` writes `model.local.yaml` with the `parameters` block of `parameters.local.yaml` (git-ignored), and `make_mesh.py` reads the dimensions from its `geometry` block (`--parameters` to choose the file); `parameters.example.yaml` documents the names with fictitious values. The README keeps the description of the case qualitatively and the comparisons as relative differences. `benchmarks.yaml` runs `model.local.yaml` and skips the case without it. With the author's values the mesh files are byte-identical to the previous script's and the model equal to the previous one (apart from its description).
- Benchmark `petri_electrodes_reference`: taped edges (author's decision, 2026-12-11). `make_mesh.py` encloses the metal and the film edges in the tapes, so only the film's gap face meets the electrolyte (`--open-edges` rebuilds the first version); reference rerun on a copy of the author's model with the same tapes. The Joule power now converges with the mesh in both codes (0.15 % and 0.24 % between their two meshes) and agrees to 0.01 %; the temperature rise at the end of the run to 0.01 % (gap centre) and 0.14 % (above the gap). `benchmarks.yaml` checks the gap potential (±2 mV) and the end temperatures (±2 mK) against the private reference.
- FreeCAD add-on version in lockstep with the release (0.1.0; `release.py bump`/`check` cover `package.xml`, `pyproject.toml`, `__version__`), so *Check Omphys engine* passes without the version warning; the FreeCAD GUI CI also runs `thermal_stress` and `current`.
- `omphys-runner` joins the release (`scripts/release.py` PACKAGES, `release.yml` matrix with environment `pypi-omphys-runner`, conda-forge recipe): first PyPI upload at the next tag, once its trusted publisher is registered.
- conda-forge recipes (`packaging/conda-forge/`): `sha256` of the 0.1.0 sdists from PyPI
  (checked against the downloaded files), `omphys --help` in the core's tests; all seven built
  and tested with rattler-build, ready for `conda-forge/staged-recipes`.
- README (English and Portuguese) and the documentation's landing page: a section "What
  Omphys adds" with the differentiators (user-written PDE, bioheat with Arrhenius damage,
  reactive species, built-in verification, run manifest, units, use without a GUI, modules)
  and a factual comparison with FreeCAD + Elmer/CalculiX and commercial suites; the status line says
  phase 1 is complete.
- Problems point to the value at fault (ADR 0036, M0 PR 2): an unknown condition or source
  type at its `type`, an unknown parameter at its key, a coupling's unbound or unknown role at
  its `physics`, and every material property problem (missing, wrong dimension, table read
  outside its field) at `materials.<label>.properties.<name>` (the line of the closest parent
  when the key is not in the file). YAML syntax errors carry their column, a repeated key its
  location, an empty file line 1. `YamlDocumentReader.parse(text, origin)` and the
  `DocumentParser` port; `validate_document` is the shared use case.
- Hyperelastic plane stress (ticket `SOLID_MECHANICS_MODULE`, ADR 0034):
  `solid_mechanics_plane_stress` takes `options: {material_model: neo_hookean}` or
  `saint_venant_kirchhoff` (thin plates in large deformations). The out-of-plane stretch λ₃
  is eliminated point by point with S₃₃ = 0: in closed form for Saint Venant-Kirchhoff (the 2D
  law with the λ* of linear plane stress), by six Newton steps in ln λ₃² written into the UFL
  expression for neo-Hookean (P₂ = μ (F₂ − λ₃² F₂⁻ᵀ)); Newton's Jacobian includes λ₃. The
  follower pressure acts on the edge thinned by λ₃; new derived field `out_of_plane_stretch`.
  Verified serially and with `mpirun -n 2`: MMS with large displacements, L2 rates neo-Hookean
  P1 1.98, P2 2.97, Saint Venant-Kirchhoff P1 1.96, P2 2.97; uniaxial
  tension of a thin plate against the closed form to 1e-9 (displacement, reaction, thickness
  ratio, Cauchy and von Mises stress; by displacement, dead traction and follower pressure;
  stretched and compressed); small strains equal to linear plane stress.

### Fixed

- Engine image (`image.yml`, run by `release.yml`): the MPI integration tests run one `mpirun -n 2` per test folder, as in `ci.yml`; one run of the whole suite was ended at ~75 % with exit code 15 and no failing test.
- Docs: the event changes (ADR 0043) are in `manifest.json` under `engine.events`, as the backend writes them, not under a top-level `events` (model-file reference, how-to "Set a value at given instants", ADR 0043 item 5).
- Coupled groups (ADR 0018) built their forms on DG0 placeholders, whose gradient UFL folds
  to zero, so a `diff` of another member's field vanished silently; the placeholders are now
  continuous P1.
- FreeCAD add-on: *Solver Omphys* and *Check Omphys engine* did not appear in the FEM
  workbench in FreeCAD 1.1 (the manipulator asked for the active workbench, which is not yet
  FEM when its menus are built); the entries are now anchored on FEM-only commands, and the
  GUI smoke test checks the menu and toolbar. The installer's closing note points to
  *Solve > Check Omphys engine*.
- The JSON Schema from `omphys schema` refused a lone name where a list of names is
  expected (`regions: plate`), which the validation accepts; it now allows both, also in
  `output.formats` and the geometry source models. Name lists carry `x-omphys-picks`
  (`regions`, `boundaries`, `interfaces`, `physics`).
- `electrostatics` with an anisotropic `relative_permittivity` (ADR 0048): the region quantity `electric_energy` multiplied the tensor by a scalar and every run stopped with a UFL error ("Can only integrate scalar expressions"); it is now ½ ∇V·ε∇V. Integration test: parallel plates with principal permittivities turned by 90° (charge, energy and energy density exact).
- 1D `interval` with `layers` of a few nanometres (a cell membrane between electrolytes): OpenCASCADE takes points closer than 1e-7 m as one and Gmsh stopped with "Could not create line"; the segments are now made with Gmsh's built-in kernel (integration test `test_gmsh_thin_layers.py`, 5 nm between two 1 µm layers, serial and `mpirun -n 2`). An exception from Gmsh that is not a `SimulationError` is now shared by every MPI process as an error (`Gmsh failed: ...`): raised on rank 0 alone it left the other ranks waiting for ever.
- Documentation checked by running every example of the new how-to guides (state variables, events, `formats: []`, `absolute_tolerance`, anisotropy, shapes, `omphys report`/`bench`) and of the electrostatics and electroquasistatic pages: "Add an ODE at every point" says that `initial` is a quantity (a bare number only for a dimensionless variable) and lists every file the run writes (the temperature files and the lossless `.bp` of the state variable); "Build a geometry from shapes" says that 2D messages name edges and adds the error of an unused shape; the electrostatics page no longer lists the tensor permittivity as missing; the expression example of the model file reference says where `N` comes from and its overview model has a valid placeholder DOI; `examples/thermal/hollow_sphere` has a probe at r = 1.5 cm and states the values of its mesh (332.99 K and 249.5 W against 333.33 K and 251.3 W). New tests: `core/tests/unit/test_docs_models.py` (every complete model in the how-to, reference and theory pages validates) and `core/tests/integration/test_howto_models.py` (the curing slab and the sampled thermostat run as written; files, `engine.events` and the validation message checked; serial and `mpirun -n 2`).

## [0.1.0] - 2026-12-10

The first release: `omphys` and the modules `heat`, `electric`, `solid`, `species`, `pde` and
`multiphysics`, all at 0.1.0, plus the FreeCAD add-on and the engine image.

### Added

- `omphys-bio` (ADR 0032, accepted 2026-12-10): physics `bioheat`, Pennes bioheat transfer:
  `heat_transfer` (every condition, source, degree, space and time scheme, reusing the heat
  formulation by subclassing) plus perfusion `ω_b ρ_b c_b (T_a − T)` and metabolic heat.
  Material properties `blood_perfusion_rate` (1/s) and `metabolic_heat` (W/m³); physics
  parameters `blood_density`, `blood_heat_capacity`, `arterial_temperature` (no built-in
  defaults). Verified serially and with `mpirun -n 2`: MMS L2 rates P1 2.10, P2 3.10; steady
  1D closed forms (fixed surface temperature to 1e-9 K and its heat flow to 1e-6, deep tissue,
  convection to 6e-9 K); lumped decay with backward Euler order 0.99 and Crank-Nicolson 2.00;
  sine decay; long-time equilibrium. Tissue library `data/materials/bio/` redone (muscle, fat,
  skin, blood) and liver added, with perfusion (stored in 1/s, conversion and density in the
  file) and metabolic heat: each value cites the source it was read in (ICRU 44 through NIST,
  Holmes' compilation with the original study, Gabriel 1996), and the IT'IS database V5.0 as
  the compilation where the primary source could not be read online (said in the file).
  Example `examples/bio/muscle_slab`, theory page `docs/theory/bioheat.md`. The package is a
  workspace member marked `Private :: Do Not Upload`, not yet in the release `PACKAGES`
  (its PyPI publisher comes first). Damage, ω_b(T) and SAR are the next PRs.
- Nearly incompressible and incompressible solids (ticket `SOLID_MECHANICS_MODULE`, ADR 0037):
  `solid_mechanics` takes `options: {formulation: mixed}` (with `discretization: {degree: 2}`),
  displacement and pressure on Taylor-Hood P2-P1 elements, which do not lock as ν → 0.5
  (`poissons_ratio: 0.5` allowed), for `linear_elastic` (σ = 2μ dev ε − p I, p = −K tr ε) and
  the new `material_model: incompressible_neo_hookean` (uncoupled, ψ = μ/2 (Ī₁ − 3) + K/2 (J −
  1)², perturbed Lagrangian, J = 1 exactly at ν = 0.5; total Lagrangian, Newton). New derived
  field `pressure` (Pa); von Mises, Cauchy components and reactions as before. Core: a
  formulation may return a mixed space (`LinearForms.primary`); the backend writes, probes,
  summarises and computes reactions on the field's part (`fenicsx/mixed.py`, `FieldView`) and
  refuses mixed setups in couplings, eigenvalue steps, contact interfaces and with inertia
  (`coupled.py`, `eigen.py`, `blocks.py` untouched). Measured (serial and `mpirun -n 2`): MMS L2
  rates (displacement, pressure) linear plane strain 2.96, 2.26 and axisymmetric 2.97, 2.10 at
  ν = 0.4999 and 0.5, 3D 2.98, 2.51 at ν = 0.5, incompressible neo-Hookean plane strain 2.96,
  2.28 (ν = 0.5 and 0.4999) and axisymmetric 2.98, 2.18; locking contrast in plane strain: P1
  displacement at ν = 0.4999 is 11 to
  73 times worse than at ν = 0.3 (rate 0.56), Taylor-Hood equal at ν = 0.3, 0.4999 and 0.5 (rate
  2.96); Lamé's cylinder (ν = 0.3, 0.4999, 0.5) bore displacement to 1.1e-6, pressure to
  1.1e-4, von Mises 2.5e-4, radial force exact; uniaxial incompressible neo-Hookean (3D, plane
  strain,
  axisymmetric; stretch 1.1, 1.5, 0.7) to 1e-8. Docs: theory (*Nearly incompressible and
  incompressible solids*), model-file reference (*Physics options*); example
  `examples/solid/rubber_pad` (bonded rubber disc squeezed 10 %, 11.2 kN).
- Physics-level parameters (ADR 0027 section 2, accepted 2026-12-10 through ADR 0032 answer
  2): a physics declares `PhysicsInterface.parameters` (a tuple of `ParameterSpec`; the new
  `ParameterSpec.default` gives an optional one a value); a model writes them once under
  `physics.<label>.parameters: {name: value with unit}`. `omphys validate` checks each at its
  own key (unknown name, dimension, bounds, expressions only where `varies_in` allows), a
  missing required one at the block; values are converted to SI, read by formulations with
  `PhysicsSetup.parameter(name)` (given, else default) and recorded in `manifest.json` under
  `physics.<label>.parameters`. Documented in the model-file reference and in "Create a
  module". No core physics uses them yet; the species velocity and rate stay per-region
  sources (their migration is a later PR).
- Electric currents: the **current density** `J = -σ∇V` (A/m²) is written after the solve as
  the derived field `current_density` (a vector, `(J_r, J_z)` when axisymmetric, a scalar in
  1D) in `<stem>_current_density`, with its range in the run report. It lives in
  discontinuous Lagrange elements of one degree less than the potential's (DG0 for P1), where
  `-σ∇V_h` is exact cell by cell: the jump of the tangential current between materials and
  the field on both sides of a contact are kept; σ(V) and σ(T) use the solution's
  conductivity. Field output keeps the jumps of a discontinuous field: XDMF as cell values
  (DG0 as is, a higher degree at the cell midpoints plus the lossless `.bp` folder), VTK as a
  discontinuous field of the mesh's degree (point data, which the FreeCAD add-on loads as one
  more pipeline). Derived fields get the sub-meshes' entity maps, so a derived field may read
  a field on another mesh (σ(T) with the temperature on the whole mesh and the potential on a
  sub-mesh). Measured, serial and `mpirun -n 2`: bar σU/L in 1D, 2D and 3D, P1 and P2, below
  1e-13 (cross components below 1e-13 of it); σ(V) Kirchhoff bar to 4e-15; 1D series with a
  contact 1e-13; 2D series with and without contact, `(I/A, 0)` in every cell of the VTK
  file; conductors side by side keep their own `σ_i U/H` up to the interface; Kohlrausch bar
  with σ(T), J equal to the consistent current to 4e-11; MMS L2 rates of J: 2D P1 0.99, P2
  2.01, P3 2.99, 3D P1 0.94, P2 1.93, axisymmetric P1 1.00, P2 1.99, with a contact P1 1.03,
  P2 1.97.
- Field-split preconditioner for the monolithic coupled block system (ADR 0018 note of
  2026-12-10, ticket `COUPLING_SEGREGATED_JOULE`): `solver: {linear_solver: fieldsplit,
  fieldsplit: {type: multiplicative | additive | schur, blocks: {<physics>: amg | hypre |
  gamg | lu}}}` solves the linear systems by flexible GMRES with PETSc `PCFIELDSPLIT`, one
  block per physics (BoomerAMG for scalar fields, GAMG with the rigid-body near-null space
  for vector fields by default). Validated with located errors (monolithic step with a
  coupled group, blocks that name coupled physics, `schur` for two physics). The manifest's
  `coupling[].linear_solver` records the solver, Newton and linear iterations; `omphys run`
  prints the linear iterations. Measured (`mpirun -n 2`): same answers as the direct solver
  (1.3e-7 K over a 14 K rise); 8–9 linear iterations per Newton iteration from 8 880 to
  110 232 unknowns on a 3D copper wire, 12–13 on a strongly coupled bar; faster than MUMPS
  only at the largest size (14–17 s against 36.6 s), not below some 3·10⁴ unknowns. Tests
  `core/tests/integration/test_fieldsplit_blocks.py`,
  `modules/multiphysics/tests/integration/test_joule_fieldsplit.py`,
  `modules/multiphysics/tests/test_fieldsplit_validate.py`.
- FreeCAD add-on: **solid mechanics, electric currents and their couplings** (ticket
  `FREECAD_FEM_SOLVER`; decision of Jânio, 09/12/2026: FreeCAD is the GUI of Omphys v1.0). The
  physics come from the constraints of the analysis: `ConstraintFixed`,
  `ConstraintDisplacement` (by component, the free ones left out), `ConstraintForce` (total
  force / area of its faces along `DirectionVector`, as CalculiX spreads it), `ConstraintPressure`
  (same sign: positive pushes; `Reversed` flips), `ConstraintSelfWeight` (gravity) →
  `solid_mechanics` with `YoungsModulus`, `PoissonRatio`, `Density`;
  `ConstraintElectrostaticPotential` (`ConstraintElectromagnetic` in FreeCAD 26.3) and
  `ConstraintCurrentDensity` in *Normal* mode → `electric_currents` with
  `ElectricalConductivity`; thermal + mechanical → `thermal_expansion` (reference: the initial
  temperature, as for CalculiX; `ThermalExpansionCoefficient`), thermal + electric →
  `joule_heating`. New solver properties: `AnalysisType` Eigenfrequency (the solid,
  `EigenmodesCount`), `Physics` (`auto`/`heat`/`solid`/`electric`), `Coupling`
  (`auto`/`none`), `CouplingStrategy` (`segregated`/`monolithic`); the defaults reproduce the
  heat-only model of a thermal analysis, and older documents get the new choices on load.
  Check names the physics and couplings; what is not representable (forces on edges, contact,
  springs, ties, plane rotations, electrostatics, a Custom current density, displacement
  formulas, amplitudes outside heat) is a warning or an error. The run summary explains the
  sign of reactions and currents and lists natural frequencies. The initial temperature of
  FreeCAD 1.x (`initialTemperature`) is read too. Verified through the add-on's own tasks and
  the engine (`test_analytic_cases.py`): bar pulled by a force and pushed by a pressure,
  displacement to 4.5e-19 m and von Mises to 1.6e-14 relative, reactions to 1e-6; self weight
  held by the support; free thermal expansion to 3e-19 m; Joule-heated bar, temperature to
  4.3e-12 K, potential to 3.4e-15 V, current and heat flow to 1e-6. `freecad_smoke.py` runs the
  cases `heat`, `solid` and `joule` in a real FreeCAD 1.1.4 without GUI (u_x 0.05 mm and
  100 MPa von Mises; 300 to 400 K); the weekly FreeCAD job installs the solid, electric and
  multiphysics modules. Not yet: the current density field (the engine writes none), the GUI
  test (author).
- Three tutorials, each on an example compared with a closed form (numbers from recorded runs):
  `docs/tutorials/thermal-stress.md` (new example `examples/multiphysics/thermal_stress_bar`:
  a steel bar heated by 100 K between two walls, heat and solid coupled by `thermal_expansion`;
  σ = −EαΔT = −240 MPa, wall reaction EαΔT H and rise (1 + ν)αΔT H to round-off, free
  expansion αΔT L = 1.2 mm without the right wall); `docs/tutorials/parametric-sweep.md` (new
  example `examples/thermal/fin_sweep`: `omphys sweep` over five heat transfer coefficients of
  an aluminium fin, `sweep.csv` read by a short Python snippet against the fin formula with a
  convective tip, within 4.2 mK at the tip and 8e-5 in the base heat flow);
  `docs/tutorials/several-species.md` (`examples/species/consecutive_reactions`: two species
  with `field` names, A → B → products, both profiles and molar flows against the closed form
  to six digits). Integration tests `modules/heat/tests/integration/test_heat_fin_example.py`
  and `modules/multiphysics/tests/integration/test_thermal_stress_bar_example.py` run the two
  new examples (serial and `mpirun -n 2`); `examples/README.md` lists them.
- ADR 0036 (accepted, Jânio 2026-12-09): an own graphical interface for v1.1 (FreeCAD stays the v1.0
  interface). Recommends a desktop application in PySide6 and PyVista, in a separate
  package `omphys-gui`, with forms generated from a complete JSON Schema of the model and
  the installed modules (no GUI code per physics), validation in the GUI process, runs
  through an engine runner shared with the FreeCAD add-on (`omphys-runner`), and results
  read from the VTK files and `manifest.json`; compares trame, Electron/Tauri with vtk.js
  and Jupyter; plans 15 PRs in four milestones (about 19 with usability fixes, 5–7 weeks)
  and lists nine questions for the author.
- Electrical contact resistance (ADR 0020, PR 8, first part): `electric_currents` takes
  `electrical_contact` (`contact_resistance` R_c in Ω·m², > 0) and `thin_resistive_layer`
  (`thickness` d and `electrical_conductivity` σ_l of an unmeshed layer, R_c = d/σ_l) on an
  interface; the normal current density is continuous and equals `(V_first - V_second)/R_c`,
  the potential jumps. Same block machinery as `thermal_contact` (one potential per
  continuity group, `g_c (V_a - V_b)(v_a - v_b) dS`); σ(V) works (Newton on the blocks). The
  manifest gets the `current` through the contact (each side, `from`/`to`) and the new
  `contact_power`, `∫ (V_a - V_b)²/R_c` (W, W/m, W/m²). Measured (serial and `mpirun -n 2`):
  1D conductors in series, probes to 1e-15 V, jump `J R_c`, currents to 1e-13, power to
  1e-14, also as a thin layer and with `between` reversed; 2D series `I = U / (L1/(σ1 A) +
  R_c/A + L2/(σ2 A))` on every cut to 1e-14; MMS with a jump, L2 rates P1 2.00, P2 3.11,
  P3 4.09, current through the contact of order 2p; 3D example
  `examples/electric/busbar_joint` (two copper bars from STEP: 186.72 A, 0.6973 W in the
  joint) to 1e-13. A quasi-static physics with contact is solved in stationary steps; a
  transient step and a coupled group (`joule_heating`, which would add the contact power as
  a surface heat source) are refused with a message for now. Docs: theory (*Contact
  resistance*) and model-file reference (*Electrical contact resistance*).
- `omphys verify --per-term` names a wrong boundary condition (ticket `PDE_MODULE`, ADR 0026):
  the term runs keep only the Dirichlet conditions and hold the boundaries of the natural
  (flux, Robin) conditions at the manufactured solution (`ManufacturedSolution.fixed`); each
  natural condition then gets a run of its own with the diffusion alone
  (`VerificationReport.conditions`, printed as `condition flux on fed
  (boundary_conditions[1])`). Measured: `examples/pde/manufactured` 3.26/2.13 (P2) in every
  run; a weak form that counts the flux `g` twice fails the whole equation and the condition's
  run (L2 rate −0.06, P1) while every term passes (2.13–2.14).
- A `pde` coefficient that reads another physics' field is checked against the regions where
  that field is solved (ADR 0025, rule 3; ticket `PDE_MODULE`), as conditions and sources
  already were: `omphys validate` reports `physics u, equation: source reads w in gel, but w
  is solved by physics w only in tissue` at the coefficient's key. A `by_region` value acts
  only in its entry's regions, and an equation coefficient not in the regions whose entry
  replaces it (new domain protocol `PlacedSpecification`).
- Hyperelasticity in `omphys-solid` (ADR 0034, ticket `SOLID_MECHANICS_MODULE`):
  `options: {material_model: neo_hookean}` (compressible) or `saint_venant_kirchhoff` on
  `solid_mechanics` (3D, plane strain, axisymmetric), from the material's `E` and `ν`; total
  Lagrangian form, the whole residual as nonlinear terms so the backend's Newton's method
  runs with the exact Jacobian; dead tractions and body forces per reference area/volume,
  follower pressure; outputs the Cauchy `von_mises_stress` and `cauchy_stress_<ij>`, and the
  reactions from the residual. Loads and prescribed displacements of the solid may now vary
  in time, so a transient step applies load increments (the quasi-static solid is solved at
  each instant from the previous one). Refused with a message: hyperelastic plane stress,
  thermal expansion, inertia and modes with a hyperelastic model; incompressible materials
  (what the mixed form needs is in ADR 0034). Verified: MMS with large displacements (4 load increments), neo-Hookean plane strain P1 2.00 / P2 2.97, 3D 1.96 / 2.94, axisymmetric 2.03 / 3.07, Saint Venant-Kirchhoff plane strain 1.98 / 2.97; uniaxial stretch (3D, plane strain, axisymmetric; 1.5 and 0.7 or 0.85 in increments; by displacement, dead traction or follower pressure) matches the closed-form nominal stress, lateral stretch and Cauchy stress to 1e-9; small strains reproduce linear elasticity (1.4e-5 on the von Mises peak); serial and `mpirun -n 2`.
- Physics options (ADR 0034): a physics may offer choices among named alternatives
  (`PhysicsOption`, `PhysicsInterface.options`), made once per setup under the physics'
  `options` block of the model file and read with `PhysicsSetup.option(name)`; `omphys
  validate` reports an unknown option or choice at `physics.<label>.options.<key>`.
  `FenicsxContext.interpolate(..., follow_time=True)` re-interpolates a time-dependent value
  at each change of time, like `dirichlet` (for essential conditions a formulation builds on
  one component of a vector field).
- Surface-to-surface radiation in time against an independent reference solution (ticket
  `SURFACE_TO_SURFACE_RADIATION`): `examples/thermal/radiant_oven/warm_up.yaml` (the
  radiant oven switched on cold and followed for 2 h, Crank-Nicolson, probes every
  15 min); `benchmarks/validation/radiant_oven_reference` gains the reference's
  transient table, `compare_transient.py` and
  `comparison_transient.md`: on the 2.5 mm mesh Omphys is within 0.012 K of the reference
  at six points every 15 min and within 0.06 W/m on every boundary flow, inside the
  reference's own spread (0.033 K between meshes, 0.19 K and 1.3 W/m between time tolerances);
  integration test `modules/heat/tests/integration/test_heat_surface_to_surface_reference.py`
  (10 mm, serial and `mpirun -n 2`). The tutorial *Radiation between surfaces* gains a
  warm-up section and the transient comparison.
- Initial material library in `data/materials/` (ticket `MATERIALS_LIBRARY`): 14 materials,
  one YAML each, read by the core reader: `metals/` copper, aluminium 6061-T6, stainless steel
  AISI 304, Ti-6Al-4V; `ceramics/` borosilicate glass (BOROFLOAT 33), alumina 99.5 %
  (temperature tables to 1500 °C); `polymers/` PDMS (SYLGARD 184), PMMA; `fluids/` water
  (280–370 K) and dry air (200–1000 K) tabulated in temperature at 1 atm; `bio/` muscle, fat,
  skin, blood (IT'IS database V5.0). Properties for heat transfer, electric currents, solid
  mechanics and thermal expansion; every value with unit, validity range and a reference with
  a DOI or URL (NIST, IT'IS, maker data sheets). Values without a verified source were left out
  (AISI 1020; PDMS Young's modulus and Poisson's ratio; bounded resistivities). Test
  `core/tests/unit/infrastructure/test_material_data.py`; reference page
  `docs/reference/materials.md`, generated by `scripts/materials_doc.py` (`--check` in the tests).
- Dynamic physics in coupled groups, the rest (ADR 0028 note of 2026-12-09, ticket
  `DYNAMICS_STUDIES`). **Energy balance:** `engine.dynamics[].energies[]` of a coupled
  dynamic member now lists `work_J` and `dissipated_J`, and `strain_J` is the stored
  elastic energy, with a thermal strain that of the strain left after the thermal one; a
  coupling may give the energy its terms store at a zero field (`zero_field_energy`,
  `CouplingEnergy`; `thermal_expansion` does), and the heating's work enters the work.
  Verified (bar fixed at one end, plane stress, ρ∞ = 1): suddenly heated, stored energy
  at rest `E (αΔT)² A L` exactly and kinetic + stored constant to 2.1e-13; heated by a
  ramp, balance closed to 1.3e-14 and work 0.500011 of it; with Rayleigh damping and a
  sudden traction, to 5.1e-14. **Adaptive steps** for coupled physics with inertia (no
  longer refused): the Zienkiewicz–Xie estimate of the generalized-α member inside the
  coupled adaptive loop, one solve per attempt when the other members are quasi-static.
  Verified: error ∝ tol^0.70 (solid alone from its first mode) and tol^0.67 (heat and
  solid together), theory 2/3; serial and `mpirun -n 2`.
- Several species in one model (`SPECIES_MULTIPLE`, ADR 0035): a physics setup may name its
  own field with `physics.<label>.field`, where the physics allows it
  (`PhysicsInterface.renamable_field`, `with_field`; names that mean something in
  expressions are refused at the key; `pde` names its field in `equation`, other physics
  refuse the key). `species_transport` allows it, so each species is one setup (`field:
  c_a`, `field: c_b`) with its own outputs and probe columns; `species_source`
  `production_rate` may read fields: other species (a reaction A -> B is a `reaction` on A
  and `production_rate: {expression: "k*c_a"}` on B; the core orders the solves or iterates
  a reversible pair, segregated or monolithic) or the species' own concentration (then
  Newton's method). Verified through `omphys run`, serial and `mpirun -n 2`: MMS of a
  reversible pair on the unit square (RMS at probes, rates P1 2.22/2.08, P2 2.90/2.87;
  monolithic equal to segregated to 4e-12), steady consecutive reaction in a slab (P2,
  concentrations and flows to 3e-10, also with the consumption as a production in its own
  concentration), batch A -> B -> with Crank-Nicolson (order 2.00-2.06 in both species).
  Example `examples/species/consecutive_reactions`; theory section *Several species*;
  model-file reference *Several setups of one physics*.

- Contact resistance checks (ADR 0020, optional items of `INTERNAL_FACES_DS`). Validation
  case `benchmarks/validation/heat_contact_reference`: the copper block in the steel plate of
  `heat_interface_reference` with `R_c = 2e-4 m²·K/W` on the joint, against an
  independent reference solution (constriction conductance `h_c = 1/R_c`; five meshes,
  stationary and 300 s transient, tables exported by the reference code); `model.yaml`, `run_variants.sh`, `compare.py`, README with
  the results; test `test_heat_contact_reference.py`. Per-step energy balance of a transient
  contact case (`test_heat_contact_energy_balance.py`: each group, each step, backward
  Euler and Crank–Nicolson, below 1e-9 W/m of 500 W/m). Graded meshes at the re-entrant
  corner of a contact (`test_heat_contact_graded.py`): uniform meshes converge at order
  4/3 in the limit, graded ones restore P1 order 2 and bring P2 to 3.2. Theory: contact
  section of `docs/theory/heat-transfer.md`.
- Documentation review for the first release (ticket `DOCS_V1`). A tutorial path, one lesson
  per physics family, ordered in the tutorials index: two new tutorials, *Vibrations of steel
  parts* (the `eigenfrequency` step on `examples/solid/cantilever_modes`, and a suddenly pulled
  bar in a dynamic step, with the frequencies, wave and energy balance recorded by the solid
  module's tests) and *Your own equation: a boundary layer* (`examples/pde/boundary_layer`
  against its closed form, then `omphys verify` on `examples/pde/manufactured`); no new FEM
  numbers, every value copied from the examples' READMEs, the theory pages or this changelog.
  The glossary grows from 11 terms to a page in six sections (model, physics and couplings,
  studies and solvers, results, verification, modules and installation). *Getting started*
  puts the Windows one-step installer first, adds `omphys-pde` and says where to get the
  examples; *Modules overview* and *Run a model* ("What runs in 0.1.0") no longer say that
  eigenvalue and dynamic studies, thermal stress, coupling and the user PDE are missing; the
  static cantilever tutorial points to the new one. `sphinx-build -b linkcheck`: no broken
  link of ours; the broken ones (SourceForge answers 403 to the checker) are in ADRs 0021
  and 0030, and `releases/latest` redirects until the first release exists.

- conda-forge recipes (ADR 0030, Decision 4 and answer 4: required before v1.0):
  `packaging/conda-forge/<name>/recipe.yaml` for `omphys` and the six modules, in the
  rattler-build v1 format, `noarch: python`, built from the PyPI sdists; run requirements
  from each `pyproject.toml`, the core adding the FEM stack of `environment.yml`
  (`fenics-dolfinx` 0.11, `petsc4py`, `slepc4py`, `mpi4py`, `python-gmsh`, `numpy`,
  `threadpoolctl`; MPI left to conda-forge's variants); tests: imports with `pip check`,
  `omphys --version` and `omphys modules`. `packaging/conda-forge/update_sha.py` writes the
  versions and internal pins and fills the `sha256` from PyPI (placeholders until 0.1.0 is
  there); `scripts/tests/test_conda_forge.py` keeps the recipes in step with the packages;
  `packaging/conda-forge/README.md` says how to submit them to staged-recipes. *Make a
  release* lists conda-forge as required before v1.0 (and `omphys-pde` in its table).

- Release workflow: the `release-assets` job checks out the tag, attaches
  `installer/windows/Install-Omphys.ps1` to the GitHub release (after the WSL distribution)
  and appends its SHA-256, the `Get-FileHash` check and a link to the code signing policy to
  the release notes (ADR 0030, answer 6: unsigned until SignPath grants signing). Step 6 of
  *Make a release* is now automatic.

- Code signing policy (`docs/code-signing-policy.md`, linked from the documentation's home
  page under *Project*), in the form SignPath Foundation asks of the projects it signs for
  free (ADR 0030, answer 6; conditions read at <https://signpath.org/terms> on 2026-12-09):
  the required attribution, what is signed (`Install-Omphys.ps1` and later Windows
  installers; never upstream binaries), signing only of release-workflow artefacts built
  from a tag on the protected `main`, every change by pull request with CI green, manual
  approval of each signing request, the roles (authors, reviewers, approvers: Jânio Anselmo
  the only approver for now) with multi-factor authentication, how to check the published
  SHA-256 and the Authenticode signature, and the privacy statement (no data collected).
  Also linked from the install section of *Use Omphys on Windows*. The installer stays
  unsigned until SignPath grants the certificate.

- Command line reference `docs/reference/cli.md` (ticket `CLI_REFERENCE`), generated from the
  `omphys` CLI itself by `scripts/cli_reference.py`, which walks the Typer application: every
  command and group, usage line, help text and, per argument and option, type, default and
  help as `--help` prints them. Regenerate with `uv run python scripts/cli_reference.py`
  (`--check` exits 1 when stale); the unit test `core/tests/unit/test_cli_reference.py`
  fails on a stale page and names that command.
- Parametric sweeps (RF-22, ADR 0031): model parameters (`parameters: {k: 14.9 W/(m*K),
  L: 10 cm, h: $(L/10)}`), referred to anywhere in the model file as `$name` or
  `$(expression)` (geometry primitives, mesh sizes, materials, conditions, probes, study
  spans, `pde` equation blocks) and by bare name inside expressions; the `sweep` block
  (lists, `{start, stop, num}` with `scale: log`, `{start, stop, step}`; `combine:
  product | zip`; `results` patterns); `omphys sweep` (`api.sweep`): every point validated
  first, then solved as `omphys run` in `point_<i>/`, the scalar results (probes, boundary
  quantities, field ranges, modes, mesh size) tabulated in `sweep.csv` and `sweep.json`;
  finished points of the same model are skipped (an interrupted sweep resumes;
  `--restart`); `--jobs N` runs N points at once, each a serial process (refused under
  `mpirun`, where each point runs on all processes). `omphys validate|run --set
  'name=value'` (`parameters=` in the API); `omphys validate` prints the parameters and
  the sweep's size; `manifest.json` records `parameters` and `model.source_sha256`.
  `schema_version` stays 1 (additive). Domain context `omphys.domain.sweep`; example
  `examples/thermal/wall_sweep` (12 points against the closed form, largest relative
  difference 4e-12); how-to *Run a parameter sweep*. Verified: a 1D wall swept over k
  and L (4 points) and a 2D plate swept over its width (re-meshed, heat flow
  proportional to the width), serial and `mpirun -n 2`.
- Windows installer `installer/windows/Install-Omphys.ps1` (ADR 0030, Decision 2, item 3 of
  §7, the script part; Windows PowerShell 5.1 and 7). It checks Windows (x86-64, build
  19041+) and WSL (`wsl --version` ≥ 2.4.4; if missing, `wsl --install --no-distribution`
  as administrator once, exit code 4 when Windows must restart; if older, `wsl --update`),
  resolves the release (`-Version`, default the latest; or a local `-WslFile` with the
  `SHA256SUMS` next to it or `-Sha256`), downloads `Omphys-<version>.wsl` and checks its
  SHA-256 against `Omphys-<version>-SHA256SUMS.txt`, asks before replacing an existing
  `Omphys` distribution (`-Force` skips; files inside it are lost), runs
  `wsl --install --from-file … --name Omphys --no-launch`, smoke-tests
  `omphys --version` inside it and writes `%APPDATA%\Omphys\engine.json` through
  `omphys engine-file write --mode wsl` (path translated to `/mnt/<drive>/…`, `wslpath`
  for paths without a drive letter). `-WhatIf` dry run, `-Uninstall` (unregisters after
  asking; removes the engine file only if it points to `Omphys`), exit codes 0–11. Tests:
  `installer/windows/tests/Test-InstallOmphys.ps1` (27 cases with `wsl.exe`, downloads and
  prompts replaced: version parsing, WSL threshold and localized output, SHA mismatch,
  existing distribution, path translation, dry run, uninstall), new CI job on
  `windows-2025`. Docs: "Install (one step)" on top of *Use Omphys on Windows* (developer
  setup kept), release step to attach the script and publish its SHA-256 (unsigned until
  SignPath, ADR 0030 answer 6). Not yet run on a clean Windows 11 machine.
- Adaptive time steps in coupled groups and Aitken/Anderson acceleration of the segregated
  loop (ADR 0018 note of 2026-12-09, ticket `COUPLING_SEGREGATED_JOULE`). `adaptive:` on a
  transient step now works when physics are coupled, segregated or monolithic: ADR 0023's
  step doubling on the whole group, the error the largest of the fields' relative errors,
  each on its own scale; the manifest's `coupling` entry lists the accepted steps
  (`adaptive.steps_s`). With inertia: see the dynamic-physics entry above. New
  `coupling.acceleration: none | aitken | anderson` and `coupling.history` (Anderson's
  depth, default 5). Verified: coupled MMS error ∝ tol^0.51 (Euler) and tol^0.64
  (Crank-Nicolson), both strategies; Joule-heated copper wire within 1.6e-3 K of a fine
  fixed step over a 14.1 K rise in 42 steps instead of 400; strongly coupled Kohlrausch
  bar that plain sweeps do not converge in 200 iterations: Aitken 21, Anderson 25,
  `relaxation: 0.5` 39 (moderate coupling: plain 11, Aitken 8, Anderson 7); serial and
  `mpirun -n 2`.
- User-written PDE, remaining items (ADR 0026, ticket `PDE_MODULE`): the equation as solved
  in `manifest.json` (`physics.<label>.equation`: every coefficient as written with its
  symbol, SI unit and the form its term went to, `a`, `L`, `m`, `N` or `none`; the
  `by_region` entries and the `flux` condition terms; `linear`), through the domain
  protocol `RecordedSpecification`; `omphys verify --per-term` (`api.verify(per_term=True)`,
  `VerificationReport.terms`, protocol `SeparableSpecification`): after the whole
  equation, `diffusion` alone and `diffusion` with each other coefficient, one line per
  term, so a failure names it; study-aware physics rules (`PhysicsInterface.step_rules`,
  called with each step that solves the physics): a `pde` with `mass` in a transient step is
  now refused by `omphys validate` at the `mass` key; Péclet notes also from coupled
  groups (`ClusterResult.notes`). Fixed: a `pde` coefficient that reads another physics'
  field now orders the solves and forms coupled groups (protocol `ValuedSpecification`;
  before, the read was missed and the run failed with "not available here"). Verified:
  electric currents written as a `pde` equal `electric_currents` (electrode, ground, fed
  face, current source) to 8e-16 (plane P1), 3.6e-15 (P2), 4.1e-15 (axisymmetric P2) of
  the 5 V on the probes, and the boundary `flow` equals `current` to 1e-14; a `pde` on the
  middle of three layers (ADR 0025) equals the cropped model, flows to round-off and
  probes to 3e-16; `omphys verify --per-term` on `examples/pde/manufactured`: every term
  L2/H1 3.26/2.13 (P2), and a convection term of the wrong sign fails in the `convection`
  run only (L2 rate 0.00).
- `omphys verify` and `diff` for the user-written PDE (ADR 0026 items 2 and 5, ticket
  `PDE_MODULE`). Expressions gain `diff(<field>, <coordinate>)`, the partial derivative of
  a solved field (parsed, no `eval`; dimension [u]/m; allowed only where the scope lists
  the field, today the coefficients of a `pde` physics, of its own field; `ufl.grad(u)[i]`
  in UFL). A model's `verification:` block (`solution`, optional `physics`, `field`,
  `levels`) feeds `omphys verify` / `api.verify`: the physics is solved with the source
  and boundary data that make the manufactured solution exact, built by the formulation
  from its strong operator (`manufactured(context, setup, exact, v)`, offered by `pde`),
  on meshes with `mesh.max_size` halved; the L2 and H1 rates must reach p + 1 and p.
  `omphys validate` checks the block; `omphys run` ignores it. Run notes from
  formulations (`FenicsxContext.notes`): the `pde` physics notes a largest cell Péclet
  number above 1. Verified: MMS with c = 1 + 0.5 u_x² + 0.1 u_y² written with `diff`,
  P1 1.93, P2 3.07; `omphys verify` L2/H1 2.15/1.08 (P1), 3.26/2.13 (P2), 3.12/2.09
  (axisymmetric P2), an altered weak form −0.19 (fails); Péclet 2.5 measured where
  β h / (2c) = 2.5. Example `examples/pde/manufactured`; how-to "Verify your own
  equation".
- The FreeCAD add-on finds the engine through an **engine file** (ADR 0030, §3, item 1 of
  its order of work): `%APPDATA%\Omphys\engine.json`, `~/.config/omphys/engine.json` or
  `~/Library/Application Support/Omphys/engine.json`, schema version 1 (`mode`, `version`,
  `omphys`, `gmsh`, `wsl_distribution`, `docker_image`), read when FreeCAD's `Mode`
  preference is empty (preferences win); clear errors name the file and the key. Installers
  write it with the new `omphys engine-file write` (`path` prints the place); in `native` mode
  it records absolute paths, by default this `omphys` and the `gmsh` next to it. A `wsl` mode
  without micromamba (`wsl.exe -d Omphys --cd <folder> -- env PYTHONUNBUFFERED=1 omphys …`;
  preference `Micromamba` = `none`), the developer command unchanged. New FEM menu command
  *Check Omphys engine*: runs `omphys --version` and `omphys modules` and warns when the
  add-on's and the engine's major.minor differ; *Check* reports a broken engine file.
- Dynamic steps, continued (ADR 0028, ticket `DYNAMICS_STUDIES`): initial values by
  component and initial velocity (`initial: {displacement_y: ..., velocity_x: ...}`,
  constants or expressions in space; components left out start at zero;
  `FieldVariable.rate_name`, `initial_target` in the domain); the acceleration written on
  request (`output: {acceleration: true}`); the work of the loads and the energy taken out
  by Rayleigh damping in `engine.dynamics` (`work_J`, `dissipated_J`); thermal stress with
  inertia (a generalized-alpha member in the coupled loop, `thermal_expansion` with
  `dynamics: dynamic`). Verified: bar started from its first mode by displacement and
  velocity expressions, 1.8e-3 of the amplitude over a period; energy balance closed to
  7e-13 (undamped and damped, ρ∞ = 1); cantilever started from the Euler–Bernoulli mode
  vibrates at the `eigenfrequency` step's 40.7153 Hz up to Newmark's period elongation
  (1.320e-3 against 1.316e-3 at T/50, 3.38e-4 against 3.29e-4 at T/100); suddenly
  heated bar rings about `α ΔT L` (mean +0.12 %, peak 1.96×), both coupling strategies;
  serial and `mpirun -n 2`. ADR 0028's "within 10 %" for the Zienkiewicz–Xie estimate
  corrected to 0.5–1 times the true local error.
- Variable diffusivity in `species_transport` (ticket `SPECIES_VARIABLE_DIFFUSIVITY`). The
  material `diffusivity` may be tabulated in the concentration, D(c), or in another
  physics' field, D(T) read through `FenicsxContext.fields` (ADR 0018); the new source
  `diffusion` gives it as an expression or table in space and solved fields, replacing the
  material value in its regions. D(c) is solved with Newton's method (exact Jacobian; SUPG
  keeps the full residual, τ from D at Newton's start). Verified: Kirchhoff 1D (P1 nodal
  error 2e-11), D(T) from a heat physics (4e-9), MMS 2D P1 2.00 and P2 3.02, with and
  without SUPG, serial and `mpirun -n 2`.
- Adaptive time step for second-order fields (ADR 0028 PR 6): the ADR 0023 controller
  (order 2) with the Zienkiewicz–Xie local error estimate, one solve per attempt; same
  `adaptive` keys. Verified: the error at the end falls as tol^0.62–0.63 (2/3 expected),
  output instants hit exactly; the estimate is of the order of the true local error (0.51 of
  it from a crest; step doubling, checked in the test, gives it to 0.5 %).

- Dynamic steps (ADR 0028 PR 5): Rayleigh damping as a physics setting
  (`damping: {rayleigh: {mass, stiffness}}` or two `{frequency, ratio}` pairs,
  `RayleighDamping` in the domain); the velocity is written with the displacement;
  `manifest.json` lists per dynamic physics the scheme, ρ∞, the damping and the kinetic
  and strain energies at the output instants; a later dynamic step continues from the
  displacement and velocity. Verified: with ρ∞ = 1 and a constant load, kinetic plus
  strain energy equals the work of the load to 6e-5 (`omphys run`, bar).

- Elastodynamics: transient steps integrate fields with a second time derivative
  (`FieldVariable.time_order == 2`, the displacement of `omphys-solid`) by
  generalized-alpha (Chung–Hulbert), with `spectral_radius` (ρ∞, default 0.8) on the
  transient step and `scheme: generalized_alpha`; displacement and velocity start at rest
  unless given; physics setting `dynamics: quasi_static | dynamic` (ADR 0028 PR 4).
  Fixed step, linear, uncoupled physics; the stepper already takes Rayleigh coefficients.
  Verified: order 2.0 in time for ρ∞ = 1, 0.8, 0.5; energy kept to 6e-14 over 10 periods at
  ρ∞ = 1; never above the start at ρ∞ = 0.8; Rayleigh decay against the closed form; a
  suddenly loaded bar against the 1D wave solution.

- Coupling across meshes (ADR 0025, PR 3; ticket `SUBDOMAIN_PHYSICS`). A physics on
  part of the regions may be coupled with, or read the field of, a physics on every
  region: each physics is formulated on its own mesh (the whole mesh or the sub-mesh of
  its regions) and every form of the coupled group is compiled with the sub-meshes'
  entity maps, segregated and monolithic. Joule heating with the current only in a wire
  and heat in the wire and its sleeve: exact in 1D layers (P2), wire in a sleeve
  axisymmetric (T within 1e-7 in the wire, 1.1e-5 in the sleeve, I and P = U I to 1e-12)
  and 3D (0.2 % from the facetted section); σ(T) two-way, segregated = monolithic, and
  the low-conductivity workaround converges to it like ε (×100 per factor 100); serial
  and `mpirun -n 2`. Contact resistance inside a physics on part of the regions now
  runs (one-sided interfaces are outer faces of its continuity groups); exact in 1D.
  Two physics on two different parts of the regions that read each other's field are
  refused with a message.
- Nonlinear kinetics in `species_transport` (ticket `SPECIES_NONLINEAR_KINETICS`): sources
  `power_law_reaction`, k c_ref (c/c_ref)^n, and `michaelis_menten`, V_max c / (K_M + c),
  optionally with Arrhenius' law; the temperature may be a constant, an expression or the
  field of a heat physics (`{expression: temperature}`, ADR 0018), with no coupling needed.
  Solved by Newton's method (exact Jacobian, SUPG-consistent). Verified: batch reactors
  (second order 9e-7, Michaelis-Menten 2e-7, Arrhenius 3e-6), steady Michaelis-Menten slab
  against an O(h^4) reference (3e-9), MMS 2D P1 2.02 and P2 3.02, serial and `mpirun -n 2`.
- Thermal expansion coupling `thermal_expansion` (heat → solid, thermal stress; ADR 0018
  note of 2026-12-09, module `omphys-multiphysics`). The temperature of a physics that
  solves `temperature` gives the strain α(T − T_ref)**I** in a physics that solves
  `displacement`: material property `thermal_expansion_coefficient` (1/K, constant or
  a table in temperature), coupling parameter `reference_temperature` (K). 3D, plane
  strain, plane stress and 2D axisymmetric; stationary and transient; segregated and
  monolithic. Solid: an eigenstrain extension point in its context's `store` (the von
  Mises stress and the reactions include the thermal strain), and both solid
  interfaces are now quasi-static (solved at each instant of a transient step). Core:
  a coupled member's `store` reaches its derived fields. Verified by free expansion,
  the clamped bar, the thick cylinder with a radial temperature (Timoshenko and
  Goodier; u_r within 1.3e-6) and a coupled MMS (P1 1.96, P2 3.09), serial and
  `mpirun -n 2`. Example
  `examples/multiphysics/thermal_stress_pipe`; how-to "Compute thermal stress".
- A PDE written in the model file (ADR 0026, first PR): new physics
  module `omphys-pde`, physics type `pde`, coefficient form
  `d_a ∂u/∂t + ∇·(−c∇u − αu + γ) + β·∇u + a u = f` with descriptive keys (`damping`,
  `diffusion`, `conservative_convection`, `conservative_source`, `convection`,
  `absorption`, `source`; the coefficient form's usual symbols in messages), `unit` and `source_unit`
  required (`1` allowed) and the unit of every coefficient checked against them, scalar,
  diagonal or full `diffusion`, coefficients per region (`by_region`), constants,
  expressions or tables (in space, time, the field itself through Newton, or other
  fields), `dirichlet` and `flux` (`−n·Γ = g − q u`) conditions, stationary, first-order
  transient and quasi-static steps, P1–P3, consistent boundary `flow`. The core gains a
  physics configured by the model (`ConfigurablePhysics`, `ConfiguredPhysics`,
  `EquationBlock`, `PhysicsDoc.equation`, `PhysicsSetup.specification`); `omphys modules`
  shows it as "configured by the model". Verified by strong-form MMS (2D P1–P3 with a full
  matrix and every coefficient, nonlinear 2D, 3D, axisymmetric; Euler and Crank–Nicolson
  in time), equivalence with `heat_transfer` and `species_transport` to round-off, and
  closed forms; serial and `mpirun -n 2`. Pages: reference `docs/reference/pde.md`,
  theory `docs/theory/pde.md`, how-to `docs/how-to/write-your-own-equation.md`.
- Ready for the first release: `omphys`, `omphys-heat`, `omphys-electric`, `omphys-solid`,
  `omphys-species` and `omphys-multiphysics` at 0.1.0, one version for all; modules pin
  `omphys>=0.1,<0.2` and their manifests declare the same `core_compatibility`. Full PyPI
  metadata (license file, classifiers, URLs, READMEs with absolute links and install lines).
- `scripts/release.py`: the single list of released packages (`PACKAGES`), `check` (versions,
  pins, manifests, metadata, `LICENSE` copies, README links, workspace members), `bump` and
  `build`. The release workflow builds from that list and runs `twine check`; CI runs the same
  check, build and `twine check` on every PR.
- `.zenodo.json` and a fuller `CITATION.cff`; how-to "Make a release" (PyPI trusted
  publishers, the `pypi` environment, Zenodo, conda-forge, the tag).
- Warning for `coupling:` settings with the monolithic strategy (Jânio, 09/12/2026).
  `omphys validate` and `omphys run` print a warning, with file, line and field, when a
  step solved by `coupling_strategy: monolithic` (set by the step or its study) gives
  `coupling:` settings (`tolerance`, `max_iterations`, `relaxation`), which only the
  segregated loop uses; the model still runs. Documented in the how-to
  `choose-a-coupling-strategy.md` and the model-file reference.
- Exact Jacobian for surface-to-surface radiation (ADR 0022 PR 6, option C; ticket
  `SURFACE_TO_SURFACE_RADIATION`). `irradiation: exact` (the default) now gives Newton's
  method the derivative of the irradiation too, a low-rank correction (one rank per
  patch) applied by a PETSc `python` matrix on top of the assembled local Jacobian,
  which preconditions GMRES. Newton converges quadratically: the heated rod in a shell
  takes 9 and 11 iterations instead of 23 and 34, the three-surface duct 3 instead of
  8, with the same answers; the iteration cap is `solver.max_iterations` again (no
  longer 4 ×). The manifest's `engine.nonlocal` strategy is `exact_jacobian`. Core:
  `LowRankJacobian` and the optional `NonlocalTerm.jacobian` (ADR 0013 note); with the
  exact Jacobian the linear solve is GMRES (`preonly` and `cg` are switched). Docs:
  `heat_flow` on a radiating boundary at a fixed temperature is the conducted flow,
  `net_radiation` the radiation (model-file reference and theory page).
- Monolithic coupling (ADR 0018, implementation plan item 3; ticket
  `COUPLING_SEGREGATED_JOULE`). `coupling_strategy: monolithic` now runs: each coupled
  group is one block system (the members' residuals as rows, each field in its own
  space) solved by one Newton's method with every Jacobian block derived by UFL, cross
  terms included, stationary and transient (θ scheme, quasi-static rows without mass).
  Newton follows the step's `solver:` settings and each physics' rows must also converge
  on their own scale (`blocks.block_norms`). `omphys validate`, `omphys run` and
  `manifest.json` report the strategy, Newton's iterations and each member's residual.
  `segregated` stays the default. Verified: same answers as segregated (Kohlrausch 1D and
  3D to 7e-10 K, coupled MMS P1 1.99, P2 3.11, Euler 0.98, CN 2.08), quadratic Newton (5
  iterations against 11 sweeps), a strongly coupled bar (T − T₀ = 319 K) where the fixed
  point fails and Newton takes 11 iterations; serial and `mpirun -n 2`. How-to
  `docs/how-to/choose-a-coupling-strategy.md`.
- Joule heating checks asked for item 3 (Jânio, 09/12/2026): a 3D wire on a Gmsh mesh of
  a cylinder (T(r) within 1.7e-3, the facetted section; Joule power = U I) and the energy
  balance of every time step (stored energy = Joule input − convection losses, to 3e-13 of
  the Joule power, backward Euler and Crank-Nicolson, both strategies).
- Physics on part of the regions, solved on a sub-mesh (ADR 0025, PR 2; ticket
  `SUBDOMAIN_PHYSICS`). `physics.<label>.regions` with part of the regions now runs:
  heat, electric currents, solid mechanics and species transport are solved on a
  sub-mesh of those regions (owned and ghost cells, so under MPI too). Cut faces are
  insulated (natural condition) and their area is reported; one-sided interfaces are
  outer faces; a condition on a boundary only partly in the regions is an error with
  the fraction. Output files hold the sub-mesh, probe points outside it are left empty
  in the CSV with a note, and `manifest.json` gains `engine.subdomains`. Physics on the
  same regions couple as before; a coupling across different regions and contact
  resistance on such a physics are refused until PR 3. `FenicsxContext.check_whole_domain`
  is removed (ADR 0013 note).
- Physics on part of the regions, domain rules (ADR 0025, PR 1; ticket `SUBDOMAIN_PHYSICS`).
  `SimulationModel.is_whole_domain`, `face_role` (`FaceRole`: outer, internal, one-sided,
  outside), `inner_side` and `one_sided_interfaces`. Rule 1: an interface with one side in
  a physics' regions is an outer face for it (types for outer boundaries, normal out of the
  regions); one with no side in them takes no condition of that physics. Rule 3: a field
  of another physics is read (material table, expression, coupling) only inside the
  regions of the physics that solves it. `omphys validate` lists the regions of every
  physics and its one-sided interfaces when some physics is on part of the regions.
- Surface-to-surface radiation solved with one patch per named boundary (ADR 0022
  PR 4). `omphys run` solves `surface_to_surface` with
  `discretization.surface_to_surface.patches: boundaries` in stationary steps: view
  factors on the radiating facets (rows shared among MPI processes, the same numbers on
  any number of processes), the closure and patch-count checks, the cache next to the
  results, the net-radiation (radiosity) solve, and `net_radiation` per surface with an
  enclosure summary in `omphys run` and `manifest.json` (`engine.nonlocal`). New setting
  `irradiation: exact | lagged`. `patches: facets` (the default) and `{size}`,
  transient steps, coupled groups and contact resistance are refused with a clear
  message (PRs 5 to 7). Core: the `nonlocal_terms` hook (`NonlocalTerm`), updated
  before every residual evaluation of Newton's method (ADR 0013 note).
- Coupled physics, segregated (ADR 0018, implementation plan item 2; ticket
  `COUPLING_SEGREGATED_JOULE`). A material table or an expression may read the field
  of another physics (σ(T)); `couplings:` in the model file binds the roles of a
  coupling interface to physics by their fields. The core builds the dependence graph
  of each step, solves the coupled groups in order and iterates each group to a fixed
  point (block Gauss-Seidel, Newton per member), stationary and transient (θ scheme,
  quasi-static electric inside each heat step); `coupling: {tolerance, max_iterations,
  relaxation}` per step; `monolithic` and adaptive steps are refused with a located
  message. `omphys validate` prints the groups and what each physics reads;
  `omphys run` and `manifest.json` report the iterations, residuals and the couplings'
  region quantities. New contract: `omphys.couplings` and `omphys.fenicsx.couplings`
  entry points, `FenicsxCoupling`, `FenicsxContext.fields`.
- Module `omphys-multiphysics` (COUPLING, depends on heat and electric) with
  `joule_heating`: σ|∇V|² into the heat equation, `joule_power` per region. Verified:
  wire T(r) exact (P2) and Joule power = U I; Kohlrausch relation with σ(T), 1D and 3D
  (10 fixed-point iterations to 1e-10); coupled MMS P1 1.99, P2 3.11, backward Euler
  0.98, Crank-Nicolson 2.08; serial and `mpirun -n 2`. Example
  `examples/multiphysics/joule_wire`, theory page `docs/theory/multiphysics.md`.
- Contact resistance in transient and nonlinear problems (ADR 0020, PR 7): the θ scheme
  (backward Euler, Crank-Nicolson, adaptive steps) and Newton's method (radiation, k(T),
  q(T), tabulated heat capacity; same settings and continuation) on the block system of a
  broken field; `R_c` that varies in time goes through Newton's method in transient steps.
  Output, probes and flows at every instant, as without contact. Verified: MMS in time with
  a jump, backward Euler order 1.00 and Crank-Nicolson 2.00; long transients end at the
  stationary jump (1e-12 K); k(T) + radiation + contact against Kirchhoff's transform to
  round-off; axisymmetric shells with the radial jump `q' R_c / (2π r)`; `R_c → 0` measured
  (condition number ~ 1/R_c; direct solver accurate to 1e-7 K down to about `1e-6 h/k`);
  serial and `mpirun -n 2`. `omphys run` no longer refuses contact in transient steps.
- Module `omphys-solid` (PHYSICS, ticket `SOLID_MECHANICS_MODULE`), first piece: linear
  elasticity, stationary. Physics `solid_mechanics` (3D, 2D axisymmetric, plane strain) and
  `solid_mechanics_plane_stress`; vector field `displacement` (m), P1 and P2; isotropic
  `youngs_modulus`, `poissons_ratio`, `density`; conditions `fixed`, `prescribed_displacement`
  (by component), `traction`, `pressure`; sources `body_force` and `gravity`. Outputs the
  consistent `reaction_force_<axis>` per boundary and the derived field `von_mises_stress`
  (L2-projected). Verified: MMS L2 P1 ≈ 2 and P2 ≈ 3 in plane strain, plane stress, 3D and
  axisymmetric; bar in tension exact; weight on a support exact; cantilever against
  Euler-Bernoulli (P2 within 0.1 %); Lamé cylinder axisymmetric and 3D; serial and
  `mpirun -n 2`. Example `examples/solid/cantilever`, theory page `docs/theory/solid-mechanics.md`.
  Core (generic): `BoundaryReaction.component` and `inward` (consistent flow of one component of
  a vector field, and its opposite), `DerivedField` / `derived_fields` (fields computed from the
  solution, written to `<stem>_<name>` and summarised), and the field summary of a vector
  field now covers every component (it read only the first half of the owned values).
- Thermal contact resistance (ADR 0020, PR 6): `thermal_contact` on an interface, with
  `contact_resistance` in m²·K/W (> 0, may vary in space and time). The temperature jumps:
  each continuity group (regions joined without crossing a contact) gets its own space on a
  sub-mesh, and the groups are coupled by `h_c (T_a - T_b)(v_a - v_b) dS` in a block system
  (core: `infrastructure/fenicsx/blocks.py`, reusable for ADR 0018's monolithic coupling).
  XDMF per group, VTK with the jump, flows through the contact for each side. Stationary
  linear steps only (`omphys run` refuses contact in a transient step). Verified: 1D wall
  exact (jump to 2e-14), MMS L2 P1 2.00 and P2 3.11, thin layer converging at order 2, serial
  and `mpirun -n 2`. Domain: `continuity_groups`, `check_contact_separates`,
  `ParameterSpec.exclusive_minimum`.
- Reference benchmark of the heat flow through an interface
  (`benchmarks/validation/heat_interface_reference`, ADR 0020): the copper block on the steel
  plate with `joint` between them; reference tables (five meshes,
  direct solver), `compare.py`, `run_variants.sh` and the integration test
  `test_heat_interface_reference.py`. The flow from copper into steel agrees with
  the reference's energy balance within the reference's mesh spread on the P2 2 mm mesh (3.4e-5 W
  stationary, 3.9e-5 W at the end of the transient).
- Adaptive time stepping (ADR 0023, proposed): an optional `adaptive` mapping on a transient
  step (`tolerance`, `initial_step`, `min_step`, `max_step`) chooses the steps by step
  doubling with an error-per-step controller; `span.step` becomes the output interval and its
  instants are hit exactly. Backward Euler, Crank-Nicolson (backward Euler start-up) and
  Newton transients; a failed solve is retried with a smaller step. The manifest reports
  `time_steps_rejected`, `time_steps_failed`, `time_step_min_s` and `time_step_max_s`.
  Verified: the final error scales as `tol^(1/2)` (Euler) and `tol^(2/3)` (Crank-Nicolson).
  Fixed steps are unchanged. Domain: `AdaptiveStepping`, `StepController`, `StepStatistics`.
  ADR 0023 accepted: `absolute_tolerance` (unit of the field), default tolerance 1e-4, and
  Newton's continuation off inside adaptive steps (a last resort at `min_step`).
- Interfaces between regions in the domain (ADR 0020, step 1): `Boundary.sides` and
  `restricted`, `Geometry.interfaces`, condition `Placement` (outer, interface, any),
  `BoundaryConditionKind.CONTACT`, and the validation rules 1–6 with located errors; heat
  declares `surface_heat_source` (interfaces only) and `temperature` anywhere. Not yet in
  the model file; `omphys run` refuses models with interfaces until they are meshed.
- Newton's method falls back to pseudo-transient continuation when it fails (k(T) or
  radiation from a start far off); cases that converged before are unchanged. The manifest
  reports `newton_strategy` (and `newton_continued`, `newton_pseudo_steps`).
- STL geometry: `geometry.source.cad` accepts `.stl` files (ASCII or binary, one or a list)
  with a required `unit`, 3D only; each closed shell is a solid (regions by solid name or
  `box`), faces from Gmsh's classification by `feature_angle` are selected by `plane` or
  `box`; open, non-manifold, self-crossing, overlapping and nested solids are refused;
  faceted geometry; mapping report in the manifest; `omphys cad FILE.stl --unit mm`.
- CAD import in 2D (`space: 2d` and `2d_axisymmetric`): named planar faces in z = 0 become
  regions and outer edges become boundaries, selected with the new `line` selector
  (`{line: {x: 0 m}}`, axes `r`/`z` when axisymmetric) or a two-coordinate `box`; report with
  faces/edges, and `omphys cad` lists them.
- How-to "Compare a result with another code" and a template for validation cases
  (`benchmarks/validation/README.md`), ahead of the reference comparison (task 11).
- Monorepo skeleton: `core/` (package `omphys`) and `modules/heat/` (package `omphys-heat`).
- DDD/hexagonal layers with architecture rules enforced by import-linter.
- Module system: `ModuleManifest`, `ModuleRegistry`, discovery through the
  `omphys.modules` entry-point group, `omphys modules` command.
- Tooling: uv workspace, Ruff (PEP 8), mypy strict, pytest, pre-commit, GitHub Actions.
- Documentation skeleton (Sphinx + MyST, Diátaxis), architecture document and ADRs 0001–0009.
- `Quantity` value object: explicit units parsed with pint and stored in SI, with
  absolute/difference temperatures and dimension checks (ADR 0005, ADR 0010).
- `Identifier` value object for naming model entities.
- `UnitError` domain error.
- Geometry context: `Space` (1D, 2D, 2D axisymmetric, 3D), `Region`, `Boundary`,
  `RegionTag`, `BoundaryTag`, `Geometry` (unique names and tags, lookups with
  helpful errors), `MeshSize`, `MeshSpec` and `CellShape`.
- Materials context: `Reference` (citation, DOI or URL), `ValidityRange`,
  `ConstantModel`, `TabulatedModel` (linear interpolation, constant or error
  extrapolation), `Property`, `MaterialId`, `Material` (with overrides, RF-09) and
  `MaterialLibrary` (suggests close ids).
- `UnknownEntityError` moved to the shared kernel (still exported by `domain.geometry`).
- Physics context: `PhysicsInterface` (declarative description published by a module),
  `PhysicsSetup` (validated against the interface), `FieldVariable`, `InitialCondition`,
  `BoundaryConditionKind`, `BoundaryConditionType`, `BoundaryCondition`, `SourceType`,
  `Source`, `ParameterSpec` and `Parameters`.
- Study context: `TimeSpan`, `TimeScheme`, `LinearSolver`, `SolverSettings`,
  `CouplingStrategy`, `Stationary`, `Transient` and `Study`.
- `SimulationModel` aggregate root with `MaterialAssignment`; it reports every
  cross-reference problem at once in a `ModelValidationError`.
- Model file format `schema_version: 1` (Pydantic v2) and its conversion to the
  domain, with every problem located by file, line and field.
- `omphys validate` and `omphys schema` commands; `validate()` and `model_schema()` in the API.
- Ports `DocumentReader`, `PhysicsCatalog` and `MaterialRepository`; adapters
  `YamlDocumentReader` (safe, line numbers, rejects repeated keys),
  `YamlMaterialLibrary` (enforces RNF-04) and `EntryPointPhysicsCatalog`.
- ADR 0012: physics interfaces are published in the `omphys.physics` entry-point group.
- `omphys-heat`: declarative `HEAT_TRANSFER` physics interface.
- Example `examples/thermal/copper_slab`.
- `scripts/setup-wsl.sh`: FEM environment (FEniCSx, PETSc, MPI, Gmsh) in WSL2/Linux without sudo;
  how-to "Use Omphys on Windows (WSL2)".
- FEM stack integration tests, run by a new CI job (serial and `mpirun -n 2`).
- ADR 0011: the project is named Omphys (packages stay `omphys`).
- `omphys run` and `run()` in the API: validate, mesh and solve a model, write the
  fields (XDMF) and `manifest.json` (versions, platform, model SHA-256, mesh,
  timings, field ranges) to `results/<model name>` by default; works with MPI.
- Ports `GeometryMesher`, `SolverBackend` and `ManifestWriter`, and the `run_model` use case.
- `GmshPrimitiveMesher`: interval, rectangle and box with named sides (`geometry.source`).
- `FenicsxSolverBackend`, `FenicsxContext` and the `omphys.fenicsx` entry-point
  group for module formulations (ADR 0013).
- `JsonManifestWriter`.
- `omphys-heat`: stationary FEniCSx formulation (conduction, fixed temperature,
  heat flux, convection, volumetric source), verified by MMS (L2 rates: P1 2.09,
  P2 3.10) and against closed-form solutions in 1D, 2D and 3D.
- Example `examples/thermal/steel_wall` (steady, with analytical solution);
  how-to "Run a model".
- Transient studies in the FEniCSx backend: θ scheme (backward Euler,
  Crank-Nicolson) built from the formulation's `a`, `L` and a new `mass` form
  (`ThetaStepper`, `integrate`); the matrix is factorised once. Each step starts
  from the previous step's fields or the initial condition. Results are an XDMF
  time series (start, every `output_every` steps and the end); the manifest and
  `omphys run` give the final time of each transient field; `TimeSpan.times`;
  `FenicsxContext.time` for time-dependent data.
- `omphys-heat`: transient heat conduction (`rho c_p dT/dt`), verified by MMS in
  time (rates: backward Euler 1.01, Crank-Nicolson 2.00), against the Fourier
  series of a cooling slab and by its steady limit.
- Nonlinear problems in the FEniCSx backend: formulations may return
  `NonlinearTerms` from a new `nonlinear` method; the backend then solves with
  Newton's method (PETSc SNES, `NewtonSolver`, `newton_options`), in stationary
  steps and in transient steps (`NewtonThetaStepper`). The manifest records
  `newton_iterations`.
- `omphys-heat`: surface radiation `eps sigma (T^4 - T_amb^4)`, verified by MMS
  (L2 rates: P1 2.09, P2 3.10), against a 1D wall with radiation and convection
  and against lumped radiative cooling (Crank-Nicolson and backward Euler).
- The FEniCSx backend limits BLAS and OpenMP to one thread while solving (`threadpoolctl`,
  added to `environment.yml`), unless `OMP_NUM_THREADS` or similar is set.
- CAD geometry (RF-02, RF-31; ADR 0014): `geometry.source.cad` reads STEP, IGES and
  BREP files through Gmsh/OpenCASCADE in metres; regions select CAD solids by name
  (or box), boundaries select outer faces by `plane` or `box`; touching solids are
  fragmented into a conforming mesh. The mapping (file SHA-256, selectors, CAD names,
  counts, volumes, areas) is printed by `omphys run` and recorded in the manifest
  under `geometry`. `omphys cad FILE` and `cad_entities()` list a file's solids and
  faces. `GmshCadMesher`, `GmshMesher` (dispatch); `MeshedGeometry.report`.
- Example `examples/thermal/layered_plate` (two-layer plate from a STEP file, with
  analytical solution).
- Fields of any Lagrange degree can be written: a field whose degree differs from the
  mesh geometry degree (for example P2 on a linear mesh) is interpolated to the mesh
  nodes before it is written to XDMF; the reported minimum and maximum come from the
  solution itself.
- `omphys validate` reports a property table whose points do not have the dimension of
  the solved variable (e.g. bare numbers for temperature); primitive sizes must be
  positive (a negative width could put an axisymmetric section at r < 0).
- Thermal conductivity tabulated in temperature, k(T): linearly interpolated (constant
  outside the table) and solved with Newton's method, in stationary and transient
  steps, mixed freely with constant regions. `FenicsxContext.material_tables` and
  `material_expression`; `interpolate_table`. Verified against the Kirchhoff solution
  of a wall (relative 3e-13) and by MMS (P1 2.09, P2 2.91). Tables in a variable the
  physics does not solve, `extrapolation: error`, and tabulated density or heat
  capacity are reported.
- Gmsh mesh files: `geometry.source.mesh` reads a ready-made `.msh` (format 2 or 4);
  physical groups give the regions and boundaries (by name, default the region's own
  name; several groups per region allowed), with an optional `unit`. Cells without a
  region, boundary groups between cells, higher-order or non-simplex elements and (in
  `2d_axisymmetric`) r < 0 are reported. The mapping goes to the manifest and the
  `omphys run` output. `GmshMeshFileReader`, `parse_mesh_source`. `omphys cad FILE.msh` and
  `mesh_groups()` list a mesh file's physical groups.
- Axisymmetric models: on `2d_axisymmetric` the context's `dx` and `ds` carry the
  weight 2πr (mesh x is r), so heat conduction is solved on the solid of revolution;
  `FenicsxContext.axisymmetric` and `radius`; formulations opt in with
  `supports_axisymmetric = True`, and the backend refuses the model otherwise. A
  rectangle must lie at r ≥ 0. Verified by MMS (P1 2.09, P2 3.06), solid cylinder
  with a source (P2 exact), pipe wall (logarithmic profile) and a side-heated
  transient. Example `examples/thermal/pipe_insulation`.
- Crank-Nicolson starts with a Rannacher start-up: each of its first two steps is taken
  as two backward Euler half-steps, so it stays second order with rough initial data
  (slab cooling at dt = 0.02 s: error 0.047 K before, 0.00016 K now). Output times do
  not change.
- Theory page "Heat transfer" and tutorial "Your first heat conduction simulation".
- Heat flow through each named boundary, ∫ -k ∇T·n ds (positive when
  heat leaves the domain; W, or W/m per unit depth in plane 2D), recorded as
  `boundary_quantities` in `manifest.json` and printed by `omphys run`, at the final
  time of transient steps. Generic hook: a formulation may define
  `boundary_quantities(context, setup, u)` returning `BoundaryIntegrand`s, which the
  backend integrates with `FenicsxContext.ds` over each boundary and sums over the MPI
  processes (`BoundaryQuantity`, `SolveResult.boundary_quantities`,
  `FenicsxContext.boundary_measure_unit`). Verified: walls between fixed temperatures
  in 1D, 2D and 3D and with convection (relative 1e-14), source wall energy balance
  with P2 (3e-13; P1 takes the secant slope of the last cell: 10 % low with 10
  cells), pipe wall 2πkΔT·H/ln(r₂/r₁) (first order with P1, 0.4 % at 0.5 mm;
  second order with P2, 1e-5), k(T) Kirchhoff wall and a long transient.
- `ParameterSpec.needed_by_transient`: an optional material property that transient steps
  need. `SimulationModel` (and so `omphys validate`) reports materials that lack it in a
  physics solved by a transient step; heat flags `density` and `heat_capacity`.
- Values that vary in space, time or the solved field (ADR 0015, phase 1: language and
  validation). Parameters and initial values accept `{expression: "..."}` (e.g.
  `"min(20[degC] + 5[K/min]*t, 80[degC])"`) and `{table: {time: [...], value: [...]},
  interpolation: linear | previous, extrapolation: constant | error}` besides constants;
  a plain string stays a constant and `schema_version` stays 1. New `expressions`
  context in the domain: immutable AST, a hand-written parser (no `eval`; at most 2000
  characters, 50 nested levels and a tree 200 levels deep), a dimension checker (same
  dimension for `+`, `-`, `min`, `max`, comparisons and `if` branches; dimensionless
  arguments for `exp`, `log` and trigonometric functions; constant exponents for
  quantities with a dimension) and dependence analysis (space, time, field). `Dimension`
  value object and `Quantity.dimension` in the shared kernel; `Space.coordinates`.
  `ParameterSpec.varies_in` (empty by default, so existing parameters stay constant-only),
  `FieldVariable.initial_varies_in`, `Parameters.value` (`Parameters.get` still returns a
  `Quantity` and refuses expressions), `PhysicsSetup.values()` and `varying_values`.
  `omphys validate` reports problems with file, line, field and the column inside the
  expression, with a caret under it; it checks coordinates against the model's space,
  fields against the physics, dependences against `varies_in`, bounds of constants and
  table values (not of expressions), time dependence in a physics no transient step
  solves, and time tables with `extrapolation: error` that do not cover the times they
  are used at. It warns (without failing) when a lone `[degC]`/`[degF]` literal is added
  to another absolute temperature, as in `temperature + 5[degC]`. Heat declares which of
  its parameters may vary (ADR 0015, table in section 3). The FEniCSx backend does not
  evaluate expressions or tables yet: `omphys run` refuses them with a message naming the
  parameter.
- `omphys run` solves expressions and tables in natural conditions and sources (ADR
  0015, phase 2). `infrastructure/fenicsx/expressions.py` translates the expression tree
  into UFL (coordinates from `ufl.SpatialCoordinate`, `r` and `z` on axisymmetric models;
  `t` from `FenicsxContext.time`; fields from the formulation; built-in functions and
  `if`; tables piecewise linear or `previous`). `FenicsxContext.value(value, fields)`
  (constants stay dolfinx constants), `FenicsxContext.coordinates` and `depends_on`;
  `interpolate_table` takes the interpolation. Heat evaluates heat flux, convection (h and
  external temperature), radiation (emissivity and ambient temperature) and sources this
  way: data in space and time stay in the linear forms (one factorisation per step size,
  loads evaluated at both ends of a θ step), values that depend on the temperature and a
  convection coefficient that depends on time go to the nonlinear terms (Newton). In a
  stationary step `t` is the end of the previous step of the study (ADR 0015, answer 6).
  The backend refuses a bilinear form that uses the time. Varying fixed temperatures and
  initial values are still refused (phase 3). Verified by MMS in space from model
  expressions (P1 2.06, P2 3.08), MMS in time (backward Euler 0.98, Crank-Nicolson
  2.01–2.10, on the linear and Newton paths), a wall with h(T) against its balance (rel
  2e-12, also with k(T)), time tables against the equivalent expressions, a source in r
  and the new example `examples/thermal/heated_plate` (closed-form solution).
- Fixed (Dirichlet) values and initial values that vary (ADR 0015, phase 3).
  `FenicsxContext.dirichlet(space, boundaries, value)`: constants as before; expressions
  and tables in space and time interpolated into the field's space, and again by
  `FenicsxContext.update()` when they depend on time; a field-dependent value is
  refused. `FenicsxContext.interpolate(function, value)` fills initial values. The θ
  steppers (linear and Newton) take an `update` hook, called after each change of time
  (Crank-Nicolson start-up half-steps included); Newton starts from the new Dirichlet
  values. The backend no longer refuses varying values. Heat's fixed temperature may vary
  in space and time, its initial temperature in space. Verified by MMS in space with a
  fixed temperature in x and y (P1 2.08, P2 3.09, linear and Newton paths), MMS in time
  with a fixed temperature in x and t (backward Euler 0.98, Crank-Nicolson 2.00, linear
  and Newton paths), the decay of a sine initial profile (0.003 K), a stationary step
  after a ramp and the new example `examples/thermal/ramped_wall` (series solution, 1e-7
  K).
- `Problem.column` and `Problem.excerpt`; `ValidationReport.warnings`, printed by
  `omphys validate` and `omphys run`. The JSON Schema offers the three forms of a value.
- Lossless output of high-order fields: a Lagrange field of a higher degree than the mesh
  geometry (P2 on a linear mesh) is also written to `<stem>.bp`, a VTX (ADIOS2) folder at
  its own degree and at the same instants as the XDMF file, which stays as before (P1
  view). Listed in the manifest's `files`; ParaView opens it with the ADIOS2 VTX reader.
  P1 fields get no `.bp`. Without ADIOS2 in dolfinx the run writes only XDMF and reports
  it in `engine.notes` and in a note of `omphys run`. Output writing moved to
  `infrastructure/fenicsx/output.py` (`FieldOutput`). Verified by reading the `.bp` back
  with the ADIOS2 C library: the P2 values of a source wall equal the exact (quadratic)
  solution at every P2 node to 1e-12, serially and with `mpirun -n 2`.
- Element degree per physics in the model file (ADR 0017): optional
  `physics.<label>.discretization: {degree: p}` (Lagrange; default 1, so existing models
  are unchanged; still `schema_version: 1`). Domain: `Discretization` on `PhysicsSetup`,
  checked against `PhysicsInterface.degrees` (P1 only unless a module lists more);
  problems located at `...discretization.degree`. `FenicsxContext.degree`; the published
  heat formulation builds its space with it (heat offers P1, P2 and P3). The run manifest
  records `physics.<label>.discretization`, and `omphys run` prints the element type when
  it is not P1. Verified by MMS driven by the model file (L2 rates P1 2.14, P2 3.16, P3
  4.14) and through `omphys run` (quadratic exact with P2, cubic exact with P3), serially
  and with `mpirun -n 2`. The P2 integration tests set the degree in their model files
  instead of monkeypatching the backend. `examples/thermal/pipe_insulation` uses P2
  (outer temperature error 1.4e-4 K, against 0.017 K with P1 on the same mesh).
- Consistent (residual-based, "reaction") boundary flow: `BoundaryReaction(name, unit)`,
  returned by a formulation's `boundary_quantities`, asks the backend for the outward flow
  of the solved scalar field computed from the residual of the solve (`a - L + N`, and in a
  transient step the residual of the last θ step) tested with the boundary's shape
  functions (`infrastructure/fenicsx/reaction.py`, `boundary_reactions`). Exactly
  conservative: the flows of all named boundaries add up to the source minus the stored
  heat, to round-off. Prescribed flows (convection, flux, radiation) are counted on each
  boundary's facets; the reaction of a node shared by two fixed boundaries is split
  equally. The θ steppers keep the previous state, the residual and the instant of the last
  step; `integrate` takes an optional `last_step` callback.
  `HeatFenicsxFormulation.gradient_heat_flow` gives the old flow from the gradient.
  Verified (serially and with `mpirun -n 2`): coarse P1 source wall Q V / 2 per face to
  7e-14 in 1D, 2D and 3D (gradient 8 % to 10 % low); a plate with convection, heat flux, a
  corner between two fixed faces and a source closes to 1e-12; pipe wall order 2.00 (P1)
  and 4.01 (P2), 4e-6 and 1e-11 at 0.5 mm (gradient: order 1 and 2, 4e-3 and 1e-5); k(T)
  Kirchhoff wall exact; stored heat plus flows equal the source at every time step to
  7e-14 (backward Euler and Crank-Nicolson, with and without radiation).
- **Probes** (ADR 0019, proposed): a top-level `probes` section in the model file names
  points (`{point: [10 mm, 10 mm, 5 mm]}`) and lines (`{line: {from: [...], to: [...],
  points: 101}}`) where every solved field is sampled, at the instants written to XDMF.
  Domain `PointProbe`, `LineProbe` (`domain/results`) and `SimulationModel.probes`;
  `omphys validate` checks length units, the number of coordinates, `r >= 0`, `points >= 2`
  and unique names, each at its line. The FEniCSx backend locates the points once, before
  solving (`bb_tree`, `compute_colliding_cells`; a point outside the mesh stops the run with
  the probe's name), evaluates each point on one process (lowest owning rank) with
  `Function.eval` and writes `<stem>_probes.csv` (long format, time, probe, index,
  coordinates in m, values in SI) on rank 0 (`infrastructure/fenicsx/probes.py`).
  `SolveResult.probes` (`ProbeSummary`), a `probes` list in `manifest.json` (point value,
  line min and max, at the last instant) and lines in `omphys run`. How-to "Sample fields
  with probes"; the `steel_wall` example has a point and a line probe. Verified (serially and
  with `mpirun -n 2`): source wall P2 and P3 exact at points, mesh nodes and faces in 1D, 2D
  and 3D; axisymmetric cylinder along a radius; transient instants match `output_every`.
- Reference benchmark (`benchmarks/validation/heat_plate_reference`): probes at the four points
  and on the cut line; `compare.py` compares the point temperatures (stationary and every
  30 s of the transient) and the stationary line (largest and RMS difference,
  `comparison_line.csv`). In P2 the points and the line agree with the reference within the
  reference's own mesh spread (stationary, within 0.0033 K on the 2 mm mesh) and within about 1.5 times
  it in the transient.

### Fixed

- A field broken on contact interfaces with `output: {formats: [vtk]}` only (no XDMF) failed
  when writing (`zip` of no XDMF outputs with the groups' functions); it now writes the VTK
  file alone.

- An adaptive `absolute_tolerance` now bounds the fields of its unit and leaves the others
  relative to their size; it must have the unit of at least one field of the step (it had
  to fit every field, which made it impossible in a group of a temperature and a
  displacement, where a displacement starting at rest needs one).
- An expression that folds to a constant through a zero factor (`473.15[K] + 0[K/m]*x` on a
  temperature condition or an initial value) no longer stops `omphys run` with
  `RuntimeError: Could not extract MPI communicator for Expression` (ticket
  `EXPRESSION_CONSTANT_FOLD`). UFL simplifies `0 * x` to zero, leaving a number with no mesh;
  `FenicsxContext` now interpolates such a value as the constant it is. Test: a slab with
  folded conditions and initial value gives the same fields as the plain constants (serial
  and `mpirun -n 2`).
- FreeCAD add-on, `docker` mode (follow-up of the non-root engine image, PR #135): on Linux
  and macOS the container now runs as the current user (`docker run --user <uid>:<gid>`), so
  a working folder of a user whose uid is not 1000 is writable and the results belong to
  that user; on Windows nothing is passed (Docker Desktop maps the permissions). New
  preference `DockerUser`: empty for this automatic choice, `none` for the image's user
  (`omphys`, uid 1000), any other value passed to `--user` as is. Not in the engine file
  (schema unchanged): the uid is a property of whoever runs FreeCAD, read at run time, not
  of the installed engine. The image's entrypoint already handled an unknown uid (`HOME`
  falls back to `/tmp/omphys-home` when not writable), so `docker/` is unchanged. Tests:
  the assembled command on Linux, macOS and Windows, `none`, an explicit value.

- Newton's method no longer stops too early when the residual is small (ticket
  `NEWTON_ABSOLUTE_TOLERANCE`, ADR 0029). The default absolute tolerance, 1e-10 in the
  residual's units, accepted wrong solutions silently for small data: a 1 cm species slab
  with D = 1e-9 m^2/s gave c(L) = 0.05 (no iteration) for 0.048459, or 0.009809 for 0.010766.
  `solver.absolute_tolerance` now has no default: Newton stops by the relative residual or
  by a step below 1e-8 of the solution (PETSc `stol`), both scale-free; an explicit value
  still applies and warns (`RuntimeWarning`) when Newton stops by it with the residual down
  by less than 1e-4. The iterative linear solver and the coupled row checks keep 1e-10.
- The exact Jacobian of non-local terms (ADR 0022 option C): under MPI its PETSc `python`
  matrix and the vectors of its context were never freed, not even by Python's cycle collector,
  so every solve left them behind until the end of the program. `NewtonSolver.close()`
  (`release_jacobian`) now destroys them at the end of each solve, at the same point on every
  process.
- Coupled groups (ADR 0018): the segregated loop with `linear_solver: iterative` stalled
  (Kohlrausch bar: the potential's residual stuck at 2.7e-11 of its zero-field value against a
  coupling tolerance of 1e-11), because the conjugate gradient stopped by the preconditioned
  residual, at 0 iterations once `ksp_atol` was met; each member's Krylov solve now stops by the
  true residual. The monolithic row check measures a row whose zero-field residual is zero
  against its residual at the start, as the segregated loop does (it was measured absolutely),
  and its extra Newton runs start from the accepted state without the continuation: one that
  cannot improve ends the retries with the rows' error.
- `coupling_strategy: monolithic` with `linear_solver: iterative` used conjugate gradients
  on the block Jacobian, which is not symmetric: the Joule bar failed (linear solve
  diverged) in 1D and did not finish in 3D. The block system now uses GMRES with the same
  preconditioner and tolerances (5 Newton iterations, as with the direct solver).

- A Dirichlet value given as an expression in time on a contact model (sub-mesh spaces,
  ADR 0020) was frozen at the time it was compiled; it now follows the time scheme.

- Newton's method no longer reports a wrong solution as converged when the initial value is
  far off: the relative tolerance is now measured against the smaller of the starting
  residual and the residual of the zero field, so it does not loosen with an absurd start
  (a radiation plate at 300 K started from 1e5 K stopped at 717 K; now 300 K). Starts closer
  than the zero field are unchanged.
- `mesh.max_size` larger than Gmsh's default size (about a tenth of the bounding-box
  diagonal) now coarsens the mesh, for primitives and CAD files; point sizes are switched off
  when `max_size` is given (finer meshes unchanged).

### Changed

- `docs/explanation/architecture.md` (kept in Portuguese, ticket `DOCS_LANGUAGE`) brought up
  to date with the repository as of 2026-12-09: ADRs 0012–0033 in the decisions table,
  bounded contexts and ports named as in the code (Expressions context, eigenvalue steps,
  coupling setup), the example model in the current syntax (`couplings` mapping,
  `electric_potential`) with planned items marked, a roadmap status table per phase and a
  status column for the pending decisions.
- **Engine image built from the lock** (ADR 0030, Decision 1). `docker/Dockerfile` now
  builds, on Debian 13 slim, the exact environment of `conda-lock.yml` (micromamba) plus the
  Omphys wheels (not editable) and their PyPI dependencies pinned with hashes from `uv.lock`;
  `omphys` and `gmsh` on the `PATH`, non-root user `omphys`, licence inventory in
  `/usr/share/omphys/licences.md`. It replaces the image based on
  `ghcr.io/fenics/dolfinx/dolfinx:stable`. The new workflow `image.yml` builds it, runs the
  integration tests inside it (1 and 2 MPI processes) and exports the same tree as the WSL
  distribution `Omphys-<version>.wsl` (`/etc/wsl.conf`, `/etc/wsl-distribution.conf`,
  first-run script); it runs on pull requests that touch the image and by hand. On a release
  tag, `release.yml` calls it **before** the PyPI upload with the release's wheels, so a
  failing image test blocks the release (Jânio, 09/12/2026); after PyPI succeeds it pushes
  that tested image to `ghcr.io/janioanselmo/omphys:<version>` and `:latest` and attaches
  the `.wsl`, its SHA-256 and the licence inventory to the GitHub release. Dependabot updates the base
  images (pinned by digest).

- **SUPG on by default in species transport** (Jânio, 09/12/2026; ticket
  `SPECIES_PR83_QUESTIONS`). An `advection` source without `streamline_stabilization`
  now stabilises with SUPG (factor 1); `streamline_stabilization: 0` switches it off.
  Rule: in a transient step whose velocity depends on time the default is off (the
  stabilised mass would change in time), and an explicit factor above 0 is still
  refused there. The term fades where diffusion dominates (τ → h²/12D). The
  `reactive_channel` example drops the explicit factor. Verified: MMS with SUPG by
  default and with it off (P1 ~2, P2 ~3; Euler ~1, CN ~2), 1D advection-diffusion exact
  at the nodes by default at Pe 20 and Pe 200, Danckwerts with u(t) in a transient.
- **Heat flow is now the consistent flow.** `heat_flow` in `manifest.json` and in `omphys
  run` comes from the residual, not from -k ∇T·n of the discrete field: same sign and unit,
  but exactly conservative and more accurate through fixed-temperature faces (order 2p
  instead of p). In a transient step its `time` is that of the flow: the final time with
  backward Euler, the middle of the last step with Crank-Nicolson (the value is the mean
  over that step). `BoundaryQuantity.time` documents this.

- **Python 3.12 or later** (was 3.11); CI tests 3.12, 3.13 and 3.14 (ADR 0016, amends ADR 0001).
- CI: actions pinned by commit SHA and updated (`setup-uv` v10.4.2, `setup-micromamba` v3.2.1
  on Node 24, `checkout` v7.0.1); runner image pinned to `ubuntu-24.04`; least-privilege
  permissions; `uv sync --locked` without fallback; `UCX_TLS=self,sm,tcp` in the integration
  job (MPI_Init aborted on runners with an RDMA card).
- Dependabot: grouped weekly updates for Actions, uv and pre-commit, 7-day cooldown.
- Security: zizmor checks the workflows; OpenSSF Scorecard weekly.
- Release workflow: a tag `vX.Y.Z` checks it against every package version, builds
  `omphys` and the modules, publishes to PyPI with Trusted Publishing (attestations) and
  creates the GitHub release (Zenodo DOI); one-time setup in the maintenance how-to.
- FEM stack locked: `environment.yml` names dolfinx 0.11 and `conda-lock.yml` fixes every
  package (linux-64); CI and `scripts/setup-wsl.sh` create the environment from the lock, and a
  monthly workflow re-locks, runs the integration suite and opens an issue with the PR link
  (ADR 0016).
- Docs: ADR 0016 (dependency, toolchain, security and release policy) and the how-to
  "Maintain and update the project".
- The pint import-linter contract forbids only direct imports, so every context can use `Quantity`.
- ADRs 0001–0011 and 0013 accepted (0007: BSD-3-Clause).
- Repository renamed to `janioanselmo/Omphys`.
- `examples/thermal/copper_slab` uses the new `geometry.source` format, and now runs.
- Cross-reference problems (unknown region or boundary, region without material, missing
  property, unknown physics in a step) carry the file line and field of the item at fault:
  `ModelValidationError.paths`, one `ProblemPath` per problem.
- A boundary condition or source parameter with a wrong unit or out of bounds is reported
  at the parameter's own line and field (`...boundary_conditions[1].heat_transfer_coefficient`),
  not at the line where the condition starts.
- With more than one step in a study, result files are named `<study>_step<n>_<physics>`.

[Unreleased]: https://github.com/janioanselmo/Omphys/compare/v1.7.0...HEAD
[1.7.0]: https://github.com/janioanselmo/Omphys/compare/v1.6.3...v1.7.0
[1.6.3]: https://github.com/janioanselmo/Omphys/compare/v1.6.2...v1.6.3
[1.6.2]: https://github.com/janioanselmo/Omphys/compare/v1.6.1...v1.6.2
[1.6.1]: https://github.com/janioanselmo/Omphys/compare/v1.6.0...v1.6.1
[1.6.0]: https://github.com/janioanselmo/Omphys/compare/v1.5.0...v1.6.0
[1.5.0]: https://github.com/janioanselmo/Omphys/compare/v1.4.0...v1.5.0
[1.4.0]: https://github.com/janioanselmo/Omphys/compare/v1.3.1...v1.4.0
[1.3.1]: https://github.com/janioanselmo/Omphys/compare/v1.3.0...v1.3.1
[1.3.0]: https://github.com/janioanselmo/Omphys/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/janioanselmo/Omphys/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/janioanselmo/Omphys/compare/v1.0.1...v1.1.0
[1.0.1]: https://github.com/janioanselmo/Omphys/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/janioanselmo/Omphys/compare/v0.1.0...v1.0.0
[0.1.0]: https://github.com/janioanselmo/Omphys/releases/tag/v0.1.0
