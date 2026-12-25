# omphys-chemistry

Coupling module (`ModuleKind.COUPLING`, ADR 0064): the reactions of a published mechanism, a
[Cantera](https://cantera.org) file, as sources of an Omphys model.

For now it is a command. It reads the mechanism once, outside any run, and writes a fragment to
review and paste into the model file: the production rate of each species and, if asked, the heat
of reaction, as ordinary expressions with units. Running the model does not need Cantera, nor this
module.

```bash
pip install "omphys-chemistry[cantera]"      # not on PyPI yet: install it from the repository
python -m omphys_chemistry mechanism.yaml --species E --species P=c_product --heat -o fragment.yaml
```

`--species NAME=FIELD` names the field of a concentration (`c_` and the name in lower case by
default); `--temperature "350 K"` replaces the field `temperature` by a constant; `--phase` picks a
phase of the file. The fragment says where it came from: the reactions, the file's SHA-256 and
Cantera's version. It leaves to you the diffusivities, boundary conditions and initial values.

Step by step: [Use a reaction mechanism](../../docs/how-to/use-a-reaction-mechanism.md). Equations,
verification and cost: [Reaction kinetics](../../docs/theory/reaction-kinetics.md). A whole model:
[`examples/multiphysics/exothermic_slab`](../../examples/multiphysics/exothermic_slab/README.md).

## What it accepts

- Irreversible and reversible reactions that follow the law of mass action, with a modified
  Arrhenius rate `A T^b exp(-E/RT)`; a named collision partner or a catalyst is a species like
  the others. Every stoichiometric coefficient that sets a rate is at least 1.
- Thermodynamic data as NASA polynomials of 7 coefficients or a constant heat capacity; only
  reversible reactions and the heat need them.
- Phases of the model `ideal-gas`, the one whose rates are written with concentrations. A mechanism
  for a liquid or a solid can be written as such a phase; the equilibrium constants are then those
  of ideal gases at the standard pressure, which matters if the number of moles changes.

Anything else (falloff, pressure-dependent rates, a third body `M`, explicit orders, surfaces) is
refused, with the name of the reaction. A reaction with a species outside the list is refused too,
or left out with `--drop-others`; the fragment lists those left out.

## Limits

The species are diluted: one diffusivity each, and the density and heat capacity are the
material's. This is not a model of combustion. Below 100 K a temperature field counts as 100 K. A
mechanism says nothing about where it holds: one for gases at 1500 K used in water at 300 K runs
without a warning.

## Layout (ADR 0008)

| Item | Where |
| --- | --- |
| Manifest | `src/omphys_chemistry/manifest.py` |
| Mechanism, and its rates in closed form (domain) | `src/omphys_chemistry/domain/` |
| Cantera reader and model fragment | `src/omphys_chemistry/infrastructure/` |
| Command | `src/omphys_chemistry/interfaces/cli.py` |
| Tests | `tests/`; the rates against Cantera, point by point, are in `test_cantera_reader.py` |
| Simulations (need the FEM engine) | `tests/integration/` |
| Cost by number of species | `benchmarks/cost_by_species.py` |
