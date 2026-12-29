# A copper trace on a circuit board

A trace of 2 mm on a board carries 4 A. The current heats the copper, the board spreads the heat
sideways, and the air takes it from both faces. How hot does the trace get?

```bash
omphys run examples/thermal/copper_trace/model.yaml   # results in results/copper_trace/
```

The model is a section across the trace: a long straight one is the same all along, so everything is
per metre of trace. [`circuit_board`](../circuit_board/README.md) is a component on a board with copper
planes.

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Current | I | 4 A |
| Trace: width, thickness | w, t | 2 mm, 35 µm |
| Board: width, thickness | W, H | 40 mm, 1.6 mm |
| Electrical conductivity of copper at 20 °C | σ | 58 MS/m |
| Thermal conductivity of copper, of the board | k_Cu, k | 390 and 0.25 W/(m·K) |
| Heat transfer coefficient on both faces | h | 10 W/(m²·K) |
| Air | T_air | 25 °C |

σ is the International Annealed Copper Standard
([NBS Handbook 100](https://nvlpubs.nist.gov/nistpubs/Legacy/hb/nbshandbook100.pdf), section 1.2), as in
the material library; the thermal conductivities are those of
[Electronics Cooling, May 1998](https://www.electronics-cooling.com/1998/05/conduction-heat-transfer-in-a-printed-circuit-board/).
The rest is illustrative.

Hot copper resists more, about 4 % for each 10 K. The model leaves it out to stay simple, so a real
trace gets some 8 % hotter than this one, by that alone.

## By hand

The current gives each metre of trace `P' = I²/(σ w t) = 3.94 W/m`. If the board were at one
temperature through its thickness, each half of it would be a fin 1.6 mm thick with its base at the trace:

```text
m = √(2h/(k H)) = 223.6 1/m
T - T_air = P' / (2 h w + 2 √(2 h k H) tanh(m (W - w)/2)) = 18.0 K
```

That is the quick estimate. The board conducts so badly that the trace is hotter than the other face,
and the estimate falls between the two.

## Series

The same sum without that assumption uses the cosine series of
[`circuit_board`](../circuit_board/README.md#closed-form), in two dimensions, for the heat that enters the
board under each narrow strip of the trace. The heat of the strips is what gives all of them the same
temperature, because copper conducts 1560 times better than the board. With 40 strips:

| Above the air | Omphys | Series | Fin, by hand |
| --- | --- | --- | --- |
| Trace | 21.51 K (46.5 °C) | 21.52 K | 18.0 K |
| Other face, below the trace | 17.47 K | 17.48 K | 18.0 K |
| Edge of the board | 0.514 K | 0.514 K | |

`modules/heat/tests/integration/test_heat_everyday_examples.py` checks the three temperatures against
the series, and that the air takes all the heat of the current.
