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
(`electric_currents`, the `pde` physics, parameters and `omphys sweep`, probes).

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
| `model.template.yaml` | the Omphys model; every value is a `$parameter` |
| `parameters.template.yaml` | names and units of the parameters and of each case (no values) |
| `parameters.local.yaml` | **git-ignored** (`*.local.yaml`): the values, and the reference table paths |
| `build_models.py` | writes `runs/<variant>.yaml`: the template with `parameters` and the case `sweep` |
| `run_variants.sh` | builds, sweeps every variant (`--jobs 2`), compares |
| `compare.py` | stage 0 and stage 1 comparison; skips cleanly without the private data |

Numerical variants (in `build_models.py`): temperature P1 and P2 on triangles of
`max_size` 0.1 mm and 0.05 mm with Δt = 0.01 s, and P2, 0.05 mm with Δt = 0.005 s; the
potential is P2.

## Running

In the FEM environment, with the private reference folder:

```bash
cp parameters.template.yaml parameters.local.yaml    # then fill in the values
export OMPHYS_THESIS_DATA=/path/to/reference/folder
bash run_variants.sh                                 # or: bash run_variants.sh p1_h100
```

`compare.py` prints its tables and writes `results/comparison.md` (git-ignored). Without
`OMPHYS_THESIS_DATA` or `parameters.local.yaml` it prints `skipped` and exits with 0.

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

## Result

Comparison run locally; the numbers were reported to the author and stay out of the
repository with the reference data.
