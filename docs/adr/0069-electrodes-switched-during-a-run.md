# ADR 0069: An electrode is switched during a run by the conductivity of its lead

- **Status:** Accepted (author, 2026-12-26; see the end)
- **Date:** 2026-12-26
- **Ticket:** `ELECTRODE_SWITCHING`

## Context

Treatments with several needles use them in pairs, one pair after the other, while the others are
disconnected. In the model file the value of a condition may change in time, and its type may not: a
boundary with a fixed potential has one from the start to the end of the step. The guide of ADR 0068
said, therefore, that an electrode cannot be disconnected during a run.

What the idle needles do is not a detail. A disconnected needle is still metal: it floats, with one
potential and no net current. Four needles in a disc of uniform tissue (6 mm between the two of a pair, 5 mm between the pairs,
100 V, plane 2D, one mesh size), with the lower pair on:

| Idle pair | Current into the pair that is on | Potential of the idle needles |
| --- | --- | --- |
| floats (metal, no condition) | 12.245 A/m, returned by its partner | 59.9 V and 40.1 V |
| is a hole with insulated walls | 12.224 A/m (−0.2 %) | not one value: the wall is not metal |
| is held at 0 V | 18.724 A/m (+53 %), of which 6.882 A/m return by the partner | 0 V |

Holding the idle pair at a potential is thus wrong by far. Insulated walls give nearly the right current, but
not the right field next to the needle: a metal cylinder in a uniform field doubles it on the sides that
face the electrodes, and an insulating one on the other two. The volume above a threshold reads that field.

## Decision

**No new key in the model file.** The switch is modelled as what it is, a piece of the lead:

1. the needle is meshed as a region of metal, not cut out as a hole;
2. between the metal in contact with the tissue and the boundary with the potential there is a thin region,
   the lead, whose conductivity is an expression of time (ADR 0045): that of a metal when the switch is
   closed, and close to zero when it is open.

```yaml
electrical_conductivity: {expression: "if(abs(t - 1[s]) < 0.5[s], 1e6[S/m], 1e-9[S/m])"}
```

This uses only what the model file already has, with nothing to implement. We add a test of it, the recipe in the
[guide](../how-to/model-electroporation.md), and take back the sentence that said it could not be done.

Verification (`modules/electric/tests/integration/test_electric_switched_electrode.py`, serial and with two
processes): currents and potentials equal, within 1e-6, to those of a model without switches whose idle
needles have no condition; the current of a needle that is off is below 1e-6 of the other; and with a
conductivity that keeps the highest field (`maximum`, ADR 0068), the second pair finds the tissue changed by
the first.

## Alternatives considered

- **`active: {from, to}` on a condition, in the core.** General: any condition of any physics, with the
  natural condition (no flux) outside the interval. But the set of fixed degrees of freedom would change
  inside a step. Today every solver takes the list of conditions once (linear, Newton, blocks, periodic
  constraints, coupled groups, co-simulation), so the step would have to be split at each switch and the
  solvers built again. And it would not be enough for electrodes: with a needle cut out as a hole, "no
  condition" is the insulated wall of the table, and not a floating needle. The metal would have to be meshed
  all the same, and then the lead already does the work.
- **A floating potential in `electric_currents`,** as electrostatics has (ADR 0049). It is solved there by
  superposition, which a conductivity that depends on the field does not allow; and it would still need to
  switch in time.
- **An electrode with a contact impedance** (a flux `(V_ext − V)/Z` with `Z` of time). Close to the switch, and
  useful for real contact impedances, but the wall that is off is again insulated and not metal.
- **One study step for each pair.** A step chooses its physics and not its conditions.

## Consequences

- Nothing to learn beyond expressions, and nothing to maintain.
- The needle and its lead are meshed: more cells, and a conductivity that jumps by many orders of magnitude. The
  direct solver, which is the default, had no trouble with 1e15 between the open and the closed lead. Iterative
  solvers were not tried.
- The conductivity that reads the time is solved by Newton's method, even in a linear tissue.
- The heat of `joule_heating` in the open lead is not that of a real part. It is small (the current is close to
  zero), and the lead can be left out of the heat physics (ADR 0025).
- With the electroquasistatic formulation (ADR 0044) the open lead would pass displacement current,
  as a real capacitance; not checked.
- The time steps must fall on both sides of each switch: a step sees only the state at its end.

## Not confirmed

- A case in 3D, with needles meshed and their lead at the top. The test is in plane 2D.
- Heat and switches together in one run.

## Questions to the author

1. **Is the lead enough, with no new key?** Suggestion: yes. `active` stays written here for the day a case
   outside electrodes needs it, such as a cooled wall that is removed.
2. **Should a condition with a contact impedance have its own ticket?** Suggestion: only with a real case.

## Answer of the author (2026-12-26)

Jânio, 2026-12-26: "aceito a ADR 0069". As suggested in both questions.
