# ADR 0041: Long expressions, the norm of a gradient, region series and region integrals

- **Status:** Accepted (pre-approval, Jânio, 2026-12-09: "até chegar a primeira versão,
  fica TUDO pré-aprovado!")
- **Date:** 2026-12-11
- **Ticket:** `THESIS_PEF_BENCHMARK` (stage 3; the thesis case is only a benchmark, every
  piece here is generic)

## Context

Stage 3 of the pulsed-field benchmark asks the post-processing and the expression
language for things they did not do, all of them generic:

1. **Long expressions.** A train of pulses with smoothed edges, written as a sum of
   one term per pulse, passes 2000 characters after a few pulses (about 340
   characters per pulse with a C² edge). The parser refused more than 2000
   characters, and a sum of *n* terms was a left-deep tree *n* levels deep, which
   would hit the depth limit of 200 at about 200 pulses even without the length
   limit. The benchmark worked around it by summing one expression per pulse in
   Python, outside the model file.
2. **The norm of a gradient.** |∇V| (an electric field strength, a thermal gradient,
   a shear rate) could not be written in an expression: `grad`, `dot` and `inner`
   were allowed only in weak contributions (ADR 0026, item 8), `diff(u, x)` only
   in the coefficients of a `pde`, and there was no norm.
3. **Aggregates at every output instant.** ADR 0040 recorded the minimum, maximum
   and mean of a field per region at the end of each step only; a peak temperature
   or a mean field *in time* needed the XDMF file.
4. **Integrals of an expression per region.** ADR 0040 left them for later: the
   power dissipated in a region (∫σ|∇V|² dx), the mean field strength, the volume
   above a threshold (∫if(|∇V| > E_c, 1, 0) dx), the heat stored.
5. **The unit of the `pde` boundary flow** went to the manifest in SI base units
   (`kg*m/s**3`), where every other physics writes the named unit (`W/m`).
6. **ODEs per region and periodic events** (a lumped cell model integrated in time
   in each region, an action every period): larger, and not decided here (see
   *Left for later*).

## Decision

1. **Long expressions.** `MAX_LENGTH` goes from 2000 to 500 000 characters. The
   parser builds a chain of more than `CHAIN_LIMIT` = 32 operands of one level
   (`a + b - c + ...`, `a*b/c*...`, `p or q or ...`) as a *balanced* tree with the
   same value: `a - b + c - d` is `(a - b) + (c - d)`, and a right half that starts
   with `-` or `/` is subtracted or divided as a whole with its signs flipped
   (`a + b - c + d` is `(a + b) - (c - d)`). The depth of a chain then grows as
   log₂ of its length and `MAX_DEPTH` = 200 and `MAX_NESTING` = 50 stay. Shorter
   chains are built from left to right, as before, so every existing expression
   gives the same tree. Literals with units are read through a cache (a train
   repeats a few units thousands of times). Measured: 1000 pulses (340 000
   characters) parse and check in about 5 s; the work is linear in the text.
2. **Security of the evaluator** is unchanged: no `eval`, no Python `ast`, a
   hand-written recursive-descent parser whose output is only the nodes of the
   language. What a long text could cost is bounded: the length bounds the tokens
   and the nodes (a node takes at least one character), the depth bounds the stack
   of every recursive walk (parser, checker, translation to UFL), and constant
   folding already refuses non-finite results. The error excerpt stays cut to 76
   characters around the column.
3. **`norm(a)`**, a new function: the Euclidean norm of a vector (√(a·a), as
   `norm(grad(V))`) or the absolute value of a scalar, with the dimension of `a`.
   `grad`, `dot`, `inner` and `norm` are allowed wherever the scope allows the
   derivatives of the fields they read (`diff`'s rule): the coefficients of a
   `pde` (own field and other physics' fields), its weak form, and the region
   integrals below (every field). The whole expression must be a scalar. `test`
   stays in weak contributions only. In UFL `norm(v)` is `sqrt(inner(v, v))`: its
   derivative is infinite where v = 0, so a coefficient solved by Newton's method
   that reads it should regularise, `sqrt(inner(grad(u), grad(u)) + e^2)`.
4. **Region series.** With `output.region_aggregates`, the aggregates of a *solved*
   field are evaluated at every instant the field is written (the output instants
   of a transient step, the end of a stationary one), not only at the end; every
   instant goes to `<stem>_regions.csv`, in a long format
   (`time [s], quantity, region, unit, value`; an empty region is the total), and
   the manifest keeps, as before, the values at the end of the step under
   `region_quantities`. Derived fields are still evaluated once, at the end.
5. **`output.region_integrals`**, a mapping from a name to
   `{expression, regions, physics, operation}`:
   - `expression` reads coordinates, `t`, the fields of every physics and their
     gradients (decision 3);
   - `operation: integral` (default) gives ∫_R f dx, in the unit of f times the
     volume measure (m³ in 3D and axisymmetric models, with the weight 2πr; per
     metre of depth, m², on plane 2D models; m in 1D); `mean` gives
     ∫_R f dx / ∫_R dx, in the unit of f;
   - `regions` (default: every region of the physics) are reported one by one and
     in total (`region: null`);
   - `physics` is the physics at whose output instants the integral is evaluated,
     with the fields it sees (its own and those of the physics solved before it, or
     with it in a coupled group). It may be left out when the expression reads the
     fields of exactly one physics; it is required otherwise.
   The values go to the same CSV file and manifest entries as the aggregates.
6. **The `pde` boundary flow** gets its unit through `si_symbol` (`W/m`, `A`,
   `mol/m/s`), like every other output.

## Alternatives considered

- **A higher depth limit instead of balancing.** The recursive walks would need a
  higher Python recursion limit, and a stack overflow is the one failure that
  does not come back as a located `ExpressionError`. Rejected.
- **Balancing every chain.** Changes the tree, and the order of floating-point
  operations, of expressions people already have; nothing gained below 32
  operands. Rejected.
- **A built-in pulse function** (`pulse(t, start, width, period, edge)`). Shorter
  texts, but one function per waveform; the long sum is general. It may still come
  as a convenience; a periodic `mod(t, T)` is a simpler candidate.
- **Every instant in the manifest.** A run of a thousand instants would multiply the
  manifest by a thousand; a CSV file is what the probes already use.
- **Integrals in a `derived` block of each physics.** An integral may read several
  physics; the output block is where post-processing lives.

## Left for later

- **ODEs per region** (a scalar state y_R(t) per region, dy/dt = f(y, aggregates,
  integrals, t), integrated alongside a transient step and readable in
  expressions). It needs a new kind of unknown in the solve, a time scheme
  consistent with the field's, and a rule for reading it in the forms (a constant
  per region, updated per step). It deserves its own ADR, after the region series
  have been used.
- **Periodic events** (an action every period: reset a state, switch a source).
  The duty factor (ADR 0040) and long expressions cover the pulse trains of the
  benchmark; true events need the stepper to land on the event instants (as the
  output instants already are, ADR 0023) and a vocabulary of actions. Also its own
  ADR.
- Aggregates of derived fields at every instant (they are computed once, at the
  end), and region integrals on the paths that do not evaluate them yet
  (fields broken on contact interfaces, eigenvalue steps): the run notes it.

## Consequences

- A whole pulse train fits in one expression in the model file.
- `norm(grad(V))` makes field strengths, gradients and their thresholds writable in
  `pde` coefficients and in region integrals.
- Peak and mean values per region, in time, without opening the field files.
- Models with region aggregates or integrals get one more CSV file per physics and
  step.
- Verified: unit tests of the parser (balanced chains equal the left-to-right value,
  depth logarithmic, a long pulse train), of the checker (`norm`, gradients outside
  weak forms, scalar result), of the `pde` flow unit; integration tests of the
  region series and integrals against analytic values, serial and `mpirun -n 2`.

## Addendum (2026-12-13): largest and smallest values over regions

`operation` also takes `max` and `min`: the largest or smallest value of the
expression, in the unit of the expression. It is evaluated cell by cell at the
interpolation points of a discontinuous Lagrange element of degree `points_degree`
(optional, 0 or more; default: the degree of the physics' field; 0 is the centroid,
1 the vertices, 2 the vertices and the edge midpoints), over the cells of the region
only. A quantity that jumps across an interface, such as a gradient, is then taken on
the side of the region asked for, as a pointwise maximum over the nodes of the
region's elements. `points_degree` with `integral` or `mean` is refused. Verified:
two conducting layers in series (1D, P1 and P2), the largest and smallest `|∇V|`
of each layer equal to its own uniform field to 1e-9, those over both layers the
larger and the smaller, the largest coordinate at the vertices and at the centroids;
serial and `mpirun -n 2`.

## Addendum (2026-12-23): boundary quantities at every output instant

`output.boundary_series: true` gives the boundary quantities (flows, reactions, forces,
interface quantities) of transient steps at every instant written, to
`<stem>_boundaries.csv` and `boundary_series` in the manifest; `boundary_quantities`
keeps, unchanged, the values at the end of the step. Decisions:

- A flow is the residual of one step of the θ scheme, so each row has the output instant,
  the length of its step and the instant the value holds, `t_n + θ Δt`: with
  Crank-Nicolson the middle of the step, where it is a second-order value of the flow. It
  is not extrapolated to the output instant.
- The value is taken when the step has been solved, before the state variables and the
  events of the instant change the coefficients, and written when it is accepted: a
  rejected adaptive step or a repeated time window (ADR 0053) leaves no row.
- The initial instant has no row, since no step ends there; a quasi-static physics is
  solved there and has one.
- Off by default. With the forms compiled once, one evaluation on a 3D heat model (747 to
  72 000 cells) took about 0.7 of a linear time step and 2 % to 6 % of a nonlinear one;
  compiling them again each time took 0.3 s to 0.6 s.
