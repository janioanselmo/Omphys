# Tutorials

Step-by-step lessons for people who have never used Omphys. Each one runs an
example of the repository's `examples/` folder end to end and compares the
result with a hand calculation or a closed form. The numbers shown are those
recorded in the examples' `README.md` files and the theory pages; your run
should reproduce them to the digits shown.

## A path through Omphys

Start with the first two, then follow the family you need. Within a family,
take the lessons in order; across families, any order works, except that the
multiphysics lessons build on the heat, electric and solid ones.

| Step | Family | Tutorial | What you learn |
| --- | --- | --- | --- |
| 1 | all | [Getting started](getting-started.md) | Install the engine and the modules, check them, solve the smallest model. |
| 2 | all | [Modules overview](modules-overview.md) | What each module solves, and where its theory is. |
| 3 | heat | [Your first heat conduction simulation](first-heat-simulation.md) | The model file line by line; validate, run, read the manifest, ParaView; steady and transient. |
| 4 | heat | [First model in the interface](first-model-in-the-gui.md) | The same wall in the desktop interface: shapes, names by clicking, forms, problems, the run and its results. |
| 5 | heat | [Radiation between surfaces](radiation-between-surfaces.md) | A cavity without a mesh, view factors, the radiation balance. |
| 6 | heat | [A parametric sweep: a cooling fin](parametric-sweep.md) | Parameters with `$`, the `sweep` block, `omphys sweep`, `sweep.csv` against the fin formula. |
| 7 | electric | [Electric currents in a copper busbar](electric-busbar.md) | Potential, ground, the boundary `current`, Ohm's law. |
| 8 | solid | [A steel cantilever](solid-cantilever.md) | Supports, tractions, P2 elements, reaction forces, von Mises stress. |
| 9 | solid | [Vibrations of steel parts](solid-vibrations.md) | Natural frequencies and mode shapes; a dynamic step, waves and the energy balance. |
| 10 | species | [A reactive channel](species-reactive-channel.md) | Advection, dispersion, reaction, SUPG, molar flows. |
| 11 | species | [Several species: consecutive reactions](several-species.md) | Two species with their own `field` names, A → B → products, the solve order. |
| 12 | multiphysics | [Joule heating of a copper wire](joule-heating-wire.md) | Two coupled physics, the solve plan, the fixed-point loop, energy balance. |
| 13 | multiphysics | [Thermal stress in a heated bar](thermal-stress.md) | Heat and solid coupled by `thermal_expansion`; σ = −EαΔT between two walls, free expansion αΔTL. |
| 14 | user PDE | [Your own equation: a boundary layer](your-own-equation.md) | Write an equation in the model file, compare with its closed form, check it with `omphys verify`. |
| 15 | bio | [Radiofrequency ablation of liver](rf-ablation.md) | A needle electrode from a STEP file, σ(T) as a table, Joule heating into Pennes bioheat, Arrhenius damage and the lesion volume. |
| 16 | waves | [A window in a waveguide](waveguide-window.md) | Ports, the mesh from the wavelength, S11 and S21 over a band against the transmission line. |

After the tutorials, the [how-to guides](../how-to/index.md) solve specific
tasks (probes, CAD and STL geometry, thermal stress, coupling strategies,
FreeCAD, Windows), the [reference](../reference/index.md) lists every key of
the model file, and the [glossary](../explanation/glossary.md) defines the
terms the pages use.

```{toctree}
:maxdepth: 1
:hidden:

getting-started
modules-overview
first-heat-simulation
first-model-in-the-gui
radiation-between-surfaces
parametric-sweep
electric-busbar
solid-cantilever
solid-vibrations
species-reactive-channel
several-species
joule-heating-wire
thermal-stress
your-own-equation
rf-ablation
waveguide-window
```

Planned:

- *From a CAD file to a simulation*: importing a STEP file and naming regions
  and boundaries (meanwhile, the example `examples/thermal/layered_plate` and
  [Mesh an STL geometry](../how-to/mesh-an-stl-file.md)).
