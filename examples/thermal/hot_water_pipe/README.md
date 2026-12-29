# A hot-water pipe, bare and insulated

Two lengths of the same 22 mm copper pipe with water at 60 °C inside: one bare, one with 19 mm of
mineral wool. How much heat does the insulation save?

```bash
omphys run examples/thermal/hot_water_pipe/model.yaml   # results in results/hot_water_pipe/
```

The model is `2d_axisymmetric`: only the cut wall of the pipe is drawn, and it stands for the whole
ring. [`pipe_insulation`](../pipe_insulation/README.md) is a layer of insulation alone, with a study of
the elements.

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Radii of the pipe, inside and outside | r₀, r₁ | 10 mm and 11 mm |
| Outer radius of the insulation | r₂ | 30 mm |
| Conductivity of copper, of mineral wool | k_c, k_w | 390 and 0.04 W/(m·K) |
| Heat transfer coefficient of the water, of the air | h_w, h_a | 1000 and 10 W/(m²·K) |
| Water, air | T_w, T_a | 60 °C and 20 °C |

Copper is that of
[Electronics Cooling, May 1998](https://www.electronics-cooling.com/1998/05/conduction-heat-transfer-in-a-printed-circuit-board/),
and the wool the rock wool of
[HyperPhysics](http://hyperphysics.phy-astr.gsu.edu/hbase/Tables/thrcn.html). The two heat transfer
coefficients, the temperatures and the thickness are illustrative.

## By hand

The resistances of a metre of pipe add up. That of a layer between two radii is
ln(r_out/r_in)/(2πk)
([MIT, *Unified Thermodynamics and Propulsion*, eq. 16.36](https://web.mit.edu/16.unified/OldFiles/www/FALL/thermodynamics/notes/node119.html)),
and that of a surface is 1/(h 2πr):

```text
bare:       q' = 2π (T_w - T_a) / (1/(h_w r₀) + ln(r₁/r₀)/k_c + 1/(h_a r₁))
insulated:  q' = 2π (T_w - T_a) / (1/(h_w r₀) + ln(r₁/r₀)/k_c + ln(r₂/r₁)/k_w + 1/(h_a r₂))
```

| | By hand | Omphys |
| --- | --- | --- |
| Heat lost by a metre of bare pipe | 27.34 W/m | 27.34 W/m |
| Heat lost by a metre of insulated pipe | 8.814 W/m | 8.814 W/m |
| Surface of the bare pipe | 59.56 °C | 59.56 °C |
| Surface of the insulation | 24.68 °C | 24.68 °C |

The insulation saves two thirds of the heat. The drawn pieces are 60 mm long, so `heat_flow` in
`manifest.json` is 0.06 m times q'.

`modules/heat/tests/integration/test_heat_everyday_examples.py` checks the four numbers.
