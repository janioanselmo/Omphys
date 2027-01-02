# Thermosolutal cavity (heat and a dissolved species drive the flow)

Air in a square cavity 2 cm wide. One side is warm and rich in water vapour, the opposite one cold
and poor in it; the floor and the roof let neither through. Warm air is light, and so is moist air:
the two buoyancies turn the air together, and the air carries both the heat and the vapour.

```bash
omphys run examples/flow/thermosolutal_cavity/model.yaml
```

The flow reads the temperature and the concentration, each in a body force (Boussinesq):

```yaml
parameters:
  rho: 1.177 kg/m^3
  g: 9.81 m/s^2
  beta_T: 0.0033333333333333335 1/K   # -(d rho / d T) / rho
  beta_c: 0.0093 m^3/mol              # -(d rho / d c) / rho
physics:
  flow:
    type: laminar_flow
    sources:
      - {type: body_force, force_density_y: {expression: "rho*g*beta_T*(temperature - T0)"}}
      - {type: body_force, force_density_y: {expression: "rho*g*beta_c*(concentration - c0)"}}
```

`beta_c` is positive for a species that makes the fluid lighter and negative for one that makes it
heavier (salt in water). Here a mole of vapour takes the place of a mole of air, 11 g heavier:
0.011/1.177 m³/mol.

The three physics are one coupled group, solved by one Newton's method
(`coupling_strategy: monolithic`). The parameters are the thermal Rayleigh number `Ra`, the ratio `N`
of the two buoyancies and the Lewis number `Le` (thermal over molecular diffusivity); the
differences between the sides follow from them, 10.7 K and 0.95 mol/m³.

## What to expect

With a Lewis number of 1 (0.86 for vapour in air) the two fields have one shape, and the flow is the
one of heat alone at a Rayleigh number of `Ra (1 + N)`, 10⁴ here. So the benchmark is that of
[`heated_cavity`](../heated_cavity/README.md): de Vahl Davis (1983,
<https://doi.org/10.1002/fld.1650030305>, table V). Velocities are divided by `alpha / L`; the
Nusselt number is the `heat_flow` of the warm side divided by `k delta_T`, the Sherwood number its
`molar_flow` divided by `D delta_c`.

| Quantity | Benchmark | Omphys |
| --- | --- | --- |
| Largest horizontal velocity at x = L/2 | 16.178 | 16.205 |
| Largest vertical velocity at y = L/2 | 19.617 | 19.643 |
| Mean Nusselt number | 2.243 | 2.246 |
| Mean Sherwood number | 2.243 | 2.246 |

Newton's method takes 6 iterations; in turn, with `coupling: {acceleration: aitken}`, 16 sweeps.

The test `modules/flow/tests/integration/test_flow_solutal.py` runs it, with other values too:

- `--set N=-0.5`: the vapour is rich on the cold side and works against the heat;
- `--set N=-1`: the two cancel, and the air is at rest whatever the Lewis number;
- `--set Le=2`: the vapour spreads more slowly than the heat, and its layers are thinner.
