# Use a reaction mechanism

Several reactions among several species can be written by hand, one source per species, but a sign
or a coefficient typed wrong creates matter without an error. The module `omphys-chemistry` takes the
reactions from a mechanism file in the format of
[Cantera](https://cantera.org/stable/yaml/index.html), in one of two ways:

| | Coupling `reactions` | Fragment of sources |
| --- | --- | --- |
| In the model | each reaction once, in a file that the model names | one expression per species, and one for the heat |
| Reported | the rate of each reaction and the heat, per region | what you ask for in `output` |
| To run the model | needs the module `omphys-chemistry` | needs no module of chemistry |
| Changing a rate by hand | in one place | in every equation that has it |

The solution is the same. Prefer the coupling; use the fragment to add something of yours to the
expressions, or for a model that must run without the module. The reasons are in
[ADR 0064](../adr/0064-reaction-mechanisms-from-cantera.md), the equations in
[Reaction kinetics](../theory/reaction-kinetics.md), and the whole model of this page, in both ways, is
`examples/multiphysics/exothermic_slab`.

Only the command that reads the mechanism needs Cantera; reading and running the model does not.

```bash
pip install "omphys-chemistry[cantera]"
```

The module is on PyPI from the first release after 1.2.0; before that, install it from a checkout:
`pip install -e core -e modules/heat -e modules/species -e "modules/chemistry[cantera]"`.

## Write the mechanism

Use a published file, or write yours. This is a reversible reaction, one mole for one:

```yaml
units: {length: m, quantity: mol, activation-energy: J/mol}
phases:
- {name: pores, thermo: ideal-gas, species: [E, P], kinetics: gas, reactions: all}
species:
- {name: E, composition: {C: 2, H: 4}, thermo: {model: constant-cp, h0: 0, s0: 220, cp0: 60}}
- {name: P, composition: {C: 2, H: 4}, thermo: {model: constant-cp, h0: -6.0e+4, s0: 110, cp0: 60}}
reactions:
- {equation: E <=> P, rate-constant: {A: 2.0e+6, b: 0, Ea: 6.0e+4}}
```

- `ideal-gas` is the kind of phase whose rates are written with concentrations; use it for a liquid
  or a solid too. The equilibrium constant is then that of ideal gases at the standard pressure,
  which matters only when a reversible reaction changes the number of moles.
- `composition` is what the balance of each reaction is checked with. Any elements will do for an
  invented species, as long as the reactions conserve them.
- A reaction written `=>` is irreversible and needs no thermodynamic data, except for the heat.

## Couple the reactions

Write the reaction file, beside the model file:

```bash
python -m omphys_chemistry mechanism.yml --species E --species P --reactions -o reactions.yml
```

Name every species to keep. A reaction with a species outside the list is refused, or left out with
`--drop-others`; the file lists those left out. Rate laws that also depend on the pressure or on a
collision partner `M` need [more options](#rates-that-depend-on-the-pressure). The file is data to review:
the equations, the rate constants with units and the thermodynamic data. End its name in `.yml`, so
that it is not taken for a model.

Then name it in the model, with the physics of each species:

```yaml
physics:
  c_e: {type: species_transport, field: c_e, ...}   # no source for the reactions
  c_p: {type: species_transport, field: c_p, ...}
  heat: {type: heat_transfer, ...}

couplings:
  kinetics:
    type: reactions
    file: reactions.yml
    physics:
      species: {E: c_e, P: c_p}
      heat: heat
    regions: [pores]      # optional; default: where all these physics apply
```

- **Temperature.** With the role `heat`, that physics gives the temperature and receives the heat of
  reaction. If the heat does not matter, use the role `temperature` instead: the rates follow that
  physics, which receives nothing. With no heat physics give `temperature: 350 K` beside `file`, or
  an expression in the coordinates and the time.
- **Every species of the file has a physics**, a catalyst too. A species that no reaction names is
  not in the file.
- **A name such as `NO`** needs quotes, `"NO": c_no`: YAML reads it as false.
- **A mechanism in each region:** one coupling for each, with its `file` and its `regions`.

The manifest gives, per region and in total, the rate of each reaction (`reaction_rate_1`, …, in the
order of the file, with its equation) and the heat released (`reaction_heat`), and records the file
with its hash. What is left to complete is the same as for the fragment, below.

## Rates that depend on the pressure

In a gas, the rate constant of many reactions depends on the pressure and on the molecules that
collide with the reactants: a third body `M`, falloff, chemically activated, P-log, Chebyshev. The
model solves no pressure, so give the one it is at, and the carrier gas that dilutes the species:

```bash
python -m omphys_chemistry h2o2.yaml -s H2 -s H -s O -s O2 -s OH -s H2O -s HO2 -s H2O2 \
  --pressure "1 atm" --bath N2=0.79 --bath AR=0.21 --table-range "800 K" "1500 K" \
  --reactions -o reactions.yml
```

- **`--bath`** is the composition of the collision partners, in mole fractions (parts are scaled to add
  up to 1). What the model solves does not change it: this is right for species diluted in the
  carrier, and wrong if they are a good part of the gas. P-log and Chebyshev rates without a third
  body do not need it. A carrier named in a reaction, as in `H + O2 + N2 <=> HO2 + N2`, is taken
  from the bath unless it is among the `--species`. A reaction whose partners are all absent from
  the bath does not go on: it is left out, and the file says so.
- **`--table-range`** is where the temperatures of your model lie. A third body only multiplies
  Arrhenius's law, which stays a formula; the other rate constants become tables of their logarithm.
  Outside the range they keep the value at the end of the table. `omphys validate` warns of a constant
  temperature outside it. If a physics solves the temperature, `omphys run` warns when it left the
  tables at the start or at any time step, also between two outputs, and lists it under `warnings`
  in the manifest, with the coupling and the range that the temperature reached.
  `outside_rate_tables`, also in the manifest, is the volume where it was outside at each output
  instant, and the only sign for a temperature given by an expression. It should be 0.
- **`--tolerance`** is the largest relative error of a rate constant between two points, 0.001 unless you
  say otherwise. `0.01` needs about a third of the points and compiles faster.

The file has the pressure, the bath, the range, the version of Cantera and the interpolation error
measured. Another pressure or carrier needs another file: a sweep of the pressure is one reaction file
for each value. A P-log rate at a pressure beyond its first or last one keeps the rate of that end, as
Cantera does, and its `law` in the file says so; a Chebyshev one is refused there.

## Or write the fragment

```bash
python -m omphys_chemistry mechanism.yml --species E --species P --heat -o fragment.yaml
```

The species are named as above. `P=c_product` also names the field of its concentration (`c_p` by
default). For a constant temperature give `--temperature "350 K"`; otherwise the rates read the
field `temperature`, which a heat physics of the model must solve.

## Complete the model

Add what the mechanism cannot know. With the fragment, paste its `physics` block into the model file
first; with the coupling, the same without the source of the reactions:

```yaml
physics:
  c_e:  # E
    type: species_transport
    field: c_e
    discretization: {degree: 2, quadrature_degree: 6}        # added
    boundary_conditions:                                     # added
      - {type: concentration, boundaries: surface, concentration: 100 mol/m^3}
    sources:
      - type: species_source
        production_rate:
          expression: >-
            ...                                              # as written by the command
```

- **Diffusivity.** The material has one `diffusivity`. For the other species add a source
  `{type: diffusion, diffusivity: 8e-7 m^2/s}`, after the one of the reactions in a fragment.
- **Initial values** in a transient step. In a stationary one they are where Newton's method
  starts: give the temperature a value near the expected one, `initial: {temperature: 500 K}`.
- **`quadrature_degree`**, the same in every physics: twice the `degree`, plus 2, was enough in the
  cases verified. Without it the degree is estimated from the expression, and exponentials make it
  far higher than needed, above all in 2D and 3D.
- **Where it reacts.** If not every region reacts, give the coupling, or the sources, its `regions`.
- **Species that no reaction changes** (a catalyst, a collision partner) get no source in a
  fragment, but the field must exist if a rate reads it: add a `species_transport` with only its
  initial value.

If the mechanism changes, write the reaction file again, or the fragment, of which you replace only
the expressions. The header has the command and the hash of the file it came from.

## Choose how to solve it

The species and the temperature read each other, so they are one coupled group
([Choose a coupling strategy](choose-a-coupling-strategy.md)):

| | `monolithic` | `segregated` |
| --- | --- | --- |
| Fast reactions, or near equilibrium | yes, with `scheme: backward_euler` | may need many iterations or fail |
| Many species | the first run compiles up to one form per pair of species, one module per species | the first run compiles two forms per species, in one module |

Up to about 10 species that react with each other `monolithic` is comfortable. With 20 or
30 its first run took 4 to 6 minutes, most of it compiling the forms, on a busy notebook and a coarse
mesh; `segregated` compiles far less. Later runs reuse the compiled forms, also with another mesh or
step, but not with another rate constant. The measurements are in
[Reaction kinetics](../theory/reaction-kinetics.md#solution).

For kinetics that start fast and end slow use the adaptive step. A product that starts from zero has
no size of its own to be relative to, so give an `absolute_tolerance` too, well below the
concentrations that matter:

```yaml
      - type: transient
        scheme: backward_euler
        span: {end: 1 h, step: 1 min}
        adaptive: {tolerance: 1e-4, absolute_tolerance: 1e-9 mol/m^3, initial_step: 1 us, min_step: 1 ns}
```

## Check before you trust it

- **Is the pressure right?** Rates taken at 1 atm say nothing of 10 atm; the file has the pressure.
- **Does the mechanism hold here?** One fitted for gases at 1500 K runs in water at 300 K without a
  word. The file and the fragment give the temperature range of the thermodynamic data, when the
  file has it; that of the rate constants is in the publication.
- **Is the system diluted?** The density and heat capacity are the material's, and each species has
  one diffusivity. This is right for species in a carrier or in a solid, and not for a flame.
- **Are the elements conserved?** With `output.region_integrals`, add the concentrations weighted by
  the atoms of an element in each; in a closed box the total must not change.
- **Does the heat close?** With the coupling, `reaction_heat` must be, at a steady state, what leaves
  through the boundaries (`heat_flow`).
- **Is the step short enough?** Halve it (or divide `tolerance` by 10) and compare.

## If something is wrong

- *has species bound to no physics: Q*: give Q its physics in the role `species`, or write the file
  again without it.
- *the rates depend on the temperature*: bind `heat` or `temperature`, or give the parameter.
- *reaction ... does not conserve C*: the two sides have different atoms; the file is wrong, or a
  `composition` is.
- *rate laws that cannot be taken over ... give the pressure, the bath composition*: see
  [Rates that depend on the pressure](#rates-that-depend-on-the-pressure). Those with no such hint
  (explicit orders, Blowers-Masel, linear Burke, plasma) have no equivalent: leave the reaction out
  of the mechanism, if you can justify it.
- *an interpolation error of ... needs more than 200 points*: give a shorter `--table-range` or a
  larger `--tolerance`.
- *adaptive time step fell below min_step ... at t = 0 s*: a species starts from zero; see
  `absolute_tolerance` above.
