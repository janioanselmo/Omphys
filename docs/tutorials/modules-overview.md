# Modules overview

The core of Omphys knows no physics: geometry, mesh, materials, studies and the
solver driver are generic. Each physics comes from a **module**, a separate
Python package; `omphys modules` lists the installed ones. This page says what
each module of release 1.0.0 solves. The equations, assumptions and
verification of each are in the [theory manual](../theory/index.md); every key
of the model file is in the [model file reference](../reference/model-file.md).

## At a glance

| Package | Kind | Physics or coupling (`type`) | Field (unit) | Studies |
| --- | --- | --- | --- | --- |
| `omphys-heat` | physics | `heat_transfer` | `temperature` (K) | stationary, transient, eigenvalue (decay rates) |
| `omphys-electric` | physics | `electric_currents`, `electrostatics` | `electric_potential` (V) | stationary; in transient steps quasi-static or electroquasistatic |
| `omphys-solid` | physics | `solid_mechanics`, `solid_mechanics_plane_stress` | `displacement` (m, vector) | stationary, transient (quasi-static or dynamic), eigenfrequency |
| `omphys-species` | physics | `species_transport` | `concentration` (mol/m³) | stationary, transient |
| `omphys-flow` | physics | `laminar_flow` | `velocity` (m/s, vector), `pressure` (Pa) | stationary, transient |
| `omphys-rf` | physics | `electromagnetic_waves`, `cavity_modes` (in development, in no release yet) | `electric_field_real`, `electric_field_imag` (V/m, vectors); `electric_field` | stationary, transient with a temperature that its material reads; `eigenfrequency` for `cavity_modes` |
| `omphys-pde` | physics | `pde` (your own equation, coefficient form) | named in the model (unit in the model) | stationary, transient |
| `omphys-bio` | application | `bioheat` (Pennes, Arrhenius thermal damage) | `temperature` (K) | stationary, transient |
| `omphys-multiphysics` | coupling | `joule_heating`, `thermal_expansion`, `electromagnetic_heating` (needs `omphys-rf`) | none of its own | as the physics it couples |
| `omphys-chemistry` | coupling | `reactions`, and a command that reads a mechanism | none of its own | as the physics it couples |
| `omphys-cosim` | coupling | none: the type `precice` of `co_simulation`, which exchanges the data of a boundary with another program | none of its own | transient |
| `omphys-battery` | application | none: the type `battery_cell` of `co_simulation`, which heats a region of `heat_transfer` | none of its own | transient |

Common to the physics modules:

- Geometry in `1d`, `2d`, `3d` and `2d_axisymmetric` (solid mechanics: `2d`
  is plane strain or plane stress, `3d`, `2d_axisymmetric`; laminar flow: not `1d`;
  electromagnetic waves: only `3d`).
- Lagrange elements P1 by default, P2 (and P3 for heat and electric currents)
  with `discretization: {degree: 2}`; laminar flow starts at P2.
  Electromagnetic waves use Nédélec elements.
- Values of conditions and sources as constants with a unit, expressions or
  tables in space and time; see
  [Values that vary](../reference/model-materials.md#values-that-vary-expressions-and-tables).
- A physics may apply to part of the regions
  ([how-to](../how-to/solve-a-physics-on-part-of-the-regions.md)).
- Every boundary of a physics reports a consistent ("reaction") quantity in
  `manifest.json`, exact to round-off in the balance of the whole domain.
- Results: one XDMF file per study and physics, `manifest.json`, and a CSV per
  field when the model has [probes](../how-to/sample-fields-with-probes.md).

Since 0.1.0, release 1.0.0 added electrostatics and the electroquasistatic
formulation, hyperelastic solids, anisotropic properties
([how-to](../how-to/model-an-anisotropic-material.md)) and the first application
module, `omphys-bio` (Pennes bioheat with thermal damage; theory:
[Bioheat](../theory/bioheat.md), tutorial: [RF ablation](rf-ablation.md),
electrostatics: [theory](../theory/electrostatics.md)). The sections below describe
each module's core; the [model file reference](../reference/model-file.md) has
every option. Laminar flow, `omphys-flow`, came in 1.1.0. Later, as
demand comes (see the [architecture document](../explanation/architecture.md)): magnetics,
acoustics and others.

## Heat transfer (`omphys-heat`)

Conduction with convection and radiation at boundaries, in solids (no flow).

| | |
| --- | --- |
| Material properties | `thermal_conductivity` (W/(m·K)); for transient steps `density` (kg/m³) and `heat_capacity` (J/(kg·K)); constants or tables in temperature |
| Boundary conditions | `temperature`, `heat_flux` (W/m², inward positive) or `total_power` (W), `convection` (h, T∞), `radiation` to the surroundings (`emissivity`, `ambient_temperature`); no condition = insulated |
| Interfaces | surface heat source, fixed temperature, thermal contact resistance |
| Sources | `heat_source` (`power_density`, W/m³) |
| Boundary quantity | `heat_flow` (W, positive leaving) |
| Time | backward Euler, Crank-Nicolson, fixed or adaptive step |

Tutorial: [Your first heat conduction simulation](first-heat-simulation.md).
Theory: [Heat transfer](../theory/heat-transfer.md).

## Electric currents (`omphys-electric`)

Stationary conduction currents in conductors, $\nabla\cdot(\sigma\nabla V) = 0$
plus sources.

| | |
| --- | --- |
| Material property | `electrical_conductivity` (S/m), constant or tabulated |
| Boundary conditions | `electric_potential`, `ground`, `normal_current_density` (A/m²) or `total_current` (A); no condition = insulated |
| Interfaces | fixed potential or ground, contact resistance (`electrical_contact`, Ω·m²), thin resistive layer |
| Sources | `current_source` (A/m³) |
| Boundary quantity | `current` (A, positive leaving); `contact_power` (W) on contact interfaces |
| Derived field | `current_density` (A/m², the vector −σ∇V, discontinuous) |
| Time | quasi-static: in a transient step the potential is solved at each instant, with no time derivative |

Tutorial: [Electric currents in a busbar](electric-busbar.md).
Theory: [Electric currents](../theory/electric-currents.md).

## Solid mechanics (`omphys-solid`)

Linear elasticity of isotropic solids, small strains: statics, natural
frequencies and elastodynamics.

| | |
| --- | --- |
| Physics | `solid_mechanics` (3D, axisymmetric, plane strain in `2d`), `solid_mechanics_plane_stress` (plane stress in `2d`) |
| Material properties | `youngs_modulus` (Pa), `poissons_ratio` (below 0.5), `density` (kg/m³, for gravity, eigenfrequency and dynamic steps) |
| Boundary conditions | `fixed`, `prescribed_displacement` (by component), `traction` (Pa, by component) or `total_force` (N, by component), `pressure` (Pa, positive pushes); no condition = free |
| Sources | `body_force` (N/m³), `gravity` (m/s², with the density) |
| Outputs | `displacement`, `von_mises_stress` (Pa); `reaction_force_<axis>` per boundary (N, or N/m in plane 2D); in dynamic steps the velocity (and the acceleration on request) and the energies |
| Studies | `stationary`; `eigenfrequency` (natural frequencies in Hz and mode shapes); `transient` with `dynamics: dynamic` (generalized-α, Rayleigh damping, initial displacement and velocity) or quasi-static (the default) |

Vector components are named after the coordinates of the model:
`traction_x`, `traction_y`, `displacement_r`, ...

Tutorials: [A steel cantilever](solid-cantilever.md),
[Vibrations of steel parts](solid-vibrations.md).
Theory: [Solid mechanics](../theory/solid-mechanics.md).

## Species transport (`omphys-species`)

One diluted species carried by a given velocity, diffusing and reacting. A model holds
several species as several setups, each naming its concentration (`field: c_a`), coupled
by reactions written in `species_source` (example `examples/species/consecutive_reactions`).

| | |
| --- | --- |
| Material property | `diffusivity` (m²/s), constant or tabulated in the concentration or in another physics' field |
| Boundary conditions | `concentration`, `molar_flux` (mol/(m²·s), inward), `mass_transfer` (coefficient in m/s and external concentration), `outflow`; no condition = impermeable |
| Sources | `advection` (velocity in m/s, SUPG stabilisation on by default), `reaction` (first order, rate constant in 1/s), `species_source` (mol/(m³·s); may read other species), `diffusion` (a diffusivity in space and fields, replacing the material's) |
| Boundary quantity | `molar_flow` (mol/s, positive leaving) |
| Time | backward Euler, Crank-Nicolson, fixed or adaptive step |

Tutorial: [A reactive channel](species-reactive-channel.md).
Theory: [Transport of a diluted species](../theory/species-transport.md).

## Laminar flow (`omphys-flow`)

Incompressible flow of a Newtonian fluid: Navier-Stokes, or Stokes with
`options: {inertia: false}`; example `examples/flow/lid_driven_cavity`. The velocity
is of degree 2 by default, or 3 (the pressure takes one degree less). Not in 1D.

| | |
| --- | --- |
| Material properties | `dynamic_viscosity` (Pa·s), `density` (kg/m³) |
| Boundary conditions | `wall` (at rest or moving), `inlet_velocity` (by component or `normal_velocity`), `outlet`, `pressure`, `symmetry`, `slip`, `pressure_point`; no condition = free of stress |
| Sources | `body_force` (N/m³), `gravity` (m/s²) |
| Boundary quantities | `volumetric_flow` (m³/s, positive leaving), `force_x`, `force_y`, ... (N, by the fluid on the boundary) |

Theory: [Laminar incompressible flow](../theory/laminar-flow.md).

## Electromagnetic waves (`omphys-rf`)

In development: in the repository, in no release yet. The electric field at one frequency, as two
fields, its real and imaginary parts (peak values). Only in 3D, with Nédélec elements of degree 2
(the default) or 1.

| | |
| --- | --- |
| Parameter | `frequency` (Hz) |
| Material properties | `relative_permittivity`, `dielectric_loss`, `electrical_conductivity` (S/m), `relative_permeability`; the first three may be tables or expressions of the temperature |
| Boundary conditions | `perfect_electric_conductor`, `perfect_magnetic_conductor`, `port` (`number`, `incident_power`; TE10 of a rectangular guide), `absorbing` (first order), `surface_impedance` (`electrical_conductivity`, `relative_permeability`, `thickness`); every outer boundary needs one |
| Source | `current_density` (A/m², `current_density_real_x`, ..., `current_density_imag_z`) |
| Open space | `matched_layer` under `sources` (`regions`, `reflection`): regions around the others where the wave dies |
| Derived fields | `electric_field_norm` (V/m), `dissipated_power_density` (W/m³) |
| Results | S-parameters `s_<i><j>_real`, `_imag`, `_modulus`, `_db`, `_phase`; `port_<i>_other_modes`; `dissipated_power` (W) per region; `outgoing_power` (W) per absorbing boundary and per matched layer; `wall_dissipated_power` (W) per boundary |

`cavity_modes` finds the natural frequencies and the fields (`electric_field`) of a closed cavity without losses, in an
`eigenfrequency` step. Material properties: `relative_permittivity`, `relative_permeability`; boundary conditions:
`perfect_electric_conductor`, `perfect_magnetic_conductor`.

Theory: [Electromagnetic waves](../theory/electromagnetic-waves.md). Tutorial:
[A window in a waveguide](waveguide-window.md). Recipes:
[Model a waveguide](../how-to/model-a-waveguide.md).

## Your own equation (`omphys-pde`)

One scalar field whose equation you write in the model file, in coefficient
form: $d_a \partial_t u + \nabla\cdot(-c\nabla u - \alpha u + \gamma) +
\beta\cdot\nabla u + a u = f$. You name the field and give its unit and the
unit of the equation; every coefficient's unit follows and is checked.

| | |
| --- | --- |
| Coefficients | `diffusion` (scalar, diagonal or full matrix), `conservative_convection`, `convection`, `absorption`, `conservative_source`, `source`, `damping`; constants, expressions in space, time, the field, its gradient (`diff`) and other physics' fields; `by_region` overrides |
| Boundary conditions | `dirichlet`, `flux` (inward flux and absorption); no condition = zero flux |
| Boundary quantity | `flow` (outward, in `source_unit` × m³) |
| Verification | `omphys verify`: manufactured solution and convergence rates of your equation |

Tutorial: [Your own equation: a boundary layer](your-own-equation.md).
Theory: [A PDE written in the model file](../theory/pde.md); keys:
[The `pde` physics](../reference/pde.md).

## Couplings (`omphys-multiphysics`)

A coupling module adds terms that link physics, so that the physics modules
never depend on each other. It offers three couplings:

- `joule_heating`: the electric current heats the conductor with
  $\sigma|\nabla V|^2$ (W/m³), and it reports the `joule_power` per region;
- `thermal_expansion`: the temperature strains a solid,
  $\alpha (T - T_\mathrm{ref})$, for thermal stress, also with inertia
  (thermal shock);
- `electromagnetic_heating`: the losses of a wave heat the material, and those of metal walls their
  surface; the wave may read the temperature back. It needs the physics of
  `omphys-rf`, which is in no release yet.

Physics may also be coupled through the
data alone: an `electrical_conductivity` tabulated in `temperature` makes the
electric physics read the temperature.

Physics that read each other form a coupled group, solved either segregated (a
fixed point, the default) or monolithic (one Newton's method on all the
fields); see [Choose a coupling strategy](../how-to/choose-a-coupling-strategy.md).

Tutorial: [Joule heating of a wire](joule-heating-wire.md). How-to:
[Compute thermal stress](../how-to/compute-thermal-stress.md).
Theory: [Coupled physics and Joule heating](../theory/multiphysics.md).

## Reaction mechanisms (`omphys-chemistry`)

A preview, on PyPI from 1.3.0. The command `python -m omphys_chemistry` reads a mechanism file with
[Cantera](https://cantera.org), once and outside any run, and writes the reactions among the
species you name into a reaction file. The coupling `reactions` reads that file, binds each species
to a `species_transport` physics, adds the production of each one and the heat of reaction, and
reports the rate of each reaction per region. Irreversible and reversible Arrhenius reactions only;
any other rate law is refused by the name of the reaction. Running the model does not need Cantera.

```bash
python -m omphys_chemistry mechanism.yaml --species A --species B --reactions -o reactions.yml
```

The same command can write the reactions as sources to paste into the model instead, which then runs
without this module.

Example: `examples/multiphysics/exothermic_slab`. How-to:
[Use a reaction mechanism](../how-to/use-a-reaction-mechanism.md). Reasons and limits:
[ADR 0064](../adr/0064-reaction-mechanisms-from-cantera.md).

## Battery cells (`omphys-battery`)

A preview, on PyPI from 1.3.0. A lithium-ion cell heats a region of a `heat_transfer` model and follows its mean
temperature, step by step: the electrochemistry (single particle models or Doyle-Fuller-Newman, with
published parameter sets) is solved by [PyBaMM](https://pybamm.org), an optional extra, and the
conduction and the cooling by Omphys, in the real geometry. The run gives the voltage, the state of
charge, the heat and the mean temperature in a CSV file and in the manifest. One cell or several, with
a constant current or one in a table of time, in `2d_axisymmetric` and `3d`.

Example: `examples/multiphysics/battery_discharge`. How-to:
[Heat a model with a battery cell](../how-to/heat-a-model-with-a-battery-cell.md). Every key:
[Battery cell](../reference/model-couplings.md#battery-cell). Reasons and limits:
[ADR 0065](../adr/0065-battery-cells-with-pybamm.md).

## Co-simulation (`omphys-cosim`)

A preview, on PyPI from 1.3.0. A transient step is solved together with another
program, a second Omphys or any solver with an adapter for [preCICE](https://precice.org): the two
exchange values and flows (temperature and heat flow, displacement and force) on a shared boundary.
preCICE is optional and comes from conda-forge; `omphys validate` works without it.

Examples: `examples/cosim/two_slabs` and `examples/cosim/stirred_tank`. How-to:
[Co-simulate with another program](../how-to/co-simulate-with-precice.md). Reasons and limits:
[ADR 0053](../adr/0053-co-simulation-with-precice.md).
