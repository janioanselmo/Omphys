# omphys-gui

The desktop interface of Omphys (ADR 0036): build, validate and run a model. PySide6 (Qt)
for the windows, PyVista for the 3D view, Gmsh for the geometry preview. Omphys is used
only through `omphys.interfaces.api`; runs go to the engine as a separate process through
`omphys-runner`.

A **preview** being built in the milestones of ADR 0036 (M1: build, validate, run). Not on
PyPI yet (marked `Private :: Do Not Upload`); from the repository:

```console
$ uv sync
$ uv run omphys-gui examples/bio/muscle_slab/model.yaml
```

- `omphys_gui.model`: the document (round-trip YAML with `ruamel.yaml`), the model tree,
  the forms, validation, runs, and the geometry (preview data, picks, selector proposals). No Qt, PyVista or VTK (an
  import-linter contract), so it is tested in the normal unit job.
- `omphys_gui.qt`: the main window and its panels (PySide6). Tested with pytest-qt under
  `QT_QPA_PLATFORM=offscreen` (marker `qt`, CI job *GUI*).
- `omphys_gui.view3d`: the 3D view (PyVista, pyvistaqt): the geometry preview, picking by
  click and from the list of names. The preview itself runs `api.preview` in a separate
  process (`omphys_gui.model.preview_job`): Gmsh starts only in a main thread.

Guide: <https://janioanselmo.github.io/Omphys/how-to/use-the-gui.html>.
