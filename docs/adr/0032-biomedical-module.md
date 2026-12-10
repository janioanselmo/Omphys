# ADR 0032: The biomedical module (`omphys-bio`) publishes a `bioheat` physics that is heat transfer plus Pennes' perfusion and metabolic terms, reusing the heat formulation; tissues come from a cited library and damage, SAR and variable perfusion follow

- **Status:** Accepted (Jânio, 2026-12-10), with the answers below
- **Date:** 2026-12-09
- **Ticket:** `BIO_MODULE`

## Context

RF-20 (phase 3, `docs/explanation/architecture.md`) asks for a biomedical
module: Pennes bioheat, Arrhenius damage, electroporation and tissues. The plan
in `modules/bio/README.md` makes it an `APPLICATION` module (ADR 0008) that
depends on `heat`, `electric` and `multiphysics`, and the architecture's phase
3 example (radiofrequency ablation of liver) already writes `type: bioheat`
and `library: bio/liver`. This ADR fixes the first piece (Pennes) and the order
of what comes after.

### The equation

Pennes' bioheat equation (Pennes 1948) adds to the heat equation a volumetric
exchange with arterial blood and a metabolic source:

```text
ρ c_p ∂T/∂t − ∇·(k ∇T) = ω_b ρ_b c_b (T_a − T) + Q_met + Q_ext
```

- ω_b: blood perfusion rate, volume of blood per volume of tissue per second (1/s);
- ρ_b, c_b: density (kg/m³) and specific heat (J/(kg·K)) of blood;
- T_a: arterial blood temperature (K), the temperature of blood entering the capillaries;
- Q_met: metabolic heat (W/m³); Q_ext: any external source (Joule, SAR) (W/m³).

The perfusion term is **linear in T**: a volumetric Robin term,
`h_v (T − T_a)` with `h_v = ω_b ρ_b c_b` (W/(m³·K)), added to the bilinear
form with `h_v T` and to the right-hand side with `h_v T_a`. It makes the
operator coercive even without a Dirichlet boundary, and introduces the length
`1/m`, `m = sqrt(h_v / k)` (a few millimetres in perfused tissue), which the
mesh must resolve near heated surfaces.

### What exists

- **`heat_transfer`** (`omphys-heat`): conduction, fixed temperature, heat
  flux, convection, Newton radiation, surface-to-surface radiation, source
  `heat_source` (W/m³, an expression or table that may read any field, ADR
  0015 and 0018), material properties `thermal_conductivity`, `density`,
  `heat_capacity`; stationary and transient (θ scheme, adaptive step), linear
  and Newton paths, P1–P3, plane and axisymmetric. There is no volumetric
  exchange term.
- **Couplings** bind roles by the field solved (`temperature`, its
  dimension), not by the physics type (ADR 0018). `joule_heating` would
  therefore heat a `bioheat` physics as it heats `heat_transfer`.
- **Physics on sub-domains** (ADR 0025): perfusion only in tissue, heat in
  tissue and electrode.
- **Physics-level parameters** (ADR 0027 §2) are *proposed*, not built: today
  a value that belongs to the whole physics (here ρ_b, c_b, T_a) must be
  repeated per region as a source parameter.
- **Material library** (`data/materials/<field>/<name>.yaml`, RNF-04): value
  with unit, validity range and citable reference per property; the loader
  and schema exist; the folder has no material yet. Its README already
  foresees `bio/` tissues.
- **The heat formulation** is a Python object (`omphys_heat.infrastructure.fenicsx`);
  an `APPLICATION` module may import a `PHYSICS` module (rule 3).

### How comparable tools do it (primary sources)

- **COMSOL Multiphysics 6.4**, *Heat Transfer Module User's Guide* (shipped as
  `doc/pdf/Heat_Transfer_Module/HeatTransferModuleUsersGuide.pdf`, also at
  <https://doc.comsol.com/>): "Theory for Bioheat Transfer" (eq. 4-37, p. 197)
  writes exactly the equation above, citing Pennes. The *Bioheat Transfer*
  interface is the heat transfer interface with a *Biological Tissue* domain
  node and a *Bioheat* subnode (p. 547–548) whose inputs are "Arterial blood
  temperature", "Specific heat, blood", "Blood perfusion rate (SI unit: 1/s,
  which in this case means (m³/s)/m³)", "Density, blood" and "Metabolic heat
  source". A *Thermal Damage* subnode adds a threshold model or an energy
  absorption (Arrhenius) model (p. 198–199). A "Bioheat" materials database
  holds tabulated perfusion and metabolic heat. So in COMSOL bioheat is **heat
  transfer with extra domain features**, offered as a named interface.
- **IT'IS Foundation tissue properties database**
  (<https://itis.swiss/virtual-population/tissue-properties/database/>;
  Hasgall et al.): per tissue, thermal conductivity, heat capacity, density,
  "heat transfer rate" (perfusion, given per mass, mL/(min·kg)) and "heat
  generation rate" (W/kg), with min/max and the literature behind each value.
  The redistribution terms of the downloadable tables are not stated on that
  page (question 4).
- **Arrhenius damage:** Henriques and Moritz (1947), Henriques (1947); review
  of the models and their parameters in Pearce (2013). Damage integral
  `Ω(x, t) = ∫₀ᵗ A exp(−E_a / (R T(x, τ))) dτ`; `Ω = 1` (63 % of cells
  damaged) is the usual lesion boundary; perfusion is often switched off
  where `Ω` exceeds a threshold or scaled by `exp(−Ω)`.
- **RF ablation modelling:** Berjano (2006) reviews the usual model:
  quasi-static electric currents (the RF wavelength is far longer than the
  tissue), Joule source `σ|∇V|²`, Pennes bioheat, σ(T) and Arrhenius damage.
  This is ADR 0018's Joule coupling with `bioheat` as the heat role.

## Options for Pennes

### A. A new physics `bioheat` in `omphys-bio`, reusing the heat formulation (recommended)

`omphys-bio` publishes `bioheat` (entry point `omphys.physics`, ADR 0012):
its `PhysicsInterface` is `heat_transfer`'s (field `temperature`, the same
conditions, sources, properties and settings blocks) plus:

- material properties `blood_perfusion_rate` (1/s, required, ≥ 0) and
  `metabolic_heat` (W/m³, optional, default 0), both constants, tables or
  expressions per material (so a tissue file carries them);
- blood properties `blood_density` (kg/m³), `blood_heat_capacity`
  (J/(kg·K)) and `arterial_temperature` (K): physics-level parameters (ADR
  0027 §2) if that lands first; otherwise a source type `blood_perfusion`
  carrying them per region (with the same values written once per region, as
  species does today for the velocity).

The formulation is a thin subclass or wrapper of the heat formulation that adds
`h_v T` to `a` and `h_v T_a + Q_met` to `L` (or to `N` when ω_b depends on T).
Boundary heat flows stay consistent (the residual includes the new term); the
manifest adds the integral of the perfusion and metabolic powers per region,
so the energy balance "stored + flows = sources − perfusion" can be checked as
heat already checks it.

- **Pros:** matches the architecture's example (`type: bioheat`) and COMSOL's
  named interface; biomedical names, units and rules (perfusion required,
  perfusion only on tissue regions, warnings for values outside physiological
  ranges) stay out of the generic heat module; every coupling written for
  `temperature` works unchanged (roles bind by field); later damage and
  perfusion models have a home.
- **Cons:** `bioheat` must follow `heat_transfer` when the latter changes
  (new conditions, new settings): built by composition (the heat interface
  plus additions, not a copy), the drift is limited to the formulation hook;
  two physics types solve "temperature", which the docs must explain.

### B. Extend `heat_transfer` with a generic volumetric exchange term

Add to `omphys-heat` a source `volumetric_exchange` (`coefficient` W/(m³·K),
`reference_temperature`), `Q = h_v (T_ref − T)`, or the Pennes source by name.
Bio would only add tissues and, later, damage.

- **Pros:** smallest code; a generic term also serves fins in 1D, two-temperature
  porous models, lumped coolant channels; no second physics type.
- **Cons:** the user writes `h_v = ω_b ρ_b c_b` by hand (or as an expression)
  and loses the units and ranges of each factor; perfusion from a tissue file
  needs the material property in heat (biology in the generic module); damage
  and perfusion shut-off would still need a home outside heat.

### C. A one-role coupling `pennes_perfusion` writing into the heat role

The coupling mechanism of ADR 0018 lets a module add terms to a physics bound
by role. A coupling with one role (`heat`) could add the perfusion term.

- **Pros:** no new physics type; reuses roles and term writing.
- **Cons:** a coupling with nothing to couple: the term is the tissue's own
  physics; `omphys validate` would report "coupling" for a single equation;
  and couplings belong to `COUPLING` modules, so `bio` would have to change kind.

**Recommendation: A**, with B's generic term kept in mind: if the author also
wants `volumetric_exchange` in heat for non-biological uses, `bioheat` can be
built on it (A's formulation adds `h_v = ω_b ρ_b c_b` through that hook).

## Decision

1. **Module.** `modules/bio/`, package `omphys-bio`, import `omphys_bio`,
   kind `APPLICATION`, depending on `omphys-heat` for the first piece; on
   `omphys-electric` and `omphys-multiphysics` only when SAR/Joule examples
   and electroporation arrive (a dependency is declared when used).
2. **Physics `bioheat`** (option A), field `temperature` (K), the whole heat
   interface plus `blood_perfusion_rate`, `metabolic_heat`, and the blood
   parameters. Default blood values are **not** built in: the model file or the
   tissue library gives them, with a reference (RNF-04). Stationary and
   transient, plane 1D/2D/3D and `2d_axisymmetric`, P1–P3, as heat.
3. **Tissue library** in `data/materials/bio/` (liver, muscle, fat, skin,
   blood, tumour as a separate entry when cited), one YAML per tissue, each
   property with unit, range and reference. Perfusion is stored as the source
   gives it when the unit converts (mL/(min·kg) to 1/s needs the tissue
   density: question 3). Blood is a material (`bio/blood`) whose `density` and
   `heat_capacity` the physics parameters may reference.
4. **Verification** (rule 6), integration tests in `modules/bio/tests/`:
   - **MMS** stationary in 2D with perfusion and metabolic heat, P1 and P2
     (expected L2 rates 2 and 3), also with ω_b(x) as an expression.
   - **1D steady analytic** (Pennes): with `m² = ω_b ρ_b c_b / k`,
     `θ = T − T_a − Q_met/(ω_b ρ_b c_b)` satisfies `θ'' = m² θ`, so
     `θ = A cosh(m x) + B sinh(m x)`. Cases: slab with fixed surface
     temperature and insulated core (`θ = θ₀ cosh(m(L − x))/cosh(mL)`); slab
     with convection at the skin; deep tissue (`θ = θ₀ e^(−m x)`). Also the
     consistent surface heat flow against `k θ₀ m tanh(mL)`.
   - **Transient analytic:** for constant coefficients the substitution
     `T − T_eq = e^(−β t) w`, `β = ω_b ρ_b c_b / (ρ c_p)`, turns Pennes into
     the plain heat equation in `w`, so every series solution heat already
     checks (cooling slab, decay of `sin(πx/L)`) gives a Pennes solution;
     plus the lumped limit (no gradients): `T − T_eq` decays as `e^(−β t)`.
     MMS in time for backward Euler (order 1) and Crank-Nicolson (order 2).
   - **Steady limit** of a long transient, and the energy balance per step
     (stored + boundary flows = metabolic + external − perfusion) to round-off.
   - Later: the author's COMSOL ablation case (thesis) as a cross-benchmark,
     as `benchmarks/validation/heat_plate_comsol` did for heat.
5. **After Pennes, in this order** (each its own PR, verified):
   1. **Temperature-dependent perfusion** ω_b(T): through tables/expressions
      in `temperature` (ADR 0015/0018), Newton path; nothing new in the core.
   2. **Arrhenius thermal damage**: `Ω` per point by
      `dΩ/dt = A exp(−E_a/(R T))`, integrated after each accepted time step
      (trapezoid in time, exact for constant T), stored as a field (DG0 or the
      temperature's space; question 5), written to the output; outputs
      lesion volume `∫ [Ω ≥ 1] dx`; perfusion switched off (`Ω ≥ Ω_c`) or
      scaled (`exp(−Ω)`), as a model option. Verification: constant T
      (`Ω = A e^(−E_a/RT) t` exactly), linear ramp (exponential integral),
      and a 1D transient against a fine reference. This needs an internal
      state variable updated by the backend between steps: if the core has
      none when this starts, a short ADR adds it (it serves plasticity and
      cure models too).
   3. **SAR / Joule source** from the electric field: RF ablation is the
      existing `joule_heating` (ADR 0018) with `bioheat` as the heat role; bio
      adds the derived output `specific_absorption_rate = σ|E|²/ρ` (W/kg) and an
      example. Microwave or RF at frequencies where the quasi-static
      assumption fails needs an electromagnetic waves module: out of scope.
   4. **Electroporation** σ(|E|) (needs tables in the field magnitude, not
      only the potential) and **threshold damage** (COMSOL's first model):
      later, with their own decisions.

## Alternatives considered

- **B** and **C** above.
- **Bio as a `PHYSICS` module with its own heat equation** (copy of heat):
  rejected, it duplicates every condition and its verification.
- **Perfusion as a constant per physics only**: rejected, perfusion differs
  by tissue (liver vs fat by an order of magnitude) and is naturally a
  material property, as COMSOL's bioheat materials and IT'IS treat it.

## Consequences

- A user writes `type: bioheat` and `library: bio/liver`; the RF ablation
  example of the architecture becomes reachable with existing couplings.
- `omphys-bio` imports `omphys_heat` (allowed: `APPLICATION` → `PHYSICS`);
  import-linter keeps the layers inside each package.
- The heat formulation needs a documented extension hook (add terms to `a`,
  `L`, `N` and to the balance) so `bioheat` does not copy it.
- Physics-level parameters (ADR 0027 §2) become more pressing: blood
  properties are the clearest case of a value that belongs to the physics.
- Arrhenius damage brings the first state variable that is not solved by a
  PDE; it may need a small core ADR.
- `modules/bio/README.md` holds the plan in this order.

## Questions for the author

1. **Physics or extension?** A new physics `bioheat` in `omphys-bio` reusing
   the heat formulation (A), a generic `volumetric_exchange` source in heat
   (B), or a one-role coupling (C)? *Recommendation:* A; add B to heat too only
   if you want the term for non-biological models.
2. **Where do the blood properties live** (ρ_b, c_b, T_a)? Wait for
   physics-level parameters (ADR 0027 §2) and write them once under the
   physics, or start with a per-region source `blood_perfusion`?
   *Recommendation:* build ADR 0027 §2 first (it also serves species and pde)
   and put them there; perfusion and metabolism stay material properties.
3. **Perfusion units in the library.** IT'IS gives perfusion per mass
   (mL/(min·kg)); the equation needs per volume (1/s). Store the source's
   value and unit (`perfusion_rate_specific`) and convert with the tissue
   density at load, or store ω_b in 1/s already converted, with the
   conversion written in the reference note? *Recommendation:* store in 1/s
   with the conversion and the density used recorded in the file; one
   property, one unit, no hidden coupling between properties.
4. **Source of the tissue values.** IT'IS database (redistribution terms not
   stated on its page; ask IT'IS or cite only), or the primary papers each
   IT'IS value comes from? *Recommendation:* cite the primary sources per
   value (Duck 1990 and the papers IT'IS lists), and IT'IS as the
   compilation; do not copy their tables wholesale until the terms are clear.
5. **Damage field.** Store Ω in DG0 (one value per cell, cheap, robust) or in
   the temperature's space (smoother maps, same output)? *Recommendation:* in
   the temperature's Lagrange space evaluated at the nodes (Ω depends only on
   T at the same point, so nodal integration is exact for the ODE and needs
   no projection); DG0 as an option for coarse 3D meshes.
6. **Scope of the first PR.** Pennes stationary and transient with the
   verification of item 4 only, damage and SAR in later PRs? *Recommendation:*
   yes; the tissue library (liver, muscle, fat, blood) in the same PR so the
   example runs from library values.
7. **COMSOL cross-benchmark.** Use the ablation case of your thesis (needs
   the `.mph` and its data outside git, as `heat_plate_comsol` did) for the
   damage PR? *Recommendation:* yes, for the damage PR, not for Pennes (the
   analytic cases are enough there).

## Author's answers

Jânio, 2026-12-10: *"Aceito todas as recomendações da ADR 0032, pode seguir"*. Every question above is answered with its recommendation: (1) option A, a `bioheat` physics in `omphys-bio` reusing the heat formulation; (2) build physics-level parameters (ADR 0027 §2) first and put ρ_b, c_b and T_a there, perfusion and metabolism stay material properties; (3) perfusion stored in 1/s, with the conversion and the density used written in the file; (4) primary sources per value, IT'IS cited as the compilation, no wholesale copy of its tables (the four tissue files of PR #152 are to be redone that way); (5) damage Ω in the temperature's Lagrange space, DG0 as an option; (6) first PR: Pennes stationary and transient with the verification of item 4 and the tissue library (liver, muscle, fat, blood); damage and SAR later; (7) the ablation case of the thesis as the COMSOL benchmark of the damage PR.

## References

- H. H. Pennes, "Analysis of tissue and arterial blood temperatures in the
  resting human forearm", *J. Appl. Physiol.* 1(2):93–122, 1948.
  <https://doi.org/10.1152/jappl.1948.1.2.93>
- F. C. Henriques, A. R. Moritz, "Studies of thermal injury. I. The
  conduction of heat to and through skin and the temperatures attained
  therein", *Am. J. Pathol.* 23(4):531–549, 1947.
  <https://www.ncbi.nlm.nih.gov/pmc/articles/PMC1934304/>
- J. A. Pearce, "Comparative analysis of mathematical models of cell death
  and thermal damage processes", *Int. J. Hyperthermia* 29(4):262–280, 2013.
  <https://doi.org/10.3109/02656736.2013.786140>
- E. J. Berjano, "Theoretical modeling for radiofrequency ablation:
  state-of-the-art and challenges for the future", *BioMed. Eng. OnLine*
  5:24, 2006. <https://doi.org/10.1186/1475-925X-5-24>
- Z.-S. Deng, J. Liu, "Analytical study on bioheat transfer problems with
  spatial or transient heating on skin surface or inside biological bodies",
  *J. Biomech. Eng.* 124(6):638–649, 2002. <https://doi.org/10.1115/1.1516810>
- IT'IS Foundation, Tissue Properties Database (P. A. Hasgall et al.).
  <https://itis.swiss/virtual-population/tissue-properties/database/>
- F. A. Duck, *Physical Properties of Tissue: A Comprehensive Reference
  Book*, Academic Press, 1990; chapter 2, "Thermal Properties of Tissue".
  <https://doi.org/10.1016/B978-0-12-222800-1.50006-1>
- COMSOL Multiphysics 6.4, *Heat Transfer Module User's Guide*, "Theory for
  Bioheat Transfer" (p. 197–199) and "Bioheat", "Biological Tissue" (p.
  547–548). <https://doc.comsol.com/>
