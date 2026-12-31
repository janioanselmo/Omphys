# A circuit board with a processor

A processor of 90 W on a circuit board, under an aluminium heat sink with fifteen fins and a fan. How hot does it
get, and what about the parts around it?

```bash
omphys run examples/thermal/processor_board/model.yaml   # results in results/processor_board/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Board, 1.6 mm thick | | 110 × 76 mm |
| Processor | P | 90 W in 30 × 30 × 2.4 mm |
| Heat sink: plate, fins | | 50 × 50 × 4.5 mm, 15 of 1.1 × 26 mm |
| Air between the fins, moved by a fan (illustrative) | h_fan | 60 W/(m²·K), at 25 °C |
| Air over the rest (illustrative) | h | 15 W/(m²·K) |
| Conductivity: board along, through | | 17.4 and 0.26 W/(m·K), as in [`circuit_board`](../circuit_board/README.md) |
| Heat sink (6061-T6 aluminium) | | 167 W/(m·K) |

The parts are illustrative: each package is one material (100 W/(m·K) for the metal ones, 5 for the plastic
ones), and they touch the board and the heat sink perfectly. A real processor has a paste under the heat sink, which
makes it a few degrees hotter.

## By hand

The heat leaves through the surface of the heat sink, A = 0.0449 m². If it all went that way, the sink would be on
average

```text
P / (h_fan A) = 33.4 K above the air
```

| | By hand | Omphys |
| --- | --- | --- |
| Heat sink, mean | 58.4 °C | 58.2 °C |
| Processor | | 68 °C |

The two agree although not all the heat goes that way: 85.3 W leave by the heat sink and 4.7 W by the board and its
parts. The surface of the fins is a little cooler than the middle of the plate, which makes up for it.

## What to look at

- **The heat stays near the processor.** The parts at the edge of the board are at 31 to 39 °C: the board
  conducts little.
- **Turn the fan off**: `--set 'h_fan=10 W/(m^2*K)'`. The processor reaches 193 °C: a real one would stop itself long
  before.
- **Fewer or lower fins**: `--set 'fin_h=13 mm'`.

`modules/heat/tests/integration/test_heat_showcase_examples.py` checks the mean of the heat sink and that the air
takes the 90 W.
