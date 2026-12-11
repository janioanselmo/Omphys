# Pulsed-electric-field flow chamber (COMSOL, private reference)

- **Reference:** a COMSOL Multiphysics 6.4 model of the author (unpublished research). Its
  values and exported tables are **not in the repository** until the author decides what may
  be published: this folder holds the Omphys model with every value as a parameter, a
  template of the parameter file, and the scripts that build, run and compare. Results of the
  comparison are reported to the author, not committed.
- **Question:** on a plane channel between parallel-plate electrodes, with a laminar flow
  and the duty-cycle-averaged Joule heating of a pulse train, do Omphys's electric field,
  outlet temperatures and energy balance agree with COMSOL over the transient that a fluid
  particle sees while crossing the channel, for several voltages, flow rates and repetition
  rates?

The case is specific; the code is not. Everything here uses generic Omphys features
(`electric_currents`, the `pde` physics, `heat_transfer` with advection, `joule_heating`
with a duty factor, parameters and `omphys sweep`, probes).

## Problem

Plane 2D channel (x along the flow, y across the gap), length `L_channel`, height
`H_channel` (= electrode gap), width out of the plane `W_channel`:

```text
             electrode_hv (potential V_applied; cooled: h_cool, T_coolant)
          +---------------------------------------------------------------+
 inlet -> |  u(y) = 6 u_mean y (H - y) / H^2  (fully developed, prescribed) | -> outlet
 T_inlet  |  Q_j = sigma (V/H)^2 w_pulse f_rep  (pulse train averaged)      |    (no condition)
          +---------------------------------------------------------------+
             electrode_ground (0 V; cooled: h_cool, T_coolant)
```

- **Electric currents** (stationary): potential `V_applied` on `electrode_hv`, ground on
  `electrode_ground`, insulated inlet and outlet; the field is uniform, `V/H`.
- **Temperature** (transient, from `T_inlet` to the residence time
  `t_res = L W H / Q`), written in the generic `pde` physics (coefficient form):

  ```text
  rho c_p dT/dt + rho c_p u(y) dT/dx - div(k grad T) = sigma (V/H)^2 w_pulse f_rep
  ```

  with `T = T_inlet` on the inlet, `-n·(-k grad T) = h_cool (T_coolant - T)` on both
  electrodes and no condition on the outlet. `u_mean = Q / (W H)`.
- **Cases:** a zip sweep of (`V_applied`, `f_rep`, `Q`), one point per reference case.
- **Stage 2a** writes the same equation with the physics instead of the `pde`
  (`model_heat_transfer.template.yaml`): `heat_transfer` with an `advection` source (the
  same parabola, SUPG on; ADR 0040) and the `joule_heating` coupling with
  `duty_factor: w_pulse f_rep`, the source coming from the solved potential. Its inlet is
  either the Dirichlet one or Danckwerts's, a `convection` condition with
  `h = ρ c_p u(y)` and `T_inlet` (the conductive inflow equals ρc_p u (T_inlet − T), the
  reference's "Inflow" condition).

Differences from the reference model, known in advance:

| | COMSOL | Omphys (stage 1) |
| --- | --- | --- |
| Flow | laminar Navier–Stokes, uniform ("plug") inlet velocity | fully developed Poiseuille profile prescribed by an expression |
| Inlet temperature | "Inflow" (Danckwerts) condition | Dirichlet `T = T_inlet` |
| Joule source | σ\|E\|² × duty from the solved field | σ(V/H)² × duty as a constant (the field is uniform) |
| Temperature element | P1 on a mapped quadrilateral mesh | P1 or P2 triangles, two sizes |
| Time scheme | BDF (order ≤ 2) | Crank–Nicolson, two steps |

The plug inlet develops into the parabola within a short entrance length; the
Danckwerts inlet sits slightly above `T_inlet`. Both are listed in the comparison.

## Files

| File | What |
| --- | --- |
| `model.template.yaml` | the Omphys model of stage 1 (`pde`); every value is a `$parameter` |
| `model_heat_transfer.template.yaml` | the model of stage 2a (`heat_transfer` + `joule_heating`) |
| `parameters.template.yaml` | names and units of the parameters and of each case (no values) |
| `parameters.local.yaml` | **git-ignored** (`*.local.yaml`): the values, and the reference table paths |
| `build_models.py` | writes `runs/<variant>.yaml`: the template with `parameters` and the case `sweep` |
| `run_variants.sh` | builds, sweeps every variant (`--jobs 2`), compares |
| `compare.py` | stage 0, stage 1 and E3 comparison; skips cleanly without the private data |

Numerical variants (in `build_models.py`): stage 1, temperature P1 and P2 on triangles
of `max_size` 0.1 mm and 0.05 mm with Δt = 0.01 s, and P2, 0.05 mm with Δt = 0.005 s;
stage 2a (`ht_*`), P1 0.1 mm and 0.05 mm and P2 0.05 mm with SUPG and the Danckwerts
inlet (`_dw`), P1 0.1 mm with SUPG and the Dirichlet inlet, and P2 0.05 mm without SUPG
(`ht_p2_h50_nosupg`, the discrete problem of `p2_h50`). The potential is P2.

## Running

In the FEM environment, with the private reference folder:

```bash
cp parameters.template.yaml parameters.local.yaml    # then fill in the values
export OMPHYS_THESIS_DATA=/path/to/reference/folder
bash run_variants.sh                                 # or: bash run_variants.sh p1_h100
```

`compare.py` prints its tables and writes `results/comparison.md` (git-ignored). Without
`OMPHYS_THESIS_DATA` or `parameters.local.yaml` it prints `skipped` and exits with 0.
With `OMPHYS_COMSOL_E3` set to the folder of the E3 tables (below), it also compares each
variant with them.

## Quantities compared

**Stage 0** (no physics):

- the reference's field (mean and maximum), Joule source, field above a threshold and
  mean velocity against `V/H`, `σ(V/H)² w f`, `max(V/H − E_threshold, 0)`, `Q/(W H)`; the
  Omphys field from the electrode current, `I / (σ L)`;
- the cell-scale pulse train `V(t) = (V/H) d gate(t)` of the reference, written in the
  Omphys expression language (each edge a smoothed step with continuous second derivative,
  clamped with `min`/`max`) and evaluated by Omphys's expression checker near every pulse
  and on every 1000th instant elsewhere (the same polynomial in NumPy covers every instant).
  Tolerance 1e-9 relative (the same formula).

**Stage 1** (each variant, each case), against the reference macro time series at every
output time:

- the flow-weighted outlet temperature `∫ u T dy / ∫ u dy` (line probe of 201 points on
  the outlet, Simpson's rule, with the prescribed parabola), its rise above the inlet, the
  mean outlet temperature and the largest temperature of the field; errors as a fraction of
  the reference rise at `t_res`;
- the energy balance of the last time step, consistent with Crank–Nicolson (boundary
  flows at the half step, storage from the exact integral of the field at both ends,
  advection as the outlet integral of ρc_p u T, exact for a divergence-free velocity);
- the ratios of the rise between cases.

Provisional tolerances (author's decision D10, until the reference's own spread is
exported): rise and flow-weighted outlet temperature at `t_res` within 1 % of the rise, RMS
in time within 1 %, largest temperature within 2 %, ratios between cases within 0.5 %,
energy balance closed to round-off.

**E3** (the reference's own spread). The reference model was re-solved in COMSOL (copies
of the model, never the originals; through the `mph` package; tables kept out of the
repository with the other reference data), one table per case and variant
(`<variant>_<case>.csv`: time, mean inlet, mean and flow-weighted outlet temperature,
rise, largest temperature, mean temperature):

| COMSOL variant | inlet velocity | mesh (quadrilaterals) | relative tolerance |
| --- | --- | --- | --- |
| `v13` | uniform (as the reference) | the reference's | the reference's (0.01) |
| `dev_m1_r2` | fully developed parabola | the reference's | 0.01 |
| `dev_m1_r6` | fully developed parabola | the reference's | 1e-6 |
| `dev_m2_r6` | fully developed parabola | 2× finer each way | 1e-6 |
| `dev_m4_r6` | fully developed parabola | 4× finer (one case) | 1e-6 |
| `plug_m2_r6` | uniform | 2× finer | 1e-6 |

The comparison against E3 is at every output time, for the flow-weighted outlet
temperature, its rise above the mean inlet temperature and the largest temperature,
against `dev_m2_r6`, within max(spread(t), 0.02 K), the spread being
|`dev_m1_r2` − `dev_m2_r6`| at that time (plan of the benchmark, stage 2a).

## Result

Comparison run locally; the absolute numbers were reported to the author and stay out of
the repository with the reference data. Below, errors are fractions of each case's rise
or kelvin differences, which give none of the reference's values.

- **Stage 0:** field, Joule source and pulse train within 3e-12.
- **Stage 1 against the published reference (v1.3):** Omphys sits 1.9–3.1 % of the rise
  above it at `t_res`, converged in mesh and step (< 0.1 %), energy balance closed.
- **E3 explains the whole gap: it is numerical, in the reference.** Re-solved with its own
  uniform inlet on a 2× finer mesh at a tolerance of 1e-6 (`plug_m2_r6`), the reference
  moves up by 2.4–3.1 % of the rise in the outlet temperature (2.7–3.3 % in the rise,
  3.2–3.5 % in the largest temperature); most of it is the relative tolerance 0.01 of its
  time stepping. The uniform inlet itself adds only 0.4–0.6 % of the rise over the
  developed one (`plug_m2_r6` against `dev_m2_r6`). Convergence of the reference, checked
  in all seven cases with a mesh 4× finer each way (400 × 160, tolerance 1e-6), at every
  output time: the developed-inlet model moves by at most 0.035 K (0.08 % of the rise),
  the uniform-inlet one by at most 0.074 K (0.20 %). The published run is the only one
  that is not converged.
- **Stage 2a against E3 (`dev_m2_r6`), every output time, every case:**
  - `ht_p2_h50_dw` (P2, 0.05 mm, SUPG, Danckwerts inlet): largest difference 0.019 K in
    the outlet temperature, 0.022 K in the rise and 0.019 K in the largest temperature;
    **passes max(spread, 0.02 K) in all seven cases.** Its mean inlet temperature matches
    the reference's to 0.002 K. Against the 4× mesh (`dev_m4_r6`) it is within 0.029 K
    (0.08 % of the rise) everywhere; there the reference's own spread is smaller, and four
    cases exceed the 0.02 K floor by at most 0.009 K.
  - With the Dirichlet inlet (`p2_h50`, `ht_p2_h50_nosupg`) the outlet and largest
    temperatures are as close (≤ 0.016 K), but the rise is off by the reference's inlet
    excess (0.02–0.08 K): a difference of the inlet condition, not of the solution.
  - P1 with SUPG and the Danckwerts inlet does not pass: on 0.1 mm the outlet temperature
    is within 0.08 K and the rise within 0.16 K, on 0.05 mm within 0.04 K and 0.06 K
    (passes in three cases of seven). The streamline diffusion of P1 raises the inlet
    temperature of the Danckwerts condition (0.02–0.09 K above the reference's on 0.1 mm)
    and halves with the cell size. P1 without SUPG (`p1_h100`, `p1_h50`, Dirichlet) keeps
    the outlet temperature within 0.04 K and 0.011 K. For this benchmark, P2 is the
    element to use.
- **Equivalence of the formulations:** `ht_p2_h50_nosupg` (`heat_transfer` + `joule_heating`)
  and `p2_h50` (`pde`) agree to 5e-13 K on the outlet probe at every time.
- **Energy balance** of the last step: round-off with P1, 1e-5 of the Joule power with P2
  (the line-probe quadrature of the outlet), with both formulations.
- **Cost:** the `heat_transfer` + `joule_heating` runs took 3–15 times as long as the
  `pde` ones on the same mesh (measured while other jobs shared the machine); their
  manifests show Newton's method at every time step (one iteration each, line search),
  where the linear `pde` path does not.

**Verdict:** with the reference's own spread, stage 1 passes once the comparison is made
against the converged reference (E3) rather than the published v1.3 run, whose time
tolerance leaves it ~3 % of the rise low; the published run is not a valid reference at
the 1 % level. The comparison with v1.3 stays in `compare.py` as a record.
