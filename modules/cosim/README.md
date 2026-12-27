# omphys-cosim (preview)

Coupling module of [Omphys](https://github.com/janioanselmo/Omphys)
(`ModuleKind.COUPLING`, ADR 0053): solves a transient step of a model
together with another program, which exchanges data with it through the
[preCICE](https://precice.org) coupling library. The other program may be a second
Omphys, or any solver that has a preCICE adapter.

**This is a preview:** what is below is verified, but options and defaults may still change between
minor versions.

```bash
pip install omphys-cosim
```

preCICE and its Python bindings are not dependencies of this package (they are
LGPL-3.0-or-later and come from conda-forge). Install them next to the FEM stack:

```bash
micromamba install -n omphys -c conda-forge "precice=3.4" "pyprecice=3.4"
```

`omphys validate` works without them; `omphys run` says what to install. The engine image and the
installers of the same version hold this module, without preCICE.

```yaml
co_simulation:
  type: precice
  participant: Solid                   # its name in the preCICE configuration
  configuration: precice-config.xml    # relative to this file
  study: cooling
  interfaces:
    wall:                              # a boundary of the geometry
      mesh: Solid-Mesh
      physics: heat
      read:
        Fluid-Temperature: {name: T_fluid, unit: K}
      write:
        Heat-Flux: {flux: heat_flow, density: true}
```

The conditions read `T_fluid` like any other field, for example
`{type: temperature, boundaries: [wall], temperature: {expression: T_fluid}}`.

Written: the solved field (`field: temperature`) or a boundary flow, outward positive, per
unit of area (`density: true`, for a consistent mapping) or per node (`nodal: true`, for a
conservative one). Vectors (displacement, traction, force) are exchanged with `vector: true`.
Only one physics is solved in the co-simulated step; a solid may have inertia.

How to use it, step by step:
[Co-simulate with another program](https://janioanselmo.github.io/Omphys/how-to/co-simulate-with-precice.html). Examples:
[`two_slabs`](https://github.com/janioanselmo/Omphys/tree/main/examples/cosim/two_slabs) and [`stirred_tank`](https://github.com/janioanselmo/Omphys/tree/main/examples/cosim/stirred_tank),
the latter with a small Python program on the other side.

## Layout (ADR 0008)

| Item | Where |
| --- | --- |
| Manifest | `src/omphys_cosim/manifest.py` |
| Settings and checks (domain) | `src/omphys_cosim/domain/` |
| Reader of the preCICE configuration | `src/omphys_cosim/infrastructure/configuration.py` |
| Participant and boundary flow (FEniCSx) | `src/omphys_cosim/infrastructure/fenicsx/` |
| Tests | `tests/` (unit), `tests/integration/` (two programs coupled through preCICE) |
| Entry points | `pyproject.toml`: `omphys.modules`, `omphys.cosimulation`, `omphys.fenicsx.cosimulation` |
