# ADR 0089: The level of a region that only far weaker surroundings hold is checked, and corrected where the problem is linear

- **Status:** Accepted (2027-01-01)
- **Date:** 2027-01-01
- **Ticket:** `CONDUCTOR_IN_INSULATOR`
- **Relates to:** ADR 0052 (periodic conditions), ADR 0086 (checks of a solution)

## Context

A piece of metal inside an insulator, touching no electrode, came out at a wrong potential, with no sign of it.
In 1D, 1 mm of insulator, 1 mm of metal and 2 mm of insulator between 1 V and 0 V must give 0.667 V in the metal:

| Contrast | 1e8 | 1e10 | 1e12 | 1e14 | 6e19 (copper in PDMS: 1.7e20) |
| --- | --- | --- | --- | --- | --- |
| Error, cells of 0.02 mm | 6e-6 V | 4.5e-4 V | 0.025 V | 0.80 V | 0.67 V (the metal at 0 V) |
| Error, cells of 0.002 mm | 7e-4 V | 0.05 V | 0.79 V | 0.67 V | 0.67 V |

The row of a node on the surface of the metal adds the conductances of both sides. In double precision the sum
keeps 16 digits, and what decides the level of the metal is in the last ones, or past them. A finer mesh makes
it worse. Heat, electrostatics, species, `pde`, transient steps and a body held by a weak film have the same
defect, since 1.0.0. A metal on an electrode is held by its own conductance and is right.

## Decision

**After each solution, the matrix is searched** for parts joined by strong entries and held by far weaker ones,
and what round-off may do to each level is estimated. It takes no form and no solve. If the estimate is under
1e-7 of the range of the field, nothing else is done and the solution is the same to the last bit.

**Where it may matter, the error is measured.** The residual assembled from its form does not lose the weak
side, because each cell adds the same flux to its nodes with opposite signs. Its sum over the part is what
enters less what leaves, and a solve of the surroundings tells by how much the level must move.

| Problem | Error above | What is done |
| --- | --- | --- |
| Linear, stationary or in time | 1e-6 of the range | corrected, and the whole system solved again for the residual left until it stays; a note says by how much it was off, from 1e-4. If it does not stay, the run stops |
| Newton's method, coupled groups | 1e-4 of the range, in one solve or added up over the steps | a note, with the largest found |
| Newton's method, coupled groups | 1e-2 of the range, in one solve | the run stops and names the region |
| Newton's method that gave up, with such a part | | the error names the region as the likely reason |

A balance that is no more than the round-off of the loads added in it is taken as zero: the mean gradient over a
periodic cell leaves one, and it says nothing of the level.

To stop a right run is worse than one note too many. What converged may be off by its tolerance, so it is told
and goes on; off by a hundredth of the range, the result is not what the model says, whatever left it so. The
range is that of all the steps so far, and at least 1e-3 of the largest value: a body of uniform temperature that
cools has none at any instant. What adds up over the steps never stops a run, because part of it decays and
that is not measured.

## Alternatives

- **To warn of the contrast** of the properties, in `omphys validate` too: it would warn of every metal on an
  electrode, which is right. Whether a region touches an electrode is known only with the mesh.
- **To compare the currents of the electrodes:** they balance to round-off or not at all depending on the mesh,
  and do not say which region is wrong.
- **A condition of floating conductor** in `electric_currents`, as in electrostatics: exact for a perfect conductor,
  but the person must know the defect to ask for it, and it does not serve heat or species. It may still be
  wanted to inject a total current; it is not needed for the level any more.
- **Iterative refinement alone:** with the lost matrix it does not converge above 1e13.
- **To correct Newton's method too:** the Jacobian has the same loss, and each iteration would need the
  correction. Whole steps repair the level by themselves up to 1e13; beyond, the run stops.

## Consequences

- Results that were right do not change. Those off by more than 1e-6 of the range do, to the right value.
- The flux *inside* the metal is still a difference of nearly equal numbers and may be round-off. The note says so.
- In a monolithic group the check sees the metal, not the criterion of Newton's method: one that stops too early,
  with conductivities near 1e-12 S/m, leaves a wrong potential everywhere, metal or not. That is another defect.
- Not covered: vector fields (a stiff solid in a soft one), several fields in one system (flow), complex fields,
  second order in time, eigenvalues, and radiation between surfaces. More than 200 separate pieces get a note only.
- The search reads the matrix once for each matrix: under 2 % of the time of the examples.
