# omphys-chemistry (preview)

Coupling module of [Omphys](https://github.com/janioanselmo/Omphys)
(`ModuleKind.COUPLING`, ADR 0064): the reactions of a published mechanism, a
[Cantera](https://cantera.org) file, as sources of an Omphys model.

**This is a preview:** what is below is verified, but options and defaults may still change between
minor versions.

A command reads the mechanism once, outside any run, and writes a reaction file to review. The
coupling `reactions` of a model names that file and says which physics solves each species:

```bash
pip install "omphys-chemistry[cantera]"
python -m omphys_chemistry mechanism.yaml --species E --species P --reactions -o reactions.yml
```

```yaml
couplings:
  kinetics:
    type: reactions
    file: reactions.yml
    physics: {species: {E: c_e, P: c_p}, heat: heat}
```

Each reaction is said once: its rate enters every species it changes and its heat the temperature,
and the manifest gives both per region. Running the model needs this module but not Cantera
(BSD-3-Clause), which only the command uses. The engine image and the installers of the same version
hold this module, without Cantera.

The command can also write a fragment to paste into the model file, which then needs neither: the
production rate of each species and, if asked, the heat of reaction, as ordinary expressions.

```bash
python -m omphys_chemistry mechanism.yaml --species E --species P=c_product --heat -o fragment.yaml
```

`--species NAME=FIELD` names the field of a concentration (`c_` and the name in lower case by
default); `--temperature "350 K"` replaces the field `temperature` by a constant; both are for the
fragment. `--phase` picks a phase of the file. What is written says where it came from: the
reactions, the file's SHA-256 and Cantera's version. It leaves to you the diffusivities, boundary
conditions and initial values.

Step by step: [Use a reaction mechanism](https://janioanselmo.github.io/Omphys/how-to/use-a-reaction-mechanism.html). Equations,
verification and cost: [Reaction kinetics](https://janioanselmo.github.io/Omphys/theory/reaction-kinetics.html). A whole model:
[`examples/multiphysics/exothermic_slab`](https://github.com/janioanselmo/Omphys/blob/main/examples/multiphysics/exothermic_slab/README.md).

## What it accepts

- Rate constants that also depend on the pressure or on a collision partner `M` (falloff, chemically
  activated, P-log, Chebyshev, third bodies), at one `--pressure` and one `--bath` composition given to
  the command and written in the file: a third body keeps Arrhenius's law, the others become tables
  of `ln k` over a `--table-range`, with the interpolation error measured.
- Irreversible and reversible reactions that follow the law of mass action, with a modified
  Arrhenius rate `A T^b exp(-E/RT)`; a named collision partner or a catalyst is a species like
  the others. Every stoichiometric coefficient that sets a rate is at least 1.
- Thermodynamic data as NASA polynomials of 7 coefficients or a constant heat capacity; only
  reversible reactions and the heat need them.
- Phases of the model `ideal-gas`, the one whose rates are written with concentrations. A mechanism
  for a liquid or a solid can be written as such a phase; the equilibrium constants are then those
  of ideal gases at the standard pressure, which matters if the number of moles changes.

Anything else (explicit orders, surfaces, other rate laws) is refused, with the name of the reaction. A reaction with a species outside the list is refused too,
or left out with `--drop-others`; the file or the fragment lists those left out.

## Limits

Rates of pressure hold at the pressure and the carrier gas of the file, whatever the model solves.
Outside a table the rate constant keeps its end value, and the manifest gives the volume where that
happened (`outside_rate_tables`). The species are diluted: one diffusivity each, and the density and heat capacity are the
material's. This is not a model of combustion. Below 100 K a temperature field counts as 100 K. A
mechanism says nothing about where it holds: one for gases at 1500 K used in water at 300 K runs
without a warning.

## Layout (ADR 0008)

| Item | Where |
| --- | --- |
| Manifest | `src/omphys_chemistry/manifest.py` |
| Mechanism, its rates in closed form, the reaction file and the coupling (domain) | `src/omphys_chemistry/domain/` |
| Cantera reader, and what the command writes | `src/omphys_chemistry/infrastructure/` |
| Weak forms of the coupling | `src/omphys_chemistry/infrastructure/fenicsx/` |
| Command | `src/omphys_chemistry/interfaces/cli.py` |
| Tests | `tests/`; the rates against Cantera, point by point, are in `test_cantera_reader.py` |
| Simulations (need the FEM engine) | `tests/integration/` |
| Cost by number of species | `benchmarks/cost_by_species.py` |
