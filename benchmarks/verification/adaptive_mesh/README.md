# Adaptive mesh against exact solutions

Does `mesh.adaptive` (ADR 0062) recover the best rate at a singularity, and how close is
its estimated error to the true one?

`adaptive_cases.py` has the scalar models and their exact solutions, some with the physics
on part of the regions, `elastic_cases.py` those of linear elasticity, `chain_cases.py`
several physics (Joule heating and thermal expansion, one way and both ways, in 2D, 3D and
axisymmetric, and close to a thermal runaway) and `curved_cases.py` heat conduction between
circles, cylinders and spheres, where the new nodes follow the walls (`-followed`: the cells do too); the integration tests
use short versions of them. `run_study.py` runs the whole study, by hand:

```bash
python benchmarks/verification/adaptive_mesh/run_study.py            # every case
python benchmarks/verification/adaptive_mesh/run_study.py corner-1   # one
```

The error is in the energy norm, `error ~ N^-rate` with `N` the unknowns, over the second
half of the rounds. The best rate is `p/d`, with `p` the degree and `d` the dimension.
Efficiency is the estimated over the true error. The results of 2026-12-23, 2026-12-24 and 2026-12-27 are in
[ADR 0062](../../../docs/adr/0062-adaptive-mesh-refinement.md).

`run_optimize.py` compares runs with and without `mesh.optimize` in 3D: unknowns, true error and
time to the same target.

`transient_cases.py` and `run_transient.py` do the same for one mesh that serves a whole
transient step, for each physics and for Joule heating and thermal expansion together: the
estimate as the time step gets shorter, and the cost against uniform meshes.
The results are in [ADR 0071](../../../docs/adr/0071-one-adaptive-mesh-for-a-transient-step.md).

```bash
python benchmarks/verification/adaptive_mesh/run_transient.py estimate
python benchmarks/verification/adaptive_mesh/run_transient.py cost          # or cost layer-1
```

The solution with four quadrants is from R. B. Kellogg, "On the Poisson equation with
intersecting interfaces", *Applicable Analysis* 4 (1974) 101-129.
