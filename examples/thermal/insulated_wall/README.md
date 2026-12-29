# A wall with and without insulation

The same brick wall twice in one model, on a cold day: bare, and with 10 cm of mineral wool on
the side of the room. How much less heat goes out, and how much warmer is the wall to the hand?

```bash
omphys run examples/thermal/insulated_wall/model.yaml   # results in results/insulated_wall/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Bricks: thickness, conductivity | L_b, k_b | 102.5 mm, 0.77 W/(m·K) |
| Mineral wool: thickness, conductivity | L_w, k_w | 100 mm, 0.04 W/(m·K) |
| Resistance of the air at the surface, inside and outside | R_in, R_out | 0.13 and 0.04 m²·K/W |
| Air inside and outside | T_in, T_out | 20 °C and 0 °C |

The bricks and the two surface resistances are those of
[BR 443, *Conventions for U-value calculations*](https://www.cibse.org/media/wzrjrf3l/conventions-for-u-value-calculations.pdf)
(BRE, 2019), which takes the resistances from BS EN ISO 6946. The wool is the 0.04 W/(m·K) of rock
wool in the [table of HyperPhysics](http://hyperphysics.phy-astr.gsu.edu/hbase/Tables/thrcn.html).
The temperatures and the thickness of the insulation are illustrative.

## By hand

The heat meets the resistances one after the other, so they add up
([MIT, *Unified Thermodynamics and Propulsion*, eq. 17.21](https://web.mit.edu/16.unified/OldFiles/www/FALL/thermodynamics/notes/node123.html),
here for 1 m²):

```text
bare:       R = 0.13 + 0.1025/0.77 + 0.04              = 0.3031 m²·K/W
insulated:  R = 0.13 + 0.1025/0.77 + 0.1/0.04 + 0.04   = 2.8031 m²·K/W
heat:       q = (T_in - T_out) / R
surface:    T = T_in - q R_in
```

| | By hand | Omphys |
| --- | --- | --- |
| Heat through the bare wall | 65.98 W/m² | 65.98 W/m² |
| Heat through the insulated wall | 7.135 W/m² | 7.135 W/m² |
| Surface in the room, bare wall | 11.42 °C | 11.42 °C |
| Surface in the room, insulated wall | 19.07 °C | 19.07 °C |

The insulated wall loses 9.2 times less heat. The two agree to rounding, as they should: the
temperature is a straight line in each layer, which the elements hold exactly. The drawn piece of
wall is 50 cm high, so `heat_flow` in `manifest.json`, per metre along the wall, is half of q.

A real wall loses more: mortar, ties and studs cross the insulation, and moisture and air move in it.

`modules/heat/tests/integration/test_heat_everyday_examples.py` checks the four numbers.
