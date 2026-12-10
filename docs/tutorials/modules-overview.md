# Modules overview

The core of Omphys knows no physics: geometry, mesh, materials, studies and the
solver driver are generic. Each physics comes from a **module**, a separate
Python package; `omphys modules` lists the installed ones. This page says what
each module of the first release solves. The equations, assumptions and
verification of each are in the [theory manual](../theory/index.md); every key
of the model file is in the [model file reference](../reference/model-file.md).

## At a glance

| Package | Kind | Physics or coupling (`type`) | Field (unit) | Studies |
| --- | --- | --- | --- | --- |
| `omphys-heat` | physics | `heat_transfer` | `temperature` (K) | stationary, transient |
| `omphys-electric` | physics | `electric_currents` | `electric_potential` (V) | stationary; quasi-static in transient steps |
| `omphys-solid` | physics | `solid_mechanics`, `solid_mechanics_plane_stress` | `displacement` (m, vector) | stationary |
| `omphys-species` | physics | `species_transport` | `concentration` (mol/m³) | stationary, transient |
| `omphys-multiphysics` | coupling | `joule_heating` | none of its own | as the physics it couples |

Common to the physics modules:

- Geometry in `1d`, `2d`, `3d` and `2d_axisymmetric` (solid mechanics: `2d`
  is plane strain or plane stress, `3d`, `2d_axisymmetric`).
- Lagrange elements P1 by default, P2 (and P3 for heat and electric currents)
  with `discretization: {degree: 2}`.
- Values of conditions and sources as constants with a unit, expressions or
  tables in space and time; see
  [Values that vary](../reference/model-file.md#values-that-vary-expressions-and-tables).
- A physics may apply to part of the regions
  ([how-to](../how-to/solve-a-physics-on-part-of-the-regions.md)).
- Every boundary of a physics reports a consistent ("reaction") quantity in
  `manifest.json`, exact to round-off in the balance of the whole domain.
- Results: one XDMF file per study and physics, `manifest.json`, and a CSV per
  field when the model has [probes](../how-to/sample-fields-with-probes.md).

Not in this release: eigenvalue (natural modes, buckling) studies, thermal
stress, a user-defined PDE, and the planned application modules
(`omphys-bio`).

## Heat transfer (`omphys-heat`)

Conduction with convection and radiation at boundaries, in solids (no flow).

| | |
| --- | --- |
| Material properties | `thermal_conductivity` (W/(m·K)); for transient steps `density` (kg/m³) and `heat_capacity` (J/(kg·K)); constants or tables in temperature |
| Boundary conditions | `temperature`, `heat_flux` (W/m², inward positive), `convection` (h, T∞), `radiation` to the surroundings (`emissivity`, `ambient_temperature`); no condition = insulated |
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
| Boundary conditions | `electric_potential`, `ground`, `normal_current_density` (A/m²); no condition = insulated |
| Interfaces | fixed potential or ground, contact resistance (`electrical_contact`, Ω·m²), thin resistive layer |
| Sources | `current_source` (A/m³) |
| Boundary quantity | `current` (A, positive leaving); `contact_power` (W) on contact interfaces |
| Time | quasi-static: in a transient step the potential is solved at each instant, with no time derivative |

Tutorial: [Electric currents in a busbar](electric-busbar.md).
Theory: [Electric currents](../theory/electric-currents.md).

## Solid mechanics (`omphys-solid`)

Linear elasticity of isotropic solids, small strains, stationary.

| | |
| --- | --- |
| Physics | `solid_mechanics` (3D, axisymmetric, plane strain in `2d`), `solid_mechanics_plane_stress` (plane stress in `2d`) |
| Material properties | `youngs_modulus` (Pa), `poissons_ratio` (below 0.5), `density` (kg/m³, for gravity) |
| Boundary conditions | `fixed`, `prescribed_displacement` (by component), `traction` (Pa, by component), `pressure` (Pa, positive pushes); no condition = free |
| Sources | `body_force` (N/m³), `gravity` (m/s², with the density) |
| Outputs | `displacement`, `von_mises_stress` (Pa); `reaction_force_<axis>` per boundary (N, or N/m in plane 2D) |

Vector components are named after the coordinates of the model:
`traction_x`, `traction_y`, `displacement_r`, ...

Tutorial: [A steel cantilever](solid-cantilever.md).
Theory: [Solid mechanics](../theory/solid-mechanics.md).

## Species transport (`omphys-species`)

One diluted species carried by a given velocity, diffusing and reacting.

| | |
| --- | --- |
| Material property | `diffusivity` (m²/s) |
| Boundary conditions | `concentration`, `molar_flux` (mol/(m²·s), inward), `mass_transfer` (coefficient in m/s and external concentration), `outflow`; no condition = impermeable |
| Sources | `advection` (velocity in m/s, SUPG stabilisation on by default), `reaction` (first order, rate constant in 1/s), `species_source` (mol/(m³·s)) |
| Boundary quantity | `molar_flow` (mol/s, positive leaving) |
| Time | backward Euler, Crank-Nicolson, fixed or adaptive step |

Tutorial: [A reactive channel](species-reactive-channel.md).
Theory: [Transport of a diluted species](../theory/species-transport.md).

## Couplings (`omphys-multiphysics`)

A coupling module adds terms that link physics, so that the physics modules
never depend on each other. In this release it offers `joule_heating`: the
electric current heats the conductor with $\sigma|\nabla V|^2$ (W/m³), and it
reports the `joule_power` per region. Physics may also be coupled through the
data alone: an `electrical_conductivity` tabulated in `temperature` makes the
electric physics read the temperature.

Physics that read each other form a coupled group, solved either segregated (a
fixed point, the default) or monolithic (one Newton's method on all the
fields); see [Choose a coupling strategy](../how-to/choose-a-coupling-strategy.md).

Tutorial: [Joule heating of a wire](joule-heating-wire.md).
Theory: [Coupled physics and Joule heating](../theory/multiphysics.md).
