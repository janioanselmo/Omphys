# Use the Omphys GUI (preview)

`omphys-gui` (import `omphys_gui`) is the desktop interface of Omphys planned in
[ADR 0036](../adr/0036-own-graphical-interface.md): PySide6 (Qt) and, from the geometry
preview on, PyVista. It is being built in the milestones of that ADR and is a **preview**:
this page grows with each step of milestone M1 (build, validate and run a model).

What it does now (M1, steps 1 to 3):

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
- keeps a **Log** of what it did.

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
