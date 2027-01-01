# Compute thermal stress

Goal: the displacement and stresses a temperature field causes in a solid, by
coupling heat transfer and solid mechanics with `thermal_expansion` (module
`omphys-multiphysics`; theory in
[Coupled physics: Joule heating and thermal stress](../theory/multiphysics.md)).

## 1. Give the material its expansion coefficient

Next to the elastic and thermal properties, the coefficient of linear thermal
expansion α in 1/K, a constant:

```yaml
materials:
  steel:
    regions: wall
    properties:
      youngs_modulus: 200 GPa
      poissons_ratio: 0.3
      thermal_conductivity: 50 W/(m*K)
      thermal_expansion_coefficient: 12e-6 1/K
```

An α that changes with the temperature is a table or an expression:

```yaml
      thermal_expansion_coefficient:
        table: {temperature: [20 degC, 300 degC, 600 degC], value: [11.9e-6 1/K, 13.6e-6 1/K, 14.9e-6 1/K]}
```

```yaml
      thermal_expansion_coefficient:
        expression: "11.9e-6[1/K]*(1 + 5.1e-4[1/K]*(temperature - 293.15[K]))"
```

**Both are the secant (mean) coefficient from the `reference_temperature` of the coupling.** The strain is
α(T)·(T − T_ref): α multiplies the whole temperature difference, and is not integrated. Most
handbooks give this mean coefficient, usually from 20 °C. Two cases need a conversion first, and nothing in
the run can tell that it is missing:

- The data are the *tangent* (instantaneous) coefficient α_t, the slope of the strain at each temperature. Use its
  mean, α(T) = ∫α_t dT / (T − T_ref), from T_ref to T. For α_t = a + b(T − T_ref) that is
  a + b(T − T_ref)/2: half the slope.
- The mean coefficient ᾱ of the data starts at another temperature T₀, where the part is not free of strain. Use
  α(T) = [ᾱ(T)(T − T₀) − ᾱ(T_ref)(T_ref − T₀)] / (T − T_ref) as a table, exact to first order in the strain.

The expression may also read the position (`x`, `y`, `z`, `r`) and the fields of other physics, such as a moisture
`concentration`. The displacement, the time, state variables and global variables are refused. Its range is not known to the run:
give `valid_for: {temperature: [20 degC, 300 degC]}` beside it, and the run warns when the temperature leaves it.

A stiffness that falls with the temperature is a table (or an expression) too, and needs nothing
else in the model:

```yaml
      youngs_modulus:
        table: {temperature: [293 K, 573 K, 873 K], value: [200 GPa, 180 GPa, 120 GPa]}
```

The stress is that of the current temperature, without plasticity or creep
([theory](../theory/solid-mechanics.md#a-stiffness-that-follows-the-temperature)).

## 2. Solve the temperature and the displacement

Two physics on the same regions: a `heat_transfer` and a `solid_mechanics`
(3D, 2D axisymmetric or plane strain) or `solid_mechanics_plane_stress`. Hold
the solid enough to stop rigid motion; a body free to expand has no thermal
stress.

## 3. Couple them

```yaml
couplings:
  expansion:
    type: thermal_expansion
    physics: {heat: heat, solid: solid}     # role: physics label
    reference_temperature: 20 degC          # no thermal strain at this temperature
    regions: [wall]                         # optional; default: where both physics apply
```

`omphys validate` checks that every coupled region's material has
`thermal_expansion_coefficient` and prints the solve order (heat, then solid).

## 4. Run and read the results

```bash
omphys run model.yaml
```

The solid's results include the thermal strain: the `von_mises_stress`
derived field and the `reaction_force_*` of each boundary (the force a support
needs to hold the expansion back).

## Transient heating

In a `transient` step the solid is quasi-static: it is solved at every instant
with that instant's temperature. Give the heat physics its initial value (the
solid needs none).

## Notes

- A hyperelastic solid (`options: {material_model: neo_hookean}` or
  `saint_venant_kirchhoff`) takes the thermal strain too, as the stretch
  `F_θ = (1 + αΔT) I` of the split `F = F_e F_θ` (large thermal strains, e.g. a
  heated rubber); see the
  [solid mechanics theory page](../theory/solid-mechanics.md#thermal-expansion-of-a-hyperelastic-solid).
- Several materials: `options: {stress_field: discontinuous}` writes the
  `von_mises_stress` cell by cell, keeping its jump at the interfaces.
- Parts bonded by a thin layer (an adhesive): put an `elastic_interface` in the solid and, if
  the layer also resists the heat, a `thermal_contact` in the heat physics on the same
  interface ([reference](../reference/model-physics.md#elastic-interface)). Each side expands with its
  own temperature, in stationary steps and at every instant of transient ones (without inertia).
- Plane strain (`solid_mechanics` on a `2d` model) holds ε_zz = 0, so a
  uniform heating already makes σ_zz = −EαΔT; use plane stress for a thin
  plate.
- An axisymmetric slice of a long pipe is in plane strain when its ends are
  held axially (`prescribed_displacement` with `displacement_z: 0 m`).
- Example: [`examples/multiphysics/thermal_stress_pipe`](https://github.com/janioanselmo/Omphys/tree/main/examples/multiphysics/thermal_stress_pipe).
