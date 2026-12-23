# Two halves of a wall, two Omphys runs

A wall of steel and aluminium, hot on the left and cooled by water on the right, cut at the
joint. Each half is a model of its own, run by its own `omphys run`; the two exchange the
temperature and the heat flow of the joint through [preCICE](https://precice.org) (ADR 0053).
One model of the whole wall would do the same with less work: the example shows the coupling,
with an answer that is easy to check.

preCICE is not installed with Omphys; see
[Co-simulate with another program](https://janioanselmo.github.io/Omphys/how-to/co-simulate-with-precice.html).
Start both halves; each waits for the other:

```bash
cd examples/cosim/two_slabs
(cd steel && omphys run model.yaml) &
(cd aluminium && omphys run model.yaml)
wait
```

The results are in `steel/results/two_slabs_steel/` and
`aluminium/results/two_slabs_aluminium/`.

## Data (illustrative)

| Quantity | Steel | Aluminium |
| --- | --- | --- |
| Thickness | 10 mm | 10 mm |
| Thermal conductivity | 15 W/(m·K) | 40 W/(m·K) |
| Density | 8000 kg/m³ | 2700 kg/m³ |
| Specific heat | 500 J/(kg·K) | 900 J/(kg·K) |
| Outer face | held at 380 K | h = 2000 W/(m²·K), water at 290 K |

Both start at 300 K.

## The coupling

- **Steel**, the worse conductor, takes the temperature of the joint and gives the heat flow
  per area; **aluminium** takes the flow and gives the temperature.
- The nodes of the two meshes do not match at the joint (1 mm and 1.5 mm); a radial basis
  function mapping carries the data.
- `serial-implicit`: each 5 s window is solved again until the temperature and the flow of the
  joint no longer change.

## Steady state

Three thermal resistances in series:

```text
q = (380 K - 290 K) / (L/k_steel + L/k_aluminium + 1/h) = 63.53 kW/m²
T_joint = 380 K - q L/k_steel = 337.647 K        T_cold = 290 K + q/h = 321.765 K
```

At t = 300 s both halves give 337.6471 K at the joint and 321.7647 K on the cold face: the
steady state, to the digits shown.
`modules/cosim/tests/integration/test_cosim_examples.py` runs this example and checks it;
`test_two_participants.py`, in the same folder, compares two halves with one run of the whole
at every instant.
