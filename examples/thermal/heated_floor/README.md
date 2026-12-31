# A heated floor

Warm water in pipes every 150 mm, inside the concrete, heats a tiled floor. Is the floor evenly warm, and how much
heat does it give to the room?

```bash
omphys run examples/thermal/heated_floor/model.yaml   # results in results/heated_floor/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Pipes: distance, outside diameter, temperature of the outside | s, d | 150 mm, 16 mm, 35 °C |
| Concrete: thickness, over the centre of the pipe | | 65 and 45 mm |
| Tiles; insulation below | | 10 mm; 30 mm |
| Conductivity: concrete, tiles, insulation (typical values) | k | 1.2, 1.0 and 0.035 W/(m·K) |
| Density and heat capacity (typical values): concrete | | 2000 kg/m³, 1000 J/(kg·K) |
| The same: tiles; insulation | | 2300 and 840; 25 and 1400 |
| Room | T_room | 20 °C |
| Floor to room, air and radiation together (the value used with EN 1264) | h | 10.8 W/(m²·K) |

The section shows four pipes; the cuts at the two ends are halfway between pipes, where no heat crosses. No heat
leaves below the insulation.

## By hand

For a row of pipes in a thick solid with one flat face, the heat per metre of pipe is

```text
q = 2π k (T_pipe − T_room) / ln( 2s/(π d) · sinh(2π z/s) )
```

The tiles and the air count as more concrete: z = 45 mm + 1.2 · (0.010/1.0 + 1/10.8) m = 168 mm.

| | By hand | Omphys |
| --- | --- | --- |
| Heat to the room | 92.7 W/m² | 91.0 W/m² |
| Mean of the floor, T_room + q/h | 28.6 °C | 28.4 °C |
| Floor over a pipe | | 28.8 °C |
| Floor between two pipes | | 28.1 °C |

The sum by hand is 2 % high: it has concrete without end below the pipes, and here there are 12 mm of it and then the
insulation.

## How long it takes

The second study, `warm_up`, switches the heating on in a floor at 20 °C:

| After | Floor over a pipe | Between two pipes |
| --- | --- | --- |
| 1 h | 25.6 °C | 23.5 °C |
| 2 h | 27.5 °C | 26.2 °C |
| 3 h | 28.3 °C | 27.3 °C |
| 8 h | 28.8 °C | 28.1 °C |

Nine tenths of the way take three hours: such a floor is switched on long before somebody comes home. The pipes are at
35 °C from the first moment and the room stays at 20 °C, so a real one is slower.

## What to look at

- **The floor is even within 0.8 °C** although the pipes are 150 mm apart: the concrete and the tiles spread the heat.
- **Fewer pipes**: `--set 'spacing=300 mm'`. The floor gives less, and feet notice the stripes.
- **Wood in place of tiles**: change the `thermal_conductivity` of `ceramic` to `0.17 W/(m*K)`.

`modules/heat/tests/integration/test_heat_showcase_examples.py` checks the heat against the formula, and that what
the pipes give is what the room gets, and that the warm-up ends at the steady floor.
