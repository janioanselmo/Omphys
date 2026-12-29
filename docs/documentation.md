# Omphys documentation

Open, modular multiphysics simulation for STEM.

Omphys lets you describe a multiphysics problem in a YAML file and solve it with
FEniCSx, without writing weak forms. A physics-agnostic core grows through
modules, and every module ships its own verification.

## What Omphys adds

Omphys is equation-based, verified and reproducible multiphysics simulation, in the open.
You choose the physics in a model description, type equations of your own and couple them,
rather than pick from a fixed set of solvers.

- **Your own PDE in the model file**, in coefficient, general or weak form,
  unit-checked and translated to UFL ([`pde` reference](reference/pde.md),
  [theory](theory/pde.md), [ADR 0026](adr/0026-generic-pde.md)).
- **Bioheat transfer**: Pennes' equation with Arrhenius thermal damage, lesion volume and
  SAR ([theory](theory/bioheat.md)).
- **Species transport with reactions**: several species, nonlinear kinetics with an
  Arrhenius factor ([theory](theory/species-transport.md)).
- **Built-in verification**: MMS convergence rates and analytical cases for every
  physics, run in CI ([theory pages](theory/index.md)); `omphys verify` for an equation you
  wrote ([how-to](how-to/verify-your-own-equation.md)). Cross-checks against an
  independent reference solution are run internally; the repository publishes only
  relative differences, in
  [`benchmarks/validation`](https://github.com/janioanselmo/Omphys/tree/main/benchmarks/validation)
  ([how-to](how-to/compare-with-another-code.md)). How accurate each module is, and where not to use
  it: [Accuracy and limits](reference/accuracy.md).
- **Reproducible runs**: every run writes a manifest with the inputs' SHA-256, versions,
  mesh, element degrees, parameters in SI units and field summaries
  ([command line](reference/cli.md)).
- **Explicit units**, with dimensions checked by `omphys validate` before anything is
  solved and errors located by file, line, field and column
  ([model file](reference/model-file.md)).
- **No GUI required**: command line, Python API, [parameter sweeps](how-to/run-a-parameter-sweep.md),
  MPI, higher-order elements and adaptive time stepping; FreeCAD is optional.
- **New physics as packages** found through entry points ([create a module](how-to/create-a-module.md)).

Heat transfer, solid mechanics, electric fields and thermo-mechanical couplings also exist
in FreeCAD's FEM workbench through Elmer and CalculiX. For those problems Omphys's
contribution is the verification, the run manifest and the use outside a GUI.

The documentation follows the [Diátaxis](https://diataxis.fr/) structure:

```{toctree}
:maxdepth: 2
:caption: Learn

tutorials/index
```

```{toctree}
:maxdepth: 2
:caption: Do

how-to/index
```

```{toctree}
:maxdepth: 2
:caption: Look up

reference/index
```

```{toctree}
:maxdepth: 2
:caption: Understand

explanation/index
theory/index
adr/index
```

```{toctree}
:maxdepth: 1
:caption: Project

code-signing-policy
```
