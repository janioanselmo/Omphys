# Pulsed-electric-field flow chamber (private reference)

- **Reference:** the author's reference model, computed with a commercial finite-element
  code (unpublished research). Its
  values and exported tables are **not in the repository** until the author decides what may
  be published: this folder holds the Omphys model with every value as a parameter, a
  template of the parameter file, and the scripts that build, run and compare. Results of the
  comparison are reported to the author, not committed.
- **Question:** on a plane channel between parallel-plate electrodes, with a laminar flow
  and the duty-cycle-averaged Joule heating of a pulse train, do Omphys's electric field,
  outlet temperatures and energy balance agree with the reference over the transient that a fluid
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
  reference's inlet condition).

Differences from the reference model, known in advance:

| | Reference | Omphys (stage 1) |
| --- | --- | --- |
| Flow | laminar Navier–Stokes, uniform ("plug") inlet velocity | fully developed Poiseuille profile prescribed by an expression |
| Inlet temperature | Danckwerts condition | Dirichlet `T = T_inlet` |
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
| `model_micro.template.yaml` | stage 2b: the cell-scale electric model without pores |
| `build_micro_mesh.py` | stage 2b: Gmsh mesh of the layered cell (structured shells) |
| `compare_micro.py` | stage 2b: exact solution of the layered sphere, verification, E4 |
| `model_micro_ep.template.yaml` | stage 3: the cell-scale model with electroporation and memory |
| `compare_ep.py` | stage 3: Omphys series against the reference export E5, convergence between variants |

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
With `OMPHYS_REFERENCE_E3` set to the folder of the E3 tables (below), it also compares each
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

**E3** (the reference's own spread). The reference model was re-solved with the reference code (copies
of the model, never the originals; through its scripting interface; tables kept out of the
repository with the other reference data), one table per case and variant
(`<variant>_<case>.csv`: time, mean inlet, mean and flow-weighted outlet temperature,
rise, largest temperature, mean temperature):

| reference variant | inlet velocity | mesh (quadrilaterals) | relative tolerance |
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
  - These runs are of before 2027-01-01, when the SUPG test function began to take the heat of
    `joule_heating` too (ADR 0040, addendum). In the one case run again, the probes of
    `ht_p2_h50_dw` at `t_res` move by at most 0.005 K (0.04 % of their span).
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

## Stage 2b: the cell-scale electric model without pores

**Problem.** Axisymmetric (r, z): a spherical cell of radius `R_cell` centred at the
origin, with two concentric shells from the outside in, a wall (`d_wall`) and a
membrane (`d_membrane`), then the cytoplasm; around it a box of medium,
r ∈ [0, `r_micro`], z ∈ [−`micro_distance`/2, `micro_distance`/2]. Steady electric
currents (`electric_currents`, P2), one constant conductivity per region (the
membrane without pores); potential `E_macro · micro_distance` on the top
(`E_macro = V_applied / H_channel`, the macro field), ground on the bottom, insulated
outer side, the axis. Values in the `micro` block of `parameters.local.yaml`.

**Mesh.** Omphys's primitives are rectangles, and a membrane a few nanometres thick
on a cell micrometres wide needs a structured mesh in the layers: `build_micro_mesh.py`
writes it with the Gmsh API (both shells transfinite, `5·2^L` elements across each
and `60·2^L` along the half circle; triangles growing by 1.15 per element away from
the cell elsewhere) and the model reads it through the mesh-file source
(`unit: um`). Levels L = 1, 2, 3 (`micro_L*`, 10 to 40 elements across each shell);
the angles k·3° are mesh nodes on every level.

**Quantities** (generic features only):

- Vm(θ) and Vw(θ), θ from the top pole every 3°: as |E|·d on the mid-line of the shell
  (the reference's definition; point probes of the derived field `electric_field_norm`)
  and as the jump of the potential across the shell (probes on both faces);
- Vm and Vw at the reference's pole probes, (0, R − d_w − d_m/2) and (0, R − d_w/2);
- the terminal current (the consistent `current` of the top boundary);
- the mean of |∇V|·d over each shell (`output.region_integrals`, ADR 0041);
- the largest |∇V|·d over each shell, faces included (`operation: max` with
  `points_degree: 2`, the vertices and edge midpoints of the shell's cells, the points
  of the reference's maximum operator), against the exact largest value over the shell.

The mid-lines are arcs; Omphys's probes are points and straight lines, so
`build_models.py` writes one point probe per angle and line.

**Verification.** The same cell in a box 40 times its radius (`micro_far_L*`)
against the exact solution of concentric spheres in a uniform field
(`compare_micro.LayeredSphere`: (A_k ρ + B_k/ρ²) cos θ per layer, continuity of the
potential and of the normal current at each interface). Largest error over θ, as a
fraction of the largest exact value:

| level | triangles | Vm (jump) | Vm (\|E\| d_m) | Vw (jump) | Vw (\|E\| d_w) | current |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 10 336 | 6.2e-5 | 4.9e-4 | 2.5e-4 | 3.4e-4 | 2.8e-9 |
| 2 | 31 590 | 1.9e-5 | 1.9e-4 | 5.2e-5 | 3.4e-5 | 7.5e-10 |
| 3 | 109 382 | 8.2e-6 | 7.3e-5 | 1.5e-5 | 9.0e-6 | 2.4e-10 |

Observed rates (log₂ of the ratio between levels) 1.2–3.3; the jump of Vm at level 3
approaches the box's own effect on the cell, about (R/L)³ ~ 1e-5. The current is
compared with the dilute limit σ₀ g π r² (1 − 3 f β) (f the cell's volume fraction,
β its dipole coefficient). The same check with generic values (thicker shells, other
conductivities, a box 20 radii wide, level 1) is an integration test,
`modules/electric/tests/integration/test_electric_layered_sphere.py` (serial and
`mpirun -n 2`).

**The reference's box** (`micro_L1`–`micro_L3`, the two cases of `MICRO_CASES`): the
values at the pole change by less than 6e-5 (Vm) and 1.3e-3 (Vw, a small radial
field) between levels 1 and 2, by 4e-5 and 3.4e-4 between levels 2 and 3, the
current by 1.4e-6 and 3.5e-7; the two definitions of Vm at the pole differ by
3e-5 at level 3. The box itself lowers Vm at the pole by about 0.6 % from the
infinite-medium value. Absolute values were reported to the author.

**Against E4** (the reference counterpart, pore-free, stationary; folder in
`OMPHYS_REFERENCE_E4`, tables `e4_*.csv`): Vm and Vw at the pole within 0.5 %, Vm(θ)
RMS within 1 % of its largest value, current within 0.5 % (provisional tolerances).
Without the folder `compare_micro.py` says `skipped`.

```bash
bash run_variants.sh micro_far_L1 micro_far_L2 micro_far_L3 micro_L1 micro_L2 micro_L3
OMPHYS_REFERENCE_E4=/path/to/e4 python compare_micro.py --out /private/folder
```

## Stage 3: the cell-scale model with electroporation

**Status:** run locally against the reference export E5 and its spread E6 (12/12/2026); the
result is at the end of this section. It uses electroquasistatics (ADR 0044), material
properties as expressions (ADR 0045), state variables (ADR 0042), events (ADR 0043) and
a fixed quadrature degree (`discretization.quadrature_degree`).

**Problem.** The cell of stage 2b (same mesh, same box, same probes) under the pulse
train of the reference, in time:

- **Electroquasistatic currents** (`options: {formulation: electroquasistatic}`),
  `div(σ∇V + ε₀ε_r ∇∂V/∂t) = 0`, a relative permittivity per region
  (`eps_*` in the `micro` block), uncharged at t = 0; potential
  `E_macro · micro_distance · gate(t)` on the top, ground on the bottom. `gate(t)` is
  the reference's train (`t_start`, `w_pulse`, `edge_smoothing`, `n_pulses`, `f_rep`), each
  edge a C² smoothed step, written as one expression (the stage 0 check of that
  expression applies unchanged).
- **Pore density** `Nt`, a state variable of the membrane (`exponential` scheme; the rate
  is affine in `Nt`):
  `dNt/dt = α exp((Vm/V_ep)²) [1 − Nt/N_eq · exp(−q (Vm/V_ep)²)]`, `Vm = |∇V| d_m`,
  `Nt(0) = N0`.
- **Membrane conductivity**, an expression in the membrane's material:
  `σ_m = σ_membrane + Nt Σ_p A_pore K(vm)`, `vm = q_e Vm/(k T_cell)`, with the
  reference's pore-conductance factor `K` (written in the template's header), `Σ_p` and
  `A_pore` computed from the parameters. `T_cell` is a value per case (the reference
  takes the macro model's mean temperature at `t_res`).
- **Memory**: the global variable `N_eq` (initially `N_eq0`), set to `Nt` at the pole
  probe of the membrane by a periodic event at `k/f_rep − memory_lead`, k ≥ 1.

**Numerics** (`build_models.py`, `ep_schedule`). One transient step per stretch of time:
inside each pulse window, from `t_k − 0.3 µs` to `t_k + w_pulse + 1 µs`, Crank–Nicolson
with Δt = 10 ns (outputs every 10 ns); between windows, backward Euler with Δt = 10 µs
(L-stable: the membrane discharges far faster than that step), written every 0.5 ms
and at the end of every stretch. Every step ends on a
window edge or on an event instant, so the memory is reset exactly there; the time step
of each stretch is the largest one not above Δt that divides it. Variants: `ep_L1`,
`ep_L2` (mesh levels 1 and 2 of stage 2b) and `ep_L1_dt5` (Δt halved inside and
between windows); `ep_L1_e1`, `ep_L1_e05` and `ep_L2_e1` also take a step of 1 ns or
0.5 ns on every rising edge, from `t_k − 0.1 µs` to `t_k + 0.4 µs` (outputs every 1 ns).
The pores open within a few nanoseconds there, and the conductivity reads the pore
density through the explicit predictor of ADR 0042: with 10 ns the conductivity lags,
the transmembrane voltage overshoots, and too many pores open (a spurious ring of pores
a few degrees from the pole at the lower voltage, ten times the pores at the higher
one). With 1 ns and 0.5 ns the pole values after the first edge agree to 1e-4 (the
higher voltage). Adaptive steps (ADR 0023) do not help here: their error is relative to
the largest value of the potential, which is near zero at the onset of each pulse. The potential is P2 with the quadrature fixed at degree 8
(`discretization.quadrature_degree`): the membrane conductivity nests exponentials of
|∇V|, and UFL's estimate of its degree asked for ~1500 quadrature points per cell. On the
first pulse edge degree 8 changes Vm and log10 Nt at the pole by less than 1e-10 and the
smoothed fractions by less than 1e-4, and is about 8 times faster. Cases `case01` and `case03` (the two voltages of stage 2b), a zip
sweep of `V_applied` and `T_cell`; the cases must share `f_rep`.

**Quantities** (`compare_ep.py`; all from generic outputs):

| Quantity | Omphys | Compared |
| --- | --- | --- |
| Vm, Vw at the pole | jump of the potential across the shell, probes on the faces on the axis | relative, on the plateau of every pulse (`t_k + 0.375 w` to `t_k + 0.95 w`) |
| largest Vm, Vw | largest \|∇V\|·d over the shell, faces included (region `max`, `points_degree: 2`); the largest jump over the probe angles (every 3°) as `vm_max_jump`, `vw_max_jump` | idem |
| Nt at the pole; largest and mean Nt | `Nt` probe at the pole; `Nt` region aggregates per instant | log10, at the end of every pulse and of the run |
| logNt = log10(1 + Nt/Nt0), largest and mean | from the largest Nt; region integral (mean) | absolute, idem |
| fractions above D2, D4, D6 (logNt) and above the Vm, Vw thresholds | region integrals (mean of a smoothed step) | absolute, at every instant; and their integrals in time |
| mean membrane conductivity | region integral of the same expression | log10, as Nt |
| `N_eq` after every reset | the run manifest (`events`) | log10 |
| crossing instants of the Vm thresholds at the pole | linear between outputs | up and down, in every pulse |
| Vm(θ), Nt(θ) | probes every 3° | at the reference's labelled instants, Vm within a fraction of its largest value, Nt in log10 |

The reference's largest Vm and Vw are pointwise, |E|·d at the nodes of the shell's
elements; in the wall the radial field falls like 1/r², so its largest value sits on
the inner face, about (R_mid/R_inner)² above the jump (d times the field averaged
across the wall): the jump is no measure of that maximum, and `compare_ep.py` takes
the region maximum when the run has it.
The reference computes Vm as |E|·d_m at the mid-line; Omphys's derived fields
(`electric_field_norm`) are written only at the end of a transient step, so in time the
comparison uses the jump of the potential, which stage 2b found within 3e-5 of |E|·d_m
at the pole (the largest values over θ are taken at the probe angles).

**Tolerances** (provisional, plan of the benchmark, decision D10; replaced by the
reference's own spread, E6, when it is measured): Vm and Vw within 1 % on the plateau;
log10 Nt (and logNt, N_eq) within 0.05; fractions within 0.02; integrals in time within
3 %; crossing instants within 20 ns. The same comparison runs between Omphys variants of
one case (mesh and time-step convergence).

**Reference tables** (E5, folder in `OMPHYS_REFERENCE_E5`, kept out of the repository):
`e5_<case>_<variant>_grid.csv` or `..._steps.csv` (time series: pole probes, `N_eq`, the
membrane and wall operators) and `e5_<case>_<variant>_profiles.csv` (Vm, Nt along the
membrane at labelled instants); columns are found by the start of their names. Without
the folder, a run or `parameters.local.yaml`, the script says `skipped`.

```bash
bash run_variants.sh ep_L1_e1 ep_L1_e05 ep_L2_e1   # also ep_L1, ep_L1_dt5, ep_L2 (10 ns edges)
OMPHYS_REFERENCE_E5=/path/to/e5 python compare_ep.py --out /private/folder
```

The scripts are tested on synthetic data (no solve) in
`modules/electric/tests/test_pef_stage3_scripts.py`.

**Result (12/12/2026, run locally; values reported to the author, not kept here).**
References: the reference run (`base`, relative tolerance 0.01) and, for
`case01`, the same model at a relative tolerance of 1e-4 (`rtol1e-4`), the reference at
the pulse edges (decision of the author, 12/12/2026); the spread E6 is the difference
between those two reference runs.

- **Omphys is converged.** `ep_L1_e1` against `ep_L2_e1`: plateau Vm and Vw within 0.2 %,
  log10 Nt within 0.007, fractions within 0.004, crossings within 1 ns, in both cases;
  10 ns, 5 ns and 1 ns edge steps agree on the plateau and on Nt at the pole within 0.1 %
  and 0.001 (the 10 ns step moves the mean of logNt by 0.007).
- **`case01` against `rtol1e-4`:** passes on the plateau Vm and Vw at the pole (within
  0.6 %), on log10 Nt at the pole, its largest and mean values and `N_eq` (Omphys higher
  by about 0.01, steady over the four pulses), on every integral in time, on the crossing
  instants and on the profiles of Nt and of Vm on the plateau. It fails on the fractions
  at single instants (up to 0.05 to 0.1, on the edges, where a shift of a few nanoseconds
  in a jump of the fraction counts whole), on the largest Vw (5 %), and on Vm(θ) at the
  end of the pulse and after it (on the falling edge, and at the end of the run where Vm
  is near zero, so a fraction of its largest value means nothing). The Nt offset is about
  twenty times the spread E6 and is not explained (candidates: continuous Nt in the reference
  against DG in Omphys, BDF against Crank–Nicolson on the spike).
- **Against `base`:** the base run does not resolve the edges (its onset steps are tens of
  nanoseconds, and it differs from `rtol1e-4` by up to 4 % in the largest Vm on the
  plateau and by up to 0.5 V in the profiles right after a pulse); the profiles after
  the edges fail against it in both cases, as they do between the two reference runs.
- **`case03` (no `rtol1e-4` run):** Omphys has log10 Nt at the pole higher by about 0.02 to
  0.03 (passes 0.05) and the plateau Vm at the pole lower by about 2 % (fails 1 %),
  consistent with more pores; it needs the reference run at 1e-4 to be judged.
