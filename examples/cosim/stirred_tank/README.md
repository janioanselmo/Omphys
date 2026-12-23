# Plate quenched in a stirred tank

A steel plate at 90 °C is put in a small tank of stirred water at 20 °C, and the water warms
up as the plate cools. Omphys solves the plate (`model.yaml`); the water is another program,
`tank.py`, that knows nothing of Omphys. The two are coupled by
[preCICE](https://precice.org) (ADR 0053). To couple a program of yours, start from `tank.py`.

preCICE is not installed with Omphys; see
[Co-simulate with another program](https://janioanselmo.github.io/Omphys/how-to/co-simulate-with-precice.html).
Start both programs in this folder; each waits for the other:

```bash
cd examples/cosim/stirred_tank
omphys run model.yaml &
python tank.py
wait
```

The plate's results are in `results/stirred_tank_plate/`; the water's temperature is in
`water.csv`.

## Data (illustrative)

| Quantity | Symbol | Value |
| --- | --- | --- |
| Half-thickness of the plate | L | 10 mm |
| Height of the plate | H | 40 mm |
| Thermal conductivity | k | 15 W/(m·K) |
| Density | ρ | 8000 kg/m³ |
| Specific heat | c_p | 500 J/(kg·K) |
| Heat transfer coefficient | h | 2000 W/(m²·K) |
| Water, per metre of plate (one side) | C | 0.8 kg × 4180 J/(kg·K) = 3344 J/K |

## The coupling

- The plate gives the heat that leaves through each node (`nodal: true`, in W). The mapping is
  *conservative*: the single vertex of the water receives the sum, the whole heat flow.
- The water gives its temperature, which every node of the plate reads as the
  `external_temperature` of its convection.
- Each window of 0.5 s is solved until the water's temperature no longer changes.

## Exact solution

With Bi = hL/k = 1.333, m = C/(ρ c_p L H) = 2.09 (the water's heat capacity over the
plate's) and Fo = kt/(ρ c_p L²):

```text
T(x, t) = T∞ + Σₙ cₙ cos(λₙ x/L) exp(−λₙ² Fo)        in the plate
Tw(t)   = T∞ + Σₙ cₙ bₙ exp(−λₙ² Fo),  bₙ = −sin λₙ/(m λₙ)    in the water
λₙ sin λₙ = Bi (cos λₙ − bₙ)
T∞ = (T_plate + m Tw,0)/(1 + m) = 315.80 K
```

With P1 elements of 1 mm and steps of 0.5 s (Crank-Nicolson) the plate, at its middle and at
its face, stays within 0.03 K of the series, and the water within 0.06 K, for a start 70 K
apart. With `scheme: backward_euler` the differences are 0.4 K and 0.1 K. Most of the water's
difference comes from the first two steps, which Omphys always solves with backward Euler: the
flow it gives there is that of the end of the window and not its mean.
`modules/cosim/tests/integration/test_cosim_examples.py` runs both programs and checks them
against this solution.
