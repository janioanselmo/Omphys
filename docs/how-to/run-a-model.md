# Run a model

`omphys run` validates a model file, builds and meshes its geometry, solves its
studies and writes the fields and a record of the run. It needs the FEM engine
(FEniCSx, Gmsh, MPI): use the conda environment (`environment.yml`), the Docker
image or, on Windows, WSL2 ([Use Omphys on Windows](use-on-windows.md)).
Without the engine, `omphys run` stops with a message saying what is missing.

## 1. Check the model first

```bash
omphys validate examples/thermal/steel_wall/model.yaml
```

This runs anywhere (also natively on Windows) and reports every problem with
file, line and field. `omphys run` repeats the same checks before meshing.

## 2. Run it

```bash
omphys run examples/thermal/steel_wall/model.yaml
```

```text
ok  examples/thermal/steel_wall/model.yaml: 2624 cells, 705 vertices
    heat.temperature: 427.924 to 473.15 K
    results in examples/thermal/steel_wall/results/steel_wall
```

Options:

| Option | Meaning |
| --- | --- |
| `-o DIR`, `--output DIR` | Results folder. Default: `results/<model name>` next to the model file. |
| `-m DIR`, `--materials DIR` | Material library folder, searched first; repeat for more. |

In parallel, start it with MPI; only the first process prints:

```bash
mpirun -n 4 omphys run examples/thermal/steel_wall/model.yaml
```

## 3. Look at the results

The results folder holds, for every study and physics, `<study>_<physics>.xdmf`
with its data in `<study>_<physics>.h5`, and `manifest.json`. Open the
`.xdmf` file in ParaView (choose the *Xdmf3 Reader S* if asked). From Windows,
files written under `/mnt/<drive>/...` in WSL are in the same folder on the
drive.

`manifest.json` records how the run was made (RNF-02): Omphys, Python, dolfinx
and PETSc versions, platform, number of processes, the SHA-256 of the model
content (independent of comments and key order), mesh size, unknowns, timings,
the range of each field and the files written.

## From Python

```python
from omphys.interfaces.api import run

report = run("examples/thermal/steel_wall/model.yaml", output_dir="out")
if report.ok:
    for field in report.result.fields:
        print(field.name, field.minimum, field.maximum, field.unit)
else:
    for problem in report.problems:
        print(problem)
```

## What runs today

Stationary, linear studies of one physics at a time, on a single Gmsh
primitive (see `geometry.source` in the [model file reference](../reference/model-file.md)),
with constant material properties. Transient studies, radiation (nonlinear),
CAD geometry and coupling come next.
