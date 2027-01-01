# ADR 0040: Heat advection with a given velocity, a duty factor for Joule heating, the electric field and region aggregates

- **Status:** Accepted (pre-approval, Jânio, 2026-12-09: "até chegar a primeira versão,
  fica TUDO pré-aprovado!"; decisions D8 and "flow is v1.1", Jânio, 2026-12-11)
- **Date:** 2026-12-11
- **Ticket:** `THESIS_PEF_BENCHMARK` (stage 2; the thesis case is only a benchmark, every
  piece here is generic)

## Context

A heated laminar flow (a channel or a pipe with a known velocity profile, a source
from a pulsed electric field) needs four things the code did not have:

1. `heat_transfer` was conduction only. `species_transport` had advection by a
   given velocity with SUPG; the generic `pde` had `convection` without
   stabilisation (a Péclet note only). The flow module (ADR 0033) is for v1.1, so
   the velocity is *prescribed* (Poiseuille, plug flow), as an expression.
2. `joule_heating` wrote σ|∇V|². A field applied in pulses heats, over times much
   longer than the period, as its cycle mean: D σ|∇V|² with D = pulse width ×
   repetition rate (author's decision D8: a generic duty factor in `joule_heating`).
3. `electric_currents` derived only the current density; the electric field and
   its norm (thresholds of electroporation, dielectric strength) had to be rebuilt
   from the potential in post-processing.
4. The manifest had per-region quantities only from state variables (ADR 0038) and
   couplings; maxima and means of a field per region (a peak temperature in a
   region, a mean field) needed the XDMF file.

## Decision

1. **`advection` source in `heat_transfer`**, in parity with `species_transport`:
   components `velocity_<coordinate>` (m/s; expressions in x, t or another
   physics' field, never the temperature), `streamline_stabilization` s ∈ [0, 2]
   (1 by default). Term ρc_p **u**·∇T v (non-conservative form, so a free outlet is
   a zero *conductive* flux and `heat_flow` stays conductive). SUPG adds the strong
   residual tested with τ **u**·∇v, with τ of the 1D optimal scheme on
   h_e = h/p and α = k/(ρc_p) (Brooks and Hughes 1982; Donea and Huerta 2003):
   τ = s h_e/(2|u|)(coth Pe − 1/Pe), Pe = |u| h_e/(2α). It is the same τ as in
   `species_transport`, consistent (orders kept), exact at the nodes for P1 in 1D,
   independent of the time step and fading where conduction dominates. A velocity
   in time goes to Newton's method; SUPG in a transient step then is off by default
   and refused if asked for (the stabilised mass would change in time). The run
   notes the largest cell Péclet number ρc_p|u|h/(2k) and whether SUPG is on. A new
   boundary quantity, `enthalpy_flow` = ∫ρc_p T **u**·**n** ds, closes the energy
   balance exactly with `heat_flow`. ρ or c_p tabulated in T is refused with
   advection for now.
2. **`duty_factor`** (dimensionless, [0, 1], optional, 1 by default; expressions in
   x and t) on `joule_heating` multiplies the source and the reported
   `joule_power`. A dimensionless quantity already accepts `100 us * 1 kHz`, so no
   pair of parameters is needed.
3. **`electric_field` and `electric_field_norm`** (V/m) as derived fields of
   `electric_currents`, in DG(p−1) like `current_density`. Derived fields are now
   sampled on the probes too (`<stem>_<name>_probes.csv`, manifest `probes`).
4. **`output.region_aggregates`**: a list of scalar field names (solved or
   derived) or `all`; for each, `<field>_min`, `<field>_max` (over the nodes of the
   region) and `<field>_mean` (∫f dx/∫dx, with 2πr on axisymmetric models) per
   region and in total, as `region_quantities` in the manifest, at the end of each
   study step.

## Alternatives considered

- **Conservative advection form** (as in species): its natural condition is a
  zero *total* flux, wrong for a free heat outlet, and `heat_flow` would mix
  conduction and enthalpy. Rejected; the enthalpy flow is reported apart.
- **Different τ** (Tezduyar's, with a transient term 2/Δt): ties τ to the time step
  and changes the matrix when the step adapts (ADR 0023). Rejected for parity.
- **Pulse width and repetition rate as two parameters**: redundant with a
  dimensionless quantity, which pint already multiplies out.
- **Aggregates as a probe kind**: probes are points and lines; a region is a
  different thing, and the region quantities already have a manifest place.
- **Aggregates of every field by default**: noisy manifests; opt-in instead.

## Consequences

- Heated flows with a known profile run with the real physics (`heat_transfer` +
  `joule_heating`), equivalent to the `pde` formulation of stage 1 of the
  benchmark; a flow module (ADR 0033) can later provide the velocity as a field.
- Aggregates are at the end of each step only (not at every output instant), and
  of fields, not of expressions; integrals of an expression per region or boundary
  (with weights) remain for a later ADR (stage 3 of the benchmark).
- Models with probes now get one more CSV file per derived field.
- Verified (rule 6), serial and `mpirun -n 2`: `test_heat_advection.py`,
  `test_joule_duty_factor.py`, `test_electric_field_output.py`.

## Addendum (2027-01-01): the sources of a coupling are in the residual that SUPG tests

SUPG keeps the order of the elements because the residual it tests vanishes for the exact solution.
The terms a coupling adds (`joule_heating`, `electromagnetic_heating`, the heat and the species of
`reactions`) were tested with v only, so that residual lacked them: the method was of order 2 with
any degree, in `heat_transfer`, `bioheat` and `species_transport`, without a message.

- **One place.** The backend hands each term of a coupling to the formulation of the physics that
  receives it (`TakesStreamlineTest.with_coupling_source`), which gives its volume integrals the
  test function v + τ **u**·∇v on the regions of the advection, and the quadrature degree that the
  other terms share. A coupling keeps writing a plain source and needs to know nothing.
- **Surface terms stay as they are** (the heat of a contact or of a wall): the residual is that of
  the inside of the cells, and the given surface sources are not in it either.
- A term with the gradient of v is no source, and is refused in a stabilised physics. No coupling
  has one.
- Without advection, or with `streamline_stabilization: 0`, the forms are those of before.
