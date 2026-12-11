# omphys-gui

The desktop interface of Omphys (ADR 0036): build, validate and run a model. PySide6 (Qt)
for the windows and, from the geometry preview on, PyVista for the 3D view. Omphys is used
only through `omphys.interfaces.api`; runs go to the engine as a separate process through
`omphys-runner`.

A **preview** being built in the milestones of ADR 0036 (M1: build, validate, run). Not on
PyPI yet (marked `Private :: Do Not Upload`); from the repository:

```console
$ uv sync
$ uv run omphys-gui examples/bio/muscle_slab/model.yaml
```

- `omphys_gui.model`: the document (round-trip YAML with `ruamel.yaml`), the model tree,
  and later the forms, validation and run controllers. No Qt, PyVista or VTK (an
  import-linter contract), so it is tested in the normal unit job.
- `omphys_gui.qt`: the main window and its panels (PySide6). Tested with pytest-qt under
  `QT_QPA_PLATFORM=offscreen` (marker `qt`, CI job *GUI*).

Guide: <https://janioanselmo.github.io/Omphys/how-to/use-the-gui.html>.
