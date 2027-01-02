# Use Omphys from FreeCAD (FEM workbench)

```{note}
In development (ADR 0021). The whole run works (translation, Gmsh mesh,
`omphys run`, results back in FreeCAD) for heat transfer, solid mechanics,
electric currents and their couplings, and was run end to end in FreeCAD 1.1.4,
without and with its GUI (automated smoke tests, and the author's hand test of
the heat, solid and Joule cases on 10/12/2026); the test in FreeCAD 26.3 with
its GUI by hand is still to be done.
```

The add-on in `integrations/freecad_workbench/` makes Omphys a solver of the
FreeCAD **FEM workbench**, next to CalculiX and Elmer. It needs **FreeCAD 26.3
or later**. FreeCAD only describes the problem; Omphys runs as a separate
program, natively, in WSL2 or in Docker.

## 1. Install the engine

- **Linux, macOS:** a conda environment with Omphys (`omphys --version` works
  in a terminal).
- **Windows (default): WSL2.** Run `Install-Omphys.ps1` from the release
  ([Use Omphys on Windows](use-on-windows.md), "Install (one step)"): it installs
  the `Omphys` WSL distribution (ADR 0030) and writes the engine file (section 3),
  so the add-on finds it without settings. Developers who set up WSL with
  `bash scripts/setup-wsl.sh` instead use the micromamba mode: the add-on calls
  `wsl.exe --cd <folder> -- bash -lc '~/.local/bin/micromamba run -r ~/micromamba -n omphys omphys ...'`.
- **Docker (alternative):** the image `ghcr.io/janioanselmo/omphys:<version>`
  (from 0.1.0 on; set it as the add-on's `Docker image`), or build it
  (`docker build -f docker/Dockerfile -t omphys .`); the add-on mounts the
  solver's working folder at `/work`. The image's own user is `omphys`
  (uid 1000); on Linux and macOS the add-on runs the container as you
  (`docker run --user <your uid>:<your gid>`), so it can write to the working
  folder and the results belong to you, whatever your uid. The entrypoint
  copes with a uid the image does not know (its home and caches go to
  `/tmp/omphys-home`). On Windows nothing is passed: Docker Desktop maps the
  folder's permissions itself. The `DockerUser` parameter changes this
  (section 3). The `FreeCAD` CI workflow runs this mode on Linux with the
  published image; Docker Desktop (Windows, macOS) has not been tested.

## 2. Install the add-on

Until it is listed in the Addon Manager, copy or link
`integrations/freecad_workbench/`, from the branch `stable` of the repository (the last
final version), into FreeCAD's `Mod` folder (for example
`%APPDATA%\FreeCAD\Mod\OmphysFem` on Windows, `~/.local/share/FreeCAD/Mod/OmphysFem`
on Linux) and restart FreeCAD. *Solver Omphys* appears in the FEM workbench's
Solve toolbar and menu.

## 3. Choose how Omphys runs

The add-on finds the engine in this order (ADR 0030, §3):

1. **FreeCAD parameters** under `BaseApp/Preferences/Mod/Omphys` (Tools →
   Edit parameters). When `Mode` is set, only the parameters count (empty ones
   keep the defaults below).
2. **The engine file**, when `Mode` is empty: written by the installers (and
   by `omphys engine-file write`), see below. Any other parameter you set still
   replaces the file's value (e.g. `Timeout`).
3. **The defaults** below: the developer setup of `scripts/setup-wsl.sh` on
   Windows, `omphys` and `gmsh` on the `PATH` elsewhere.

| Parameter | Default | Meaning |
| --- | --- | --- |
| `Mode` | `wsl` on Windows, `native` elsewhere | `native`, `wsl` or `docker` |
| `Executable` | `omphys` | the Omphys command |
| `WslDistribution` | empty (WSL's default) | e.g. `Ubuntu-26.04` |
| `Micromamba` | `~/.local/bin/micromamba` | micromamba inside WSL; `none` runs `omphys` directly in the distribution |
| `MicromambaRoot` | `~/micromamba` | its root prefix |
| `Environment` | `omphys` | the conda environment |
| `DockerImage` | `omphys` | the Docker image |
| `DockerUser` | empty (your `uid:gid` on Linux and macOS, none on Windows) | `docker run --user`: `none` keeps the image's user (`omphys`, uid 1000); any other value (`1000:1000`) is passed as is |
| `Gmsh` | `gmsh` | Gmsh, in the same environment as Omphys (it meshes) |
| `Timeout` | `0` | seconds after which a run is stopped; `0` waits for ever |

In WSL the add-on runs, with micromamba (the developer setup),
`wsl.exe -d <distribution> --cd <folder> -- bash -lc '<micromamba> run -r <root> -n omphys omphys …'`
and, without it (the Omphys WSL distribution, or `Micromamba` = `none`),
`wsl.exe -d <distribution> --cd <folder> -- env PYTHONUNBUFFERED=1 omphys …`.

### The engine file

| System | Place (`omphys engine-file path` prints it) |
| --- | --- |
| Windows | `%APPDATA%\Omphys\engine.json` |
| Linux | `~/.config/omphys/engine.json` (`$XDG_CONFIG_HOME/omphys` if set) |
| macOS | `~/Library/Application Support/Omphys/engine.json` |

Schema version 1:

```json
{
  "schema_version": 1,
  "mode": "wsl",
  "version": "1.5.0",
  "omphys": "omphys",
  "gmsh": "gmsh",
  "wsl_distribution": "Omphys-1.5.0"
}
```

- `mode`: `native`, `wsl` or `docker`; `version`: the Omphys version installed.
- `omphys`, `gmsh`: in `native` mode **absolute paths** (FreeCAD started from
  a shortcut or Finder does not see the shell's `PATH`); in `wsl` mode paths or
  names inside the distribution; in `docker` mode commands inside the image.
- `wsl_distribution` (only and always in `wsl` mode; the Windows installer puts the
  version in the name, and up to 1.4.0 it was `Omphys`), `docker_image` (only and
  always in `docker` mode).
- Any other key, or another `schema_version`, is an error: *Check* and
  *Check Omphys engine* say which file and what is wrong.

Write it by hand with the engine's own `omphys` (installers do the same):

```bash
# Linux, macOS: the absolute paths of this omphys and of the gmsh next to it
omphys engine-file write --mode native
# in WSL, for FreeCAD on Windows (the Windows file seen from WSL)
omphys engine-file write --mode wsl --wsl-distribution Ubuntu-26.04 \
  -o /mnt/c/Users/<you>/AppData/Roaming/Omphys/engine.json
# Docker
omphys engine-file write --mode docker --docker-image ghcr.io/janioanselmo/omphys:latest
```

### Check the engine

**Solve → Check Omphys engine** (FEM workbench) runs `omphys --version` and
`omphys modules` the way a solve would, writes the commands and their output
to the Report view, and warns when the add-on's version and the engine's
differ in major or minor version (the add-on writes the model file the engine
reads, so the two must move together) or when the engine file names another
version than the engine reports.

## 4. Build and run the analysis

1. Make a solid in Part or PartDesign, create an analysis, a **Gmsh mesh**
   object and a **solid material** with the properties of the physics you
   solve (below).
2. Add the constraints. The add-on takes the physics from them: thermal
   constraints give heat transfer, mechanical ones solid mechanics, electric
   ones electric currents, and two physics that meet are coupled. The full
   mapping and what is not supported are listed in the add-on's
   [README](https://github.com/janioanselmo/Omphys/tree/main/integrations/freecad_workbench).
3. Add **Solver Omphys** and set its properties: `AnalysisType` (Stationary,
   Transient, or Eigenfrequency for the solid), `EndTime`, `TimeStep`,
   `TimeScheme`, `OutputEvery`, `ElementDegree` (1 to 3; 1 or 2 with a solid),
   `EigenmodesCount`; `Physics` (`auto`, or one of `heat`, `solid`,
   `electric` to solve that one only), `Coupling` (`auto` or `none`) and
   `CouplingStrategy` (`segregated` or `monolithic`). The defaults give what
   the constraints describe.

### Heat transfer

- Material: thermal conductivity; density and specific heat for a transient
  analysis or a heat source in W/kg.
- Constraints: temperature, heat flux (flux, convection, radiation), initial
  temperature, body heat source. A positive heat flux **enters** the body.
- Results: the temperature (`SolverOmphys_main_heat`) and, in the summary, the
  heat flow through each boundary, **positive when heat leaves the body**.

### Solid mechanics

- Material: Young's modulus and Poisson's ratio; density with a self weight or
  an Eigenfrequency analysis.
- Constraints: fixed, displacement (the components that are not *free*),
  force (the total force on its faces, spread by area along its direction),
  pressure (positive **pushes** on the face; *Reversed* pulls), self weight.
  Forces on edges or vertices, contact, springs, ties and plane rotations are
  not supported (Check reports them).
- Large deformations: the solver's `MaterialModel` picks `saint_venant_kirchhoff` or
  `neo_hookean` instead of `linear_elastic`, with the same Young's modulus and
  Poisson's ratio.
- Nearly incompressible materials (Poisson's ratio up to 0.5): set the solver's
  `Formulation` to `mixed` and `ElementDegree` to 2, with `linear_elastic` or, for
  rubber, `incompressible_neo_hookean`, which needs both.
- Large loads: a Stationary analysis applies the whole load in one step, which may not
  converge (a rubber bar stretched by 5 % does, by 10 % does not, on a 10 mm mesh).
  Apply it little by little: `AnalysisType` Transient, `EndTime` 1 s, `TimeStep`
  0.1 s, and on the displacement, force or pressure `EnableAmplitude` with the
  `AmplitudeValues` `0, 0` and `1, 1` (time in s, factor). The same bar then reaches 30 %
  (`freecad_smoke.py incompressible`, against the closed form). The time only orders
  the loads: the solid is solved without inertia.
- `StressField` `discontinuous` writes the stresses cell by cell, which keeps the
  jump between two materials; `continuous` (the default) smooths it.
- The three are written to `model.yaml` only when they are not the default, so older
  documents give the same model.
- Use `ElementDegree` 2 for bending: linear elements lock in shear. A new solver object starts with 2;
  one of a saved document keeps the degree that it has.
- Results: the displacement (`SolverOmphys_main_solid`, a vector in m: add a
  *Warp by vector* filter for the deformed shape) and the von Mises stress
  (`SolverOmphys_main_solid_von_mises_stress`, Pa); the summary lists the
  reaction force through each boundary (the force the surroundings exert on
  the body) and, for Eigenfrequency, the natural frequencies.

### Electric currents

- Material: electrical conductivity (`ElectricalConductivity` in FreeCAD's
  cards). Omphys solves DC currents in conductors, not electrostatics.
- Constraints: electrostatic potential (Dirichlet, in V; at least one), current
  density in *Normal* mode (positive into the body).
- Results: the electric potential (`SolverOmphys_main_electric`), the current
  density J = −σ∇V (`SolverOmphys_main_electric_current_density`, a vector in
  A/m², constant per cell with `ElementDegree` 1: colour by its magnitude or
  add a *Glyph* filter for arrows) and, in the summary, the current through
  each boundary, **positive when it leaves the body**. The *Custom* mode of
  the current density constraint (a vector) is FreeCAD's source current of its
  magnetodynamic solvers and is ignored (Check warns).

### Couplings

- **Thermal stress**: thermal and mechanical constraints together couple by
  thermal expansion. The material needs a thermal expansion coefficient, and
  the analysis an **initial temperature**: the temperature at which the body
  is free of stress (as for CalculiX).
- **Joule heating**: thermal and electric constraints together: the current
  heats the body. Give the temperature (or convection) on other faces than the
  electric potentials: a face should carry one constraint only.
- `Coupling: none` solves the physics one after the other, uncoupled;
  `CouplingStrategy: monolithic` solves a coupled group with Newton at once
  instead of a fixed point.
- In a transient analysis the solid and the electric currents follow the
  temperature at each instant (quasi-static).

### Example: thermal stress of a bar held at both ends

A check you can do by hand, with a closed form (the same case as
`freecad_smoke.py thermal_stress` and the analytic test
`test_thermal_stress_of_a_bar_held_at_both_ends`):

1. *Part* → Cube, 100 × 20 × 20 mm (Face1 at x = 0, Face2 at x = 100 mm,
   Face3/Face4 at y = 0/20 mm, Face5/Face6 at z = 0/20 mm).
2. Analysis; *Material for solid*: steel with Young's modulus 200000 MPa,
   Poisson's ratio 0.3, thermal conductivity 50 W/m/K and thermal expansion
   coefficient 0.000012 m/m/K.
3. Four *Constraint displacement*, each with one component not free and 0 mm:
   x on Face1, x on Face2, y on Face3, z on Face5 (the bar may grow sideways
   but not in length).
4. *Constraint temperature* 400 K on Face4 and Face6, and *Constraint initial
   temperature* 300 K (the stress-free temperature).
5. Gmsh mesh, *Solver Omphys* (Stationary), *Write*/*Run*.

Expected (ΔT = 100 K): temperature 400 K everywhere; σ_xx = −E α ΔT =
**−240 MPa**, so the von Mises stress (`SolverOmphys_main_solid_von_mises_stress`)
is **240 MPa** everywhere; no displacement along x; u_y = (1 + ν) α ΔT y, up to
**0.0312 mm** at y = 20 mm (and the same in z); in `SolverOmphys_Output`, the
`reaction_force_x` is **+96 kN** on the Face1 support and **−96 kN** on the
Face2 one (the walls push the bar inwards, |σ_xx| × 400 mm²). Removing the
Face2 support gives free expansion: no stress, 0.012 mm of growth per 100 mm.

### Physics FreeCAD's solvers do not have (ADR 0039)

Two analysis objects bring Omphys's own modules into FEM, from the FEM
*Solve* menu (after *Check Omphys engine*):

- **Omphys physics: bioheat** and **Omphys physics: PDE** add an *Omphys
  physics* object; the solids selected when you run the command (or its
  `References` later) limit it to those materials, none means all. Its
  properties come from what the module declares (`physics_catalog.json`,
  generated from the Omphys schema), each with its unit in the tooltip.
- **Omphys boundary condition** adds a condition of a PDE on the selected faces.

Values are text: a number and its unit (`1050 kg/m^3`, `37 degC`), a list
for a vector (`[1 m/s, 0 m/s, 0 m/s]`), or an **expression** with the units in
brackets (`1e5[W/m^3]*(1 - x/0.1[m])`, `-50[W/(m*K)]*diff(u, x)`). An empty
property is not written. FEM's own *Equation* objects (Elmer's heat, elasticity,
electrostatic... equations under a solver) are **not used** by Omphys: the
physics come from the constraints and from these objects.

#### Biotransfer (Pennes bioheat)

Needs an engine with the `bio` module: **Omphys 1.0.0 or later** (`omphys-bio`
joins the engine with the next release). *Check* asks the engine
(`omphys modules`) and stops with a clear message if it lacks it.

1. Build a heat transfer analysis as above (material with thermal
   conductivity, thermal constraints: skin temperature, convection to the air,
   a heat source...).
2. Add **Omphys physics: bioheat**. The heat transfer of the analysis becomes
   Pennes bioheat, ρc ∂T/∂t − ∇·(k∇T) = ω_b ρ_b c_b (T_a − T) + Q_met + Q: every
   thermal constraint applies to it, and Joule heating or thermal expansion
   couple to it.
3. Set its properties:
   - *Parameters* (required): `BloodDensity`, `BloodHeatCapacity`,
     `ArterialTemperature` (e.g. 1050 kg/m^3, 3617 J/(kg*K), 37 degC);
   - *Tissue (every material)*: `BloodPerfusionRate` (1/s, required),
     `MetabolicHeat` (W/m^3), and for damage `DamageFrequencyFactor` (1/s) and
     `DamageActivationEnergy` (J/mol). A material whose card has the key
     (`blood_perfusion_rate` or `BloodPerfusionRate`) keeps its own value, so
     tissues can differ;
   - *Options*: `ThermalDamage` `arrhenius` accumulates the damage Ω in a
     transient analysis (field `thermal_damage`), `DamageField` `nodal` or
     `cellwise`;
   - *Sources*: `SpecificAbsorptionRate` (W/kg, times each tissue's density,
     so the material needs a density).
4. Run. Results: the temperature (`SolverOmphys_main_bioheat`), the damage
   (`SolverOmphys_main_bioheat_thermal_damage`) and, in `SolverOmphys_Output`
   under *Region quantities*, the **lesion volume** (where Ω ≥ 1) per material
   and in total at the last instant.

Checked against closed forms through the add-on (`test_analytic_cases.py`,
`freecad_smoke.py bioheat`): a 100 mm bar held at 34 °C at one end matches
θ = θ₀ cosh(m(L − x))/cosh(mL) to 2e-5 K (P2), and a bar held at 52 °C has the
whole bar as lesion after 600 s (Ω = 2.4).

#### PDE (coefficient and general form)

1. Add **Omphys physics: PDE** (no FEM material is needed for a PDE alone).
   Its label names the physics (and its result pipeline,
   `SolverOmphys_main_<label>`).
2. *Equation*: `Form` (`coefficient`, `general` or `weak`), `Field` (the unknown's
   name, `u`), `Unit` ([u], e.g. `K`) and `SourceUnit` ([f], the unit of every
   term, e.g. `W/m^3`).
3. *Coefficients* (empty: zero), each with its unit rule in the tooltip:
   - coefficient form,
     e_a ∂²u/∂t² + d_a ∂u/∂t + ∇·(−c∇u − αu + γ) + β·∇u + a u = f:
     `Mass`, `Damping`, `Diffusion` (c: a number, a diagonal list or a matrix),
     `ConservativeConvection` (α), `ConservativeSource` (γ), `Convection` (β),
     `Absorption` (a), `Source` (f);
   - general form, e_a ∂²u/∂t² + d_a ∂u/∂t + ∂S/∂t + ∇·Γ = F: `Flux` (Γ, a
     list of expressions of x, t, u and `diff(u, x)`...), `Source` (F),
     `Storage` (S), `Mass`, `Damping`.

   - weak form: `Weak`, the domain terms that sum to zero, as expressions of
     the field and `test(u)` (a list sums them:
     `[-50[W/(m*K)]*inner(grad(u), grad(test(u))), 1e5[W/m^3]*test(u)]`), with
     `Mass`, `Damping`, `Storage`; boundary terms of the weak form go in
     `ExtraYaml` (`weak_contribution` conditions).

   A coefficient of another form is ignored with a warning.
   `InitialValue` starts a transient.
4. Add **Omphys boundary condition** on faces: `Kind` `dirichlet` (u =
   `Value`) or `flux` (−n·Γ = `Value` − `Absorption` u, `Value` an **inward**
   flux in [f]·m); a face without a condition has zero flux. With several PDEs,
   set its `Physics` to the one it belongs to.

Checked through the add-on: −c u″ = f on the 100 mm bar with u = 0 at x = 0 and
an inward flux of 1000 W/m² at x = L gives u = −f x²/(2c) + (g + fL) x/c, 0 to
12 K, to 1e-6 K in both forms (P2; `freecad_smoke.py pde`).

### Anything else: `ExtraYaml`

The solver's `ExtraYaml` (a list of lines; the property editor opens it as a
text box) is YAML laid over the model the add-on writes: a mapping merges key
by key, any other value replaces, `null` removes. For example a probe and a
physics option no object offers:

```yaml
probes:
  deep: {point: [100 mm, 10 mm, 10 mm]}
physics:
  bioheat:
    discretization: {degree: 3}
```

Use the names the add-on writes (`model.yaml` in the working folder shows
them: regions and boundaries are the FEM objects' names, the physics labels
`heat`, `bioheat`, a PDE's label...). *Check* names the keys `ExtraYaml` set;
*Prepare* runs `omphys validate` on the merged model, so a mistake stops
there with its line. Without PyYAML in FreeCAD, write it as JSON.

### Run it

1. Double-click the solver and press *Write*, then *Run* in its task panel
   (or select the solver and use FEM's *Run solver* command). **Check** names the physics and
   couplings it found, and lists what Omphys cannot represent (warnings) and
   what blocks the run (errors). **Prepare** writes
   `model.yaml`, exports the shape (`shape.brep`) and a Gmsh script
   (`mesh.geo`, with the sizes and algorithms of your Gmsh mesh object and one
   physical group per material and constraint), meshes it with the engine's
   Gmsh into `mesh.msh` and runs `omphys validate`. **Solve** runs
   `omphys run model.yaml -o results --progress jsonl` and shows its output line
   by line, with a line for each phase and each tenth of a transient step
   (`[ 40%, 12 s] main: t = 240 of 600 s`); *Abort* stops it, MPI processes
   included. FreeCAD's status bar shows the phase, a bar and the time while it
   solves from the task panel (*Run solver* keeps FreeCAD busy until the end,
   so nothing moves meanwhile). An engine too old to report its progress is run
   without it, and the log says so.
2. **Results** adds to the analysis a result pipeline per field
   (`SolverOmphys_main_heat`, `SolverOmphys_main_solid`... one frame per
   output instant of a transient, or per mode; a transient opens at its last
   instant, and `Frame` chooses another) and a text document
   `SolverOmphys_Output` with the run summary: field ranges, heat flows,
   reactions and currents through each boundary (with their signs), natural
   frequencies, probes, warnings. Clip, cut, plot along a line and the
   other FEM filters work on the pipeline as for CalculiX or Elmer. The
   objects appear once the run has ended: the Results step reads the files
   while the solver runs and makes the objects in FreeCAD's GUI thread
   (*Run solver* keeps that thread busy until the end; making them earlier
   froze FreeCAD, fixed on 10/12/2026).

The working folder keeps everything: `model.yaml` (run it again by hand with
`omphys run model.yaml`), `mesh.geo`, `mesh.msh`, and `results/` (XDMF for
ParaView, VTK in metres, `manifest.json`, and `results/freecad/`, the VTK copy
in millimetres that FreeCAD shows).

Your Gmsh mesh object itself is not used to solve: the add-on meshes the shape
again with the same settings (ADR 0021, answer 4). Mesh regions, boundary
layers and quadrilateral/hexahedral recombination are not carried over yet
(Check warns).
