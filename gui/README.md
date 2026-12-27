# omphys-gui (preview)

The desktop interface of [Omphys](https://github.com/janioanselmo/Omphys), an open source
multiphysics simulator: build, validate and run a model, and look at its fields and plots. PySide6 (Qt) for the windows,
PyVista for the 3D view, matplotlib for the plots, Gmsh for the geometry preview.

**This is a preview** (ADR 0036, milestone M1 and most of M2). It is meant to be
tried and to collect problems before the first full release of the GUI (after milestone M2).
What it does and what it does not do yet:

| Works now | Not yet (milestone M2 and later) |
| --- | --- |
| open and save `model.yaml`, keeping its comments and order; undo | a probe at a point typed after the run |
| forms generated from the installed modules, with units | a signature on the Windows installer (`.exe`) |
| live validation, problems on the tree, the form and a panel | what a co-simulation reads and writes, and the details of its `exchange`, edited without YAML |
| materials, physics, conditions, sources, studies, steps, couplings, probes, variables, events and parameters added without YAML | |
| geometry: CAD import (STEP, IGES, BREP, STL, `.msh`), FreeCAD documents (`.FCStd`) with their labels, named faces and Spreadsheet cells in lists, primitives, shapes rotated, mirrored, moved, repeated and combined by union, difference and intersection, 3D view, picking by click, rectangle or name, naming faces and interfaces | |
| runs in the engine (native, WSL or Docker), progress, abort | |
| results: fields by step or mode, clip, slice, deformed shape, arrows, colour bar with the unit | |
| plots over a line and of the probes, tables of flows, reactions and modes, CSV export, animation of the steps and of the modes, saved as GIF, PNG pictures or MP4 (with `ffmpeg` installed apart) | |
| parametric sweeps: a table editor, the state of each point, results table and plot, each point's own results | |
| sensitivity studies (`omphys uq`): the study as a form, its samples, bars and table of the indices | |

## Install

The GUI needs Python 3.12 or later. It does not contain the FEM engine (FEniCSx): runs go to
an engine installed apart, natively on Linux, in WSL on Windows, or in Docker
([Use Omphys on Windows](https://janioanselmo.github.io/Omphys/how-to/use-on-windows.html)).

```console
$ pip install omphys-gui omphys-heat omphys-bio   # the GUI and the modules whose forms you want
$ omphys-gui model.yaml
```

or with [uv](https://docs.astral.sh/uv/), without touching another environment:

```console
$ uv tool install omphys-gui --with omphys-heat --with omphys-bio
$ omphys-gui
```

Then *Run → Engine settings...* says where the engine is (the file the installer wrote,
`%APPDATA%\Omphys\engine.json` on Windows, or by hand) and *Check engine* tests it.

`python -m omphys_gui --check-graphics` says whether this machine's OpenGL can draw the 3D
view (it needs OpenGL 3.2); without it the view stays off and the list of names still picks.

## Report a problem

Open a bug report at <https://github.com/janioanselmo/Omphys/issues/new/choose> with a title
starting `[GUI]`: the GUI's version (`python -m omphys_gui --version`), the system, the
first lines of the *Log* panel (they name the OpenGL found) and, if you can, the model file.

## For developers

From the repository: `uv sync`, then `uv run omphys-gui examples/bio/muscle_slab/model.yaml`.

- `omphys_gui.model`: the document (round-trip YAML with `ruamel.yaml`), the model tree,
  the forms, validation, runs, the geometry (preview data, picks, selector proposals), the
  index of a run's results, the numbers behind its plots and tables, and the OpenGL check. No Qt, PyVista or VTK (an import-linter contract), so it is tested in
  the normal unit job.
- `omphys_gui.qt`: the main window and its panels (PySide6). Tested with pytest-qt under
  `QT_QPA_PLATFORM=offscreen` (marker `qt`, CI job *GUI*).
  `gui/tests/qt/test_engine.py` (marker `integration`) runs the real engine: it needs dolfinx
  and `omphys` in the environment of the tests, and is skipped elsewhere.
- `omphys_gui.view3d`: the 3D views (PyVista, pyvistaqt): the results (`results`, no Qt, and
  `results_widget`, with the plots and tables of `results_pages`), the geometry preview, picking by click and from the list of names. The preview itself runs `api.preview` in a separate
  process (`omphys_gui.model.preview_job`): Gmsh starts only in a main thread; the OpenGL
  check runs `omphys_gui.view3d.glprobe` in another, since a too old OpenGL may end the
  process that tries it. An animation is saved by a third (`omphys_gui.view3d.video_job`,
  started by `omphys_gui.model.video`), so the window goes on and a cancel leaves no file.

Guide: <https://janioanselmo.github.io/Omphys/how-to/use-the-gui.html>.
