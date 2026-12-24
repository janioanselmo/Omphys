# ADR 0061: Exchange of a species with an immobile form of it, as a source

- **Status:** Accepted (author, 2026-12-23; see "Decision (author)")
- **Date:** 2026-12-24
- **Ticket:** `SPECIES_TRAPS`

## Context

A diluted species often stays for a while at fixed places of the medium: traps in a metal,
adsorption sites of a porous solid, binding sites of a tissue. With `c` the mobile
concentration and `c_t` the immobile one, both in mol per m³ of medium:

```text
∂c/∂t + ∇·(−D ∇c + u c) = … − r
∂c_t/∂t = r,        r = k c (n − c_t) − p c_t
```

`n` is the capacity, `k` the capture constant, `p` the release constant. With fast exchange
this is Langmuir sorption (`c_t = n c / (c + p/k)`); with few places taken, a retardation
`1 + k n / p`.

The comparison with an open reference code (ADR 0054,
`benchmarks/validation/hydrogen_permeation_reference`) showed that the model file could
already say this in two ways, both poor:

- a second `species_transport` that hardly diffuses: one more global unknown per node, a
  diffusivity that must not be zero, and Newton's line search stalls with the saturation;
- a state variable with `coupling: implicit` (ADR 0042, decision of 23/12/2026), which is right
  and robust, but the user writes the rate twice, with opposite signs, in two places. A slip
  creates or destroys matter without an error.

## Decision (author)

Jânio, 23/12/2026: one generic source of the `species` module that serves traps and sorption,
carried inside by an implicit state variable, with no global unknown more. He also accepted the
name `immobile_exchange`, the equilibrium in a stationary step, said in a note of the run, and
the scope below.

## Decision

1. **The source** `immobile_exchange` of `species_transport`:

   | Parameter | Unit | |
   | --- | --- | --- |
   | `capacity` | mol/m³ | `n ≥ 0` |
   | `capture_constant` | m³/(mol·s) | `k ≥ 0` |
   | `release_constant` | 1/s | `p ≥ 0`; 0 never releases |
   | `initial_concentration` | mol/m³ | `c_t` at the start, 0 by default; may vary in space |
   | `field` | a name | of `c_t`; the species' field and `_immobile` by default |

   `regions` as in every source. `n`, `k` and `p` may be expressions or tables in space, time
   and solved fields, so a temperature law is written as an expression. The units are checked:
   a capacity in particles per volume or a capture constant in m³/s is refused with the unit
   expected. An `initial_concentration` above a constant `capacity` is refused, and so is a value
   that reads an immobile concentration of the same species.

2. **A source may bring a state variable** (core). A `SourceType` may declare a `SourceState`:
   the unit of the variable, the parameter that names it and a function that gives its rate,
   initial and steady values as expressions (ADR 0015). The model adds one `StateVariableSpec`
   per source, with `coupling: implicit`, to those of the file. From there it *is* a state
   variable: solved with the field at every point by the time scheme of the step, written,
   probed, aggregated, carried to the next step and read by name in any expression. The core
   knows nothing of what it holds (rule 2). The formulation reads the rate from the same
   declaration, so the two sides of the exchange cannot differ.

3. **The rate uses `c⁺ = max(c, 0)`**, as the other kinetics of the module do: with a numerical
   undershoot below zero, `k c + p` could change sign and `c_t` would grow without limit. It is
   written so that its derivative at `c = 0` is that of `c > 0`: an empty medium starts there.

4. **Several sources per species** are one small system per point, eliminated symbolically
   (ADR 0042). Each rate reads only its own variable and `c`, so they meet in the species'
   equation alone.

5. **Stationary step.** `r = 0`, so the source leaves the species' equation. After the solve,
   `c_t = k c⁺ n / (k c⁺ + p)` at every point (where `k c⁺ = p = 0` it keeps the value it
   had), it is written and starts the next step. The run's notes say so. In the core this is the
   optional `steady` of a `StateVariableSpec`. An equation that reads `c_t` in a stationary step
   is refused, since the value is not known while it is solved; the message says to write the
   steady value in terms of `c` there.

6. **The exchange is integrated at the nodes** of `c_t` (core, `nodal_measure.py`), with the
   integrals of its basis functions as weights. ADR 0042 keeps a state variable at the nodes and
   the forms read it at the quadrature points; there each step takes
   (exact − interpolated) `c_t / Δt` from the species, also when nothing changes any more. The
   comparison with FESTIM below found it: with places that fill, the flow was 2.9 % of the steady
   one too low, falling only at first order, with no warning. At the nodes the form reads the
   stored values and the sum over the steps telescopes. P2 on tetrahedra has negative weights, so
   it keeps the usual points and ADR 0042's warning.

   *Note (2026-12-24, `STATE_NODAL_EXCHANGE`):* the same rule now serves an exchange written by hand
   with `coupling: implicit` in the sources of `heat_transfer`, `species_transport` and `pde`
   (`reaction_measure`). An exchange may be split in terms of which only some read the variable
   (`absorption: k`, `source: k*y`), so all the terms without derivatives of a physics that reads
   one take the rule. It is not used where the source goes beyond the variable's regions (a jump
   written with coordinates falls on the nodes), where the variable has a lower degree than the
   field, or in a weak contribution; there the run warns above 1 % of the variable, no longer
   5 %. Steady flow through sites that are full, ten cells, exact 0.1 mol/(m² s): before 0.0933
   (P1) and 0.09984 (P2) out of the far face, now 0.1 to 1e-9 or better. The price is the
   rule's own error in space: 1.1e-5 with P2 on four cells in the manufactured solution of ADR
   0042, falling as `h^4`, so the order of the method stays.

7. **Results.** The field `c_t` at the output instants, and per region at the end of each step the
   amounts `<c>_amount`, `<c_t>_amount` and `<c>_total_amount` (mol; per m² in 1D, per m in plane
   2D). In time, a region integral of `c + c_t` (ADR 0041).

## Alternatives considered

- **A second global field for `c_t`** (a mixed space or a second physics). One unknown more per
  node and kind of site, for something that does not move.
- **Only a guide on `state_variables`.** Nothing to build, but the exchange is still written
  twice, a stationary step is still wrong (the variable stays as it was and the source does not
  vanish), and there is no check of the constants.
- **Equilibrium as a storage term**, `(1 + ∂c_t/∂c) ∂c/∂t`. Cheaper for fast exchange, wrong for
  slow, and `c_t` then has no initial value of its own. The full rate handles the fast limit at
  any step (verified at `k n Δt` = 1.2e8; see the limit under Consequences).
- **Generating the variable when the file is converted**, not in the model. Models built in
  Python would not have it.

## Consequences

- With an exchange the species' equation is solved by Newton's method, also where it was linear.
- `c + c_t` is conserved to the solver's tolerance over any number of steps, on any mesh, with P1
  and on intervals, triangles, quadrilaterals and hexahedra with P2 (axisymmetric triangles with
  P2: to a constant that does not grow). The exchange ignores
  `discretization.quadrature_degree`.
- The user's own `state_variables` with `coupling: implicit` keep the defect of item 6: an
  exchange written by hand cannot be told from any other term. Same case, written so: 0.969 of the
  steady flow at 100 s, where the converged value is 0.995. See the open question 5.
- **Limit of double precision.** The forms read the rate as `k c (n − c_t) − p c_t`, two large terms
  that cancel at equilibrium, so each step rounds the exchange by about `ε k c (n − c_t) Δt`
  (ε = 2.2e-16). Measured in a closed box with 2 mol/m³: 4e-9 at `k n Δt` = 1.2e8. From about
  1e9 Newton's method may not reach its tolerance and the run stops with an error (at 1.2e9 it ran
  in serial, 2e-8, and stopped with 2 processes; at 1.2e10 it always stopped). Smaller
  constants with the same `k / p`, still fast for the problem, give the same answer.
- Crank-Nicolson conserves but oscillates where `(k c + p) Δt` is much larger than 1; backward
  Euler does not.
- `mesh.adaptive` refuses a model with the source, as it does any state variable (ADR 0062).
- New core file: `infrastructure/fenicsx/nodal_measure.py`. Core files changed: `domain/physics/state.py`, `conditions.py`, `interface.py`, `domain/model.py`,
  `application/dto/convert.py`, and `infrastructure/fenicsx/user_state.py`, `state_elimination.py`,
  `state.py`, `backend.py`, `coupled.py`. `Expression.variables` now also sees tables
  inside a larger expression, which only built trees have.

## Verification

`modules/species/tests/integration/test_species_immobile_exchange.py`, in serial and with
`mpirun -n 2`:

- **Closed box, uniform:** `c + c_t` constant to Newton's tolerance (1e-9) or the rounding above, and `c_t` against the closed form of its
  Riccati equation: orders 0.99 (backward Euler) and 1.94 (Crank-Nicolson). Also with
  `k Δt` = 4e7 m³/mol, and with `p = 0` until the places or the species run out.
- **Closed box with a gradient, ten cells, places that fill, 50 steps:** the total stays to 1e-9,
  with P1 and P2.
- **Permeation long after breakthrough, ten cells:** `D c₀ / L` on both faces to 1e-12.
- **Advection with SUPG, axisymmetric:** inflow against gain, 9e-14 (P1) and 2.5e-5 (P2).
- **MMS with a capture constant that varies in space and time:** in space 2.00 (P1) and 3.00 (P2),
  in time 0.98 (backward Euler) and 1.91 (Crank-Nicolson), for `c`; the same within 0.02 for `c_t`.
- **Fast exchange, few places taken:** a cosine decays at `D π² / (1 + k n / p)` to 3.3e-6.
- **Stationary step:** equilibrium, and a transient step that starts from it and stays, to 1e-9.
- **Two exchanges in one region; two species that react, each with an exchange,** segregated and
  monolithic.
- **The rule itself** (`core/tests/integration/test_nodal_measure.py`), on every cell shape, with P1
  and P2.
- **FESTIM, full rate** (`benchmarks/validation/hydrogen_permeation_reference`): largest difference over
  the steady flow 7.4e-5, 2.0e-5 and 5.1e-6 on three meshes in the case of the FESTIM V&V book, and
  5.4e-4, 1.4e-4 and 3.6e-5 with traps that fill to 93 %.

## Out of scope

Solubility laws at interfaces and surfaces (Sieverts, Henry; ticket
`SPECIES_INTERFACE_SOLUBILITY`), recombination and dissociation at a surface, and energies in eV:
write `exp(-E/(R*T))` with `E` in J/mol, or `exp(-E/(k_B*T))` with both in J.

## Open questions (for the author)

1. **Sites shared by several species** (competitive sorption, isotopes): `n − Σ c_t` over two
   species. The source refuses a value that reads another immobile concentration of the *same*
   species only; a shared capacity needs the variables of two physics in one system per point
   (which ADR 0042 can solve in a group) and a way to say it in the file. Suggestion: wait for a
   case.
2. **`steady` for the user's own `state_variables`**: the core has it; the file does not offer it.
   Suggestion: offer it when someone needs it.
3. **Porosity**: `c` and `c_t` are per m³ of medium. A sorbed amount in mol per kg of solid needs
   the bulk density multiplied by hand. Suggestion: leave it to a porous-media physics.
4. **An implicit equation that reads `c_t` in a stationary step** (a diffusivity that depends on it)
   is refused. It could be substituted into the equation as in a transient step. Suggestion: wait
   for a case.
5. **Hand-written exchanges with `coupling: implicit`** lose or gain matter in every step where the
   variable is not linear in the field (item 6), and ADR 0042's 5 % warning did not catch it.
   Suggestion: a ticket of its own, either to keep the variable at the quadrature points or to
   offer the nodal rule to any source that reads one. *Done on 2026-12-24 with the nodal rule:
   note in item 6.*
