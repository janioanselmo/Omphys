# Hydrogen diffusion with an Arrhenius diffusivity in a temperature gradient

- **Reference:** the exact (manufactured) solution, and FESTIM, open source (Apache-2.0);
  citation below. Everything in this case is public.
- **Question:** does `species_transport`, with a diffusivity that follows Arrhenius' law of the
  temperature solved by `heat_transfer`, give the error that FESTIM publishes on the same mesh?

## Problem

"Simple diffusion with varying temperature" of the FESTIM V&V book
([page](https://festim-vv-report.readthedocs.io/en/latest/verification/mms/simple_temperature.html)):
unit square, stationary, T = 300 K + x·(1 K/m), D = 2 exp(−2 eV / k_B T) m²/s with
k_B = 8.6173303e-5 eV/K. The source and the concentration on the boundary are those of
c = 1 + 2 x² + 3 y² (mol/m³ here, H/m³ in the book: the problem is linear, so only the unit
changes). D is about 5e-34 m²/s, which also tests the solver's scaling.

In Omphys the temperature is not given: `heat_transfer` solves it, and the source `diffusion`
reads it (`D0*exp(-E_kB/temperature)`).

## Settings in each code

| | FESTIM 1.4.2 | Omphys |
| --- | --- | --- |
| Elements | P1 | P1, concentration and temperature |
| Mesh | `UnitSquareMesh(n, n)`, n = 25, 50, 100 (the book's) | the same triangles, by Gmsh (`make_mesh.py`) |
| Temperature | given expression | solved by `heat_transfer` |

## Open reference: FESTIM (ADR 0054)

**FESTIM**: R. Delaporte-Mathurin, J. Dark, G. Ferrero, E. A. Hodille, V. Kulagin, S. Meschini,
"FESTIM: An open-source code for hydrogen transport simulations", *International Journal of
Hydrogen Energy* 63, 786–802, 2024,
[DOI 10.1016/j.ijhydene.2024.03.184](https://doi.org/10.1016/j.ijhydene.2024.03.184). The case:
R. Delaporte-Mathurin, J. Santana, V. Kulagin, *FESTIM V&V book*, MIT, 2024,
[hdl 1721.1/156690.3](https://hdl.handle.net/1721.1/156690.3).

Where each FESTIM number comes from:

- **"printed in the book"**: the output `L2 error: 8.33e-05` of that page, read on 2026-12-23.
- **"run here"**: FESTIM 1.4.2 itself (the book's series, 1.4), run by
  `reference_open/solve_festim.py` in an environment of its own.

The book measures the distance from c_h to the P1 projection of c, not to c. Both are given
([`comparison_open.md`](reference_open/comparison_open.md)); for Omphys the first follows from the
second and the projection's own error (`projection_error` in `compare.py`).

## Result

Measured 2026-12-23, the book's measure of the L2 error:

| Squares | Omphys | FESTIM, run here | FESTIM, printed in the book |
| --- | --- | --- | --- |
| 25 x 25 | 1.332146e-3 | 1.332147e-3 | |
| 50 x 50 | 3.330331e-4 | 3.330331e-4 | |
| 100 x 100 | 8.325806e-5 | 8.325806e-5 | 8.33e-5 |

- **No discrepancy:** Omphys rounds to the published 8.33e-5, and agrees with the run of FESTIM
  to 4e-9 (relative) on every mesh. The convergence rate is 2.00, as expected of P1.
- The rerun of FESTIM reproduces the book's printed number, so it stands for the published one
  on the other two meshes.
- **How independent this is:** both codes come from the FEniCS family (FESTIM 1.4 on the legacy
  DOLFIN 2019.1, Omphys on dolfinx 0.11) and use the same elements on the same mesh, which is why
  they agree so closely. The check of the equations is the exact solution; FESTIM checks the
  setting up of the case and its published figure.
- `mpirun -n 2` gives the same squared errors to 5e-10 (relative).

## Regenerate

```bash
# Omphys, in the FEM environment (about a minute); PROCESSES=2 for mpirun -n 2
bash benchmarks/validation/hydrogen_thermal_diffusivity_reference/run_variants.sh
# FESTIM, in its own environment (hydrogen_permeation_reference/reference_open/environment-festim.yml)
python benchmarks/validation/hydrogen_thermal_diffusivity_reference/reference_open/solve_festim.py
# The table
uv run --group reference python \
    benchmarks/validation/hydrogen_thermal_diffusivity_reference/reference_open/compare.py --from-runs
```

FESTIM's side is not in the weekly `open-reference.yml`: it needs conda.
