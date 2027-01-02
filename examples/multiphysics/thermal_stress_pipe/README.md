# Thick steel pipe, hot inside: thermal stress

Heat transfer and solid mechanics coupled by `thermal_expansion` (module
`omphys-multiphysics`, ADR 0018): the steady temperature across the wall makes
the thermal strain α(T − T_ref) of the steel, and the solid answers with the
displacement and stresses that keep the wall continuous. One-way coupling (the
temperature does not depend on the displacement): heat is solved first, then
the solid. 2D axisymmetric model (r, z), P2 elements; the ends of the slice are
held axially (u_z = 0), which is a long pipe in plane strain.

```bash
omphys validate examples/multiphysics/thermal_stress_pipe/model.yaml
omphys run examples/multiphysics/thermal_stress_pipe/model.yaml   # results in results/thermal_stress_pipe/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Bore and outer radius | a, b | 100 mm, 200 mm |
| Temperatures | T_a, T_b | 120 °C (bore), 20 °C (outside) |
| Stress-free temperature | T_ref | 20 °C |
| Young's modulus, Poisson's ratio | E, ν | 200 GPa, 0.3 |
| Expansion coefficient | α | 12 × 10⁻⁶ 1/K |
| Thermal conductivity | k | 50 W/(m K) (does not change T(r)) |

## Closed form

The steady temperature is T(r) = T_a − (T_a − T_b) ln(r/a)/ln(b/a). For a long
cylinder in plane strain (Timoshenko and Goodier, *Theory of Elasticity*, 3rd
ed., §150) the radial displacement is

u(r) = (1 + ν)/(1 − ν) · α/r ∫ₐʳ ΔT r dr + C₁ r + C₂/r

with C₁, C₂ from σ_r(a) = σ_r(b) = 0. With the data above:

| r | u_r | σ_r | σ_θ | σ_z | von Mises | von Mises, Omphys |
| --- | --- | --- | --- | --- | --- | --- |
| 100 mm (bore) | 60.53 µm | 0 | −209.8 MPa | −302.9 MPa | 268.8 MPa | 268.7 MPa |
| 150 mm | 116.83 µm | −26.7 MPa | 17.4 MPa | −102.4 MPa | 105.0 MPa | 105.0 MPa |
| 200 mm (outside) | 121.06 µm | 0 | 133.0 MPa | 39.9 MPa | 118.2 MPa | 118.2 MPa |

The bore, hotter than the rest, is held back by the cooler outside and is in
compression; the outside is pulled into hoop tension. The probes
(`results/thermal_stress_pipe/steady_solid_probes.csv`) give u_r within 1.3e-6
of these values (the same model is a test,
`modules/multiphysics/tests/integration/test_thermal_expansion.py`); the von
Mises stress is the derived field `steady_solid_von_mises_stress`, within 0.02 %: the last column
is that of the run, the others are of the closed form.
