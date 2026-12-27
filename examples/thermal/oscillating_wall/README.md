# Wall whose temperature oscillates, with an adaptive mesh

A steel block, 30 cm by 30 cm, whose left wall goes up and down by 10 K every 10 minutes. Heat
enters and leaves through that wall, and only the first centimetres notice: the cells are needed
there. `mesh.adaptive` finds it out: it solves the whole step, splits the cells where the error,
summed over the time, is, and solves the step again (see "Adaptive refinement" in the model file
reference).

```yaml
mesh:
  max_size: 5 cm
  adaptive:
    target_energy_error: 0.15
```

```bash
omphys run examples/thermal/oscillating_wall/model.yaml   # results in results/oscillating_wall/ next to the model
```

The target is the error of the **mesh**. That of the time steps is not estimated, and the run
says so: compare with a shorter `span.step`.

## Exact solution

In a thick block, in the periodic regime (over 30 cm the oscillation falls to 2e-5 of that of the
wall),

```text
T = 300 K + 10 K exp(-x/d) cos(2 pi t/P - x/d),   d = sqrt(k P/(pi rho c)) = 2.764 cm
```

with P = 600 s. The block starts with it at t = 0.

## Results

Five meshes, from 90 to 675 cells. The estimated error of the last one is 0.107, below the target
of 0.15; that of the first was 0.534.

| `below_wall`, 2 cm deep | Model (K) | Exact (K) |
| --- | --- | --- |
| t = 150 s | 303.259 | 303.211 |
| t = 300 s | 296.389 | 296.365 |
| t = 450 s | 296.757 | 296.789 |
| t = 600 s | 303.622 | 303.635 |

The largest difference over the period is 0.05 K, 1 % of the amplitude at that depth (4.85 K).
