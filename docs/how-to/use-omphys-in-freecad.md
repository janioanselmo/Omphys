# Use Omphys from FreeCAD (FEM workbench)

```{note}
In development (ADR 0021). The whole run works (translation, Gmsh mesh,
`omphys run`, results back in FreeCAD) and was run end to end in FreeCAD 1.1.4
without its GUI; the test in FreeCAD 26.3 with its GUI is still to be done.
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
- **Docker (alternative):** the image `ghcr.io/janioanselmo/omphys:<version>`
  (from 0.1.0 on; set it as the add-on's `Docker image`), or build it
  (`docker build -f docker/Dockerfile -t omphys .`); the add-on mounts the
  solver's working folder at `/work`. The image runs as the user `omphys`
  (uid 1000): on Linux, the working folder must be writable by that uid.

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
| `Gmsh` | `gmsh` | Gmsh, in the same environment as Omphys (it meshes) |
| `Timeout` | `0` | seconds after which a run is stopped; `0` waits for ever |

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
   `model.yaml`, exports the shape (`shape.brep`) and a Gmsh script
   (`mesh.geo`, with the sizes and algorithms of your Gmsh mesh object and one
   physical group per material and constraint), meshes it with the engine's
   Gmsh into `mesh.msh` and runs `omphys validate`. **Solve** runs
   `omphys run model.yaml -o results` and shows its output line by line;
   *Abort* stops it.
5. **Results** adds to the analysis a result pipeline per field
   (`SolverOmphys_main_heat`, the temperature, one frame per output instant of
   a transient) and a text document `SolverOmphys_Output` with the run summary:
   temperature range, heat flow through each boundary (**positive when heat
   leaves the body**), probes, warnings. Clip, cut, plot along a line and the
   other FEM filters work on the pipeline as for CalculiX or Elmer.

The working folder keeps everything: `model.yaml` (run it again by hand with
`omphys run model.yaml`), `mesh.geo`, `mesh.msh`, and `results/` (XDMF for
ParaView, VTK in metres, `manifest.json`, and `results/freecad/`, the VTK copy
in millimetres that FreeCAD shows).

Your Gmsh mesh object itself is not used to solve: the add-on meshes the shape
again with the same settings (ADR 0021, answer 4). Mesh regions, boundary
layers and quadrilateral/hexahedral recombination are not carried over yet
(Check warns).
