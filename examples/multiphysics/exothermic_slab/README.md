# Exothermic reaction in a porous slab, written from a mechanism

`E <=> P` in a porous catalyst slab, 2 mm from the surface to the plane of symmetry: E diffuses
in, P diffuses out, and the heat of reaction is conducted to the surface. The rate follows the
temperature (Arrhenius) and the reaction is reversible, with an equilibrium that moves back as the
slab warms, so the three fields read each other: one coupled group, solved `monolithic`.

```bash
omphys run examples/multiphysics/exothermic_slab/model.yaml
```

The reaction is in `mechanism.yml`, a [Cantera](https://cantera.org) file with invented constants.
The sources in `model.yaml` were written from it, once, by the command of the module
`omphys-chemistry` (ADR 0064); running the model needs neither of them:

```bash
cd examples/multiphysics/exothermic_slab
python -m omphys_chemistry mechanism.yml --species E --species P --heat -o fragment.yaml
```

What was added to the fragment by hand: degree 2, the values at the surface, the diffusivity of P
and the start of the temperature. The steps are explained in
[Use a reaction mechanism](../../../docs/how-to/use-a-reaction-mechanism.md).

| Quantity | Value |
| --- | --- |
| Diffusivity of E, P | 10⁻⁶, 8 × 10⁻⁷ m²/s |
| Thermal conductivity | 0.3 W/(m·K) |
| At the surface | c_E = 100 mol/m³, c_P = 0, 500 K |
| Rate constant | 2 × 10⁶ 1/s · exp(−60 kJ/mol / RT) (1.08 1/s at 500 K) |
| Enthalpy, entropy of reaction | −60 kJ/mol, −110 J/(mol·K) (K = 3.33 at 500 K) |

## The same slab with the coupling `reactions`

`model_coupling.yaml` names the reaction once, in `reactions.yml`, instead of writing it in each
equation. It needs the module `omphys-chemistry` to run, but not Cantera:

```bash
python -m omphys_chemistry mechanism.yml --species E --species P --reactions -o reactions.yml
omphys run model_coupling.yaml
```

The fields are the same. The manifest adds, for each region, the rate of the reaction
(`reaction_rate_1`, 0.0904945 mol/(m²·s)) and the heat released (`reaction_heat`, 5429.67 W/m²),
which are the uptake and the heat flow of the table below.

## What to expect

At a steady state the three fluxes come from the same reaction, so at every point, whatever the
kinetics,

```
D_E (c_E0 − c_E) = D_P (c_P − c_P0) = k (T − T0) / (−ΔH)
```

and the slab can never be warmer than T0 + D_E c_E0 (−ΔH) / k = 520 K. With these two relations one
ordinary equation is left for c_E; its solution by an independent method (shooting) gives

| Depth | c_E (mol/m³) | c_P (mol/m³) | T (K) |
| --- | --- | --- | --- |
| 0 | 100 | 0 | 500 |
| 0.5 mm | 66.5332 | 41.8334 | 506.693 |
| 1 mm | 50.0520 | 62.4350 | 509.990 |
| 1.5 mm | 42.8928 | 71.3840 | 511.421 |
| 2 mm (centre) | 40.9195 | 73.8506 | 511.816 |

The slab takes in 0.0904945 mol/(m²·s) of E, gives back as much P, and releases 5429.67 W/m²
through the surface (`molar_flow` and `heat_flow` in the manifest).

The test `modules/chemistry/tests/integration/test_exothermic_slab_example.py` checks the
table and the flows of both models to a relative error of 10⁻⁶.
