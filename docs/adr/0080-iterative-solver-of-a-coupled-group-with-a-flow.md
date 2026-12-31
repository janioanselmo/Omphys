# ADR 0080: `linear_solver: iterative` takes a monolithic group of a flow with heat and species

- **Status:** Accepted (2026-12-30, by the author)
- **Date:** 2026-12-30
- **Ticket:** `FLOW_ITERATIVE_SOLVER`
- **Relates to:** ADR 0077 (iterative solver of a flow), ADR 0033 (the flow module), ADR 0018
  (coupled groups)

## Context

ADR 0077 solves a flow on its own without a factorisation and refuses it in a step with physics it
reads or is read by. Natural convection, where the temperature drives the flow that carries it, is
therefore left with the direct solver, whose memory grows fast in 3D: 1.5 GB for 82 392 unknowns in
the [heated cube](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/heated_cube/README.md).

The linear system of a monolithic group, with $t$ the temperature or a concentration, is

$$
\begin{pmatrix} F & G & B \\ D & 0 & 0 \\ C & 0 & H \end{pmatrix}
\begin{pmatrix} \mathbf{u} \\ p \\ t \end{pmatrix} =
\begin{pmatrix} r_u \\ r_p \\ r_t \end{pmatrix} ,
$$

$B$ being the buoyancy (and a viscosity that follows $t$), $C$ what the velocity carries, and $H$
the conduction and convection of $t$.

## Decision

**In the model file**, nothing new: `coupling_strategy: monolithic` with
`solver: {linear_solver: iterative}`. `direct` stays the default.

**The method:** the flexible GMRES of ADR 0077 on the whole system, with one block more for each
other field in its preconditioner, in this order:

1. each other field by a multigrid cycle of its own block, one after the other,
   $t = \tilde H^{-1} r_t$;
2. the pressure, as in ADR 0077, $p = \tilde S^{-1} r_p$;
3. the velocity, with what both do to it, $u = \tilde F^{-1} (r_u - G p - B t)$.

$C$, what the velocity does to the temperature, is left to GMRES. The core still knows no physics: it
takes the blocks from the matrix of the group and the forms of the pressure from the formulation of
the flow (`FieldForms.schur`). The multigrid of the other fields is that of the velocity, whose
smoother stands convection.

**GMRES keeps up to 200 vectors in a group** and not 50. At a Rayleigh number of 10⁵ on the mesh 6:8,
the systems took 34 to 78 iterations without a restart; with one every 50, the fifth system did not
converge in 300. Only the vectors used take memory, two of the size of the system for each
iteration.

**Never a wrong answer in silence.** The rules of ADR 0077 hold: the residual is computed again from
the matrix, and a system that does not reach its tolerance in 300 iterations stops the run with what
to do. The Newton's method of the group also checks the equation of continuity, which only a direct
solver satisfies to round-off by itself.

**Refused by the validation**, with the way out: the segregated loop; physics of the step that read
the flow or are read by it from outside the group; a partner that is a vector, has several fields,
is in mixed form or jumps on an interface; periodic sides.

**No continuation**, as in ADR 0077: march with a transient step instead.

## Measurements

30/12/2026, dolfinx 0.11, one process. Largest memory of the process and time of the whole run. **The
machine was shared with other work, so the times are an indication only.**

**Heated cube** (half of it; velocity and temperature of second order), Nusselt number of the warm
side against Lo, Young and Murugesan (2005):

| Ra | Mesh | Unknowns | Nusselt number | Reference | Direct | Iterative | Iterations per system (most) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 10⁴ | 10:16 | 32 519 | 2.0530 | 2.054 (-0.05 %) | 113 s, 0.67 GB | 160 s, 0.38 GB | 34 (40) |
| 10⁴ | 14:22 | 75 189 | 2.0545 | 2.054 (+0.02 %) | 466 s, 1.56 GB | 223 s, 0.59 GB | 34 (40) |
| 10⁵ | 8:16 | 25 655 | 4.3078 | 4.335 (-0.63 %) | 66 s, 0.53 GB | 150 s, 0.36 GB | 61 (82) |
| 10⁵ | 10:30 | 82 392 | 4.3305 | 4.335 (-0.10 %) | 400 s, 1.51 GB | 541 s, 0.66 GB | 56 (71) |
| 10⁵ | 14:36 | 152 247 | 4.3345 | 4.335 (-0.01 %) | does not fit in 6 GB | 909 s, 1.04 GB | 57 (72) |
| 10⁵ | 18:44 | 273 666 | 4.3359 | 4.335 (+0.02 %) | not run | 2696 s, 1.71 GB | 57 (72) |

Wherever both ran, the ten digits compared are the same; on the mesh 8:16 with two processes too.
"6 GB" is a limit on the address space of the process, as in ADR 0077; MUMPS says that it does not get
its memory, and the run names the iterative solver.

**The limit.** At a Rayleigh number of 10⁶ on the mesh 10:30, steady, after 6 iterations of Newton's
method a system does not converge in 300 iterations, and the run stops with the message. The direct
solver solves it (8.581 against 8.666, 620 s, 1.51 GB).

**Where it pays.** The memory is less from the smallest of these meshes on, and less than half near
80 000 unknowns. The time is more up to 33 000 unknowns, half at 75 189 (10⁴) and a third more at
82 392 (10⁵): the crossover is near 80 000, about twice that of a flow on its own.

From rest at 10⁴ on the mesh 6:8 with BDF2, 15 steps: 19 iterations per system, and the seven digits
printed of the heat flow at three times are those of the direct solver.

**Against the direct solver**, field by field in the $L^2$ norm, with one and with two processes
(`test_flow_iterative_group.py`; the test asks for 10⁻⁶):

| Case | Iterations per system | Largest difference |
| --- | --- | --- |
| Closed cube, steady | 38 | 7·10⁻¹² |
| Closed cube, BDF2 | 16 | 3·10⁻¹³ |
| Closed cube with heat and a species | 38 | 8·10⁻¹⁵ |
| Closed cube, viscosity that follows the temperature | 40 | 2·10⁻¹² |
| Open channel over a warm floor, steady | 23 | 6·10⁻¹⁴ |
| The same, BDF2 | 8 | 8·10⁻¹³ |
| The same, adaptive steps | 6 | 6·10⁻¹³ |
| Cavity beside a solid wall that conducts | 24 | 3·10⁻¹⁴ |

(Iterations and differences with one process.) In SI units, boxes of air (2 cm, 10 K), water (5 mm,
4 K) and oil (2 cm, 10 K, Prandtl number 680) gave the heat flow and the extremes of the direct
solver to 4·10⁻¹¹, with 30 to 61 iterations.

## Alternatives considered

- **PETSc's `PCFIELDSPLIT`** (`linear_solver: fieldsplit`), one block per physics: the block of the
  flow would need the solver of ADR 0077 inside, with a Krylov method in each application, and the
  scaling and the checks would be repeated around it.
- **A second correction of the temperature** after the velocity, $t = \tilde H^{-1} (r_t - C u)$: on
  the mesh 6:8 at a Rayleigh number of 10⁵ the average stayed at 64 iterations, for one cycle more
  each. Not kept.
- **A Schur complement of the temperature** with the flow eliminated (Howle and Kirby 2012): it takes the
  coupling into the preconditioner, at the price of solves of the flow inside each application. The
  next step if higher Rayleigh numbers ask for it. Not tried.
- **Segregated groups:** each member solves its own matrix, so the solver of ADR 0077 could be used as
  it is. In the cube at 10⁵ the loop took 53 sweeps against 9 iterations. Left out.

Elman, Mihajlović and Silvester (2011) precondition the same system for buoyancy driven flow, in time.

## Consequences

- 3D natural convection fits a computer that the direct solver fills.
- The gain is in memory. In time the direct solver is the better one up to some tens of thousands of
  unknowns, and at high Rayleigh numbers.
- The iterations grow with the Rayleigh number, and hardly with the mesh.
- Not done: segregated groups, periodic sides, vector partners (a solid), more than one flow, the advice
  of ADR 0077 on large 3D flows for groups.

## Choices to confirm

1. **The same word** `iterative`, with the monolithic strategy asked for by the user. Suggested.
2. **Refuse the segregated loop** and not change the strategy alone. Suggested.
3. **A note for large groups**, as for a flow on its own. Suggested from 80 000 unknowns in 3D, the
   crossover above, and naming the limit in the Rayleigh number. Not implemented here.

## References

- V. E. Howle, R. C. Kirby, "Block preconditioners for finite element discretization of incompressible
  flow with thermal convection", *Numer. Linear Algebra Appl.* 19, 427-440, 2012.
  <https://doi.org/10.1002/nla.1814> (record and abstract read, not the paper).
- H. Elman, M. Mihajlović, D. Silvester, "Fast iterative solvers for buoyancy driven flow problems",
  *J. Comput. Phys.* 230, 3900-3914, 2011. <https://doi.org/10.1016/j.jcp.2011.02.014> (abstract
  read, not the paper).
- D. C. Lo, D. L. Young, K. Murugesan, "GDQ method for natural convection in a cubic cavity using
  velocity-vorticity formulation", *Numer. Heat Transfer B* 48, 363-386, 2005.
  <https://doi.org/10.1080/10407790591009251>

## Addendum (2026-12-30): the advice in a large 3D group is a note of the run

**Decision (Jânio, 2026-12-30):** this ADR is accepted with its suggestions, the note of choice 3
among them. The defaults do not change.

As for a flow on its own (addendum of ADR 0077), the run gives it, once the mesh and the spaces exist:
in 3D, from 80 000 unknowns of all the fields of the group, in a step with `coupling_strategy:
monolithic` and `direct`, if `iterative` would take the same step. The note gives the number of
unknowns, the way and the limit in the Reynolds and Rayleigh numbers. It is silent in 2D, with
`iterative`, in the segregated loop and where `iterative` is refused (a species of the same step that
only reads the flow, a field that jumps). Test: `test_flow_iterative_group.py`, with the limit lowered.
