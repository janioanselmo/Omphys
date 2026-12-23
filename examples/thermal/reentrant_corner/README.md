# Re-entrant corner with local mesh refinement

Steady conduction in an L-shaped plate (a 2 m square without one quarter). At
the inner corner the temperature gradient is unbounded, so a uniform mesh spends
its cells in the wrong place; `mesh.refinements` (see "Local refinement" in the
model file reference) puts them at the corner: 1 mm there, growing to 10 cm at a
distance of 1 m.

```yaml
mesh:
  max_size: 0.1 m
  refinements:
    corner:
      box: [[-1 mm, -1 mm], [1 mm, 1 mm]]
      size: 1 mm
      transition: 1 m
```

```bash
omphys run examples/thermal/reentrant_corner/model.yaml   # results in results/reentrant_corner/ next to the model
```

## Exact solution

With r the distance to the corner and φ the angle from the diagonal opposite to
the notch, the temperature given on the outer sides is that of

```text
T = 300 K + 100 K (r / 1 m)^(2/3) cos(2φ/3)
```

which is harmonic and 300 K on the two faces of the notch. Its gradient grows as
r^(-1/3) towards the corner.

- `near_corner`, at (1 cm, 1 cm): 305.848 K.
- `dirichlet_energy`, ∫ |∇T|² dA: 18362 K². The discrete value exceeds it by the
  square of the error of the gradient, up to the interpolation of the
  temperature on the outer sides.

## Results

This model (4670 cells, 2414 unknowns, P1) gives 305.836 K at `near_corner` and
18371 K² for `dirichlet_energy`. Errors relative to the exact solution, against
uniform meshes of the same plate:

| Mesh | Unknowns | Error of T (L2) | Error of ∇T (L2) |
| --- | --- | --- | --- |
| uniform, 0.1 m | 399 | 3.8e-3 | 6.7e-2 |
| uniform, 0.05 m | 1482 | 1.6e-3 | 4.4e-2 |
| uniform, 0.025 m | 5706 | 6.4e-4 | 2.8e-2 |
| **this model** | **2414** | **1.4e-4** | **1.4e-2** |

Refining uniformly, the error of ∇T falls only as N^(-1/3) with the number of
unknowns N; refining the corner along with the rest, as N^(-1/2), the best rate
of these elements in 2D. `modules/heat/tests/integration/test_heat_mesh_refinement.py`
checks both.
