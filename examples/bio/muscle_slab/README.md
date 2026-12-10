# Muscle layer cooled by air (Pennes bioheat)

A 30 mm layer of resting skeletal muscle (`bio/muscle` from the tissue library),
perfused by arterial blood at 37 °C, its surface cooled by air at 25 °C with
h = 10 W/(m²·K); the deep face is insulated (the symmetry plane of a limb).
Physics `bioheat` (module `omphys-bio`, ADR 0032), stationary, P2.

```bash
omphys run examples/bio/muscle_slab/model.yaml   # from the repository root
```

## Data

| Quantity | Symbol | Value | Source |
| --- | --- | --- | --- |
| Thermal conductivity | k | 0.495 W/(m·K) | `bio/muscle` (IT'IS) |
| Perfusion | ω_b | 4.725e-4 1/s (27 mL/(min·kg)) | `bio/muscle` (Holmes, after Keele and Neil) |
| Metabolic heat | Q_met | 951.3 W/m³ | `bio/muscle` (IT'IS) |
| Blood density, heat capacity | ρ_b, c_b | 1060 kg/m³, 3617 J/(kg·K) | `bio/blood` |
| Arterial temperature | T_a | 37 °C | |
| Air | h, T_∞ | 10 W/(m²·K), 25 °C | |

## Closed form

With h_v = ω_b ρ_b c_b = 1811.6 W/(m³·K), m = sqrt(h_v / k) = 60.50 1/m
(1/m = 16.5 mm) and T_eq = T_a + Q_met / h_v = 37.525 °C, the temperature is
T = T_eq + A cosh(m (L − x)) with A = h (T_∞ − T_eq) / (h cosh(mL) + k m sinh(mL))
= −1.035 K:

| Where | Closed form |
| --- | --- |
| surface (x = 0) | 34.263 °C |
| x = 10 mm | 35.635 °C |
| deep face (x = 30 mm) | 36.490 °C |
| heat flow out through the surface, h (T_s − T_∞) | 92.63 W/m² |

`omphys run` matches them to 1e-6 K at every probe point and to 1e-6 relative in
the heat flow (`modules/bio/tests/integration/test_bio_muscle_slab_example.py`,
serial and `mpirun -n 2`). Without perfusion and metabolism, the insulated layer
would cool all the way to the air temperature; here the blood holds the deep
face 1 K below T_eq.
