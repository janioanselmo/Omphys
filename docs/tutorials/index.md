# Tutorials

Step-by-step lessons for people who have never used Omphys. Each one runs an
example of the repository's `examples/` folder end to end and compares the
result with a hand calculation or a closed form. The numbers shown are those
recorded in the examples' `README.md` files and the theory pages; your run
should reproduce them to the digits shown.

## A path through Omphys

Start with the first two, then follow the family you need. Within a family,
take the lessons in order; across families, any order works, except that the
multiphysics lesson builds on the heat and electric ones.

| Step | Family | Tutorial | What you learn |
| --- | --- | --- | --- |
| 1 | all | [Getting started](getting-started.md) | Install the engine and the modules, check them, solve the smallest model. |
| 2 | all | [Modules overview](modules-overview.md) | What each module solves, and where its theory is. |
| 3 | heat | [Your first heat conduction simulation](first-heat-simulation.md) | The model file line by line; validate, run, read the manifest, ParaView; steady and transient. |
| 4 | heat | [Radiation between surfaces](radiation-between-surfaces.md) | A cavity without a mesh, view factors, the radiation balance. |
| 5 | electric | [Electric currents in a copper busbar](electric-busbar.md) | Potential, ground, the boundary `current`, Ohm's law. |
| 6 | solid | [A steel cantilever](solid-cantilever.md) | Supports, tractions, P2 elements, reaction forces, von Mises stress. |
| 7 | solid | [Vibrations of steel parts](solid-vibrations.md) | Natural frequencies and mode shapes; a dynamic step, waves and the energy balance. |
| 8 | species | [A reactive channel](species-reactive-channel.md) | Advection, dispersion, reaction, SUPG, molar flows. |
| 9 | multiphysics | [Joule heating of a copper wire](joule-heating-wire.md) | Two coupled physics, the solve plan, the fixed-point loop, energy balance. |
| 10 | user PDE | [Your own equation: a boundary layer](your-own-equation.md) | Write an equation in the model file, compare with its closed form, check it with `omphys verify`. |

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
radiation-between-surfaces
electric-busbar
solid-cantilever
solid-vibrations
species-reactive-channel
joule-heating-wire
your-own-equation
```

Planned:

- *From a CAD file to a simulation*: importing a STEP file and naming regions
  and boundaries (meanwhile, the example `examples/thermal/layered_plate` and
  [Mesh an STL geometry](../how-to/mesh-an-stl-file.md)).
