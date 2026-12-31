# omphys-bio

[![PyPI](https://img.shields.io/pypi/v/omphys-bio)](https://pypi.org/project/omphys-bio/)

Application module (`ModuleKind.APPLICATION`): biomedical engineering. Plan and
decisions: [ADR 0032](https://github.com/janioanselmo/Omphys/blob/main/docs/adr/0032-biomedical-module.md) (accepted
2026-12-10, ticket `BIO_MODULE`). Depends on `omphys-heat`.

Install: `pip install omphys-bio` (it brings `omphys` and `omphys-heat`); the FEM
stack that `omphys run` needs (dolfinx, PETSc, MPI, Gmsh) comes from conda-forge, see
the [Omphys README](https://github.com/janioanselmo/Omphys#readme). Published to PyPI
from release 1.0.0 (it joined `scripts/release.py` `PACKAGES` on
2026-12-11); until then, install from the repository: `pip install -e modules/bio`.

## Status: Pennes bioheat

- Physics `bioheat`: everything `heat_transfer` offers (conditions, sources,
  properties, P1–P3, plane and axisymmetric, stationary and transient), reusing
  its formulation, plus Pennes' terms `ω_b ρ_b c_b (T_a − T) + Q_met`.
- Material properties `blood_perfusion_rate` (1/s, required) and
  `metabolic_heat` (W/m³, optional) per tissue; `blood_density`,
  `blood_heat_capacity` and `arterial_temperature` are physics parameters
  (ADR 0027 §2), written once under `physics.<label>.parameters`.
- Tissue library in `data/materials/bio/` (liver, muscle, fat, skin, blood),
  every value with unit, range and the source it was read in (RNF-04).
- Verification: MMS (P1 2.10, P2 3.10), 1D steady closed forms (fixed
  temperature, deep tissue, convection), lumped and sine decay in time
  (backward Euler order 1, Crank-Nicolson order 2), serial and `mpirun -n 2`.
- Arrhenius thermal damage (`options: {thermal_damage: arrhenius}`): Ω
  accumulated in transient steps from each tissue's `damage_frequency_factor`
  (1/s) and `damage_activation_energy` (J/mol), as the field `thermal_damage`,
  nodal (default) or cellwise; a state variable of the core (ADR 0038).
  Verified at constant temperature (exact) and on a ramp (order 2).
- Damage feeding back into the perfusion (vascular stasis), option
  `perfusion_damage`: `exponential`, ω_b = ω_b0 e^(−Ω) (the default choice when
  feedback is wanted), or `stasis`, ω_b = 0 from Ω ≥ `stasis_damage` (1 by
  default); `none` by default. Newton's residual with an explicit damage
  predictor, order kept: against the coupled ODE, backward Euler 1.00, Crank-
  Nicolson 1.95; perfusion fraction e^(−Ω) to round-off (ADR 0038 note of
  2026-12-11).
- Lesion volume: with damage, the run manifest's `region_quantities` hold
  `lesion_volume = ∫[Ω ≥ 1] dx` per damaged region and in total, at the end of
  each transient step.
- Perfusion tabulated in temperature, ω_b(T): the exchange goes to Newton's
  residual (MMS P1 2.11, P2 3.09; deep-tissue closed form; lumped cooling).
- SAR: source `specific_absorption_rate` (W/kg, times each tissue's density),
  and the output `specific_absorption_rate = σ|∇V|²/ρ` when a `joule_heating`
  coupling heats the `bioheat` physics.
- σ(T) for RF ablation: a property linear in the temperature is a two-point
  table (`omphys_bio.domain.conductivity.linear_in_temperature` builds it);
  Arrhenius pairs with sources for skin, liver, muscle and blood (none found
  for fat).
- Example [`examples/bio/rf_ablation`](https://github.com/janioanselmo/Omphys/blob/main/examples/bio/rf_ablation/README.md):
  liver around a needle electrode, Joule heating with σ(T), bioheat and damage.
  Theory page: [`docs/theory/bioheat.md`](https://janioanselmo.github.io/Omphys/theory/bioheat.html);
  example: [`examples/bio/muscle_slab`](https://github.com/janioanselmo/Omphys/blob/main/examples/bio/muscle_slab/README.md).

- Electroporation (ADR 0068): two laws of the electrical conductivity, `electroporation_sigmoid` and
  `electroporation_linear`, published in `omphys.property_models`. They read the field of the instant or,
  with a state variable `maximum`, the highest one so far. Verified with a manufactured solution, between
  coaxial electrodes, with the field falling and turning, and by the Joule heat `U I`.
  Example [`examples/bio/electroporation_needles`](https://github.com/janioanselmo/Omphys/blob/main/examples/bio/electroporation_needles/README.md),
  next to measured currents, and
  [`examples/bio/electroporation_tumor`](https://github.com/janioanselmo/Omphys/blob/main/examples/bio/electroporation_tumor/README.md),
  a tumor under the skin next to a published curve; theory page
  [`docs/theory/electroporation.md`](https://janioanselmo.github.io/Omphys/theory/electroporation.html).

## Next, in order (ADR 0032)

1. Temperature-dependent perfusion ω_b(T): done (tables in temperature; Newton).
2. Arrhenius thermal damage: done (Ω, ADR 0038), with the lesion volume. Still
   to do: a separate vascular-stasis Arrhenius pair (the perfusion now
   follows the tissue's own Ω, done 2026-12-11), A and E_a for fat (none
   found; skin, liver, muscle and blood are in the library), and the
   cross-comparison with a reference ablation case from the author's thesis.
   The example ablation was compared with NGSolve (2026-12-30,
   [`rf_ablation_reference`](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/rf_ablation_reference/README.md)).
3. SAR / Joule heating: done (source per unit mass, output
   `specific_absorption_rate`), with σ(T) and the RF ablation example
   (2026-12-11).
4. Electroporation: done (ADR 0068, 2026-12-26), with threshold damage as the volume where the highest
   field passed a threshold.
