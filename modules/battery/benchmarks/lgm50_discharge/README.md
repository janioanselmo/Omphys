# Discharges of an LG M50 cell against measurements

- **Reference:** C.-H. Chen, F. Brosa Planella, K. O'Regan, D. Gastol, W. D. Widanage, E. Kendrick,
  *Experimental data for "Development of Experimental Techniques for Parameterization of Multi-scale
  Lithium-ion Battery Models"*, Zenodo, 2020,
  [doi:10.5281/zenodo.4032561](https://doi.org/10.5281/zenodo.4032561), licence
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), read on 2026-12-25. The test is described
  in Chen et al., *J. Electrochem. Soc.* 167, 080534 (2020),
  [doi:10.1149/1945-7111/ab9050](https://doi.org/10.1149/1945-7111/ab9050).
- **Question:** with a published parameter set and nothing adjusted to a discharge, how close are the
  temperature and the voltage of a cell (ADR 0065, verification 5)?

`measured.csv` is an extract of that data set, with the values unchanged and fewer rows: the
discharges at C/2, 1C and 1.5C of the three cells and the first half hour of rest after 1C.
`make_measured.py` writes it from the three files of the record.

```bash
python compare.py                                  # DFN, ORegan2022, the three rates: a few minutes
python compare.py --model SPMe --parameters Chen2020
```

## Problem

The cells were charged to 4.2 V, rested for two hours and were discharged to 2.5 V in a chamber, whose
sensor read 26.5 to 28.3 °C. One thermocouple per cell; the record says neither where it was
nor how the air moved. The model is that of
[the example](../../../../examples/multiphysics/battery_discharge/README.md), whose README says where
each property comes from; the thermocouple is taken to be on the side, at mid-height. Steps
of 150 A·s (30 s at 1C), explicit exchange, elements of degree 2.

**The coefficient of the surface** is not known from the test, so it is read from the cooling after the
discharge at 1C, between 300 s and 900 s of rest, when there is almost no heat: the distance to the
chamber falls as an exponential of 994 s, 831 s and 1029 s in the three cells, which with the heat
capacity of the model means 10.8, 12.9 and 10.5 W/(m²·K). The mean, 11.4, is used at every rate and for
every cell. The rate at which the cells warm in a discharge has no part in it. Only the ratio of the
coefficient to the heat capacity is measured, so an error in the heat capacity enters both.

## Result

Measured on 2026-12-25 with PyBaMM 26.12.1. Rise of the surface since the start of each discharge, in K;
the measured columns are the lowest and the highest of the three cells.

`DFN` with `ORegan2022`, the set measured on this type of cell with its thermal properties
and entropy:

| Rate | At 1/4, 1/2 and 3/4 of the model's discharge | Measured then | At the end of each | Measured |
| --- | --- | --- | --- | --- |
| C/2 | 3.0, 4.0, 5.1 | 2.4 to 3.0, 2.9 to 3.9, 3.4 to 4.6 | 9.5 | 6.8 to 8.8 |
| 1C | 7.7, 11.3, 13.8 | 6.3 to 7.5, 9.5 to 11.6, 11.4 to 14.2 | 20.7 | 15.5 to 19.2 |
| 1.5C | 12.0, 18.6, 23.1 | 10.4 to 12.1, 16.7 to 20.1, 20.8 to 25.3 | 31.9 | 25.9 to 31.7 |

| Rate | End (s) | Measured (s) | Heat (kJ) | Measured, about (kJ) | Voltage, mean and rms (mV) |
| --- | --- | --- | --- | --- | --- |
| C/2 | 6834 | 7090 to 7096 | 2.07 | 1.52 to 1.77 | +5, 44 |
| 1C | 3371 | 3549 to 3553 | 3.23 | 2.76 to 3.05 | +37, 66 |
| 1.5C | 2228 | 2363 to 2367 | 4.07 | 3.79 to 4.17 | +71, 94 |

The voltage is model minus measured, over the time both have. The heat measured is estimated from
the surface alone: what the cell stored plus what it lost at its own time constant.

What this says:

- **Over the first three quarters** of the discharge the model is within the three cells at 1C and
  1.5C, or up to 0.2 K above the warmest, and up to 0.5 K above it at C/2. The cells
  differ among themselves by up to 4.5 K.
- **At the end it is too warm at every rate**, by 9, 8 and 1 % of the rise of the warmest cell and 23,
  21 and 12 % of the mean one, in the order of the table.
- **It ends 4 to 6 % too soon.** From 4.186 V this set gives 4.6 to 4.7 Ah until the
  cut-off, and the cells gave 4.92 to 4.93 Ah. The voltage falls early, and in that last part
  the heat is at its largest.

`SPMe` instead of `DFN` lowers the rise at the end by less than 0.5 K. With `Chen2020`, whose set
has no entropy term, the cell lasts as long as the measured ones (7246, 3574 and 2350 s) and the voltage
is as close (rms 82, 74 and 75 mV), but in the middle of the discharge the rise is 5.3, 15.7 and 26.5 K:
35, 30 and 28 % above the warmest cell.

What was varied at 1C, with `SPMe` (rise at the end 20.4 K):

| Change | Rise at the end |
| --- | --- |
| Steps half as long (15 s) | 20.4 K |
| Heat capacity 15 % higher, and the coefficient with it | 18.3 K |

The second is about the heat capacity PyBaMM's lumped model takes from the same set, which fills the
volume of the cell with layers (60.6 J/K at 25 °C, against 52.8 J/K here). It would put the end at 1C
within the measured cells. It was not adopted: the mass it means, 75 g, is not that of the cell.

**Not settled here:** how much of the difference comes from the parameters of the electrochemistry, from the
heat capacity, which was not measured on these cells, and from the place of the thermocouple. The
accepted tolerance is therefore none: this is a comparison to read, and no test decides on it. The
next section, with another cell, tells the first two apart.

## Why it is too warm at the end

- **Reference:** Zeng, Guo, Ireland and Marco, data set
  [doi:10.17632/k86rymk5kn.2](https://doi.org/10.17632/k86rymk5kn.2), licence
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), read on 2026-12-26: an LG M50 cell with an
  optical fibre wound around it, which gives the temperature along the whole surface.

`surface.csv` is an extract of its file `C07_LGM50_data.mat`: the second discharge, at 3.15 A from the
charged cell, and the half hour of rest after it, one row in 20 s, with the mean over the fibre.
`make_surface.py` writes it.

```bash
python heat_balance.py                             # PyBaMM only, no FEM engine; seconds
```

The cooling after the discharge has a time constant of 496 s. With it the measured temperature gives the
heat of the cell divided by its heat capacity, at every instant. PyBaMM (`DFN`) gives the heat at the
measured temperature. The ratio is the heat capacity the cell would need; where the model has the right
heat, it is the same all along.

| Time (s) | Voltage, model minus measured (mV) | Heat capacity (J/K) | The same, with the measured voltage (J/K) |
| --- | --- | --- | --- |
| 600 | +22 | 44.8 | 62.1 |
| 1800 | +13 | 51.4 | 61.1 |
| 3000 | +7 | 52.9 | 59.4 |
| 4200 | -40 | 55.5 | 58.3 |
| 5200 | -135 | 60.4 | 57.5 |
| 5338, end of the model | -412 | 62.3 | 57.1 |

`ORegan2022`. The last column replaces the voltage of the model by the measured one in the heat.

One cause is clear, the other is possible:

- **The voltage falls too early.** The model ends at 5338 s and the cell at 5563 s, and the heat of
  the last part is one the cell did not give. With the measured voltage the heat capacity is nearly constant.
- **The heat capacity of the model may be low.** It has 52.8 J/K at 25 °C, by mass; the measured
  discharge asks for **57 to 62 J/K**, 8 to 18 % more, if the fibre reads the temperature of the surface. It
  may read less, which would explain that too: see the next section.

With `Chen2020`, which has no entropy term, it would take 76 to 83 J/K, far from what the mass gives.

What limits this: one cell and one rate; the mean of the surface stands for the mean of the cell, which
is a little warmer; the fibre and its glue add to the heat capacity, and may read less than
the surface; and the measured voltage is put in with the equilibrium voltage of the model.

**Decision (Jânio, 2026-12-26):** the model and the example keep 52.8 J/K. It comes from the mass of the
cell and not from a discharge, so the comparison above stays a prediction.

## Along and around the cell

The same fibre gives the temperature over the surface, and the model has one too: uniform heat, the
conduction of the layers and one coefficient on every face. `profile.csv` has the rise since the rest
before each discharge, in 12 bands of height and 12 sectors around the cell; `make_surface.py` writes it too.

```bash
python along_the_cell.py                           # needs the FEM engine and PyBaMM
```

Largest difference between bands of height, and twice the first harmonic around the cell, in K
(second discharge; the first gives the same within 0.15 K):

| Time (s) | Mean rise, measured | Along, measured | Along, model | Around, measured |
| --- | --- | --- | --- | --- |
| 900 | 2.9 | 0.37 | 0.03 | 0.4 |
| 2780 | 3.9 | 0.35 | 0.04 | 0.6 |
| 4170 | 4.5 | 0.38 | 0.05 | 0.6 |
| End: 5563, model 5315 | 7.1 | 0.40 | 0.10 | 1.0 |
| 600 s of rest | 2.6 | 0.28 | | 0.4 |

- **The surface is near one temperature:** at the end these differences are at most about 0.5 K from the mean,
  in a rise of 7 K.
- **Along the cell the model has less than it should**, 0.03 to 0.10 K against 0.35 to 0.44 K, and another
  shape: its two ends are the colder part, and in the cell the top is 0.2 K warmer than the bottom during the
  discharge and 0.15 to 0.2 K colder in the rest. More heat near the top and more cooling there
  would both be needed; the model has neither.
- **Around the cell**, where the model has no difference at all, one side is warmer and the other colder by 7
  to 8 % of the rise. It is the same side, and the same fraction, in both discharges and **in the
  rest, when there is no heat**. So neither the heat nor the tabs make it: with the conductivities of the
  model such a difference fades in about 6 s. A cooling that changes from side to side is not enough either:
  if it went from nothing to twice the mean, it would give 4 %. What is left is the fibre: glued outside, it
  is between the surface and the air, and where the contact is poorer it reads a smaller part of the
  rise. This is a deduction from the numbers, not something the data set says.

The bottom is taken to be where the fibre starts, as its end is given from the positive cap.

**What follows for the section above:** if the fibre reads less than the surface also in the mean, the heat
capacity found there is too high by the same fraction. A reading 10 % short would bring 57 to 62 J/K
down to 51 to 56 J/K, which includes the 52.8 J/K of the model. How much it reads short is not known.

## What was looked for

- The curves of O'Regan et al., *Electrochimica Acta* 425, 140700 (2022), which gives the set, were
  not found with a licence that lets them be copied here.
- A measured heat capacity of the whole cell: not found.
