# ADR 0049: Electrostatics is a separate physics of `omphys-electric`, with charge conditions, floating conductors by superposition, and energy and capacitance as outputs

- **Status:** Accepted (pre-approved, 2026-12-09)
- **Date:** 2026-12-11
- **Ticket:** `ELECTROSTATICS_PHYSICS` (RF-14, mandatory: "electric currents and
  electrostatics")

## Context

`omphys-electric` has one physics, `electric_currents` (ADR 0018): conduction,
`−∇·(σ∇V) = Q_j`, stationary or quasi-static, with the electroquasistatic option of
ADR 0044 (PR #239) that adds the displacement current `−∇·(ε ∂∇V/∂t)` and introduces the
material property `relative_permittivity` (ε_r, dimensionless, `ε = ε₀ ε_r`,
ε₀ = 8.8541878188e-12 F/m, CODATA 2022). ADR 0044, decision 9, already decided that
electrostatics would be a separate physics of the same module, reading the same
property, because its conditions (charge, not current) and its outputs (energy,
capacitance) differ. This ADR fixes that physics.

Electrostatics solves Gauss's law with `E = −∇V` in perfect dielectrics:

$$
-\nabla\cdot(\varepsilon_0\varepsilon_r\nabla V) = \rho_v ,
\qquad \mathbf{D} = \varepsilon_0\varepsilon_r\mathbf{E}.
$$

Typical uses: capacitors and capacitance matrices of electrode sets (sensors, MEMS,
interconnects, cable sections), field concentration and insulation design (field
strength at edges, layered insulation), fields of fixed charge distributions, and the
instantaneous (capacitive) response of a layered dielectric. RF-14 is part of v1.0.

Forces: rule 2 (all charge and capacitance logic stays in the module; the core only
offers generic mechanisms already there: conditions on boundaries and interfaces,
ADR 0020; sub-domains, ADR 0025; boundary reactions; region quantities); the backend's
linear path (one assembly, one factorisation) should be reused; a floating conductor
(unknown constant potential, given total charge) is a non-local condition the core does
not have; the relation with EQS must be clear to users (a conducting medium reaches the
conduction steady state, not the electrostatic one); verification (rule 6).

## Decision

### 1. Physics `electrostatics` in `omphys-electric`

- Field `electric_potential` (V), as `electric_currents`, so expressions, probes and
  couplings read the same name; `renamable_field` (ADR 0035) is set, so a model that holds
  both physics on overlapping regions renames one.
- Material property `relative_permittivity`, the one of ADR 0044, here **required**,
  `ε_r > 0` (exclusive minimum 0); constant, table (of the temperature or another field),
  expression (ADR 0045) or tensor (ADR 0048). A permittivity that reads the own potential
  or field strength (nonlinear dielectric) goes to Newton's residual by the rule of
  ADR 0045, decision 5.
- Stationary, and quasi-static in transient studies (`quasi_static=True`: solved at each
  instant with the data of that instant, no initial value), like `electric_currents`.
  Plane 1D/2D/3D and `2d_axisymmetric` (measure `2πr dx`); degrees 1, 2, 3 (ADR 0017).
- The usual region set is the **dielectrics only** (ADR 0025): conductors are left out
  of the physics' regions (or out of the mesh), and their surfaces are boundaries with a
  potential or floating condition. Meshing a conductor as a high-ε_r region is allowed
  but not recommended (the documentation explains why: ill-conditioned, charge not on
  the surface).

### 2. Source

`space_charge_density` ρ_v (C/m³), varying in space, time and other fields (so a species
concentration can give `F Σ z_i c_i`, the Poisson part of a future Poisson–Nernst–Planck
model; open question 4).

### 3. Conditions

Signs follow the weak form: integrating `∫ε∇V·∇v dx` by parts leaves
`∫(ε∇V·n) v ds` with `n` the outward normal, and `ε∇V·n = −D·n`.

| Type | Kind, placement | Data | Meaning |
| --- | --- | --- | --- |
| `electric_potential` | Dirichlet, any | `electric_potential` (V) | fixed potential (an electrode) |
| `ground` | Dirichlet, any | — | V = 0 |
| `zero_charge` | natural, outer | — | `n·D = 0` (the default on boundaries without a condition; the explicit type only documents it) |
| `surface_charge_density` | Neumann, outer or interface | `surface_charge_density` ρ_s (C/m²) | outer: `−n·D = ρ_s`, i.e. `L += ∫ρ_s v ds`; interface (ADR 0020): `n₁·(D₂ − D₁) = ρ_s` on the internal facets, `L += ∫ρ_s v dS` (the potential stays continuous) |
| `floating_potential` | non-local, outer | `charge` Q (C; 0 by default) | the boundaries given form one conductor at an unknown constant potential V_f whose total charge `∮ −n·D ds = Q` (decision 4) |
| `thin_dielectric_layer` | contact, interface | `thickness` d (m), `relative_permittivity` ε_l | an unmeshed layer: `D_n = ε₀ε_l (V₁ − V₂)/d`, the potential jumps; the contact machinery of ADR 0020 with conductance ε₀ε_l/d in place of σ_l/d, stationary steps |

The `thin_dielectric_layer` is the stationary counterpart of the contact capacitance that
ADR 0044 (open question 1) left for EQS; the two share the helper when that one is
decided. All data may vary in space and time (ADR 0015).

### 4. Floating conductors: superposition, not a new global unknown in the core

For a permittivity that does not depend on the own field, the problem is linear and the
potential with `n` floating conductors is

$$
V = V_0 + \sum_{k=1}^{n} V_{f,k}\,\varphi_k ,
$$

where `V₀` solves the model with every floating conductor at 0 V, and `φ_k` solves it
with conductor `k` at 1 V, the other floating conductors and the Dirichlet boundaries at
0 and no sources. The charges are linear in the unknowns,
`Q_k = Q_{0,k} + Σ_j C_kj V_{f,j}`, with `C_kj` the charge on `k` of `φ_j` (the
consistent boundary reaction, decision 5); the `n × n` system `C V_f = Q − Q₀` gives the
potentials, then `V` is assembled. That is `n + 1` solves with **one** matrix and one
factorisation, done inside the formulation through the backend's linear solve, exact (no
penalty), and parallel-safe (`n` is small and every rank solves the same `n × n` system).
A dolfinx "Real" element or `dolfinx_mpc` would add a dependency or a mixed space for a
handful of scalars. A floating conductor with a nonlinear permittivity is refused in v1
(open question 2). Each V_f goes to the manifest.

### 5. Outputs

- **Boundary quantity `charge`** (C; C/m in plane 2D, per unit depth; axisymmetric in C
  for the full revolution), on every boundary with a Dirichlet or floating condition: the
  consistent charge, the residual of the form tested with the boundary's indicator (as
  `current` in `electric_currents`): the charge on the electrode, `Q = ∮ −n·D ds` with `n`
  the outward normal of the dielectric, positive when `D` enters the dielectric from it.
  It converges at twice the rate of the potential's gradient, and the charges of all
  boundaries sum to minus the space and surface charges of the model (Gauss).
- **Derived fields** (discontinuous Lagrange of one degree less than the potential, as
  `current_density`): `electric_field` E = −∇V (V/m), `electric_displacement`
  D = ε₀ε_r E (C/m²; with a tensor ε_r, ADR 0048, D may be at an angle to E) and
  `electric_energy_density` w = ½E·D (J/m³).
- **Region quantity `electric_energy`** W = ½∫E·D dx per region and in total (J; J/m in
  plane 2D). For a nonlinear permittivity the "½" form is the coenergy only for a linear
  medium; the documentation says so and the region quantity is still ½∫E·D (open
  question 3).
- **Capacitance matrix**, on request: `physics.<label>.capacitance: {terminals: [t1, t2,
  ...]}`, each terminal one boundary or a list of boundaries that carry a Dirichlet or
  floating condition (*declared by a `terminal` name on the conditions instead: see the
  addendum of 2026-12-12*). The formulation solves with terminal `j` at 1 V and the others at 0
  (the superposition of decision 4, the same factorisation) and writes the Maxwell
  capacitance matrix `C_ij` (F, F/m in plane 2D), its symmetry error, the mutual
  capacitances `−C_ij` and, for two terminals, the two-terminal capacitance
  `C = (C₁₁C₂₂ − C₁₂²)/(C₁₁ + C₂₂ + 2C₁₂)`; a single terminal against ground gives `C₁₁`.
  Boundaries not listed keep their conditions (grounded shields stay grounded); sources
  and fixed charges are ignored in these solves (capacitance is a property of the
  geometry and the dielectrics). Refused with a nonlinear permittivity.
- **Forces** (Maxwell stress `T = D⊗E − ½(E·D)I`, `F = ∮T·n ds` on a surface around a
  body, or virtual work from the capacitance matrix) are **later**: they need a
  boundary-integral output of a tensor and a coupling to the solid module. Open
  question 5.

### 6. Relation to `electric_currents` and EQS

- Electrostatics is the limit of EQS **with no conduction** (σ = 0). In a medium with any
  conductivity, the steady state is the conduction solution, whatever ε is; electrostatics
  gives the *instantaneous* (capacitive) division at a voltage step, the first state of an
  EQS transient (ADR 0044, decision 5). The theory page states it with the two-layer
  example.
- The permittivity helper (`ε₀ ε_r` per region, constant, table, expression or tensor) is
  shared by the two formulations in the module.
- No coupling module is needed in v1: Joule heating does not apply (no conduction). A
  potential or charge read by another physics uses the ordinary field reads (ADR 0018).

## Verification (rule 6)

Serial and `mpirun -n 2`, in `modules/electric/tests/integration/`:

1. **MMS:** plane 2D, 3D and axisymmetric, P1, P2 and P3, with ε_r piecewise constant on
   two regions (manufactured with continuous `D·n` across the interface) and ε_r an
   expression of x: L2 rates `p + 1`, H1 `p`; a manufactured interface surface charge
   (jump in `D·n`); a tensor ε_r once ADR 0048 lands.
2. **Parallel plate:** 1D, 2D and 3D, `V` linear, `Q = ε₀ε_r A V/d`, `C`, `W = ½CV²` to
   round-off (P1 exact).
3. **Layered dielectric:** two and three layers in series, interface potentials
   `V ε₂d₁/(ε₁d₂ + ε₂d₁)` and the series capacitance exact; the same with a fixed
   interface charge; a meshed thin layer against `thin_dielectric_layer`.
4. **Coaxial:** annulus in plane 2D, `C' = 2πε₀ε_r/ln(b/a)` (F/m) and `V(r)`; rates of the
   potential and of the charge-based capacitance; energy against `½C'V²`.
5. **Spheres:** concentric spheres, `C = 4πε₀ε_r ab/(b − a)`, axisymmetric and 3D; an
   isolated sphere with the exact `V = Q/(4πε₀ r)` on a truncated outer boundary.
6. **Floating conductors:** an uncharged floating plate between two electrodes (exact
   potential from the series capacitances); an isolated sphere with given charge `Q`
   (V_f = Q/(4πε₀a)); an uncharged conducting sphere in a uniform field (axisymmetric,
   exact `V = −E₀ r cos θ (1 − a³/r³)`, V_f = 0 by symmetry; and shifted so V_f ≠ 0).
7. **Capacitance matrix:** three concentric spheres against the closed-form Maxwell
   matrix; symmetry `|C_ij − C_ji|` to 1e-10 relative.
8. **EQS consistency:** the first backward-Euler step of an EQS two-layer capacitor with
   a vanishing σ and a small Δt equals the electrostatic solution (capacitive division).
9. **Unit tests** of the domain: conditions, placements, units, refusals (floating
   with a nonlinear ε_r, capacitance request naming a boundary without a potential).

An example (`examples/electric/capacitor_fringing`: a parallel-plate capacitor with
fringing fields, its capacitance against the ideal one) and a theory page
(`docs/theory/electrostatics.md`) come with the implementation.

## Alternatives considered

- **A choice of `electric_currents`** (`formulation: electrostatic`): rejected in
  ADR 0044, decision 9; the conditions and outputs differ, and a user picking
  "electrostatics" from the physics list should find it by name.
- **A new module** (`omphys-electrostatics`): the field, the permittivity helper, the
  contact machinery and the documentation are shared with `electric_currents`; a second
  module would duplicate them or depend on the first (rule 3 forbids physics modules
  depending on each other).
- **Floating potential by a Lagrange multiplier / global unknown** (a "Real" space or
  `dolfinx_mpc`): general (works for nonlinear ε) but needs a mixed or constrained system
  in the core for a few scalars; superposition is exact, cheap and local to the module.
  Revisit with open question 2.
- **Floating potential by a high-permittivity region:** approximate, ill-conditioned and
  the charge is not on the surface.
- **Capacitance from the energy only** (`C = 2W/V²`): gives the two-terminal value but not
  the matrix; the consistent charges give both, the energy is kept as a check.

## Consequences

- RF-14 is covered; `omphys-electric` lists two physics; the README's "Not yet: floating
  potential, electrostatics" goes away when the code lands (the floating potential in
  `electric_currents`, current-driven terminals, stays a separate gap).
- The superposition machinery (several right-hand sides with one factorisation) is a
  module-level helper first; if another physics needs it (a floating terminal in
  `electric_currents`, thermal "floating" bodies), it moves to the core as a generic
  linear-solve service with its own ADR.
- Implementation in small PRs: (1) domain, Dirichlet/Neumann/interface conditions,
  `charge`, derived fields and energy, MMS and analytical cases 1–5; (2) floating
  conductors and the capacitance matrix (cases 6–7); (3) `thin_dielectric_layer`,
  EQS consistency, example and theory page.

## Open questions (for the author)

1. **Name of the source and conditions:** `space_charge_density` and
   `surface_charge_density` follow the full-word style of the material names (commercial
   suites use "space charge density" and "surface charge density"). Keep?
2. **Floating conductors with a nonlinear permittivity:** needs the global-unknown
   approach (a block system with one row per conductor in Newton). Wanted in v1, or when
   a case asks? Recommendation: when a case asks.
3. **Energy with a nonlinear permittivity:** report `∫∫E·dD` (the stored energy for a
   field-dependent ε_r) instead of `½∫E·D`? Recommendation: keep `½∫E·D` with the
   documented caveat until a nonlinear-dielectric case exists.
4. **Poisson–Nernst–Planck** (space charge from `species_transport` concentrations, and
   migration of the species in E): a coupling module later, or out of scope for v1?
5. **Electrostatic forces** (Maxwell stress on a surface, and the coupling to
   `solid_mechanics` for electrostatic actuators): a later ADR, after v1?
6. **Open (infinite) domains:** truncation with `zero_charge` or `ground` far away is the
   v1 answer; a Kelvin transform or infinite elements would avoid large air boxes. Wanted?

## Addendum (2026-12-12): how terminals are declared and where the matrix goes

Implemented in the ticket `ELECTROSTATICS_EXTRAS` (pre-approved, 2026-12-09).

1. **Declaration.** Not a `capacitance` block under the physics: that would be a key the
   core schema knows for one physics (rule 2). The conditions `electric_potential`,
   `ground` and `floating_potential` take an optional identifier parameter `terminal`
   (the generic mechanism of ADR 0022); the boundaries of every condition with the same
   name form one terminal, in the order the names first appear. A setup that names at
   least one terminal gets the matrix; one that names none is solved as before. A
   terminal goes on outer faces of the physics' regions and needs a permittivity that does
   not read the potential or the time.
2. **Conductors that are not terminals.** Fixed potentials are held at 0 V (grounded
   shields). Floating conductors stay floating and uncharged: the matrix `M` over the
   terminals `T` and those conductors `F` is reduced, `C = M_TT − M_TF M_FF⁻¹ M_FT`.
3. **Solves.** One per terminal and per floating conductor that is not a terminal, on
   the matrix with every fixed and floating boundary held, factorised once (LU) and shared
   with the floating-conductor solves (decision 4); unit solves are cached by their set
   of raised boundaries. The model's own solve is unchanged.
4. **Two-terminal capacitance** computed as `−C₁₂ + C₁g C₂g/(C₁g + C₂g)` with the row sums
   `C_ig` (the formula of decision 5, written so that it stays defined, `−C₁₂`, when
   nothing else is grounded and the row sums vanish).
5. **Output, a small generic hook in the core.** A formulation may append a
   `MatrixReport` (name, unit, row and column labels, values, extra JSON keys) to
   `FenicsxContext.matrices`; the backend writes `<stem>_<name>.csv` (process 0) and an
   entry of `engine.matrices` in the manifest (study, step, physics, the matrix, the
   extra keys, the file), for single and coupled solves. The core does not know what the
   matrix means. Electrostatics reports `capacitance_matrix` in F (F/m in plane 2D, F/m²
   in 1D) with `terminals`, `symmetry_error`, `mutual_capacitance`, `ground_capacitance`,
   `solves` and, for two terminals, `two_terminal_capacitance`.
6. **Verification 7** extended: parallel plates (1D, 2D, 3D), layered dielectric (one and
   two terminals), plane and axisymmetric coaxial lines, concentric spheres, three
   concentric conductors (closed form, `C₁₃ = 0`, rows adding up to zero, and the middle
   one floating), two wires in a grounded box (mirror symmetry); serial and
   `mpirun -n 2`.

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.

## Addendum (2026-12-23): thin layers, force on conductors, EQS limit

Implemented in the ticket `ELECTROSTATICS_EXTRAS`.

1. **`thin_dielectric_layer`** as in decision 3, on the contact machinery of ADR 0020: the
   formulation's `contact` with `c_l = ε₀ε_l/d`. Its energy is a boundary quantity,
   `layer_energy`, not part of `electric_energy`.
2. **Not with floating conductors or terminals.** The superposition of decision 4 solves one
   continuous potential before the forms are returned; with a layer the backend calls
   `stationary` once per continuity group, and no group sees the whole problem. Refused at
   validation. Lifting it needs the superposition on the block system.
3. **Stationary steps only**, checked at validation (the backend refuses a quasi-static
   physics with a broken field in a transient step).
4. **Tensor permittivity** (verification 1) was already done with ADR 0048: MMS with
   principal values turned by 20°, 2D, P1 and P2, in `test_electric_anisotropic.py`, and
   plates with the axes turned by 90°, in `test_electrostatics_analytic.py`.
5. **Force on conductors** (decision 5, open question 5, without the solid coupling): option
   `maxwell_force: conductors` of the physics, off by default. A volume integral of the
   stress against a harmonic weight function, not the surface integral `∮T·n ds` of
   decision 5: on a plate with sharp corners the surface integral is 18 % off on the mesh
   where the volume one is 0.35 % off, and does not improve steadily with the mesh. The
   stress is `T = E⊗D − ½(E·D)I` with the convention `F = ∮T·n`, which for a tensor
   permittivity is not the `D⊗E` written above. Weights are zero on the interfaces between
   regions, so the force on a dielectric is never counted as a conductor's. Not offered: the
   force on a dielectric body.
6. **How the force is reported.** A formulation can report boundary integrals and
   consistent flows, not a number computed after the solve (`FenicsxContext.matrices` is
   read when the forms are built). The force is returned as the uniform traction whose
   integral over the boundary is the force. A small core hook for scalars computed after the
   solve would remove this detour.
7. **EQS consistency** (verification 8): one backward-Euler step of EQS from `V = 0` with
   `σ = 0` equals electrostatics to round-off; the difference is linear in a small `σ`.
8. **Example** `examples/electric/capacitor_fringing`.

## Addendum (2026-12-24): force next to a permittivity that varies

Implemented in the ticket `ELECTROSTATICS_EXTRAS`.

1. **Force on conductors with ε a function of position.** Where ε varies inside a region,
   `∂_j T_ij = ρ_v E_i − ½ E·(∂_i ε)E`, so the volume integral of the addendum of 2026-12-23
   gains `+∫ ½ γ E·(∂_i ε)E dx`: it takes away the force the field exerts inside the graded
   dielectric, and the force on the conductor alone is left. `∂_i ε` is the UFL derivative, so
   it covers expressions of the coordinates, tables and expressions in the field of
   another physics (a temperature), tensors, and local axes that turn in space.
2. **A correction.** Constant principal values with an orientation that varies in space were
   accepted before without this term, and the force was wrong: 4.9 % off on the finest mesh
   of the virtual-work test, without converging; now 0.03 %.
3. **Refused, with a message:** a permittivity that reads the potential or its gradient (the
   stress of a nonlinear dielectric needs the coenergy `∫D·dE` in place of `½E·D`, open
   question 3, and an ε that depends on the potential itself has no such energy); one that
   reads a state variable or the gradient of a field; an `if` decided
   by anything but the time or a global variable (its jump would be left out of `∂_i ε`
   silently: use `min`/`max`, or two regions).
4. **Tensor permittivity, 3D MMS** (verification 1): a full tensor with every off-diagonal
   entry, P1 and P2, in `test_electric_anisotropic.py`.

### Force on a dielectric body: options

*Decided on 2026-12-24, as recommended; what was built is in the next section.*

The formula follows from the same volume form: `γ = 1` on the whole closed body, 0 on the
conductors and outer boundaries that do not touch it, harmonic in the regions around it, and
the same integrals (stress, charge, `∂ε`, uncharged walls). A prototype on P2 meshes gave, for
a rod (ε_r = 4) near a wire in a grounded shell, 9 %, 2 % and 0.02 % against the derivative of
the energy with its position (meshes of 0.6, 0.3 and 0.15 mm), and for a slab partly inserted
between two plates, which it touches, `½ε₀(ε_r − 1)U²/d` to round-off. What it does not settle:

- **Which regions are bodies.** (a) Every region: with a slab in air, the air is a "body"
  too, and the traction on a shared interface is counted in both. (b) A list of region names
  given by the user. (c) A list of groups, so that a coated particle is one body.
- **Where to write it.** Options of a physics are a fixed set of words (`none`,
  `conductors`), so region names need a new key in the core schema, or a new kind of option.
- **A body that touches an electrode.** The force along the electrode is well defined; the
  force normal to it depends on how the traction is shared at the contact. Report the
  component only when no touching electrode faces that way, or report it with a stated
  convention (the charge on the electrode belongs to the electrode).
- **How to report it.** Region quantities are integrals with a total over the regions, which
  has no meaning here; the scalar hook of the addendum of 2026-12-23, item 6, would fit both
  forces.
- **A liquid around the body.** The Maxwell stress gives the force together with the
  pressure the field sets up in an incompressible liquid; the documentation must say so.

**Recommendation:** (c), as an option that takes region names (a small core change, generic),
with the scalar hook, and the normal component on a touching electrode refused with a
message. A decision for the author.

### Force on a dielectric body: decision (author, 2026-12-24) and what was built

The author accepted the three recommendations: groups of regions, each one a body; the force
of each body through a scalar hook, without a total; and only the component across the contact
refused where a body touches an electrode.

1. **`bodies`, a new key of a physics**, `physics.<label>.bodies: {particle: [core, coat],
   rod: rod}`, not an entry of `options`: an option is one word among a fixed set, with a
   default, and is recorded and listed as such; a group of regions has none of that. The names
   are the user's, so a result has a label of its own. The key is generic: a physics says what
   it reports per body in `PhysicsInterface.bodies` (empty: the key is refused), and the core
   checks the names, that the regions exist and lie in the physics' regions, and that a body
   does not take the name of a region unless it is that region alone. Bodies may share regions.
   Giving the key asks for the forces; it does not depend on the option `maxwell_force`.
2. **The scalar hook.** A formulation may define `scalar_quantities(context, setup, u)`, called
   after the solve with the derived fields, at the final time of a step. The numbers go to
   `region_quantities`, with the name of the body as the region and no total, so the manifest,
   the report, the sweeps and the benchmarks read them as they are. The conductors' force stays
   a boundary quantity: it is already published, and has a value at every output instant.
3. **The integral** runs over the regions *around* the body only, with the stress just outside
   its surface: what is inside (free charge, a graded or layered body, a thin layer on its
   surface) is part of the body. Where the body reaches an uncharged outer boundary, the
   stress inside it closes the surface. Each body has its own weight function, one P1 solve.
4. **Contact with an electrode.** The components with a non-zero normal on the contact are left
   out and a line of the run's notes gives the reason; the others are reported. The run does
   not stop: a slab sliding between two plates touches both. A body that touches an outer
   boundary with a surface charge has every component left out, since that charge is pulled
   along the surface too.
5. **Two bodies that touch** each get the force from the stress in the other one at the shared
   surface; the two do not add up to the force on the pair, which is a body of its own.
6. **Permittivity:** the rules of item 3 of this addendum, in every region of the physics.

## Addendum (2026-12-26): thin layers in transient steps, with floating conductors and terminals

Implemented in the ticket `ELECTROSTATICS_EXTRAS`; it lifts items 2 and 3 of the addendum of
2026-12-23.

1. **Transient steps.** A quasi-static physics with a broken field is solved at each instant of
   the span (ADR 0020, PR 8, third part); the physics' own refusal is removed. `d(t)` and
   `ε_l(t)` go through Newton's method.
2. **Floating conductors and terminals.** The superposition of decision 4 runs on the block
   system of the continuity groups: the same matrix, factorised once, with one potential per
   group and the layers in the off-diagonal blocks. The charge of a conductor is the sum over the
   groups it touches. `stationary` is still called once per group: the first call solves for all
   of them, reached through its context, and the others read the potentials. No change to the
   formulation protocol or to the model file.
3. **Still refused.** A floating conductor in a transient step, as without a layer; and the
   capacitance matrix, computed once per step, of a layer that varies in time in a transient step.
4. **In the core**, a physics with a broken field solved alone now passes on the notes and
   matrices its formulation leaves, which were dropped.

## Addendum (2026-12-26): the superposition and the fields solved in the same step

The superposition of decision 4 runs while the forms are built. In a coupled step (ADR 0018) the
other physics have only placeholders then, zero everywhere, so a permittivity or a space charge
that read their fields gave a wrong potential and a wrong matrix without a word: 3.75 V where
the closed form gives 7.06 V. The run now refuses it and asks for the other physics in an
earlier step, where the result is exact. The matrix leaves the charges out, so only the
permittivity counts for it. The rule (`provisional_reads`) is in the module's domain and reads
only the model; the validation does not call it, since no rule of a physics is given the model.

**2026-12-27.** `omphys validate` now calls it, through the rules that are given the model
(`PhysicsInterface.model_rules`, ADR 0026), and refuses at the value that reads the field.

## Addendum (2026-12-27): floating conductors in transient steps

Implemented in the ticket `ELECTROSTATICS_EXTRAS`; it lifts item 3 of the first addendum of
2026-12-26 for the floating conductors.

1. **Why it was refused.** The superposition runs while the forms are built, once per step, and
   its potentials entered as constants. Nothing in the physics is against it: electrostatics has
   no time derivative, so each instant is a stationary problem and the given `Q(t)` is the whole
   balance of the conductor. There is no storage term, unlike in EQS.
2. **What is done.** `C` is the same at every instant, and `Q₀(t)` follows by reciprocity from the
   unit solutions, `Q₀,k = (A ψ_k)·g(t) − ψ_k·L(t)` (theory page): one load vector per instant
   and no solve. The unit solves are done at the start and freed there; what is kept is vectors
   of numbers, with no PETSc object to destroy at the end of the step. Solving `V₀` again
   at each instant gives the same, but needs the factorised matrix during the step and a place to
   free it on every process, which the context of a formulation does not have; a constraint in the
   system (decision 4) needs a global unknown in the core.
3. **In the core**, `FenicsxContext.follow` takes a function that `update` calls after the
   time-dependent conditions, so that a formulation can compute the value of a condition itself. It
   works in the three paths (alone, broken field, coupled group) without a change to them.
4. **`charge` may vary in time**, as an expression or a table; before, only a constant. No change
   to the schema version: every file that was valid is.
5. **Refused, now by `omphys validate` too** (`linear_superposition`): a permittivity that reads the
   potential, the time, a state variable of the physics or a global variable, and a space charge that
   reads the potential, both refused before only by the run; a space charge that reads a state
   variable of the physics in a transient step, which may be solved with the potential (ADR 0042);
   a thin layer that varies in time in a transient step, as for the capacitance matrix.
6. **A correction.** Periodic sides (ADR 0052) were accepted with a floating conductor or a terminal,
   and the superposition left them out without a word: on a square with a permittivity that
   varies in both directions, the uncharged conductor ended with 0.2 % of the charge of the
   model. Now refused.

## Addendum (2026-12-27): combinations verified, and two corrections

Ticket `ELECTROSTATICS_EXTRAS`. No decision changes.

1. **Verified** against closed forms: a floating conductor in a transient step with
   `maxwell_force`, `bodies`, full permittivity tensors and co-simulation (ADR 0053); a thin
   layer, and the electrical contact of ADR 0020, on oblique and curved interfaces; `bodies` and
   `maxwell_force` with `mesh.adaptive` (ADR 0062).
2. **Correction: forces on a refined mesh.** `bodies` and `maxwell_force` stopped the run after the
   first refinement with an error of dolfinx (`Entity-to-cell connectivity has not been
   computed`): the weight functions need a connectivity that the first mesh has and a refined one
   does not.
3. **Correction: the note of the first instant in a co-simulation.** The superposition runs while
   the forms are built, before the other program gives its first values, and the run's note of the
   potential at the start was the one for data equal to zero. The solution, the charges and the
   other notes were right. The note is now written again when the first instant is solved.
