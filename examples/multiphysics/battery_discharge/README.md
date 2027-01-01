# Discharge of a cylindrical lithium-ion cell

An LG M50 cell (21700: 21 mm x 70 mm) is discharged at 5 A (1C) in a chamber with circulating air,
from full until its lower voltage limit. At every step the electrochemistry gives the heat for the
mean temperature of the cell, and the heat equation gives the temperature for that heat.

It needs the module `omphys-battery` and [PyBaMM](https://pybamm.org), which solves the
electrochemistry (`omphys validate` needs only the module):

```bash
pip install "omphys-battery[pybamm]"   # from 1.3.0; before, from a checkout (see the how-to)
omphys run examples/multiphysics/battery_discharge/model.yaml
```

About a minute on a laptop, longer the first time, when the forms are compiled. How to write such a
model: [Heat a model with a battery cell](../../../docs/how-to/heat-a-model-with-a-battery-cell.md).

| Quantity | Value | Where it comes from |
| --- | --- | --- |
| Electrochemistry | `DFN` with `ORegan2022` | O'Regan et al. (2022), as in PyBaMM |
| Charge at the start | 0.977 | 4.186 V measured at rest; in this set 1 is 4.4 V, above the 4.2 V the cell is charged to |
| Density | 2820 kg/m³ | the 68.38 g of the cell (Chen et al. 2020) in the volume of the model |
| Heat capacity | 773 J/(kg·K) at 25 °C, a table | the layers of the set by mass (56.4 g; the roll weighs 57 g), and the other 11.4 g as steel, 470 J/(kg·K), an assumption |
| Conductivity | 1.24 W/(m·K) in r, 25.1 W/(m·K) in z | the layers of the set in series and in parallel |
| Coefficient of the surface | 11.4 W/(m²·K) | how fast three cells cooled **after** the discharge |
| Chamber, start | 27.2 °C, 26.5 °C | measured, mean of the three cells |

No value was adjusted to the temperature or to the voltage of the discharge.

## What to expect

| | Omphys | Measured, three cells |
| --- | --- | --- |
| End, at 2.5 V | 3371 s | 3549 to 3553 s |
| Surface at mid-height, rise after 1685 s | 11.3 K | 9.5 to 11.6 K |
| Surface at mid-height, rise at the end of each | 20.8 K | 15.5 to 19.2 K |

With the exact temperatures of the start and of the chamber, in the comparison below, the rise at the end is
20.7 K.

The model follows the cells over most of the discharge and is too warm at its end, which it also
reaches 5 % too soon: the voltage of the model falls early, and its heat capacity, 52.8 J/K for the cell, may be
low: a measured discharge asks for 57 to 62 J/K, unless its sensor reads less than the surface. Other rates, the voltage and how this was found:
[the comparison](../../../modules/battery/benchmarks/lgm50_discharge/README.md).

- At the end the surface is at 47.3 °C and the axis at 48.2 °C; the largest difference inside the cell
  is 1.11 K. The manifest has it (`largest_temperature_difference`), and the notes of the run too: the
  heat was solved at the mean.
- The cell gives 3.2 kJ. `heat_flow` in `discharge_heat_boundaries.csv` times the interval,
  added over the rows, is the part lost to the air; the rest is stored.
- `discharge_lg_m50.csv` has the voltage, the state of charge, the heat and the mean temperature at
  every step.
- The run says that it stopped at the limit (`at_limit: stop`) and not at the 75 min of the span.

## Things to try

- `--set "I=7.5 A"`: 1.5C. The surface warms by about 32 K.
- `--set "h=50 W/(m^2*K)"`: a stronger cooling. The surface ends at 35 °C, the difference inside grows
  to 1.9 K, and the colder cell gives more heat, 3.7 kJ.
- `model: SPMe`: a simpler model of the cell, faster to solve, and 0.3 K cooler at the end here.
