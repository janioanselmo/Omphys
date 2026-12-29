# A heat sink

An aluminium heat sink with seven fins takes 20 W from a chip and gives it to the air of a small fan.
How hot does the chip get?

```bash
omphys run examples/thermal/heat_sink/model.yaml   # results in results/heat_sink/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Plate: width, depth, thickness | W, D, L_b | 62, 60 and 5 mm |
| Fins: number, thickness, height | N, t, L | 7, 2 mm and 25 mm |
| Aluminium 6061-T6 at 25 °C | k | 167 W/(m·K) |
| Heat, spread over the whole lower face | P | 20 W |
| Heat transfer coefficient | h | 25 W/(m²·K) |
| Air | T_air | 25 °C |

The conductivity is that of the material library (`metals/aluminium_6061_t6`, from a NASA handbook). The
size, the power and the heat transfer coefficient are illustrative: a real one depends on the fan and
on the gaps between the fins, and is not the same everywhere.

## By hand

The efficiency of a fin and of the array, with the length corrected for the tip, as in the
[summary of section 3.6 of a course at Brigham Young University](https://www.et.byu.edu/~vps/ME340/TABLES/3.6.3.pdf):

```text
L_c = L + t/2 = 26 mm,  m = √(2h/(k t)) = 12.24 1/m
η_f = tanh(m L_c)/(m L_c) = 0.9676                          of a fin
A_t = N A_f + A_b = 7 · 2 L_c D + (W - 7 t) D = 247.2 cm²    fins and plate between them
η_o = 1 - (N A_f/A_t)(1 - η_f) = 0.9714                     of the whole
T_chip = T_air + P (1/(η_o h A_t) + L_b/(k W D)) = 58.48 °C
```

| | By hand | Omphys |
| --- | --- | --- |
| Chip (middle of the lower face) | 58.48 °C | 58.66 °C |

The model is 0.18 K warmer, 0.5 % of the rise over the air. The sum by hand takes the plate to be at
one temperature under the fins and between them; in the model the heat has to gather into the fins.
Without the fins, the plate alone would reach 240 °C with the same air: P/(h W D) = 215 K.

`modules/heat/tests/integration/test_heat_everyday_examples.py` checks the chip against the sum, and
that all the 20 W go out through the cooled faces.
