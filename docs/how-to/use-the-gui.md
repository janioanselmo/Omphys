# Use the Omphys GUI (preview)

`omphys-gui` (import `omphys_gui`) is the desktop interface of Omphys planned in
[ADR 0036](../adr/0036-own-graphical-interface.md): PySide6 (Qt) and, from the geometry
preview on, PyVista. It is being built in the milestones of that ADR and is a **preview**:
this page grows with each step of milestone M1 (build, validate and run a model).

What it does now (M1, step 1):

- opens and saves a model file (`model.yaml`), keeping its comments, the order of its keys
  and its indentation; a model nobody edited is saved byte for byte;
- shows the model as a tree: the sections of the file, each material, physics, coupling,
  study and probe, each boundary condition, source and study step;
- shows the selected node's settings (as YAML for now; generated forms come next);
- edits the whole model as text in the **YAML** tab; the tree follows 0.3 s after the last
  keystroke, and a YAML syntax error appears in the **Problems** panel with its line
  (double-click it to go there);
- keeps a **Log** of what it did.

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

When a form changes the model (from the next step on), the file is written again by
`ruamel.yaml`: comments, key order and indentation stay, but a flow list that the file had
folded over two lines (`boundaries: [a, b,` / `c]`) is written on one line. The YAML means
the same.
