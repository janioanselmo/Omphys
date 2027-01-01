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
- Not covered: vector fields (covered by the addendum below), several fields in one system (flow), complex fields,
  second order in time, eigenvalues, and radiation between surfaces. More than 200 separate pieces get a note only.
- The search reads the matrix once for each matrix: under 2 % of the time of the examples.

## Addendum (2027-01-01): a stiff solid that something far softer holds

Ticket `RIGID_IN_SOFT_SOLID`. A solid loses a rigid motion (three in the plane, six in 3D) where a scalar field loses
a level. What decides is not the contrast of the stiffness alone, but how the soft part holds the stiff one.

**Embedded**: a disk or a sphere inside three times its radius of soft solid, pushed and turned, or moved with its
outer side; degree 1 and 2, cells of 1/5 to 1/50 of its radius in 2D and of 1/2 to 1/5 in 3D. Largest error of the
displacement:

| Contrast | 1e8 | 1e9 | 1e10 | 1e12 |
| --- | --- | --- | --- | --- |
| Error | 6e-6 | 1e-4 | 6e-4 | 6e-2 |

Steel on rubber is 2e5, on soft silicone 3e6, on tissue 4e7 and on the softest gels 1e9. Inside something soft it was
right, and is left as it was. The peak stress was right too; where the stress of the steel is a small part
of the peak it may be round-off, with degree 2 from 1e8.

**At the end of a slender soft arm**, a block loaded across it. An arm gives way $(L/h)^3$ times more than a block of
it does, and the same digits are lost at contrasts thousands of times lower. Before this addendum, degree 2, with no
sign of it:

| Contrast | 2e5 | 1e6 | 1e7 | 1e8 | 1e9 |
| --- | --- | --- | --- | --- | --- |
| 2D, 10 times longer than thick, 10 cells in the thickness | 2e-4 | 2.5e-3 | 1.4 % | 17 % | 34 times |
| 2D, 50 times, 10 cells | 1.8 % | 1.6 % | 3 times | lost | lost |
| 3D, 20 times, 2 cells (4e-3 at 3e6) | 4e-4 | | 6 % at 4e7 | | 3 times |

The stress of the arm is off by as much. These are real pairs, so the check is extended.

**Decision.**

1. A linear solution with a vector field is measured when the largest diagonal entry of the matrix is 1e3 times the
   smallest. Nothing is done below that: there the same arms are off by 2e-5 (50 times) and 3e-4 (200 times).
2. The measure is one more solve with the factors there are, for the residual assembled from its form, which keeps the
   balance of forces and of moments. Up to 1e-6 of the largest displacement the solution is left to the last bit.
3. Above it, the residual is solved for by GMRES, with the lost matrix as the preconditioner and the product assembled
   from the form. Only the lost motions need iterations, so there is no search for the parts, no limit to
   their number, and nothing the module has to declare. A note says by how much it was off, from 1e-4.
4. Newton's method and the coupled groups are measured only: a note from 1e-4, and the run stops from 1e-2.

With it the arms above agree with those of a contrast of 1e4 to 4e-7 of the displacement, and the stress of the arm
to 1e-9, up to a contrast of 1e12 (3D: 3e-8). With the iterative solver, 2e-5 at 1e9.
The measure took 4 to 11 % of the solve, 2D and 3D, direct solver, and only with such a contrast. A correction with the
iterative solver takes many solves: 2 to 14 times the run.

**Left.** The stress *inside* the stiff part is a difference of nearly equal displacements, which a double does not
hold: near 1e9 it may be round-off, and the note says so. The mixed form (`formulation: mixed`) and a solid with
inertia were not measured (covered by the addendum below). Of
the other cases named above, a flow with regions of different viscosity is right to 3e-5 up to 1e9, and to 2.5e-3 at 1e12.
Radiation between surfaces is right for copper down to 4 K, and the waves of a guide with a piece of metal in it do not move
by more than 1e-6 from 6e7 to 1e12 S/m: in both nothing is lost with real materials.

**Alternatives.** To look for the parts, as for a scalar field, and correct their rigid motions: the search finds the
parts but cannot tell that the arm is slender, which is what matters, without a solve. Plain iterative refinement
diverges where more than half of the motion was lost.

## Addendum (2027-01-01): the mixed form, and a solid with inertia

Ticket `RIGID_MIXED_AND_DYNAMIC`. The two cases left above, with the arm 10 times longer than thick and no sign of an error:

| Contrast | 2e5 | 1e7 | 1e9 | 1e12 |
| --- | --- | --- | --- | --- |
| Mixed, stationary | 4e-5 | 1e-3 | 16 % | 90 % |
| With inertia, 50 steps of 1 ms | 1e-6 | 3e-6 | 1e-4 | 18 % |
| 300 steps of 10 ms | 1e-5 | 0.8 % | | |
| 100 steps of 0.1 s | 3e-4 | 4.3 % | 34 % | diverges |
| 1500 steps of 20 ms, no numerical dissipation | 1e-3 | 16 % | 2.4 times | lost |
| 10 steps of 10 s | 5e-5 | 1.4 % | 1.1 % | lost |

With inertia the loss *adds up*: each step loses a little, and the next starts from there. At 1e7 what the 100 steps of 0.1 s
lost one by one comes to less than a tenth of the error they end with, so a limit on each step would say nothing.

**Decision.**

1. **Mixed form.** What is lost is the motion of the stiff body, so the contrast is read in the rows of the displacement alone (those
   of the pressure have another unit, and a diagonal that is zero in an incompressible material), and the error is
   that of the displacement, with the limits above. The correction takes both unknowns. In GMRES each counts relative to its own
   largest value. Newton's method is measured only, as before.
2. **Inertia.** The error since the start is followed: the residual of each step is assembled as if the step had started from the
   displacement, velocity and acceleration without their errors, and one solve gives the error of the displacement at its end.
   Those of the velocity and the acceleration follow by Newmark's formulas. Up to 1e-6 of the largest displacement so far nothing is
   touched. Above it the three fields lose their errors together, and the step is refined as a stationary one. What decays is not counted.
3. The note says how much was taken out over the steps, from 1e-4 in all. It is less than the error there would have been.
4. Newton's method with inertia is measured in the same way: a note from 1e-4, and the run stops from 1e-2. Here what added up counts
   too, since it is measured and what decays is not in it.

| With it, against a contrast of 1e4 | Error, up to a contrast of 1e9 | At 1e12 |
| --- | --- | --- |
| Mixed, Poisson's ratio 0.3 to 0.5: displacement; stress and pressure of the arm | 9e-7; 7e-7 | 9e-6; 8e-6 |
| With inertia: displacement, 100 steps of 0.1 s and 10 of 10 s | 3e-6 | 3e-6 |
| 1500 steps of 20 ms, no numerical dissipation | 1e-5 | |

Some of it is the contrast of 1e4 itself. The error followed without taking it out was that of the run: 2.75e-3 against 2.75e-3 of the
displacement at 1e6 after 100 steps, 1.63e-4 against 1.60e-4 of the velocity, 1.38e-2 against 1.38e-2 of the acceleration.

**Cost.** Stationary: as above. With inertia the matrix is factorised once, so one more solve and one more residual are
as much as the step itself: the steps took about twice as long where they are measured (2D, 2000 to 20 000 unknowns), and the run,
with its files, up to twice. Where they are corrected, 4 to 7 times, and the run 1.4 to 2.4 times. Only with a contrast of 1e3 or more.

**Left.**

- A solid in a **coupled group** with the mixed form or inertia is not measured.
- **The mixed form with inertia, a stiff compressible part and steps much longer than its waves** starts wrong, for a
  reason that is not round-off: the start (ADR 0037) moves the body to fit its first pressures, by an amount that grows with the
  stiffness. With steps of 0.05 s and Poisson's ratio 0.3, the arm starts off by 2e-4 % of its largest displacement at a
  contrast of 100 and by 1.6 % at 1e4. With an incompressible arm it does not happen, and the correction holds (1e-5 at 1e9).
- Newton's method with a tolerance much looser than the default: the measure uses the Jacobian of the last iteration, and says less
  than the error there is. With the default tolerance a Saint Venant-Kirchhoff block with inertia was right to 1e-6 up to 1e7
  and did not converge at 1e9.
