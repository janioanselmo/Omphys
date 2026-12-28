# Permeation of hydrogen through a slab, with and without a trap

- **Reference:** the series of transient permeation, and FESTIM, open source (Apache-2.0);
  citation below. Everything in this case is public.
- **Question:** does `species_transport` give the downstream flow of FESTIM and of the series,
  with the trapped hydrogen written as a second species that does not move, and with the source
  `immobile_exchange`?

## Problem

"Effective diffusivity regime" of the FESTIM V&V book
([page](https://festim-vv-report.readthedocs.io/en/latest/verification/mes/tmap_1da.html)), which
takes it from TMAP7's V&V report (J. Ambrosek, INEEL/EXT-04-01657, 2008, case Val-1da,
[DOI 10.2172/952009](https://doi.org/10.2172/952009)). A slab of 1 mm at 1000 K, empty at t = 0;
hydrogen held at c0 on one face and at zero on the other; one kind of trap:

```text
d(c_m)/dt = div(D grad c_m) - r      c_m: mobile,  c_t: trapped
d(c_t)/dt = r,   r = k c_m (n - c_t) - p c_t
```

| | Value at 1000 K | In the book |
| --- | --- | --- |
| D | 1.8655e-8 m²/s | 1.9e-7 exp(−0.2 eV / k_B T) |
| c0 | 8.8072e-3 mol/m³ | √(1e5) · 2.9e-5 exp(−1 eV / k_B T) · 1.0525e5 |
| n | 105.25 mol/m³ | 1e-3 of 6.3382e28 atoms/m³ |
| k | 1.5513e6 m³/(mol·s) | 1.58e7 / N_A · exp(−0.2 eV / k_B T) |
| p | 9.1247e7 1/s | 1e13 exp(−1 eV / k_B T) |

Trapping and detrapping are far faster than diffusion, so the flow follows the slab without
traps with D replaced by D / (1 + k n / p) = 6.688e-9 m²/s:
J = (D c0 / L) [1 + 2 Σ (−1)^m exp(−m² π² D_eff t / L²)]. This series is an approximation with
the trap and exact without it, so the slab is also run without the trap (not in the book).
The book's text defines τ = L² / (2π² D_eff); its code uses L² / (π² D_eff), the correct one.

**Difference from the book:** `model.yaml` uses r = k c_m n − p c_t. At most 1.5e-4 of the traps
fill, so the saturation it drops is small; it is measured below. The reason is under "What this
case found".

## Settings in each code

| | FESTIM 1.4.2 | Omphys |
| --- | --- | --- |
| Elements | P1 | P1 |
| Mesh, step | 99 cells, 0.5 s (the book's); 198, 0.25 s; 396, 0.125 s | the same |
| Time scheme | backward Euler | backward Euler |
| Flow at each instant | `DerivedQuantities` | `output.boundary_series`, every 0.5 s in one run |
| Trapped hydrogen | its own trap equation, full rate | a second `species_transport`, diffusivity 1e-30 m²/s, solved together (`monolithic`) |
| Flow | −D grad c · n on the face | consistent (`molar_flow`) |

## Open reference: FESTIM (ADR 0054)

**FESTIM**: R. Delaporte-Mathurin, J. Dark, G. Ferrero, E. A. Hodille, V. Kulagin, S. Meschini,
"FESTIM: An open-source code for hydrogen transport simulations", *International Journal of
Hydrogen Energy* 63, 786–802, 2024,
[DOI 10.1016/j.ijhydene.2024.03.184](https://doi.org/10.1016/j.ijhydene.2024.03.184). The case:
R. Delaporte-Mathurin, J. Santana, V. Kulagin, *FESTIM V&V book*, MIT, 2024,
[hdl 1721.1/156690.3](https://hdl.handle.net/1721.1/156690.3).

**Where the FESTIM numbers come from:** the book's page has a figure and no numbers. Every FESTIM
number here is from FESTIM 1.4.2 itself (the book's series, 1.4), run by
`reference_open/solve_festim.py` with the book's parameters, in an environment of its own.

Measured 2026-12-23, the Omphys side again on 2026-12-28; all differences over the steady flow, 1.643001e-7 mol/(m²·s). Full tables in
[`reference_open/comparison_open.md`](reference_open/comparison_open.md):

| Largest difference, 10 s to 100 s | Coarse | Middle | Fine |
| --- | --- | --- | --- |
| Without trap, Omphys − series (exact) | 2.4e-2 | 1.2e-2 | 6.2e-3 |
| Without trap, FESTIM − series (exact) | 2.4e-2 | 1.2e-2 | 6.2e-3 |
| Without trap, Omphys − FESTIM | 5.5e-5 | 1.3e-5 | 3.3e-6 |
| With trap, Omphys − series (approximate) | 8.5e-3 | 4.3e-3 | 2.2e-3 |
| With trap, FESTIM − series (approximate) | 8.4e-3 | 4.4e-3 | 2.2e-3 |
| With trap, Omphys − FESTIM | 1.1e-4 | 4.4e-5 | 2.9e-5 |
| With trap, `immobile_exchange` − FESTIM | 7.4e-5 | 2.0e-5 | 5.1e-6 |
| Traps that fill, `immobile_exchange` − FESTIM | 5.4e-4 | 1.4e-4 | 3.6e-5 |

The last two rows (2026-12-24) are the full rate in both codes: the source `immobile_exchange` of
`species_transport` (ADR 0061), on the case above and on one that is not in the book, with few
traps that release slowly (n = 0.02 mol/m³, p = 1000 1/s): 93 % of them fill at the upstream face.
Both differences fall four times per mesh, and `mpirun -n 2` gives the same flows to 3e-12.

- **The whole curve in one run** (2026-12-28): Omphys used to run seven steps, one per instant
  compared, since a flow was kept only at the end of a step. With `output.boundary_series` one step
  of 100 s gives it every 0.5 s. The flows at the seven instants are the same to the last digit
  (to 2e-11 of the steady flow in the two runs with steps of 0.02 s). The curve shows what the
  seven instants, from 10 s on, leave out: the largest distance from the series comes earlier, at
  3 s without the trap (2.5e-2, 1.4e-2 and 7.7e-3 on the three meshes) and at about 8 s with it
  (1.1e-2, 5.7e-3 and 3.0e-3). FESTIM's committed results have the seven instants only.
- **No discrepancy.** Both codes approach the series at first order, the order of backward Euler,
  with the same error.
- Without the trap, what separates the codes falls four times per mesh: it is the way each one
  computes the flow through the face.
- With the trap it levels off near 3e-5. That is the dropped saturation: the full rate changes
  Omphys's own flow by 6e-6 at 10 s to 2.6e-5 at 30 s (99 cells, 0.02 s steps).
- **How independent this is:** FESTIM 1.4 runs on the legacy DOLFIN 2019.1 and Omphys on dolfinx
  0.11, two generations of the FEniCS family, with the same elements and time scheme. The
  independent check of the equations is the series without the trap.
- `mpirun -n 2` gives the same flows to 2e-8 of the steady flow.

## What this case found

1. **The full trapping rate stalls Newton's method at the book's step.** With
   r = k c_m (n − c_t) − p c_t and 0.5 s steps the run stops at the second step ("Newton's method
   did not converge (PETSc reason -5)"). The product k c_m c_t makes the residual rise after a
   correct Newton step, and the backtracking line search then accepts only tiny steps. In a
   scratch copy of the core with the line search off (`snes_linesearch_type: basic`) the same
   model ran in 422 iterations for 201 solves. There is no such setting in a model file. With the
   line search, steps of 0.1, 0.05 and 0.02 s converge (tried up to 10 s), the longer ones slowly (up to 292 iterations
   in one solve at 0.1 s, 20 at 0.02 s). A state variable avoids it: see item 2.
2. **A state variable gave a wrong flow, without a warning; corrected on 2026-12-23** (ADR 0042).
   Trapped hydrogen is an ODE at every point, which `state_variables` is made for. The first
   `coupling: implicit` let almost nothing through the slab (about 1e-59 instead of
   1.6e-7 mol/(m²·s)): the species' equation read the rate at the end of the step while the
   variable advanced with the mean of its coefficients over it. Now the variable takes the
   step's time scheme and is solved with the species at every point. Scaling k and p together,
   which keeps their ratio (flow at 20 s, 0.5 s steps, mol/(m²·s)):

   | p Δt | Two species | State variable, before | State variable, 2026-12-23 |
   | --- | --- | --- | --- |
   | 0.046 | 9.142129e-8 | 9.12e-8 | 9.142129e-8 |
   | 0.46 | 7.772749e-8 | 7.64e-8 | 7.772749e-8 |
   | 46 | 7.693931e-8 | 1.6e-16 | 7.693931e-8 |
   | 4.6e7 (this case) | 7.693553e-8 | 2.2e-59 | 7.693553e-8 |

   (Before: p Δt 1 % smaller.) Over the whole run the two agreed to 1.4e-9 of the steady flow, with one
   global unknown per node instead of two. Since 2026-12-24 the exchange is integrated at the
   nodes (item 4), another rule than the second species': on the coarse mesh they differ by up
   to 1.5e-4 of the steady flow (`state_variable`), an error of the mesh and not of the balance.
   The full rate, which stalls the two-species model at this step (item 1), runs too
   (`state_full_rate`) and is closer to FESTIM than the two-species model with the linear rate
   (at most 7.4e-5 of the steady flow instead of 1.1e-4).
3. **A species cannot have zero diffusivity**, so the trapped one gets 1e-30 m²/s. The source
   `immobile_exchange` needs neither that nor the rate written twice.
4. **Traps that fill showed a sink in the state variable** (2026-12-24). A variable kept at the
   nodes and read at the quadrature points takes (exact − interpolated) c_t / Δt from the species
   in every step, also at the steady state. With the traps that fill, the first
   `immobile_exchange` was 2.9e-2 of the steady flow below FESTIM on the coarse mesh, 1.5e-2 and
   7.4e-3 on the others. It now integrates the exchange at the nodes, and the sink is gone. An
   exchange written by hand with `state_variables` had it too: 0.969 of the steady flow at 100 s
   on the coarse mesh, where FESTIM gives 0.995. Since 2026-12-24 it takes the same rule, and
   gives the numbers of `immobile_exchange` to the last digit. In the book's case the variable is almost linear
   in c_m, so it does not show there.

## Regenerate

```bash
# Omphys, in the FEM environment (a few minutes); PROCESSES=2 for mpirun -n 2
bash benchmarks/validation/hydrogen_permeation_reference/run_variants.sh
# FESTIM, in its own environment, never Omphys's (a few minutes)
micromamba create -f benchmarks/validation/hydrogen_permeation_reference/reference_open/environment-festim.yml
micromamba run -n festim-reference python \
    benchmarks/validation/hydrogen_permeation_reference/reference_open/solve_festim.py
# The tables, with plain Python
uv run python \
    benchmarks/validation/hydrogen_permeation_reference/reference_open/compare.py --from-runs
```

FESTIM's side is not in the weekly `open-reference.yml`: it needs conda.
