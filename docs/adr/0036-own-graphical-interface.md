# ADR 0036: An own graphical interface for v1.1: a desktop application in PySide6 and PyVista, separate package `omphys-gui`, with forms generated from the model schema and the installed modules, and runs through the same engine runner as the FreeCAD add-on

- **Status:** Accepted (Jânio, 2026-12-09), with the answers below
- **Date:** 2026-12-09

## Context

Decision (Jânio, 2026-12-09): FreeCAD is the graphical interface of v1.0 (ADR 0021); an own
Omphys interface comes in v1.1 and starts with this ADR. The roadmap already has it as
phase 5, *"Interface gráfica sobre a mesma API"* (RF-30, `docs/explanation/architecture.md`),
and the public API says so: `omphys.interfaces.api` is *"what notebooks, scripts, the CLI
and future GUIs rely on"*. The author asked for an honest cost and a clear recommendation.
This ADR decides nothing yet; it proposes.

### What exists that a GUI can stand on (measured in the repository on 2026-12-09)

- **The model file is the contract.** `model.yaml` (`schema_version: 1`, ADR 0004) is read
  by a Pydantic v2 schema (`core/src/omphys/application/dto/schema.py`, `ModelDoc`);
  `api.model_schema()` and `omphys schema` already print its JSON Schema.
- **That JSON Schema is not enough for forms on its own.** Three parts are open
  dictionaries in it: boundary conditions and sources (`BoundaryConditionDoc`,
  `SourceDoc`: `extra="allow"`, "every other key is a parameter"), the physics settings
  sections, and `geometry.source` (`dict[str, Any]`, read by the Gmsh adapters'
  own Pydantic models: `CadSource`, the primitives, mesh and STL files in
  `core/src/omphys/infrastructure/gmsh/`). What fills them is declared by each physics
  module in the domain: `PhysicsInterface.boundary_condition_types`, `source_types` and
  `material_properties`, each a list of `ParameterSpec` (name, unit, required, bounds,
  description, `varies_in`, kind), plus `degrees`, `discretization_sections` and, with
  ADR 0034, `options` (named choices). `api.installed_interfaces()` returns them. So the
  data a form needs exists; it is just not exported as JSON Schema yet.
- **Validation is located.** `api.validate(path)` returns problems with a `location`
  (the key path, e.g. `physics.heat.boundary_conditions.2.heat_flux`) and a line number;
  domain findings carry a `path` too (`Finding.path`). It runs without the FEM engine:
  `pip install omphys` validates on native Windows (ADR 0030, option G).
- **The engine is a separate program on Windows.** dolfinx with PETSc does not run on
  native Windows; the engine lives in the `Omphys` WSL distribution, a Docker image, or a
  native conda environment on Linux and macOS, and an installer writes `engine.json`
  (ADR 0030 §3). The FreeCAD add-on already runs the engine in those three modes
  (`integrations/freecad_workbench/omphys_freecad/runner.py`, `process.py`: stream
  output, abort with terminate then kill, time out) and reads what `omphys run` writes
  (`results.py`: `.pvd` collections and `manifest.json`). Those modules are **pure
  standard-library Python with no FreeCAD import**, so they can be reused as they are.
- **Size of the add-on, for calibration** (measured, `git log` and `wc -l`): 8 PRs between
  2026-12-06 and 2026-12-09, 3444 lines of code and 3331 lines of tests.

### Facts about the candidate stacks (measured or sourced on 2026-12-09)

*Measured* means read from the PyPI JSON API (`https://pypi.org/pypi/<name>/json`) on this
date; sizes are of the largest Windows wheel for CPython 3.12 (or the universal wheel).

| Package | Version | Licence (PyPI metadata) | Windows wheel |
| --- | --- | --- | --- |
| `PySide6-Essentials` (+ `shiboken6`) | 6.12.1 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only | 81.9 MB (+ 1.3 MB) |
| `PySide6-Addons` (not needed for the MVP) | 6.12.1 | same | 40.5 MB |
| `vtk` | 9.7.2 | BSD | 80.4 MB |
| `pyvista` | 0.49.3 | MIT | 2.7 MB |
| `pyvistaqt` | 0.14.1 | MIT | 0.1 MB |
| `trame` / `trame-server` | 4.0.0 / 4.1.3 | Apache-2.0 | small |
| `trame-client` / `trame-vuetify` | 4.1.5 / 3.3.0 | MIT | 0.6 / 6.8 MB |
| `trame-vtk` | 2.11.17 | BSD | 0.9 MB |
| `pywebview` | 6.2.1 | BSD-3-Clause | 0.5 MB |
| `pytest-qt` | 4.5.0 | MIT | small |
| `gmsh` | 4.15.2 | GPL-2.0-or-later | 42.2 MB |

- **Qt for Python** is offered under the LGPL-3.0 or the GPL, with a commercial option
  ([Licenses used in Qt for Python](https://doc.qt.io/qtforpython-6/licenses.html)). The
  LGPL lets a BSD application use the Qt libraries unchanged as shared libraries, which is
  how the wheels and conda-forge ship them; the user must be able to replace them, and
  the licence texts go with the bundle. This is not legal advice.
- **Accessibility:** Qt *"does use platform-specific APIs to expose the semantic structure
  of your GUI"* to assistive tools ([Qt accessibility](https://doc.qt.io/qt-6/accessible.html)).
  A web front gets the browser's accessibility tree (ARIA). In both, the 3D view itself is
  not accessible; what it does must also be reachable from lists.
- **Headless tests:** pytest-qt recommends Xvfb (`pytest-xvfb`) on CI servers without a
  display, and mentions `QT_QPA_PLATFORM=offscreen`
  ([pytest-qt troubleshooting](https://pytest-qt.readthedocs.io/en/latest/troubleshooting.html)).
  PyVista renders off screen for image tests.
- **trame as a desktop application:** a trame app *"can be bundled into a standalone
  desktop application"*: PyInstaller for the Python side, pywebview for a native window
  (`--app`), or Tauri, which adds file dialogs, several windows and an installer
  ([trame desktop deployment](https://kitware.github.io/trame/guide/deployment/desktop.html)).
  PyVista has a trame backend with client (vtk.js), server and mixed rendering
  ([PyVista trame backend](https://docs.pyvista.org/user-guide/jupyter/trame.html)), and
  its picking API (`enable_cell_picking`, `enable_point_picking`, rectangle picking) is
  part of the `Plotter`.
- **JSON Schema forms on the web:** JSON Forms (EclipseSource, MIT) builds forms from a
  JSON Schema plus a UI schema for layout and visibility rules, with React, Angular and
  Vue bindings ([jsonforms.io](https://jsonforms.io/),
  [licence](https://github.com/eclipsesource/jsonforms)). There is no equivalent
  maintained library for Qt widgets; with Qt the form generator is ours to write.
- **Packaging and signing:** ADR 0030 already chose conda `constructor` for Linux and
  macOS installers and SignPath Foundation (free for open source) for Windows signing;
  `constructor` builds signed Windows `.exe` installers (NSIS) through `signtool` or
  `azuresigntool` ([CONSTRUCT.md](https://github.com/conda/constructor/blob/main/CONSTRUCT.md)).
  A Windows installer of the GUI does **not** need PETSc (the engine stays in WSL), so the
  objection of ADR 0030 to a `constructor` `.exe` does not apply to it.

### How comparable tools do it (primary sources)

- **ElmerGUI** (Qt): its menus and panels are generated from XML *definition files*
  (`edf/` and `edf-extra/`), which also tell the generator how to write the solver input
  file; adding a solver means adding a definition file, not GUI code
  ([ElmerGUI manual](https://mirrors.nic.funet.fi/index/elmer/doc/ElmerGUIManual.pdf),
  appendix *ElmerGUI definition files*). This is the closest precedent to forms generated
  from module manifests.
- **Commercial multiphysics suites:** a model tree; clicking a node opens a settings
  window with that node's settings; the graphics window selects domains and boundaries.
  The author knows this layout (the reference code of ADR 0021 and of
  `benchmarks/validation/` uses it), so it is the UX reference.
- **FreeCAD** (Qt, Coin3D) and **ParaView** (Qt, VTK) are desktop Qt applications; ParaView's
  web and trame variants come from the same company as VTK (Kitware). **Gmsh** has its own
  FLTK interface. FreeFEM and FEniCSx are used through scripts.

### Forces

- One developer with agents. Code is cheap to write; what is expensive is what only a
  person can judge (does picking feel right, does a form make sense), distribution, and
  years of upgrades of Qt, VTK and PyVista.
- CLAUDE.md rule 2: the core knows no physics. Rule 1: hexagonal layers, checked by
  import-linter. A GUI must not add GUI code per physics module, or every new module
  (bio, flow, ADRs 0032 and 0033) would need a GUI PR.
- Windows first (ADR 0021, answer 5; ADR 0030): the GUI runs on native Windows and must not
  need dolfinx, PETSc or MPI; it reaches the engine as a program.
- The model file stays the single source of truth: anything the GUI writes, the CLI runs;
  a user who edits the YAML by hand must not have the GUI destroy their comments.
- Reuse, not duplication: the add-on's runner and results readers already solve the
  engine side.

## Goal and scope of the first version (MVP)

The MVP lets a user build, check, run and inspect any model the installed modules
support without typing YAML, on Windows with the engine in WSL.

**In scope**

1. **Project file:** open and save `model.yaml`; new model from a template or an example;
   a synchronised YAML text tab. Round-trip keeps comments, key order and formatting of
   what the user did not change.
2. **Project tree** like the model tree of commercial multiphysics suites: Parameters, Geometry (source, regions,
   boundaries, interfaces), Materials (assignments, library browser over
   `data/materials/`), Physics (one node per setup; conditions and sources under it),
   Couplings, Studies (steps), Outputs (formats, probes, lines), Sweep. Add, remove,
   rename and reorder from context menus.
3. **Geometry:** import STEP, IGES, BREP and STL (`geometry.source.cad`) and mesh files;
   Gmsh primitives (interval, rectangle, box and their boolean forms) from a form.
4. **3D view:** the tessellated geometry with regions and boundaries coloured by name;
   **picking** by click (face, region, rectangle) and by name (a list that highlights);
   a pick fills the boundary or region list of the condition being edited, or proposes a
   selector (`plane`, `box`) for an unnamed CAD face, checked against the CAD inventory
   so that it takes exactly the faces picked.
5. **Forms generated from the schema and the module manifests:** every physics,
   condition, source, material property, option, coupling and study step gets its form
   from data; no GUI code per module (section *Decision* 3).
6. **Validation with live errors:** the model is validated in the background as the user
   edits; every problem is shown in a problems list and at its place (the tree node and
   the field), using the `location` validation already returns.
7. **Run** through the engine (native, WSL `Omphys` distribution through `engine.json`,
   Docker) with a progress bar, the log, and *Abort*; engine check (version and modules)
   as in the add-on.
8. **Results:** fields on the mesh (scalar and vector, deformed shape), clip, slice, line
   plot along a segment, probes (the manifest's probe columns over time), boundary
   quantities (flows, reactions) as tables, transient animation with a time slider, and
   eigenmodes (frequency list, mode shape, animation).
9. **Sweeps:** edit the sweep block as a table, run it with per-point progress, and show
   the result table with plots of any output against any parameter.

**Out of scope:** drawing CAD (FreeCAD or any CAD tool makes it; ADR 0009), editing the
mesh by hand, a parametric geometry kernel, remote or cluster execution, plugins with
GUI code, multi-document windows, undo across sessions.

*Amended by ADR 0066 (2026-12-24):* geometry can be built in the interface, as a list of operations
kept in the model file.

## Options

### A. Desktop application in PySide6 (Qt 6) with PyVista and pyvistaqt (recommended)

A Python desktop program: Qt widgets for the tree, forms, tables and dialogs;
`pyvistaqt.QtInteractor` (a VTK render window inside Qt) for the 3D view; Matplotlib or
PyVista charts for line plots.

- *For:* one language (Python), the same as the core; the GUI process imports
  `omphys.interfaces.api` directly for schema, validation and CAD inventory, with no
  server in between. VTK is the reference for scientific 3D (ParaView, SALOME); picking of
  cells, points and rectangles is mature and in PyVista's API. Native file dialogs, menus,
  shortcuts, drag and drop and accessibility from Qt. pytest-qt and PyVista off-screen
  rendering test it in CI on Linux; a Windows runner can run a smoke test. Licences are
  BSD-compatible for distribution (VTK BSD, PyVista and pyvistaqt MIT, PySide6 LGPL as
  shared libraries). Familiar to FreeCAD users (also Qt).
- *Against:* no off-the-shelf JSON Schema form library for Qt: the form generator is ours
  (estimated 1–1.5 k lines with tests, a third of the add-on). Size: about 165 MB of
  wheels for Qt and VTK alone (measured above); the installed size is *to measure* (likely
  400–600 MB with Python, *estimate*). VTK needs OpenGL 3.2; old or virtual Windows
  machines without a GPU driver may fall back to software rendering (*to test*).
  Desktop only: no use from a browser on a remote server.

### B. Web application with trame (Kitware), in a browser or a pywebview window

The same Python process serves a Vue/Vuetify page; the 3D view is VTK rendered on the
server and streamed, or rendered in the browser by vtk.js; on the desktop, pywebview gives
a native window (WebView2 on Windows).

- *For:* one code base for the desktop and for a remote server (a workstation or a cluster
  node with the engine, the user in a browser); Vuetify gives modern widgets; the PyVista
  trame backend exists; licences are permissive (Apache-2.0, MIT, BSD).
- *Against:* forms in Vuetify are still written by us (JSON Forms is React, Angular or Vue,
  not wired into trame); picking behaves differently in client (vtk.js) and server
  rendering, and must be tested in both; the desktop build stacks PyInstaller, pywebview
  and WebView2, where the trame docs point to Tauri for file dialogs and several windows,
  i.e. a second technology; trame had a major version (4.0.0) in 2026-09, so API churn is a
  risk; tests need a browser driver (Playwright) on top of pytest; still needs VTK in the
  Python process for server rendering, so the size saving over A is small.

### C. Other routes

- **C1. Electron or Tauri with vtk.js and a Python sidecar.** A TypeScript front, vtk.js
  (BSD) for 3D, JSON Forms for the forms (the only option where form generation is
  off the shelf), and a Python process for validation, schema and runs. *Against:* two
  languages and two build chains for one developer; the sidecar is a small server anyway;
  Electron bundles Chromium (on the order of 100 MB, *estimate*); signing twice (front and sidecar). Worth it only
  with a web-developer collaborator.
- **C2. Jupyter front** (ipywidgets or Voilà, PyVista's trame backend in a notebook).
  Cheapest to write and natural for scripting users, but not an application for someone
  who does not use Jupyter, and file dialogs, picking and long runs are awkward. Kept as a
  by-product: the presenters of section *Decision* 2 can drive notebook widgets later.
- **C3. Keep only FreeCAD** (own workbench, ADR 0021 option B). Reuses FreeCAD's CAD and
  3D, but ties the GUI to FreeCAD's Python (3.11, older than the core's minimum) and
  release cycle, and FreeCAD's FEM objects do not map one to one onto every Omphys
  physics (ADR 0021, *Mapping*). The add-on stays; it is not the v1.1 GUI.

### Comparison

| | A PySide6 + PyVista | B trame | C1 Electron/Tauri + vtk.js | C2 Jupyter |
| --- | --- | --- | --- | --- |
| Windows, engine in WSL, no dolfinx in the GUI | yes | yes | yes (sidecar) | yes |
| Languages | Python | Python (+ Vue templates) | TypeScript + Python | Python |
| Forms from JSON Schema | write our own (Qt) | write our own (Vuetify) | JSON Forms (MIT) | write our own (ipywidgets) |
| 3D picking | VTK, mature | vtk.js or VTK, two paths | vtk.js | limited |
| Remote use in a browser | no | yes | no (desktop) | yes |
| Installer | `constructor` `.exe` (ADR 0030 tools), SignPath | PyInstaller + pywebview (+ Tauri) | Electron/Tauri bundler + sidecar | none (user's Jupyter) |
| Size (wheels, measured) | ≈ 165 MB (Qt + VTK) | ≈ 90 MB (VTK + trame) + WebView2 | Chromium (≈ 100 MB *est.*) + Python | user's environment |
| CI tests | pytest-qt, offscreen, image tests | pytest + Playwright | Jest/Playwright + pytest | nbval |
| Licences | LGPL (Qt), BSD, MIT | Apache, MIT, BSD | MIT, BSD | BSD |
| Maintenance | Qt 6 and VTK upgrades | trame 4.x, Vue 3, pywebview | Node ecosystem + Python | low |

## Decision

### 1. Option A: a desktop application in PySide6 and PyVista

Build the v1.1 interface as a Qt desktop program. It answers the main audience (Windows,
engine in WSL), keeps one language, and has the strongest 3D picking. The cost that A
adds over C1, the form generator, is paid once and is the heart of the design anyway
(item 3). Remote browser use (B's advantage) is left for later: item 2 keeps it possible.

### 2. A separate package `omphys-gui`, layered so the logic does not depend on Qt

- **Where:** a new workspace member `gui/` with the package `omphys-gui` (import
  `omphys_gui`), published to PyPI with the others; the core gains no GUI dependency. It
  is an *interfaces* adapter in the hexagonal sense (a composition root, like the CLI),
  but in its own package because of its weight (Qt, VTK).
- **Inside:**
  - `omphys_gui.model`: pure Python. The document (round-trip YAML with `ruamel.yaml`,
    MIT, so comments and order survive), the tree model, the form model built from the
    JSON Schema, the mapping from problem locations to nodes and fields, the run and
    results controllers. No Qt import; unit-tested like the core.
  - `omphys_gui.qt`: widgets, dialogs and the main window; the only package that imports
    PySide6.
  - `omphys_gui.view3d`: the PyVista/pyvistaqt view, picking and result pipelines (clip,
    slice, line, warp, animation).
- **import-linter contracts:** `omphys_gui` may import `omphys.interfaces.api` (and the
  DTO types it returns), never `omphys.infrastructure`, `omphys.domain` internals, any
  `omphys_<module>` or dolfinx; `omphys_gui.model` may not import PySide6, pyvista or vtk.
  A trame or notebook front could then reuse `omphys_gui.model` unchanged.

### 3. Forms generated from the schema and the module manifests

No widget is written per physics. The GUI asks the core for a **complete JSON Schema of
the model for the installed modules** and builds every form from it.

- **New in the core:** `api.model_schema(modules=True)` (and `omphys schema --modules`)
  composes, in JSON Schema 2020-12:
  - `ModelDoc.model_json_schema()` as today;
  - per physics type (`if type == "heat_transfer" then …`): a `oneOf` of its boundary
    conditions and of its sources, discriminated by `type`, each with the properties of its
    `ParameterSpec`s; its `options` (ADR 0034) as `enum`s; its degrees as an `enum`;
  - the material properties each physics needs, with `needed_by_transient`;
  - the couplings and their roles; the study step types;
  - `geometry.source` as the `oneOf` of the Gmsh adapters' Pydantic models (CAD, primitives,
    mesh file, STL), so the schema describes the whole file.
- **Omphys keywords** carry what JSON Schema cannot, generated from the domain and never
  written by hand: `x-omphys-unit` and `x-omphys-dimension` (a quantity field with a unit
  box that converts), `x-omphys-varies-in` (a constant, or also an expression or a table,
  ADR 0015), `x-omphys-picks` (`regions`, `boundaries`, `interfaces`: the field is a list
  of names that the 3D view fills), `x-omphys-placement` (outer boundary or interface,
  ADR 0020), and the description (tooltip and help).
- **UI hints, optional, per module:** where generation is not enough (grouping and order
  of fields, an "advanced" fold, a picture), a module may add a small `ui` table to the
  metadata it already publishes, e.g. `{group: "Radiation", advanced: true}` per
  parameter; a missing hint never blocks a form. Discretisation sections whose readers are
  code (`DiscretizationSection.read`) and the configurable `pde` physics (ADR 0026) start
  with a YAML text editor for that block, validated live like the rest; a section may
  later declare a schema.
- **Side effect for v1.0 users:** the complete schema also gives VS Code and other YAML
  editors autocompletion of conditions and sources, which `omphys schema` does not today.
  It is useful before any GUI exists, so it goes first in the plan.

### 4. Validation in the GUI process, runs in the engine

- The GUI imports `omphys` and the modules (pure Python, no FEM engine, ADR 0030 option G),
  so schema and validation run in its own process, in a worker thread, debounced
  (≈ 300 ms after the last edit). New in the core: `api.validate_text(text, base_folder)`
  (no temporary file; material folders resolved from `base_folder`).
- **Version skew:** the GUI and the engine carry the same Omphys version (one installer,
  item 7). The engine check (as the add-on's: `omphys --version`, `omphys modules`) warns
  when they differ; a module installed only in the engine is shown from the engine's
  `omphys schema --modules` (forms work; live validation of that module waits for the
  engine's `omphys validate`).
- **Runs always go through the engine as a separate process**, also on Linux with a native
  engine: abort, MPI (`mpirun -n N`) and crashes in PETSc stay outside the GUI.

### 5. One engine runner for the add-on and the GUI

Move `runner.py`, `process.py`, `engine_file.py` and the result readers of `results.py` from
the add-on into a small standard-library package **`omphys-runner`** (import
`omphys_runner`, Python ≥ 3.11 so FreeCAD's Python can use it), with their tests. The GUI
depends on it; the add-on keeps a vendored copy generated from it by a script, with a CI
check that the copy is identical (the Addon Manager can install pip dependencies, but into
FreeCAD's Python and only online, ADR 0030). The core's own
`omphys.infrastructure.io.engine_file` (written by `omphys engine-file write`) and the
runner's reader then share one tested format.

- **Progress:** new in the core, `omphys run --progress jsonl` (and `sweep`) writes one JSON
  object per line to standard error at each event (meshing done, step *n* of *N*, time *t*,
  Newton iteration and residual, sweep point *k* of *K*, files written). The add-on can use
  it too instead of parsing text.

### 6. Geometry preview and picking without the engine

- **New in the core:** `api.preview(model)` (and `omphys mesh --preview out.vtu`) reads the
  geometry source with Gmsh, applies the same naming as the solver (regions, boundaries,
  interfaces, selectors), and writes a coarse surface tessellation with cell data
  `region`, `boundary`, `interface` and the CAD face index, **without dolfinx**. The GUI
  calls it in process (the `gmsh` wheel exists for Windows, 42 MB), so picking is
  immediate and the names are exactly those the engine will use.
- **Picking:** a click picks a cell; the view maps it to the face index and to its names.
  If the face has a name, the name goes into the field being edited; if not, the GUI
  proposes a `plane` selector for a planar face or a `box` around it, and checks with the
  CAD inventory (`api.cad_entities`) that the selector takes exactly the picked faces
  before writing it. Every pick has a list equivalent (accessibility, item 8).
- **Licence:** bundling Gmsh (GPL-2.0-or-later) puts the GUI installer under the same
  licence-inventory and source-offer duty as the engine bundles (ADR 0030 §5); Omphys's
  code stays BSD-3-Clause.

### 7. Results from the files the engine writes

- The GUI reads the results folder: `manifest.json` (fields, ranges, probes, boundary
  quantities, modes, files), the probe and sweep CSV tables, and the fields as VTK
  collections (`.pvd`, `.pvtu`; what the add-on reads), so GUI runs add `vtk` to
  `output.formats` when the model does not have it; XDMF through VTK's Xdmf3 reader is
  a later addition (*to test* on high-order and transient output).
- Clip, slice, warp by vector, line plot (`sample_over_line`), probes and animation are
  PyVista filters on the loaded data; eigenmodes are the step's mode collection animated
  by a phase factor.

### 8. Distribution, tests and accessibility

- **Windows:** a `constructor` `.exe` (per user, no administrator) with Python, the core, the
  modules, `omphys-runner`, the GUI, Gmsh, PySide6 and VTK from conda-forge, built in CI
  from a win-64 lock, signed through SignPath (ADR 0030, answer 6); `Install-Omphys.ps1`
  installs the engine distribution and may chain the GUI installer. **Linux and macOS:**
  the GUI goes into the ADR 0030 `constructor` installers (engine and GUI in one
  environment). `pip install omphys-gui` for developers.
- **Tests:** `omphys_gui.model` in the normal unit job (no Qt); widgets with pytest-qt under
  `QT_QPA_PLATFORM=offscreen` or Xvfb on Linux; the 3D view with PyVista off-screen image
  comparisons; a Windows smoke job (start, open an example, validate, close); end-to-end
  run against the engine in the integration job. Screenshots for the docs generated by
  script.
- **Accessibility:** keyboard navigation of tree and forms, accessible names on every
  widget, no information by colour alone (problem markers have an icon and text), font
  scaling from the system; anything done in the 3D view can be done from a list.
- **Language:** English first, every string wrapped for Qt's translation tools so a
  Portuguese translation can follow.

## Plan in pull requests

Each PR stands alone with tests and docs. **M0** is useful before any GUI exists and can
start during v1.0.

| # | Milestone | PR | Main tests |
| --- | --- | --- | --- |
| 1 | M0 core | Complete model schema: `api.model_schema(modules=True)`, `omphys schema --modules`, `x-omphys-*` keywords, `geometry.source` from the adapter models | every file in `examples/` validates against it; a fake module's condition appears |
| 2 | M0 core | `api.validate_text` and problem locations for every problem kind | locations of known bad models |
| 3 | M0 core | `api.preview` / `omphys mesh --preview` (named tessellation, no dolfinx) | names equal the solver's on the examples |
| 4 | M0 core | `omphys run`/`sweep --progress jsonl` | event sequence of a transient run and a sweep |
| 5 | M0 runner | `omphys-runner` package from the add-on modules; add-on uses a vendored copy with a CI identity check | the add-on's existing tests, moved |
| 6 | M1 GUI | `gui/` package skeleton, import-linter contracts, main window (tree, settings, 3D, problems, log), open/save with round-trip YAML, YAML text tab, CI job | round-trip keeps comments; pytest-qt smoke |
| 7 | M1 GUI | Form generator (quantity with unit, expression, table, enum, list, name pickers, `oneOf` by `type`), UI hints | forms for every installed physics, condition and source |
| 8 | M1 GUI | Live validation (worker, debounce, markers on tree and fields) | an error appears at its field and clears |
| 9 | M1 GUI | Geometry: CAD import, primitives form, 3D preview, picking by click and by name, selector proposal | pick a face of `examples/` CAD and get its boundary |
| 10 | M1 GUI | Engine settings from `engine.json`, engine check, run with progress, log and abort | fake engine process; integration run on the CI engine |
| 11 | M2 results | Results reader and field view (scalar, vector, warp), clip, slice | image comparison on a heat example |
| 12 | M2 results | Line plot, probes, boundary quantities, transient animation, eigenmodes | values equal the manifest's |
| 13 | M2 results | Sweeps: table editor, per-point progress, result table and plots | a two-parameter sweep example |
| 14 | M3 release | Windows `constructor` installer, win-64 lock, SignPath, Windows smoke job; GUI in the Linux and macOS installers | installer built and started in CI |
| 15 | M3 release | Tutorial *First model in the interface*, how-to pages, generated screenshots, accessibility pass | docs build with `-W` |

After the author tries M1 and M2, expect **3 to 5 more PRs** of usability fixes: they cannot
be planned in advance and are the real cost of a GUI.

### Estimate (honest)

- **Size:** about 15 + 4 ≈ **19 PRs**; roughly 8–12 k lines of code and as many of tests
  (*estimate*, from the add-on: 8 PRs, 3.4 k + 3.3 k lines, which already did a run panel,
  engine modes and result reading).
- **Duration with agents:** M0 about 1 week, M1 2–3 weeks, M2 1–2 weeks, M3 1 week of work,
  i.e. **5–7 weeks of calendar** if the author can test each milestone within a few days.
  The writing is not the bottleneck: the author's testing on Windows and the usability
  loop are. SignPath's approval is outside our control (weeks).
- **Recurring cost:** Qt, VTK and PyVista each move several times a year; a PyVista 0.x
  or VTK 9.x change can break the 3D view. Plan a GUI check in the monthly lock refresh
  (ADR 0016) and image tests that catch it.

### Risks

1. **3D on the user's machine:** OpenGL drivers, remote desktop and virtual machines (VTK
   needs OpenGL 3.2); *to test* on a clean Windows 11 laptop early (in PR 9, not M3).
2. **Picking unnamed curved CAD faces:** `plane` and `box` selectors may not isolate a
   curved face; the clean answer is a face-index selector in `geometry.source`, a small
   core addition that would need its own decision.
3. **Form generator coverage:** expressions, tables and the `pde` equation block are where
   generated forms are weakest; the YAML fallback keeps them usable.
4. **Two front ends to keep in step** (FreeCAD add-on and own GUI): mitigated by the shared
   runner and the shared schema; the add-on's translator stays its own.
5. **Installer size** (≈ 400–600 MB installed, *estimate*) on top of the engine distribution.

## Alternatives considered

- **trame (B) as the first front:** strongest for remote use, but the desktop is what v1.1
  needs on Windows, and the build stack and picking paths are less settled. The layering
  of Decision 2 keeps the door open for a trame front over the same `omphys_gui.model`.
- **Electron or Tauri with vtk.js (C1):** the only route with forms off the shelf, at the
  price of a second language and build chain; not for one developer.
- **Jupyter (C2):** a useful extra for script users, not an application.
- **Only FreeCAD (C3):** stays as the v1.0 interface and as an alternative afterwards, not as
  the own GUI.
- **GUI inside the core (`omphys.interfaces.gui`):** would make Qt and VTK dependencies of
  every install, including the engine image and servers.
- **Hand-written forms per physics:** quicker for the first module, a GUI PR for every
  module and every parameter afterwards; refused by the forces above.

## Consequences

- The core gains a complete schema, text validation, a named preview mesh and a progress
  stream; all are useful without the GUI (editors, the add-on, scripts).
- A module gets its interface by declaring its parameters well (units, bounds,
  descriptions), which it already must do for validation; an optional `ui` table refines it.
- One more package to release (`omphys-gui`) and one small one (`omphys-runner`); the add-on
  vendors the runner.
- A Windows installer for the GUI, signed, plus a win-64 lock: one more artefact per
  release (ADR 0030 grows).
- A GUI is never finished: usability work and upgrades of Qt, VTK and PyVista become a
  permanent line in the maintenance budget.

## To measure before accepting

- Installed size and start-up time of the GUI environment on Windows (conda-forge win-64:
  PySide6, VTK, PyVista, Gmsh, the core).
- Picking and rendering on a Windows 11 laptop without a discrete GPU and through Remote
  Desktop.
- Time of `api.validate_text` on the largest example (the target for live validation is
  under 0.5 s).

## Questions for the author

1. **Stack.** Desktop PySide6 + PyVista (A), web trame (B), or Electron/Tauri with vtk.js
   (C1)? *Recommendation:* A; keep the logic free of Qt so a trame front can come later if
   remote use is asked for.
2. **Package.** A separate `omphys-gui` in `gui/` of the monorepo, published to PyPI, or a
   `gui` extra of the core? *Recommendation:* separate package; the engine image and servers
   must not carry Qt and VTK.
3. **Shared runner.** Extract the add-on's runner into `omphys-runner`, with the add-on
   vendoring a checked copy, or let the add-on install it with the Addon Manager?
   *Recommendation:* the vendored, CI-checked copy; the add-on keeps working offline and
   with no pip step inside FreeCAD.
4. **Gmsh in the GUI.** Tessellate and pick with Gmsh in the GUI process (fast, bundles a
   GPL program, inventory as in ADR 0030 §5), or ask the engine through WSL each time
   (about a second per call, no Gmsh on Windows)? *Recommendation:* in the GUI process.
5. **YAML round-trip.** Use `ruamel.yaml` in the GUI so comments and order of hand-edited
   files survive, accepting a second YAML library next to the core's PyYAML?
   *Recommendation:* yes; a GUI that strips comments would push users away from editing
   the file.
6. **Windows installer.** A signed `constructor` `.exe` for the GUI (SignPath), chained from
   `Install-Omphys.ps1`, or the GUI inside the WSL distribution shown through WSLg?
   *Recommendation:* the native `.exe`; WSLg windows do not behave like Windows programs
   (file dialogs see Linux paths, no Start-menu integration of their own).
7. **Start of M0.** Begin the core part (PRs 1–5) now, during v1.0, since the complete schema
   and the progress stream also help editors and the FreeCAD add-on? *Recommendation:* yes,
   after the 0.1.0 release; M1 onwards after v1.0.
8. **Scope of the first release of the GUI.** Release v1.1 after M2 (everything in the MVP),
   or a preview after M1 (build, validate, run; results opened in ParaView)?
   *Recommendation:* a preview after M1 to collect feedback early, marked as such; v1.1
   after M2.
9. **Language.** English with strings ready for translation, Portuguese later?
   *Recommendation:* yes, as the public docs (ticket `DOCS_LANGUAGE`).

## Author's answers

Jânio, 2026-12-09: *"Aceito todas as recomendações, pode seguir"*. Every question below is answered with its recommendation: (1) PySide6 + PyVista; (2) separate package `omphys-gui`; (3) the add-on keeps a CI-checked copy of `omphys-runner`; (4) Gmsh inside the GUI, with the licence inventory updated; (5) `ruamel.yaml`; (6) native signed `.exe` on Windows; (7) M0 starts during v1.0, after the 0.1.0 release; (8) a preview after M1, v1.1 after M2; (9) English first, strings ready for translation.

## Notes from the implementation

- **M0 PR 1 (#179, 2026-12-10):** `geometry.source` is an `anyOf` of the adapters' models,
  not a `oneOf`: `cad: part.stl` matches both the CAD and the STL shape, and the mesher picks
  by suffix (accepted by the main session, 2026-12-10). The plain schema now allows a lone
  name where a list of names is expected, as the validation always did.
- **M0 PR 2 (2026-12-10):** `api.validate_text(text, base_folder)`; measured 0.06-0.12 s on
  the three largest examples (target under 0.5 s). Problems of every kind found by the tests
  carry a key path and a line; YAML syntax errors carry a line and a column but no key path.
- **M0 PR 3 (2026-12-10):** `api.preview(path, output)` and `omphys mesh --preview out.vtu`.
  Every Gmsh adapter now returns a plan (`GmshPlan`: the named Gmsh model, built on demand)
  that the run meshes fully and hands to dolfinx, and the preview meshes up to dimension 2
  and tessellates without dolfinx, so the names come from the same physical groups. An
  interface without a selector is found from the adjacency of the CAD entities (a mesh file:
  from its cells). The VTU file is ASCII VTK XML written without VTK; the names travel as
  field data (`region_names`, `region_tags`, ...), which PyVista reads. Measured 0.1-0.6 s on
  the examples (1.4 s for `pde/boundary_layer`, a 2D model of 37 000 triangles, where the
  preview is the whole 2D mesh). `api.preview` reads a model file; a variant for text (as
  `validate_text`) is left for the GUI if it needs one.
- **M0 PR 4 (2026-12-10):** `omphys run --progress jsonl` and `omphys sweep --progress jsonl`
  (`api.run(..., progress=)`, `api.sweep(..., progress=)`, `api.progress_stream(stream)`).
  As §5 says, the lines go to **standard error**; stdout keeps the human report unchanged,
  and standard error may also carry the human `ERR` lines and messages of Python, PETSc or
  MPI, so a reader keeps only the lines that parse as JSON with a `progress` field. Every
  line is `{"progress": 1, "event": ..., "elapsed_s": ..., <fields>}`, flushed at once;
  under MPI only rank 0 writes. Events (version 1): `start`, `validated`, `mesh_start`,
  `mesh_end`, `step_start` (kind, physics, `t_start`, `t_end`, `time_steps`), `time_step`
  (index of count, `t`, `dt`, `t_end`; adaptive steps have `count: null`), `newton_iteration`
  (iteration from 0, absolute residual), `coupling_iteration`, `step_end` (files written),
  `warning`, `error`, `done` (ok, manifest, or `sweep.json` for a sweep) last; a sweep adds
  `sweep_start`, `point_start` and `point_end`, and the events of each point's run carry
  `point`. Chosen here, as §5 gives no format: the names and fields, the version rule (new
  events and optional fields keep the version) and the published JSON Schema
  (`docs/reference/progress.schema.json`, `omphys schema --progress`), generated from the
  port `omphys.application.ports.progress`. The use cases report through that port; the
  FEniCSx backend gets the reporter at construction and makes it current for the solve
  through a context variable, so the time loops, the segregated loop and Newton's method
  (a SNES monitor, installed only when a reporter is current) send events without the
  reporter in their signatures. Files are reported per step (`step_end`), not at each
  write. With `--jobs` above 1 a sweep reports only `point_end` for the points run in
  other processes. Measured: no event costs anything without the flag (one context
  variable lookup); `radiant_oven/warm_up` gives 973 lines in 17 s.
- **M0 PR 5 (2026-12-11):** the package `omphys-runner` in `runner/` (import
  `omphys_runner`), a workspace member as §5 says, not a module of the core: it must run in
  FreeCAD's Python 3.11 and import nothing of Omphys, so it sits outside the core's hexagonal
  layers, and import-linter forbids it any `omphys*` import, YAML, Pydantic and any Qt binding
  (and forbids the core to import it). Modules: `engine_file` (moved from the add-on),
  `engine` (the add-on's command builder without FreeCAD's preferences, plus `mpirun` and the
  translation of the paths the engine writes back to the caller's: WSL and Docker), `process`
  (the add-on's runner, now with standard error read apart and the stop sent to a process
  group of its own on POSIX, so `mpirun` and its ranks end together), `progress` (one frozen
  dataclass per event of version 1; the fields, their JSON types and which are optional are
  read from the annotations and are the check; a test compares them with the core's
  `EVENTS`, since the runner cannot import the core) and `session` (`run_engine` with
  callbacks, `EngineRun` to iterate, cancel and wait; `RunOutcome`). Chosen here: an unknown
  event of version 1 is kept as `UnknownEvent` (new events keep the version), a line of
  another version or with a bad field becomes `InvalidEvent` with the reason, and anything
  that is not a JSON object with `progress` is an output line. The add-on's copy is
  `omphys_freecad/_runner/`, byte-identical (relative imports only), written by
  `scripts/vendor_runner.py` and checked by a unit test; the add-on's FreeCAD part
  (`config_from_parameters`) stays in its `runner.py`. Not on PyPI yet (`Private :: Do Not
  Upload` until its trusted publisher exists). The result readers of `results.py` stay in the
  add-on for now (the GUI's results come in M2). Measured in WSL: a serial run, a run under
  `mpirun -n 2` (one stream), a sweep, and an `mpirun -n 2` run cancelled after validation
  with no process left.
- **M1 PR 6 (2026-12-11):** the workspace member `gui/` (`omphys-gui`, `Private :: Do Not
  Upload` until the preview is published) with `PySide6-Essentials` rather than the `PySide6`
  meta-package (Widgets, Gui and Core are enough; abi3 wheels cover Python 3.14) and
  `ruamel.yaml`. Chosen here: the YAML text is the document's truth; a form's edit changes
  the round-trip tree and writes the text again with the indentation guessed from the file,
  never folding a line and keeping `[{type: stationary}]` braced; an unchanged file is saved
  byte for byte (line ends included). The one change a rewrite makes, measured on the 25
  examples: a flow list the file folded over two lines (`radiant_oven`'s `boundaries`) is
  written on one. The model tree carries the same key paths as `Problem.location`. The Qt
  tests (marker `qt`) run in a job of their own (Ubuntu with Qt's system libraries, and
  Windows); the unit job runs the document model with pytest-qt turned off, since the plugin
  loads `QtGui` (libEGL) at start. The new job is not yet a required check.
- **M1 PR 7 (2026-12-11):** forms generated from `api.model_schema(modules=True)`, read at a
  key path with the document's values (`SchemaIndex`: `$ref`, the `if`/`then` of a physics'
  `type`, the `oneOf` of a condition's, source's or step's `type`, the `anyOf` of
  `geometry.source` by the keys present). Chosen here: a field is a quantity when it has
  `x-omphys-kind: quantity` *or* `x-omphys-unit` (material properties carry only the unit);
  the unit box offers the field's SI unit and the common units of the same dimension (pint)
  and converts the number when changed, while the model keeps the text the user gave (never
  rewritten in SI); a material's form lists only the properties a physics of the model reads
  (`x-omphys-needed-by`); a new `type` for a list item removes the keys the new variant does
  not know, keeping the rest with their comments; a key added at the end of a block takes
  the blank line that ruamel had kept on the block's last value, so it stays inside the
  block. UI hints are read as `x-omphys-group` and `x-omphys-advanced` on a property (the
  core marks the advanced fields of its own blocks since 27/12/2026; no module publishes either yet). The schema takes
  about 4 s to build (importing the modules), so the GUI reads it in a thread and shows the
  node's YAML until it is ready. Measured: forms for the 47 conditions and sources of the 7
  installed physics, and for every node of the 25 examples.
- **M1 PR 8 (2026-12-11):** live validation in the GUI's process, as §4 says: one worker
  thread (`ThreadPoolExecutor` of one, so two checks never run at once) runs
  `api.validate_text` 300 ms after the last edit (form or YAML tab) with the model's folder
  for its materials; each request carries a generation and only the latest is shown. A YAML
  syntax error shows at once (the check says the same a moment later). Chosen here: a
  finding marks its node of the tree and every node above it with the worst severity (so a
  folded section still shows it), with the sign, the word in the tooltip and accessible
  text, and a colour only as a third cue; at the form, the finding goes to the field whose
  path is the longest start of its location, and findings of the node itself go to a
  banner on top. Measured: the first check of a session takes about 1.3 s (imports), later
  ones 0.1-0.25 s on the bio example.
- **M1 PR 10 (2026-12-11), before PR 9:** runs from the GUI through `omphys-runner`
  (`EngineRun` in a thread, items handed to the GUI thread by a signal). PR 10 does not
  depend on PR 9 (the 3D view needs VTK and a test on a clean Windows laptop, §*Risks*), so
  it went first to close "build, validate, run". Chosen here: a run needs a model without
  errors (if edits are not checked yet, a check runs then) and a saved file; `sweep` is
  used when the model has a `sweep:` block; the engine settings (engine file or by hand,
  MPI processes) are kept with `QSettings` as JSON; the engine check is `omphys --version`
  (the version skew of §4 is reported, not blocking); the progress bar shares 0-1 equally
  among a study's steps, a transient step by its time, a sweep by the points done (a sweep
  point's own `done` does not end the bar). Tested with a fake engine process that replays
  the recorded `ramped_wall` events (run to the end, abort while it hangs, refusal with
  errors, save before the run) and with the real `omphys --version`. Not yet: a run against
  the FEM engine in the integration job (that job's environment has no Qt), adding `vtk` to
  `output.formats` for the results (§7, M2).
- **M1 PR 9 (2026-12-13):** geometry and the 3D view. *Geometry → Import geometry file*
  (CAD, STL, Gmsh mesh; path relative to the model; a CAD file replacing another keeps the
  names' mapping) and *Primitive* (the seven Gmsh primitives, only those that fit the space);
  the 3D view in `omphys_gui.view3d` (`pyvistaqt.QtInteractor`, made at the first preview, so
  the GUI starts without OpenGL), coloured by region, boundary or interface, with a list of
  every name and of the unnamed outer faces beside it. Chosen here: the preview runs
  `api.preview` (and `api.cad_entities` for a CAD or STL source) in a **separate Python
  process** (`omphys_gui.model.preview_job`, JSON back), not in a thread of the GUI as §6
  says: Gmsh installs a signal handler when it starts, which Python allows only in the main
  thread (measured: `ValueError` from a worker thread), and a process also keeps Gmsh's
  global state and crashes out of the GUI; it costs about 1-2 s per preview (measured
  1.9 s on `layered_plate`, 2.4 s for an unsaved model, written to a hidden file beside it
  so relative paths resolve). The preview is rebuilt 0.8 s after `geometry`, `mesh` or
  `parameters` change, or with F6. A click (press and release within 4 px; a drag rotates)
  picks a cell with `vtkCellPicker`; the list's double-click or Enter picks without the mouse.
  A pick goes into the form's field of names (`x-omphys-picks`; the focused field first, else
  boundaries, interfaces, regions for a face and regions for a region cell), toggling it. An
  unnamed outer face proposes, for a CAD or STL source, a `plane` (`line` in 2D) through a
  flat face, else a `box` around it (OpenCASCADE's 1e-7 m padding removed, 6 significant
  digits, `mm` below 1 m), kept only if the mesher's rule (bounding box inside the selector
  widened by 1e-6 of the diagonal plus 1 um, outer faces only) takes exactly that face
  against the inventory; for a box, rectangle or interval, its side. The user names it
  (`face_<n>`), and `geometry.boundaries` and the selector are written in flow style. Tested:
  the example `layered_plate` (a face picked gives `heated`; an unnamed side gets a box that,
  previewed again, names exactly that face; the interface is refused), the selector rule on
  its inventory, the list, and a real click in a VTK window where OpenGL is available (a
  probe in a subprocess skips it elsewhere). **Not yet:** a preview of a model that does not
  validate (the core's `api.preview` validates the whole model; a geometry-only preview would
  be a core addition); rectangle picking; proposing interfaces; picking on a clean Windows 11
  laptop without a GPU (§*Risks* 1).
- **Addendum (2026-12-13, Jânio's decision, ticket `OWN_GUI`): a geometry-only preview.**
  The 3D view must work while a model is being written, before it validates. The core gets
  `api.preview(..., geometry_only=True)` and `omphys mesh --preview out.vtu --geometry-only`:
  only the blocks `schema_version`, `name` (optional, `geometry` when missing or not an
  identifier), `description`, `parameters`, `geometry` and `mesh` are resolved and checked
  (schema `GeometryOnlyDoc`, the same conversion of `geometry` and `mesh` as a run, the same
  locations and lines in the problems); `materials`, `physics`, `studies` and every other
  block are not read, so they may be missing or wrong. The geometry adapters still take a
  `SimulationModel`: `SimulationModel.geometry_only(name, geometry, mesh)` builds one with
  no materials, physics or studies, skipping the constructor's checks (which need a physics
  and a study); it is not a model to solve, and only the preview use case makes one. Its
  periodic `constraints` are not applied (they name physics; the preview's coarse
  tessellation does not need matching meshes). A problem raised by the geometry adapter
  (Gmsh: a selector that takes nothing, a bad side name) keeps, as in a full preview, its
  message without a location. The GUI's preview process runs the full preview first and,
  when the model does not validate, the geometry-only one (`"geometry_only": true` in its
  JSON); the view then says *geometry only (the model does not validate yet)*, and *No
  preview (the geometry must validate)* when the geometry itself is wrong. Measured: a 2D
  rectangle with a physics and no material or study is previewed with its region and
  boundary; a box primitive in a model with only `geometry` shows in the 3D view. Not done:
  locating the adapter's problems (a later change, for every preview).
- **M2 PR 11 (2026-12-23):** the results reader and field view, in a *Results* tab beside the
  geometry view: opened by itself when a run ends, or from *Run → Open results*. The index of a
  run (`omphys_gui.model.results`, standard library only) comes from `manifest.json` and the
  headers of the `.pvd` and `.pvtu` files; `omphys_gui.view3d.results` (PyVista, no Qt) loads one
  frame, cuts, deforms and draws it. **Format:** the VTK collections of §7. XDMF cannot be read
  here: the `vtk` 9.7 wheel of PyPI has `vtkIOXdmf2` and no Xdmf3 module, and the Xdmf2 reader
  crashes on dolfinx's files; so the "later addition" of §7 needs another build of VTK, or a
  reader of the HDF5 file. Chosen here: `vtk` is added to `output.formats` **in the
  model itself**, visibly (log, YAML tab, saved), and not in a hidden copy, so the manifest's
  file name and fingerprint are those of the user's model; a menu switch turns it off, and
  `formats: []` and sweeps are left alone. The manifest does not say which study step an entry of
  `fields` belongs to: the n-th entry of a field is matched to its n-th collection, and no range
  is shown when the counts differ. A field is deformed by the displacement of its own step,
  sampled at its points when they differ (a field that jumps). The section goes through the
  original geometry, before the deformation; the colours span the whole frame. Frames are read
  in a worker thread, the last 8 kept: the engine writes VTK as text, and 426 000 tetrahedra took
  15 s to read (on a loaded machine) while the main thread never stopped for more than 0.2 s. **Tests:** four small
  results of real runs (`gui/tests/data`, made by `make_results.py`), whose values are checked
  against their manifests, and an image of `heated_plate` compared with a reference after
  averaging blocks of 8 x 8 pixels (drivers and fonts differ), with a clipped and a mirrored plate
  that must fail. For PR 12 and 13: `RunResults.manifest` keeps the probe, boundary and mode
  tables, and `load_frame` works without a plotter. **Not yet:** a colour range fixed over all the
  instants (with the animation), other units than SI on the colour bar.
- **M2 PR 12 (2026-12-23):** plots, probes, quantities and animation, as pages beside the
  picture (*Line plot*, *Probes*, *Quantities*) and a row of playing controls. None of the
  pages needs OpenGL. **Sources, kept apart:** the probes come from the `*_probes.csv` files,
  the solver's own values at any degree; the tables from `manifest.json`; the line plot is
  sampled from the VTK files, linear between vertex values, and says so under the plot.
  **The numbers** are in `omphys_gui.model.plots` (standard library only): what is drawn,
  listed and exported is one object. **Plots:** matplotlib, which PyVista requires and installs (PSF-based licence,
  permissive, ADR 0050); without it the panel shows the table. **Animation:** the next step is
  asked for only when the last one is on the screen. The range over all the instants is found
  by reading them once (the manifest has the last instant's), and the frames read stay in
  memory up to 512 MB (instead of the last 8). A mode swings by moving the points of the mesh
  drawn. **Tests:** probe files and tables equal the manifests' values exactly; a line plot of a
  degree 1 field equals the solver's line probe to 1e-9 K at every instant. **Not yet:** a probe
  at a point chosen after the run, region quantities over time, a video file.
- **M2 PR 13 (2026-12-23):** sweeps (ADR 0031). **Editor:** `sweep.parameters` has a table
  instead of the generated form (`qt.sweep_form`, over `omphys_gui.model.sweep_edit`): it edits
  the document entry by entry, and moves or removes whole lines of a block, so comments stay.
  **Run:** the *Sweep* tab follows `sweep_start`, `point_start` and `point_end`; with several
  points at a time (`--jobs`) the engine reports only their ends. **Results:** `sweep.json` is
  read, not `sweep.csv` (it also has the messages); a test holds the table equal to the CSV, cell
  by cell. A failed point keeps its row and leaves a gap in the plot, and the results show although
  the engine's exit code is not 0. **Decision:** a sweep run from the GUI does not add `vtk` to
  the model; a point without it says how to turn the fields on. matplotlib, until now installed
  by PyVista, is a declared dependency. **Not yet:** choosing `--jobs`, uncertainty studies.
- **Manifest (2026-12-23), after PR 11:** the entries of `fields` in `manifest.json` now have
  `study`, `step` and `files`, as those of `modes` already had `study`, `step` and `file`. The
  results index uses them; matching by order (PR 11) stays only for the manifests of Omphys 1.0.1
  and earlier. `files` is a list, as a field on a contact interface has one XDMF file for each
  side. The report's table of field ranges leaves the new keys out.
- **Leftovers of M1 and M2 (2026-12-23):** **Problems** of the preview join those of the live
  validation, with their line; the same message is listed once. **Sweeps:** `--jobs` from the
  engine settings; automatic is a quarter of the logical processors, the limit half of them;
  never with MPI, which the engine refuses. **Interfaces:** the preview process builds the
  geometry a second time with an interface declared for each pair of regions without one; the
  pairs that get faces are those that touch, for any source and with the solver's own rule. It
  doubles the preview's time for models with several regions. **Rectangle:** only faces wholly
  inside and visible (VTK's hardware selector) are added. **Screens:** lists no longer ask for
  their longest entry, long labels wrap above their field, and the window opens inside the
  screen. **Engine test:** `gui/tests/qt/test_engine.py` runs a model and a sweep in the real
  engine and compares with the analytical wall. **Not yet:** uncertainty studies.
- **Sensitivity studies and undo (2026-12-23):** **Study file (ADR 0058):** edited beside the
  model with the same round trip. The public API has no check of a study without running it, so
  the GUI checks its shape with a copy of the engine's rules (a test compares both on the same
  files) and its values by validating the model with the ends of each distribution as a sweep.
  The runner's `progress_arguments` knows only `run` and `sweep`; the GUI builds the arguments of
  `omphys uq`. **Undo:** every change of the model goes through the YAML tab's text as one edit,
  so its undo serves the whole window. **Several faces:** a CAD or STL boundary has one selector,
  so a common name needs a plane or box that takes exactly those faces.
- **One check of a study (2026-12-23):** `omphys.interfaces.uq` checks a study without running
  it (`check_study`, `check_study_text`), the same check `omphys uq` makes first. The GUI calls it
  in its worker with the texts being edited, and has no copy of the rules any more. The runner's
  `progress_arguments` knows `uq`; an engine without that command still shows its own message.
- **Video, the add-on's progress and MPI through WSL (2026-12-26):** **Video:** an animation is
  drawn in a process of its own (`view3d.video_job`), with the scene of the window, into a hidden
  folder beside the target, and moved into place when complete: the window goes on, and a cancel
  or a crash leaves no file. GIF and PNG are written by Pillow (MIT-CMU licence, permissive), which
  matplotlib requires and installs; a GIF has one colour table for all its pictures, or a value
  would change colour from one to the next. MP4 is written by `ffmpeg` where the user has it:
  its usual builds are GPL, so it is only run as a separate program, neither installed nor shipped
  (ADR 0050, rule 3); packages that bring a binary of it were left out for that reason.
  **Add-on:** its *Solve* uses `--progress jsonl`; `RunProgress` moved from the GUI to the runner
  (`omphys_runner.tracker`), so both show the same phase and fraction. An engine that refuses the
  option (exit code 2, no event) is run without it. **MPI through `wsl.exe`:** measured on Windows
  11 with WSL2: ending `wsl.exe` ends `mpirun`, MPICH's proxy and the ranks, also ranks that write
  nothing, and leaves another run alone; no change was needed, and a test repeats it
  (`OMPHYS_TEST_WSL`).
- **Adding, renaming and removing nodes (2026-12-26):** (`model.nodes`, no Qt.) **What is
  offered** comes from the schema; what the schema does not say (whether a type fits the space, or
  a step solves a physics) is asked of `api.validate_text` on a small sample model, once each, so
  the interface repeats no rule. A type is left out only when the check finds in this space
  something that it does not find in every space; in doubt it is offered, and the check of the
  model has the last word. The types of a physics configured by the model (ADR 0026) are read
  from the checked sample. An alternative, `x-omphys-spaces` in the schema, would need each
  module to declare its spaces apart from the rule that refuses them. **Empty values** are left
  out, not invented; `boundaries: []` is written so that the keys keep their usual order.
  **Removing** leaves the references, which the check marks, as the builder of ADR 0066 does.
  **Colour bar:** its height follows its letters, not the window, and the geometry is fitted and
  centred in what is left.
- **M3 PR 15, accessibility, and the other nodes (2026-12-26):** **Accessibility (§8)** is checked by
  tests that walk the widgets, so that a new control is checked too: names, labels, Tab forwards and
  backwards, contrast (4.5 to 1), letters of the system. They found tables and the YAML editor that kept the Tab key,
  forms that came last in its order, labels that led to no field, marks too dark for a dark theme,
  and curves and bars told apart by colour alone. No screen reader was tried. **Other nodes:** couplings,
  constraints, probes, variables and events are offered by the same means (schema, then
  `api.validate_text` on a sample). The check tells which physics can have each role of a coupling
  and which key an entry without a type must have (a point or a line).

## References

- Qt for Python, licences: <https://doc.qt.io/qtforpython-6/licenses.html>
- Qt 6, accessibility: <https://doc.qt.io/qt-6/accessible.html>
- pytest-qt, troubleshooting (CI without a display):
  <https://pytest-qt.readthedocs.io/en/latest/troubleshooting.html>
- PyVista, trame backend and picking: <https://docs.pyvista.org/user-guide/jupyter/trame.html>
- trame, desktop deployment: <https://kitware.github.io/trame/guide/deployment/desktop.html>
- JSON Forms: <https://jsonforms.io/>, licence <https://github.com/eclipsesource/jsonforms>
- conda constructor: <https://github.com/conda/constructor/blob/main/CONSTRUCT.md>
- ElmerGUI manual (definition files): <https://mirrors.nic.funet.fi/index/elmer/doc/ElmerGUIManual.pdf>
- PyPI JSON API (versions, licences and wheel sizes, read on 2026-12-09):
  `https://pypi.org/pypi/<package>/json`

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.

## Note (2026-12-26): the Windows installer (PR 14)

`Omphys-GUI-<version>-Windows-x86_64.exe`, made by `installer/constructor/build.sh` like the other
installers. The Linux and macOS ones already carry the GUI (ADR 0030). Chosen here:

- **Packages:** §8 says conda-forge for all of them. Only Python comes from there
  (`gui-windows-lock.yml`, win-64, 20 packages); Qt, VTK, Gmsh, NumPy and the rest are the wheels
  pinned in `uv.lock`. They are the versions that the GUI's tests run with on Windows, and what
  `pip install omphys-gui` installs, so there is one set to keep and not two. They are installed
  offline, as in the other installers.
- **For one user:** no administrator rights, a folder per version in `%LOCALAPPDATA%\Programs`, a
  Start menu entry and an uninstaller. The `PATH`, other Pythons and `engine.json` are not touched:
  only the engine's installer writes that file. `Install-Omphys.ps1` does not chain this one.
- **Licences:** the inventory and the source offer of ADR 0030 §5, for Gmsh (GPL) and now also for Qt
  (LGPL). The PySide6 wheels carry only Qt's commercial licence text, so all the installers now bring the
  texts of the LGPL and the GPL 3.
- **CI:** `installer-windows.yml` installs it silently in a folder with a space and accents, checks
  the packages with nothing else on the `PATH`, validates an example, meshes one with Gmsh, opens the
  window with no display and from the Start menu, uninstalls it and lists what is left; and installs it as a user
  who is not an administrator. In a release it is a job that holds nothing else back.
- **Measured** on GitHub's runner: 362 MB, built in 79 s, installed in 39 s, 1.1 GB on disk (the
  estimate above was 400 to 600 MB); the longest path inside has 136 characters.
- **Not yet:** the signature (SignPath, ADR 0030, answer 6), so SmartScreen warns; an icon of its own. The runner
  has no OpenGL, so the 3D view of the installed GUI was not tried there.

## Note (2026-12-27): titles and areas

The interface showed the names of the model file (`solid_mechanics_plane_stress`). What a person
reads is now a title:

- **Made from the name** unless the module declares one: `_` is a space, the first letter a capital,
  a component gets its axis apart ("Velocity, x"), a word with a digit or without vowels is an
  abbreviation (BDF2) and one letter a symbol. The rule is in `omphys.domain.shared.titles`; the GUI
  has the same one for modules of an older core, and a test keeps them equal.
- **Declared** where that does not read well: `title` on whatever a module declares with a name, and
  `choice_titles` on a `PhysicsOption`. One line of up to 40 characters. The core gives titles to its
  own fields only in such cases.
- **In the schema:** `x-omphys-title` on a key or a type, `x-omphys-titles` beside a list of values or
  of types. JSON Schema's `title` was not used: Pydantic fills it by itself, and the conditions keep
  their name in it.
- **`area`** of a physics (`heat`, `solid`...), in `x-omphys-areas` beside the types, for the search of
  what to add (Ctrl+K) and icons by field of science. It is an open list: nothing is checked against it.
- **`synonyms`** of a physics, a boundary condition, a source and a coupling (`voltage` for a potential),
  in `x-omphys-synonyms`: a few words for that search. The GUI has no list of its own.
- **`symbol`** of a boundary condition (`fixed`, `force`...), in `x-omphys-symbol` (added 2026-12-31): what the
  geometry view draws where the condition is. An open name, like `area`: the GUI has the drawings, and one that
  it does not know falls back to that of the condition's kind.

None of it changes what a model file may have. The names stay in the file, the commands, the results
and the tooltips ("In the file: heat_transfer"); names the user gives are never changed.

## Note (2027-01-01): where the names are

The text under the results says where the highest and the lowest value are. The files of a field
have no names, so it could say "on the hot wall" only for the sides of an interval, a rectangle or a
box, from the model that the manifest keeps (ticket `RESULT_REGION_NAMES`).

With VTK among the formats, the engine now writes one file more per run, `<model>_names.npz`
(numpy), with the nodes of each named boundary and interface and, with two regions or more, of each
region. The new entry `names` of `manifest.json` has the file and the number of each name. Nothing
that was there changes: a run without the entry opens as before, and an older window ignores it.

- **Not a number per cell in the `.vtu` files:** the cells say nothing of the boundaries, each
  instant of each field would repeat it, and other readers would find a second array beside the field.
- **Not in the manifest:** the nodes of a fine 3D mesh are megabytes of text. The names alone do
  not say where they are.
- **The nodes go by their coordinates, not by their numbers:** each field has its own order, and a
  parallel run one piece per process. A process sends the nodes that it has to the first one, which
  writes them once.
- **The window does not guess.** A name is given only when it holds all the places with that value. A
  place where boundaries meet is told by its coordinates, with all their names. One where two
  regions meet, out of any named boundary, has its coordinates only. So do the new places that a cut
  makes, which are no nodes of the mesh.
