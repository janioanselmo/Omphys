# Steel bar between two rigid walls: thermal stress

The simplest thermal stress problem, with heat transfer and solid mechanics
coupled by `thermal_expansion` (module `omphys-multiphysics`, ADR 0018). A
steel bar 1 m long and 50 mm high fits between two walls at 20 °C; both ends
are then held at 120 °C, so the steady temperature is 120 °C everywhere
(ΔT = 100 K). The walls stop the bar from growing, and it is compressed.
Plane stress (a thin bar), per metre of depth; the bar slides on a smooth
floor (u_y = 0 there), the top face is free. P2 elements.

```bash
omphys validate examples/multiphysics/thermal_stress_bar/model.yaml
omphys run examples/multiphysics/thermal_stress_bar/model.yaml   # results in results/thermal_stress_bar/
```

The tutorial [Thermal stress in a heated bar](../../../docs/tutorials/thermal-stress.md)
reads the model block by block.

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Length, height | L, H | 1 m, 50 mm |
| Temperature, stress-free temperature | T, T_ref | 120 °C, 20 °C |
| Young's modulus, Poisson's ratio | E, ν | 200 GPa, 0.3 |
| Expansion coefficient | α | 12 × 10⁻⁶ 1/K |

## Closed form

The walls hold ε_xx = 0, so the thermal strain αΔT is cancelled by the stress
σ_xx = −EαΔT; in plane stress σ_yy = 0, and the bar grows in height by
ε_yy = αΔT − νσ_xx/E = (1 + ν)αΔT.

| Quantity | Closed form | Computed (2026-12-09) |
| --- | --- | --- |
| σ_xx (von Mises = \|σ_xx\|) | −EαΔT = −240 MPa | von Mises 2.4e+08 Pa, min and max |
| Push of each wall, per metre of depth | EαΔT H = 1.2 × 10⁷ N/m | `reaction_force_x` ±1.2e+07 N/m (left, right) |
| Rise of the top face | (1 + ν)αΔT H = 78 µm | 7.8e-05 m (probe `top_end`) |

The fields are linear in x and y, so P2 reproduces them to round-off (relative
difference below 1e-13). Without the right wall (remove `right` from the
`displacement_x` condition) the bar expands freely: the right end moves by
αΔT L = 1.2 mm, the top rises by αΔT H = 60 µm, and the stress vanishes (von
Mises below 2 × 10⁻⁴ Pa). The test
`modules/multiphysics/tests/integration/test_thermal_stress_bar_example.py`
runs this example and checks the table.
