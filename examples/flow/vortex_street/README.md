# A vortex street

A wire hums in the wind and the water behind a bridge pier turns in eddies for one reason: a flow that passes a round
body leaves vortices, now on one side, now on the other. Here is how often.

```bash
omphys run examples/flow/vortex_street/model.yaml   # some minutes; results in results/vortex_street/
```

## Data

The case 2D-2 of a benchmark by Schäfer and Turek (1996), with its own round numbers:

| Quantity | Symbol | Value |
| --- | --- | --- |
| Channel | | 2.2 × 0.41 m |
| Post, slightly below the middle | D | 0.1 m |
| Mean speed at the inlet, faster in the middle | U | 1 m/s |
| Fluid | ρ, μ | 1 kg/m³, 10⁻³ Pa·s |
| Reynolds number, ρ U D/μ | Re | 100 |

The fluid starts at rest and the inlet opens at once. Nothing shakes the flow: the post is 5 mm below the middle, and
that is enough.

## Against the published values

| | Published, converged | Omphys, this model | Difference |
| --- | --- | --- | --- |
| Strouhal number, D f/U: the rhythm | 0.302 | 0.288 | −5 % |
| Drag, largest coefficient | 3.227 | 3.17 | −2 % |
| Lift, largest coefficient | 0.987 | 0.80 | −19 % |

Those of Omphys are means over the last three periods, when the swing has grown.

**This model is made to be seen, not to be exact**: its cells (10 mm at the post) and its steps (20 ms) are large, so
that it ends in minutes. The lift is what suffers most. With smaller ones Omphys reaches the published values within
0.05 %: [`benchmarks/validation/cylinder_vortex_shedding`](../../../benchmarks/validation/cylinder_vortex_shedding/README.md)
has the study and the sources.

## What to look at

- *Play* the speed of the flow. For about a second and a half the wake is almost straight; then it starts
  to swing, and does not stop.
- The pressure shows each vortex as a dark spot that travels with the flow.
- `shedding_flow_boundaries.csv` has the force on the post in time: `force_y` swings once for each pair of vortices,
  `force_x` twice.
- **A slower flow**: change the `1.5[m/s]` of the inlet to `0.3[m/s]` (Reynolds number 20). The swing disappears:
  two eddies stay still behind the post.
