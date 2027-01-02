# ADR 0045: Material properties given as expressions

- **Status:** Accepted (pre-approved, 2026-12-09)
- **Date:** 2026-12-11
- **Ticket:** `THESIS_PEF_BENCHMARK` (stage 3; the thesis case is only a validation
  benchmark, everything here is generic)

## Context

A material property was a constant or a table of one variable (RF-08; ADR 0013,
0018, 0024). ADR 0042 (open question 1) left a gap: `electric_currents` could not
take a conductivity such as

```text
σ_m = σ0 + N·c·K(|∇V|·d)
```

with `N` a user state variable (ADR 0042) and `K` a function of the local field,
the electroporated membrane of the stage 3 benchmark. The same need is common
elsewhere: a conductivity that grows with the field strength (breakdown, varistors),
a diffusivity that depends on a damage or cure state, a thermal conductivity
written as a fitted formula of the temperature, a stiffness graded in space. The
expression language (ADR 0015, 0041) already reads coordinates, `t`, fields,
gradients, state and global variables; materials did not use it.

Forces: rule 2 (the core knows no physics, so the decision must be generic: any
property, any physics); rule 1 (UFL only in the infrastructure); the backend
assembles the bilinear form `a` once and refuses an `a` that uses the time
(ADR 0015), and a state variable's predictor and a global variable change between
steps without being the time constant (ADR 0042, 0043), so a coefficient that reads
them in `a` would be stale; a property in the physics' own field makes the problem
nonlinear; units are checked by `omphys validate`; the result must not depend on the
number of processes; verification (rule 6).

## Decision

1. **Domain.** A third property model, `ExpressionModel(expression)`, beside
   `ConstantModel` and `TabulatedModel` (`omphys.domain.materials`). It has no unit
   of its own (`si_unit` is `None`): its dimension is checked against the one the
   physics expects of the property. `variables` lists the names it reads that are
   not coordinates or `t`. A table or a `test(...)` is refused. The expression type
   is imported only for typing (the expressions package imports the materials one).
2. **Document.** A property is exactly one of `value`, `table` or `expression`
   (`{expression: "..."}`), inline or in the library. Parameters are replaced by
   their values when the file is read, as in every `{expression: ...}` (ADR 0031).
3. **Checks** (`SimulationModel`). The scope is `property_scope()`: every field of
   the model (solved fields with their gradients; state variables without), the
   global variables, the coordinates and `t`. The result must have the dimension of
   the property's specification; its values are not checked against the bounds
   (ADR 0015, answer 5). The fields and state variables it reads are needs of the
   physics (ADR 0018), so the solve order follows; a field read in a region where its
   solver is absent is reported as for tables; global variables are never needs.
4. **Infrastructure** (`FenicsxContext`):
   - `material_expression(name, fields)` adds, for each region that gives an
     expression, its UFL translation (coordinates, `time`, the fields passed, the
     other physics' fields, state and global variables) times the region's indicator,
     as it does for tables.
   - `material_field(name)` takes an expression of the coordinates (and parameters)
     only, so *every* property of *every* physics may vary in space in any form;
     one that reads a field, a variable or `t` is refused with a message naming the
     material and property, because the caller may put it in `a` or in a mass form
     that is assembled once.
   - `material_varies(name)`, `material_reads(name)`, `material_expressions(name)`
     and `material_nonlinear(name, field)`: the last is true when the property reads
     the own `field` (a table or an expression of it or of its gradient), or when an
     expression reads `t`, a state variable or a global variable. A formulation uses
     it to decide where the term goes.
   - `material_integral` (the enthalpy form, ADR 0024) refuses an expression: the
     antiderivative of an arbitrary expression is not available in closed form.
5. **Own field: Newton, not lagged.** When the property reads the own field or its
   gradient, the formulation writes the term in Newton's residual and UFL derives the
   exact Jacobian (the path of tables in the field, ADR 0013, 0024), with the line
   search and the pseudo-transient fallback already in place. A *lagged* (Picard)
   option is not offered now: it converges linearly at best, may not converge at all
   for a field-strength law that grows fast (the case that motivates this ADR), and
   in a transient step lagging over the step would lower the order of the θ scheme
   and its stability, which Newton keeps. A term that reads `t`, a state variable or a
   global variable but not the own field goes to the residual too; it is linear in
   the field and converges in one iteration.
6. **Formulations.** `electric_currents` (σ), `heat_transfer` (k) and the species
   physics (D) use `material_nonlinear`/`material_varies` instead of looking for
   tables in the own field: any expression works for them, in the bilinear form when
   it reads only space and other physics' fields, in the residual otherwise. The
   reference conductivity of the heat physics' streamline stabilisation refuses an
   expression in the residual (it needs a value at Newton's start); without the
   stabilisation such a conductivity is taken. Other properties
   (densities, capacities, elastic moduli, perfusion, ...) take expressions in space;
   a formulation that wants more uses the same helpers.
7. **`norm` at zero.** `norm(v)` is translated as `sqrt(v·v)` where `v ≠ 0` and 0
   where `v = 0`: the same value (ADR 0041), but UFL's derivative is then the
   subgradient 0 instead of `0/0`, so Newton can start from a uniform potential when
   σ reads `norm(grad(V))`. The derivative is still large near 0; the documentation
   says to write `sqrt(dot(v, v) + e^2)` when a smooth one is needed.
8. **Derived fields** (current density, heat flux) are evaluated after the step with
   the stored values of the state variables the physics carries and the global
   variables, so a conductivity that reads them is the one of the solution.

## Alternatives considered

- **Coefficients of a `pde` instead** (ADR 0042, the workaround): works, but every
  physics would have to be rewritten as a `pde` to get a formula property, and
  couplings that read material properties (Joule heating reads σ) would not see it.
- **A unit on the expression** (`unit: S/m`): redundant with the physics'
  specification, which already fixes the dimension; a wrong unit would be a second
  error to report. Rejected.
- **Lagged (Picard) evaluation** of a property in the own field: see decision 5;
  left as an open question.
- **Allowing field- or time-dependent expressions in `material_field`**: the forms it
  feeds (`a`, mass) are assembled once, so the values would be silently stale.
  Rejected for an explicit refusal.
- **Evaluating each region's expression only on its cells** (a conditional instead
  of an indicator): the indicator form matches the tables and is exact where the
  expression is finite; an expression that overflows outside its region (`exp` of a
  large argument) would give `0·inf`. Users keep such expressions bounded (`min`).
  Revisit if it bites.

## Consequences

- The stage 3 membrane conductivity σ(N, |∇V|) is written in the material of the
  membrane region, for the `electric_currents` physics itself (quasi-static, or
  electroquasistatic once ADR 0044 lands: its conduction term is the same
  `material_expression` and goes to the residual by the same test).
- `material_field` now returns UFL (a DG0 function plus indicator terms) when a
  region gives an expression in space; formulations already used it only inside
  forms.
- Verified (rule 6), serial and `mpirun -n 2`:
  - `modules/electric/tests/integration/test_electric_material_expressions.py`:
    MMS on the unit square with σ = 2(1 + x²)(1 + 0.1|∇V|² + 0.05V), written in the
    model file: L2 rates 2.07 (P1) and 3.10 (P2); a 1D bar with
    σ = σ0(1 + x/L)(1 + |V'|/E0) against its closed form (Newton from a uniform
    potential): P1 error 1.2e-5 at h = L/40, order 2.00; P2 1.7e-10, order 4 at the
    nodes; consistent current equal to J to 1e-9; σ = σ0 + c·s in the material with
    `ds/dt = k|∇V|` carried by `electric_currents` (feedback through the predictor):
    order 1.92–1.96 in `s` and 2.07–2.13 in `V`, the figures ADR 0042 measured with a
    `pde`.
  - `modules/heat/tests/integration/test_heat_material_expressions.py`: a wall with
    k(x) (bilinear form, no Newton) and k(T) (Kirchhoff closed form, Newton) to 1e-6
    and 1e-8 K.
  - `core/tests/unit/application/test_validate_material_expressions.py`: the
    document, the dimension check, unknown names, state and global variables, needs.
- The EQS transient with σ depending on a state is not verified here: ADR 0044
  (PR #239) was not in `main` when this was written; its formulation calls the same
  helpers, so the check belongs with its merge.

## Open questions (for the author)

1. **Lagged evaluation** as an option (`material_update: lagged`) for very stiff
   laws where Newton struggles: recommendation, measure on the stage 3 model first.
2. **Other properties in the residual**: density and capacity of a transient heat
   problem as expressions of the temperature need the storage of ADR 0024 for an
   arbitrary C(T) (a quadrature of the antiderivative, or the apparent-capacity form);
   elastic moduli of a field need the solid's residual. Wanted now, or when a case
   asks?
3. ~~**Region-restricted evaluation** (alternative 5), if an expression that overflows
   outside its region appears in a real model.~~ Done, see the note of 2026-12-28.

## Note (2026-12-28): each region's expression on its own cells

It replaces the indicator of decision 4 by the conditional that the alternatives had left for later. With
the physics on part of the regions (ADR 0025) a field is zero where it is not solved, so an ordinary
law such as `1 / temperature`, in a material of the regions where the temperature *is* solved, was `0 * inf` in the others,
and the solve stopped as if Newton's method did not converge. An expression of the coordinates alone had the same
trouble: `sqrt(1.5[m] - x)` in a material that ends before 1.5 m.

- The value is now that of the expression in the cells of the region and zero in the others, by a conditional on the cell. UFL
  differentiates a conditional branch by branch, so the Jacobian does not read the other branch either.
- Nothing is replaced *inside* the region: a value that is not a number there still stops the solve.
- Tables keep the indicator: they are finite for any value of their variable.
- The estimated quadrature degree is the same.
