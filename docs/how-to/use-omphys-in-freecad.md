# Use Omphys from FreeCAD (FEM workbench)

```{note}
In development (ADR 0021). The translator, the solver object and the runner
exist; FreeCAD does not yet write the mesh file (the next step) nor load the
results (Omphys's VTK output comes first). This page grows with them.
```

The add-on in `integrations/freecad_workbench/` makes Omphys a solver of the
FreeCAD **FEM workbench**, next to CalculiX and Elmer. It needs **FreeCAD 26.3
or later**. FreeCAD only describes the problem; Omphys runs as a separate
program, natively, in WSL2 or in Docker.

## 1. Install the engine

- **Linux, macOS:** a conda environment with Omphys (`omphys --version` works
  in a terminal).
- **Windows (default): WSL2.** Follow [Use Omphys on Windows](use-on-windows.md)
  up to `bash scripts/setup-wsl.sh`. The add-on calls
  `wsl.exe --cd <folder> -- bash -lc '~/.local/bin/micromamba run -r ~/micromamba -n omphys omphys ...'`.
- **Docker (alternative):** build the image
  (`docker build -f docker/Dockerfile -t omphys .`); the add-on mounts the
  solver's working folder at `/work`.

## 2. Install the add-on

Until it is listed in the Addon Manager, copy or link
`integrations/freecad_workbench/` into FreeCAD's `Mod` folder (for example
`%APPDATA%\FreeCAD\Mod\OmphysFem` on Windows, `~/.local/share/FreeCAD/Mod/OmphysFem`
on Linux) and restart FreeCAD. *Solver Omphys* appears in the FEM workbench's
Solve toolbar and menu.

## 3. Choose how Omphys runs

The add-on reads FreeCAD parameters under
`BaseApp/Preferences/Mod/Omphys` (Tools → Edit parameters); empty values keep
the defaults:

| Parameter | Default | Meaning |
| --- | --- | --- |
| `Mode` | `wsl` on Windows, `native` elsewhere | `native`, `wsl` or `docker` |
| `Executable` | `omphys` | the Omphys command |
| `WslDistribution` | empty (WSL's default) | e.g. `Ubuntu-26.04` |
| `Micromamba` | `~/.local/bin/micromamba` | micromamba inside WSL |
| `MicromambaRoot` | `~/micromamba` | its root prefix |
| `Environment` | `omphys` | the conda environment |
| `DockerImage` | `omphys` | the Docker image |

## 4. Build and run the analysis

1. Make a solid in Part or PartDesign, create an analysis, a **Gmsh mesh**
   object and a **solid material** with thermal conductivity (and density and
   specific heat for transient analyses or a heat source in W/kg).
2. Add thermal constraints: temperature, heat flux (flux, convection,
   radiation), initial temperature, body heat source. The mapping and what is
   not supported are listed in the add-on's
   [README](https://github.com/janioanselmo/Omphys/tree/main/integrations/freecad_workbench).
3. Add **Solver Omphys** and set its properties: `AnalysisType` (Stationary or
   Transient), `EndTime`, `TimeStep`, `TimeScheme`, `OutputEvery`,
   `ElementDegree` (1 to 3).
4. Double-click the solver and run it. **Check** lists what Omphys cannot
   represent (warnings) and what blocks the run (errors). **Prepare** writes
   `model.yaml` in the working folder and runs `omphys validate`. **Solve**
   runs `omphys run model.yaml -o results` and shows its output.

Until the add-on writes the mesh, Prepare stops and lists the Gmsh physical
groups `mesh.msh` must contain (one per material and per constraint, named
after the FreeCAD object). Results are in `results/` (XDMF and
`manifest.json`); open them in ParaView.
