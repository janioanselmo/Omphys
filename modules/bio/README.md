# omphys-bio (planned, phase 3)

Application module (`ModuleKind.APPLICATION`): biomedical engineering. Plan and
open questions: [ADR 0032](../../docs/adr/0032-biomedical-module.md) (Proposed,
ticket `BIO_MODULE`).

## First piece: Pennes bioheat

- Physics `bioheat`: heat transfer (all of `heat_transfer`'s conditions,
  sources and settings, reusing its formulation) plus Pennes' terms
  `ω_b ρ_b c_b (T_a − T) + Q_met`.
- Material properties `blood_perfusion_rate` (1/s) and `metabolic_heat`
  (W/m³) per tissue; blood density, blood heat capacity and arterial
  temperature as physics-level parameters (ADR 0027 §2) or, until then, per region.
- Tissue library in `data/materials/bio/` (liver, muscle, fat, skin, blood),
  every value with unit, range and reference (RNF-04).
- Verification: MMS (P1, P2; stationary and in time); 1D steady analytic
  solutions (`T − T_a − Q_met/(ω_b ρ_b c_b) = A cosh(mx) + B sinh(mx)`,
  `m² = ω_b ρ_b c_b / k`); transient solutions through `T − T_eq = e^(−βt) w`;
  energy balance per time step.

## Then, in order

1. Temperature-dependent perfusion ω_b(T) (tables and expressions; Newton).
2. Arrhenius thermal damage Ω, lesion volume, perfusion stopped or scaled by Ω
   (may need a state variable in the core); cross-comparison with a COMSOL
   ablation case from the author's thesis.
3. SAR / Joule heating from the electric field: the existing `joule_heating`
   coupling with `bioheat` as the heat role, plus the output
   `specific_absorption_rate` and the RF ablation example.
4. Electroporation (conductivity in |E|) and threshold damage.

Depends on: `heat` (first piece); `electric` and `multiphysics` from item 3.
