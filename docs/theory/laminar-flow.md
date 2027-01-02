# Laminar incompressible flow

Module `omphys-flow`, physics type `laminar_flow` (ADR 0033): the flow of an
incompressible Newtonian fluid, by the Navier-Stokes equations or, without inertia, the
Stokes equations. This page follows the code:

- declarative interface (fields, conditions, sources, properties, units):
  `modules/flow/src/omphys_flow/domain/laminar_flow.py`;
- weak form (FEniCSx): `modules/flow/src/omphys_flow/infrastructure/fenicsx/formulation.py`;
- solution of several fields together: `core/src/omphys/infrastructure/fenicsx/fields.py`, and
  in a coupled group `core/src/omphys/infrastructure/fenicsx/fields_member.py`.

## Strong form

In a domain $\Omega$ with outward unit normal $\mathbf{n}$,

$$
\rho (\mathbf{u} \cdot \nabla) \mathbf{u} = \nabla \cdot \boldsymbol{\sigma} + \mathbf{f},
\qquad \nabla \cdot \mathbf{u} = 0,
\qquad \boldsymbol{\sigma} = -p \mathbf{I} + \mu (\nabla \mathbf{u} + \nabla \mathbf{u}^T).
$$

| Symbol | Meaning | SI unit | Model file name |
| --- | --- | --- | --- |
| $\mathbf{u}$ | velocity | m/s | field `velocity` |
| $p$ | pressure | Pa | field `pressure` |
| $\rho$ | density | kg/m³ | `density` (material; needed by the inertia and by `gravity`) |
| $\mu$ | dynamic viscosity | Pa·s | `dynamic_viscosity` (material, $> 0$) |
| $\mathbf{f}$ | body force | N/m³ | source `body_force` (`force_density_x`, ...), or `gravity` (`acceleration_x`, ...), $\rho \mathbf{g}$ |

The option `inertia: false` leaves out the left-hand side (Stokes flow), for a Reynolds
number $\mathrm{Re} = \rho U L / \mu$ well below 1.

The models are `2d` (plane; quantities per metre of depth), `3d` and `2d_axisymmetric`
without swirl, whose components are $u_r$ and $u_z$. There, $u_r = 0$ is imposed on the
axis without asking: every regular flow satisfies it.

**Limits.** The flow is laminar: no turbulence model exists, and a stationary solution of the equations may be
unstable in reality (a cylinder sheds vortices above $\mathrm{Re} \approx 47$). The
Galerkin method has no stabilisation of the convection, so a mesh too coarse for its
Reynolds number oscillates or does not converge ([what the run says of it](#is-the-mesh-fine-enough)).

## Boundary conditions

| Type | Condition | Parameters |
| --- | --- | --- |
| `wall` | $\mathbf{u} = \mathbf{u}_w$ (no slip) | `wall_velocity_x`, ...: zero when left out |
| `inlet_velocity` | $\mathbf{u}$ given | `velocity_x`, ... (zero when left out), or `normal_velocity`, the speed into the domain through a flat boundary |
| `outlet` | $(-p \mathbf{I} + \mu \nabla \mathbf{u}) \mathbf{n} = -p_0 \mathbf{n}$ | `pressure` $p_0$: 0 Pa when left out |
| `pressure` | $\boldsymbol{\sigma} \mathbf{n} = -p_0 \mathbf{n}$ | `pressure` |
| `symmetry`, `slip` | $\mathbf{u} \cdot \mathbf{n} = 0$, no tangential traction | none |
| `pressure_point` | $p = p_0$ at one point | `point_x`, ...; `pressure`: 0 Pa when left out |

- **`outlet` or `pressure`.** A developed flow crosses an `outlet` undisturbed (the
  "do-nothing" condition of Heywood, Rannacher and Turek). `pressure` prescribes the
  true normal stress, which makes a developed flow spread at the opening. For a channel
  or pipe driven by a pressure difference use `outlet` at both ends.
- **Symmetry and slip.** Where every facet is normal to a coordinate axis the component
  along it is fixed. On an inclined or curved boundary $\mathbf{u} \cdot \mathbf{n} = 0$
  is imposed weakly by Nitsche's method, with the penalty $10 k^2 \mu / h$. **On a curved
  boundary use `mesh.geometric_order: 2`:** the corners between straight facets hold the
  fluid back. In a ring turning on a frictionless core the velocity next to the core was
  12 %, 7 % and 4 % low with straight cells of 1/4, 1/8 and 1/16 of the inner radius, and
  0.003 % off with second-order cells of 1/4. The run notes it.
- **Shared corners.** Where two boundaries give different velocities the order is
  symmetry and slip, inlets, moving walls, walls at rest, and the last holds.
  A uniform inlet between walls therefore falls to zero over its last facets, and the flow
  that enters is a little below speed times area: `volumetric_flow` gives the actual one.
- **No condition** leaves the boundary free of stress, so the fluid may cross it. The run
  notes it; a solid wall always needs `wall`.

### Pressure level

When every boundary prescribes the normal velocity the pressure is known up to a
constant. The code detects this and returns the pressure with zero mean, with a note in
the run, or with the value of `pressure_point`. The prescribed velocities must balance:
a net flow above $10^{-3}$ of the flow through the boundaries is an error. Below that (what
interpolating a profile leaves), the net flow $Q$ is spread as the uniform source
$Q / |\Omega|$ in the continuity equation.

A fluid in **separate parts**, with a solid between them, has all this for each part: a part
whose boundaries all prescribe the velocity has a constant of its own, also beside a part with
an outlet, and gets zero mean over the part; `pressure_point` sets the level of the part that
has the point; and the velocities must balance around each part. The note of the run names
the regions of those parts. Parts that touch, even at one point, count as one.

## Weak form and solution

The velocity is of degree $k = 2$ (or 3) and the pressure of degree $k - 1$, both
continuous (Taylor-Hood, inf-sup stable). $k = 2$ is the default; `discretization:
{degree: 3}` asks for the other. Find $(\mathbf{u}, p)$ such that, for every $(\mathbf{v}, q)$ with $\mathbf{v} = 0$ where the
velocity is given,

$$
\int_\Omega \rho (\mathbf{u} \cdot \nabla) \mathbf{u} \cdot \mathbf{v}
+ 2 \mu \, \boldsymbol{\varepsilon}(\mathbf{u}) : \boldsymbol{\varepsilon}(\mathbf{v})
- p \, \nabla \cdot \mathbf{v} \, dx
- \int_{\Gamma_{out}} \mu (\nabla \mathbf{u}^T \mathbf{n}) \cdot \mathbf{v} \, ds
= \int_\Omega \mathbf{f} \cdot \mathbf{v} \, dx
- \int_{\Gamma_{out} \cup \Gamma_p} p_0 \, \mathbf{n} \cdot \mathbf{v} \, ds,
\qquad \int_\Omega q \, \nabla \cdot \mathbf{u} \, dx = 0 .
$$

The two fields are the two blocks of one system, factorised by MUMPS. Newton's method
with a line search starts from the Stokes flow of the same model, and stops on the
residual of the momentum equations or on the relative change of the velocity, never on
that of the pressure, whose level may hide the velocity.

When Newton's method fails from the Stokes flow, the solver marches in pseudo-time
towards the steady state and then tries it again; the manifest says so
(`newton_continued`, `newton_pseudo_steps`). In the lid-driven cavity with 40 cells per side
Newton's method alone converged up to Re 1250 (15 iterations), and the continuation solved
Re 1500, 2000 and 3200, with 117 to 135 iterations. Those runs show that a solution is
found, not that the mesh resolves it. If the continuation fails too, refine the mesh or
lower the Reynolds number: above some value a flow has no stable steady state. The
continuation takes at most 100 pseudo-time steps, or `solver.max_iterations` if that is more.

**Picard iterations.** With `solver: {picard_iterations: 100}` (none by default), a stationary step of
a flow solved on its own starts with at most that many iterations in which the velocity
that carries the momentum is that of the last one, $\rho (\mathbf{u}_k \cdot \nabla)
\mathbf{u}_{k+1}$, so that each solves a linear problem. They reach the region where Newton's method
converges, and give way to it when the velocity changes by less than 1 %, or by less than 10 % once
the change has stopped falling. If they do not settle, or Newton's method does not converge from
their result, a note says so and the solve starts again without them. Iterations in the lid-driven cavity
(the same velocities at the two points compared, to five digits, where both solved it):

| Re | Cells per side | Without: Newton | With: Picard + Newton |
| --- | --- | --- | --- |
| 1500 | 40 | 118 | 7 + 3 |
| 3200 | 40 | 135 | 15 + 4 |
| 5000 | 40 | 338 | 14 + 10 |
| 7500 | 40 | 584 | 19 + 11 |
| 10000 | 40 | not solved (869) | not solved |
| 10000 | 80 | not measured | 29 + 5 |

A solution found at a high Reynolds number may be unstable, and then no real flow stays in it. Nor
does finding it show that the mesh resolves it: at Re 5000 with 20 cells per side the velocity is up
to 23 % of that of the lid away from the tables of Ghia, Ghia and Shin. The run
[says so](#is-the-mesh-fine-enough); still, halve the cells and compare.

The equations may have more than one solution, and the way to it decides which one is found: see
[an eddy at the outlet](#an-eddy-at-the-outlet).

An expression of the model that leaves the range where it or its derivative is defined gives a value
that is not a number: $\sqrt{T}$ at 0 K, $1/T$, the exponential of a large number. No mesh and
no number of iterations helps there. The run stops with the name of the equation that has it; keep
the argument in range, as in `sqrt(max(temperature, 1[K])/1[K])`, or give initial values inside it.

### Is the mesh fine enough?

After each step of a flow with inertia the run looks at what is left of the divergence in each cell
(`coarse_mesh_note`, ADR 0086). The elements make it zero against the pressures only, so what remains is what
the cell misses. A cell counts as too large if

$$
h \, \lVert \nabla \cdot \mathbf{u}_h \rVert_K \sqrt{\mathrm{Re}_K} > 1.25 \, U,
\qquad \mathrm{Re}_K = \frac{\rho \, \lVert \mathbf{u}_h \rVert_K \, h}{\mu} ,
$$

with $h$ the edge of a regular cell of the same volume, the norms the root mean squares over the cell and
$U$ that over the fluid. If they take more than 10 % of the volume, a note gives their share, the
region, their size and a place among them. Halve the cells there, with `mesh.refinements` or a smaller `mesh.max_size`, and
compare. Less than 10 % is the corner of a moving lid, where the velocity jumps and no cell is small enough.

Measured in 132 runs, each against a fine mesh of the same model (01/01/2027). The error is that of the
velocity, over its root mean square, that 90 % of the volume stays below:

| Flow | Cells | Largest Reynolds number of a cell | Error | Share of too large cells | Note |
| --- | --- | --- | --- | --- | --- |
| Straight channel, Re 1000, parabola at the inlet | 1 across | 976 | 0 | 0 | |
| Kovasznay, Re 400 | 4 in a metre | 205 | 1.4 % | 0 | |
| | 2 | 315 | 13 % | 60 % | yes |
| Cavity, Re 400 | 10 per side | 32 | 3.5 % | 5.2 % | |
| | 5 | 55 | 26 % | 47 % | yes |
| Cavity, Re 5000 | 40 per side | 107 | 2.0 % | 0.9 % | |
| | 20 | 196 | 40 % | 13 % | yes |
| Cylinder in a channel, Re 100, steady | 12 mm beside it, 36 mm behind | 119 | 1.7 % | 0 | |
| | 24 and 72 mm | 225 | 28 % | 32 % | yes |
| Uniform inlet of a channel, Re 1000 | 4 across | 301 | 16 % | 0 | |
| | 2 | 574 | 35 % | 65 % | yes |
| Heated cavity, Ra 10⁶ | 40 per side | 8 | 2.4 % | 0 | |
| | 20 | 15 | 13 % | 0 | |
| | 10 | 31 | 44 % | 13 % | yes |
| Square duct in 3D, Re 200, parabolas at the inlet | 3 across | 179 | 2.8 % | 2.6 % | |
| | 2 | 267 | 7.6 % | 49 % | yes |
| Cube with a moving lid, Re 400 | 8 per side | 44 | 28 % | 17 % | yes |
| Heated cube, Ra 10⁴ | 6 per side, 8 at the walls | 5 | 5.5 % | 0 | |
| | 3 and 4 | 8 | 21 % | 15 % | yes |

- Of the flows right to 5.5 % none had more than 7.9 % of too large cells; those with a note were off by 7.1 % or more.
- Of those off by 20 % or more all had the note, but for three whose data the mesh changed (below) and the two of the
  [eddy at the outlet](#an-eddy-at-the-outlet).
- The Reynolds number of the cell says nothing by itself: 976 in an exact flow, 8 in one 21 % wrong.
- These are second-order velocities on triangles and tetrahedra. Of the third order only four cavities were run, and they
  agree; quadrilaterals and hexahedra have the same limit, which was not studied.

**No note does not prove that a flow is right.** Not seen:

- errors of 10 % or so, and larger ones in natural convection, where the Reynolds number of a cell is small: at
  a Rayleigh number of 10⁶, 13 % with 20 equal cells per side;
- what a coarse mesh takes off the data: a uniform inlet between walls lets in less fluid (an error of 24
  to 27 % with two cells across, up to Re 500);
- a small part of a large domain;
- a viscosity or a density given by an expression, and every instant of a transient step but its last;
- another solution of the same equations, as below.

### An eddy at the outlet

Behind a step that doubles the height of a channel, at Re 400 on the mean speed of the inlet and its
height, a channel of 12 inlet heights ends inside the eddies. There are then two steady
solutions, both confirmed by refining the mesh:

| Cells, over the height of the inlet | Newton's method: force on the walls | With Picard iterations |
| --- | --- | --- |
| 1/4 | 0.0661 N/m | 0.0435 N/m |
| 1/5.6 | 0.0668, started from the one above | 0.0436 |
| 1/8 | 0.0670, started from the one above | 0.0436 |
| 1/12 | 0.0670, started from the one above | 0.0434 |

So this is not an error of the mesh, and no measure of the mesh can tell one from the other: in both, the
divergence and the residual of the cells are the same within 10 %. In both, fluid comes back in through the `outlet` (4.7 % and 1.7 % of
what the inlet gives), and no condition gives the speed of that fluid. In a channel of 20 heights
nothing comes back, and both ways end in one solution.

The run says when more than 1 % of what leaves through an `outlet` or a `pressure` boundary comes back in through it
(`backflow_note`). Put the boundary further downstream. Above 50 % nothing is said, for the boundary is then an inlet given by its
pressure, or both open ends of a channel; nor is it of a flow with a body force, where the weight may well drive the fluid in and out
through one opening.

### Iterative solver

`solver: {linear_solver: iterative}` solves the same linear systems without factorising them, for a
3D flow that does not fit the memory (ADR 0077). Written by blocks,

$$
\begin{pmatrix} F & G \\ D & 0 \end{pmatrix}
\begin{pmatrix} \mathbf{u} \\ p \end{pmatrix} =
\begin{pmatrix} \mathbf{f} \\ g \end{pmatrix},
\qquad S = -D F^{-1} G .
$$

Flexible GMRES iterates on the two fields together, preconditioned by the upper block triangle: a
multigrid cycle for $F$, and for the Schur complement $S$ the pressure convection-diffusion
approximation of Kay, Loghin and Wathen, with the time step as in Cahouet and Chabard:

$$
S^{-1} \approx M_{1/\mu}^{-1} + A^{-1} \left( \alpha + K M^{-1} \right),
$$

where $M$ is the mass matrix of the pressure ($M_{1/\mu}$ over the viscosity), $A$ the Laplacian
over the density, $K$ the convection of the pressure by the velocity and $\alpha$ the coefficient of
the time derivative (0 in a steady flow). Without inertia the first term is enough. The equation
of continuity is scaled to the size of the momentum equations, so that one tolerance judges both,
and the residual is computed again from the matrix before the answer is accepted.

**Measured** in one process of at most 6 GB (29/12/2026; the tables, the times and the
alternatives are in ADR 0077):

| Flow, second-order velocity | Direct, largest that ran | Iterative, largest that ran | Iterations per linear system |
| --- | --- | --- | --- |
| Square duct, Stokes | 71 300 unknowns, 1.5 GB | 264 668 unknowns, 1.5 GB | 39 to 53, from 4 to 16 cells across |
| Channel, Re 100 | 39 020 unknowns, 0.8 GB | 264 668 unknowns, 1.5 GB | 22 to 25, from 6 to 16 cells across |
| Closed cavity, Re 100 | 63 414 unknowns, 1.6 GB | 292 015 unknowns, 1.7 GB | 32 to 40, from 6 to 24 cells per side |

Up to about 40 000 unknowns the direct solver is as fast or faster. The iterations hardly depend on
the mesh, and grow with the Reynolds number: in the cavity with 16 cells per side, 26 at Re 10, 37 at
100, 46 at 200 and 128 at 400. A mesh too coarse for the convection makes it give up: the steady
channel at Re 1000 with 12 cells across did. It stops then, and gives no result.

**In a monolithic group** with heat or species (ADR 0080), as in natural convection, the
preconditioner has one block more for each other field. They are solved first, by a multigrid cycle
each, then the pressure as above, and last the velocity with the buoyancy that they give it. What the
velocity carries is left to GMRES. In half a heated cube, one process, 30/12/2026:

| Ra | Unknowns | Nusselt number (published) | Direct, memory | Iterative, memory | Iterations per system |
| --- | --- | --- | --- | --- | --- |
| 10⁴ | 32 519 | 2.0530 (2.054) | 0.67 GB | 0.38 GB | 34 |
| 10⁴ | 75 189 | 2.0545 (2.054) | 1.56 GB | 0.59 GB | 34 |
| 10⁵ | 25 655 | 4.3078 (4.335) | 0.53 GB | 0.36 GB | 61 |
| 10⁵ | 82 392 | 4.3305 (4.335) | 1.51 GB | 0.66 GB | 56 |
| 10⁵ | 152 247 | 4.3345 (4.335) | does not fit in 6 GB | 1.04 GB | 57 |
| 10⁵ | 273 666 | 4.3359 (4.335) | not run | 1.71 GB | 57 |

The iterations grow with the Rayleigh number and hardly with the mesh. The gain is in memory; in time
the direct solver was faster up to 33 000 unknowns, and near 80 000 it depended on the case. At a
Rayleigh number of 10⁶ in a steady step the iterative solver gave up, and said so; the direct one
solved it on the mesh of 82 392 unknowns.

## Transient steps

A transient step adds $\int_\Omega \rho \, \partial_t \mathbf{u} \cdot \mathbf{v} \, dx$,
with `inertia: false` too (unsteady Stokes flow), and needs an `initial` velocity or a
previous step. The pressure has no time derivative: it is taken, like every other term, at
the new instant, so `scheme: crank_nicolson`, which averages over the step, is refused.

- `backward_euler` (the default): first order.
- `bdf2`: second order at the same cost per step. With $\omega$ the ratio of a step to the one
  before, the derivative at $t_{n+1}$ is

$$
\frac{1}{\Delta t} \left( \frac{1 + 2 \omega}{1 + \omega} \mathbf{u}^{n+1}
- (1 + \omega) \mathbf{u}^n + \frac{\omega^2}{1 + \omega} \mathbf{u}^{n-1} \right) .
$$

  Its first step is backward Euler, which does not lower the order.

```yaml
physics:
  flow:
    type: laminar_flow
    # ...
    initial: {velocity: 0 m/s}
studies:
  main:
    steps:
      - {type: transient, scheme: bdf2, span: {end: 2 s, step: 0.05 s}}
```

**The start.** An incompressible flow cannot start from any velocity: it must have no
divergence and agree with the prescribed velocities at the start. The step therefore starts
from the velocity closest to the given one, in kinetic energy, that does. For a consistent
initial velocity this corrects its interpolation only. For another (a fluid at rest and a
sudden inlet) it is the flow just after the jump, and a note of the run gives the change.

**At $t = 0$** the files and probes have that velocity and the pressure that goes with it:
the pressure is not a datum, it follows from the velocity, the loads and the rate of the
prescribed velocities, and an `initial` pressure is not used (a note says so). It is that of
a backward Euler step of 10⁻⁴ of the first step. In a closed domain the level of the
pressure (zero mean, or `pressure_point`) holds at every instant.

**`adaptive`** steps ([time stepping](../reference/model-studies.md#time-stepping)) control the
velocity with the same settings as other physics. The error of a step is found from its
distance to the extrapolation of the steps before, without extra solves; only the first
step is solved three times. `bdf2` steps grow by at most 2 at a time.

**With other physics in the same step**, all are solved at every instant, in turn; see
[A flow that reads what it carries](#a-flow-that-reads-what-it-carries).

Not yet with events, state variables or co-simulation of the flow itself.

## Periodic flow

Two sides tied by a [periodic constraint](../reference/model-physics.md#periodic-conditions) have the
same velocity and the same pressure: the flow repeats itself from cell to cell. A pressure that
falls along the flow does not repeat itself, but its gradient does. Write it as
$P = p - \mathbf{G} \cdot \mathbf{x}$, with $-\mathbf{G}$ the mean gradient: $p$ is periodic, and
$\mathbf{G}$ (N/m³) is a `body_force` that drives the flow.

```yaml
constraints:
  cell_x: {type: periodic, source: left, target: right, translation: [1 mm, 0 mm]}
  cell_y: {type: periodic, source: bottom, target: top, translation: [0 mm, 1 mm]}
physics:
  flow:
    type: laminar_flow
    sources: [{type: body_force, regions: fluid, force_density_x: 100 N/m^3}]
    boundary_conditions: [{type: wall, boundaries: fibre}]
```

- **Permeability.** The mean velocity over the cell, solid included, is the `volumetric_flow`
  through the side `right` over the area of that side, and the permeability along x is
  $\mu \bar{u} / G$ (with `inertia: false`).
- **Forces.** `force_<axis>` on the walls adds up to $\mathbf{G}$ times the volume of the
  fluid. The drag of a body in the real flow has also the push of the mean gradient on it,
  $\mathbf{G}$ times its own volume, which the model does not know. The periodic sides have a
  `volumetric_flow` and no force.
- **Pressure level.** Without an `outlet`, a `pressure` or an open boundary the pressure has zero
  mean, or the value of `pressure_point`. Parts of the fluid that the constraint joins, such as
  the two sides of a plate across the cell, have one level.
- **Something must hold a steady flow back.** Without a `wall` or an `inlet_velocity` it could run
  as a whole at any speed: this is refused, also where every `slip` plane is parallel to some
  direction. A body with `slip` holds it, and a transient step needs nothing.
- **Rotation.** In a sector the velocity turns with the angle. Prescribed velocities and body
  forces have to turn too.
- **The same nodes on both sides**, as Omphys meshes them unless one is divided differently.
  Interpolated values would not keep the volume of the fluid, and a constant pressure would push it.
- **Heat and species in the same cell.** The flow may be in a segregated coupled group (buoyancy,
  a viscosity of the temperature) and in a transient step with what it carries; a `monolithic`
  group does not take periodic sides yet, and `antiperiodic` is refused. The temperature and the
  concentration repeat themselves too. Where they grow along the cell, as between walls that
  heat the fluid all along, write $T = \mathbf{\Gamma} \cdot \mathbf{x} + \theta$ and solve
  $\theta$, with the heat $-\rho c_p \, \mathbf{\Gamma} \cdot \mathbf{u}$ as a `heat_source` that
  reads the velocity.
- **Level of the temperature.** In a stationary step some boundary outside the periodic sides must
  hold it (a fixed value or a convection): with fluxes only it is known up to a constant, and the
  model is refused. A transient step keeps the level of its start.

The unknowns of the target follow those of the source, $\mathbf{x} = P \mathbf{y} + \mathbf{g}$, and
the system solved is $P^T A P \, \mathbf{y} = P^T (\mathbf{b} - A \mathbf{g})$ (ADR 0052).

## Outputs

Velocity and pressure have separate files (`<study>_step<n>_<label>` and the same name
with `_pressure`), probes and summaries. On each boundary the manifest gives

- `volumetric_flow`, $\int \mathbf{u} \cdot \mathbf{n} \, ds$, positive leaving (m³/s; m²/s in
  `2d`);
- `force_x`, `force_y`, ..., the force the fluid exerts on the boundary,
  $-\int \boldsymbol{\sigma} \mathbf{n} \, ds$ (N; N/m in `2d`), from the residual of the
  discrete equations: drag and lift. In a transient step they are those of its end;
  [`output.boundary_series: true`](../reference/model-results.md#output) gives them at every output
  instant, in `<study>_step<n>_<label>_boundaries.csv`.

At an edge or corner shared by two boundaries with a given velocity (a wall next to an
`inlet_velocity`) the residual gathers the force on both. It is shared out by the stress
of the solution, $\boldsymbol{\sigma}(\mathbf{u}_h, p_h) \mathbf{n}$, integrated over
the facets of each, and what is left is split equally. The sum over the boundaries is
exact in any case. The force on one of them is exact for Poiseuille flow, and otherwise as
good as the stress at the corner: where that is singular (a moving wall against a fixed
one, a uniform inlet against a wall) compare two meshes. A body surrounded by fluid shares
nothing.

## Heat and species carried by the flow

The `advection` source of `heat_transfer` and `species_transport` reads the velocity by
component (ADR 0063):

```yaml
sources:
  - type: advection
    velocity_x: {expression: velocity_x}     # velocity_r and velocity_z in 2d_axisymmetric
    velocity_y: {expression: velocity_y}
```

In a stationary step the flow is solved first and the others read it, unless the flow
[reads them too](#a-flow-that-reads-what-it-carries); a later step, stationary or transient,
reads the velocity at the end of the flow's step. A transient step with the flow and its
readers solves the flow and then the readers at every instant, each reading the velocity of that
instant.
The flow may be solved on part of the regions and the temperature on all of them (conjugate
heat transfer): then the advection names the fluid regions. Give every component: one left
out is zero, and `omphys validate` warns about it.

**Conservation.** The velocity of degree $k$ is divergence-free only against the pressures,
of degree $k - 1$: $\int q \, \nabla \cdot \mathbf{u}_h \, dx = 0$ for those $q$, while
$\nabla \cdot \mathbf{u}_h$ is not zero at a point. The two transport equations meet it
in different ways:

| | Form of the advection | Global balance | Uniform field without sources |
| --- | --- | --- | --- |
| `heat_transfer` | $\int \rho c_p (\mathbf{u} \cdot \nabla T) v$ | exact up to degree $k - 1$ | exact at any degree |
| `species_transport` | $-\int c \, \mathbf{u} \cdot \nabla v$ | exact at any degree | exact up to degree $k - 1$ |

So **a temperature or concentration of degree up to $k - 1$ keeps both** at round-off
($\rho c_p$ uniform in the fluid): the defaults do, P1 on P2-P1, and so does P2 on P3-P2.
With a higher degree one of the two holds only to the discretisation error:
`omphys validate` warns about it, and the run says so in a note. Measured in the entrance of a channel with a uniform inlet velocity,
whose corners are singular, 4 cells across:

| Field on flow | Energy imbalance / heat fed | Largest error of a uniform concentration |
| --- | --- | --- |
| P1 on P2-P1 | $10^{-13}$ | $10^{-14}$ |
| P2 on P2-P1 | $2 \cdot 10^{-3}$ | 11 % |
| P2 on P3-P2 | $10^{-12}$ | $10^{-13}$ |

## A flow that reads what it carries

The body force $\mathbf{f}$ and the viscosity $\mu$ may read the fields of other physics: the
temperature, a concentration. If those physics read the velocity, the flow and they are one
coupled group.

**Buoyancy** in the Boussinesq approximation: the density varies in the weight only, linearly,

$$
\mathbf{f} = -\rho_0 \beta (T - T_0) \, \mathbf{g}, \qquad \beta \Delta T \ll 1 ,
$$

given as a `body_force`. A dissolved species adds $-\rho_0 \beta_c (c - c_0) \, \mathbf{g}$, with
$\beta_c = -(\partial \rho / \partial c) / \rho_0$ (m³/mol), negative for one that makes the fluid
heavier. The constant part $\rho_0 \mathbf{g}$ only adds a hydrostatic
pressure; leave it out, or give it with `gravity`. A `density` that depends on the temperature
is refused: the continuity equation here conserves the volume.

**Viscosity**: $\mu(T)$ as a table or an expression, in the full stress
$2 \mu(T) \boldsymbol{\varepsilon}(\mathbf{u})$. The energy equation has no heat of viscous
friction.

**Solution, segregated** (the default). The group is solved by the loop of
[coupled physics](multiphysics.md#segregated-strategy-fixed-point): the flow, velocity and
pressure together with the other fields held, by the Newton's method above; then the
temperature, linear for a given velocity; and so on. The first solve starts from the Stokes
flow, or from the velocity of an earlier step, the next ones from the last flow. The loop
judges the flow by the residual of its momentum equations and by the change of its velocity.
The pressure has no test of its own: it enters the momentum equations. The velocity of a fluid
at rest is round-off, whose relative change never falls, so a change counts only if its viscous
forces are above the round-off of the other terms of the momentum equations. Aitken's and
Anderson's mixing act on the velocity and on the other physics' fields; the pressure follows
from them.

The loop converges when the feedback is weak. In the cavity below it needs an acceleration
from a Rayleigh number of about 10⁴ and a relaxation of 0.2 at 10⁵; see
[how to couple a flow with the temperature](../how-to/couple-a-flow-with-the-temperature.md).

**Solution, monolithic** (`coupling_strategy: monolithic`). One Newton's method solves the block
system of all the fields,

$$
\begin{bmatrix} A + C & B^T & F_T \\ B & 0 & 0 \\ H_u & 0 & H_T \end{bmatrix}
\begin{bmatrix} \delta \mathbf{u} \\ \delta p \\ \delta T \end{bmatrix}
= -\begin{bmatrix} R_u \\ R_p \\ R_T \end{bmatrix},
$$

with $F_T$ the derivative of the buoyancy and of the viscosity in the temperature and $H_u$ that of
the heat carried, and of its stabilisation, in the velocity, all exact. The rows of a physics are
divided by one number so that the line search weighs newtons and watts alike: the size of the terms
of the momentum equations, the residual at the start for the temperature. Newton's method stops when
both tests of the loop hold for every physics, with `solver.relative_tolerance`: the residual on its
own scale, and the change of the field over the last iteration. A pressure known up to a constant is
treated as in the flow on its own. The first solve starts from the Stokes flow driven by the initial
temperature. If Newton's method fails, it is tried with the rows not divided, then by the
[continuation](#weak-form-and-solution).

**Transient steps.** The group is solved at every instant. All the physics of the step take one
scheme, `backward_euler` or `bdf2`: with $c_0, c_1, c_2$ the weights
[above](#transient-steps) and $m_i$ the mass of the physics $i$ (the stored enthalpy, where it
is nonlinear),

$$
\frac{1}{\Delta t} m_i(c_0 u_i^{n+1} - c_1 u_i^n + c_2 u_i^{n-1}, v)
+ R_i(u_1^{n+1}, u_2^{n+1}, \dots; v) = 0 .
$$

Everything but the derivative is taken at the new instant, the velocity that carries the heat and
the temperature that lifts the fluid included, so the group keeps the order of the scheme.
`crank_nicolson` is refused, since the pressure cannot be averaged. The streamline stabilisation
tests the derivative too, with the velocity of the new instant in every term of it.

At the start the velocity is made consistent as above; the pressure at $t = 0$ is found with the
other fields at their initial values, together with the quasi-static physics of the group (an
electric potential). Not with an inertial solid, state variables that keep a maximum or, with
`bdf2`, any state variable, a contact interface or adaptive steps: `omphys validate` refuses them.

State variables with `coupling: implicit` on the heat or on a species (`immobile_exchange` among
them) are eliminated at every point (ADR 0042): each equation, the momentum equation included,
reads the value at the end of the step as a function of the fields being solved. The rate may read
the velocity, not the pressure.

## Verification

The tests are in `modules/flow/tests/integration` and pass in serial and with two
processes.

**Manufactured solutions** with a density of 20 kg/m³, a viscosity of 0.7 Pa·s and a
domain of 1 m. The expected rates are $k + 1$ (velocity, $L^2$), $k$ (velocity, $H^1$)
and $k$ (pressure, $L^2$).

| Model | Elements | Velocity $L^2$ | Velocity $H^1$ | Pressure $L^2$ |
| --- | --- | --- | --- | --- |
| 2D, Stokes | P2-P1 | 2.98 | 1.98 | 2.17 |
| 2D | P2-P1 | 3.00 | 2.00 | 2.37 |
| 2D | P3-P2 | 4.00 | 3.00 | 3.44 |
| axisymmetric | P2-P1 | 3.22 | 2.07 | 2.03 |
| axisymmetric | P3-P2 | 3.88 | 2.91 | 2.93 |
| 3D | P2-P1 | 2.96 | 1.96 | 2.78 |

**Exact flows in the discrete space**, compared with a relative tolerance of $10^{-8}$
($10^{-7}$ for the pressure of the inclined channel):

- Poiseuille flow in a channel, driven by its profile or by the pressure at two outlets,
  with and without inertia: maximum velocity, pressure drop $12 \mu U L / H^2$, flow
  rate and force on the walls;
- the same flow in 3D between slip planes, and in half a channel inclined by 30°, whose
  symmetry plane uses Nitsche's method;
- Poiseuille flow in a pipe (axisymmetric): $8 \mu U L / R^2$, flow rate and wall force;
- a fluid at rest under gravity: hydrostatic pressure, with zero mean and with
  `pressure_point`.

In these channels the forces on all the boundaries add up to zero.

**Kovasznay flow** at $\mathrm{Re} = 40$, the velocity given on every side: relative
errors of 1.28·10⁻⁴ (velocity) and 6.8·10⁻⁴ (pressure) with cells of 1/16 m, rates 2.89 and
2.02 between 1/8 and 1/16 m, 4 Newton iterations.

**Lid-driven cavity** against the tables of Ghia, Ghia and Shin (1982) on the centre
lines, 40 cells per side (17035 unknowns), velocities relative to the lid's:

| Re | Newton iterations | Largest difference, $u$ | Largest difference, $v$ |
| --- | --- | --- | --- |
| 100 | 4 | 0.0050 | 0.0093 |
| 400 | 6 | 0.0028 | 0.0062 |

Halving the cells changes the seven velocities checked by at most 0.00005 at either Reynolds
number, so the differences are not due to this mesh. The tables were read from two public transcriptions that agree with each
other, not from the paper. One value is left out: $v = -0.23827$ at $x = 0.9063$ for Re
400, which lies far off its neighbours (the solution here gives $-0.390$) and is taken as
a misprint.

**Taylor–Green vortex**, decaying in a square of 1 m whose sides have its velocity, compared
at 0.3 s with a solution of 64 `bdf2` steps on the same mesh. Rates between 8 and 16 steps:

| Scheme | Inertia | Velocity | Pressure |
| --- | --- | --- | --- |
| `backward_euler` | yes | 0.98 | 0.98 |
| `backward_euler` | no | 0.98 | 0.98 |
| `bdf2` | yes | 2.14 | 2.14 |
| `bdf2` | no | 2.14 | 2.15 |

The pressure at $t = 0$, which the model does not give, is within 0.15 % of the exact one.

**Start-up of Poiseuille flow** from rest against the series solutions, in a channel and in a
pipe, 40 steps, `bdf2`: the velocity is off by at most 0.14 % (channel) and 0.08 % (pipe) of
the final one, the pressure by 0.04 % of its drop, the force on the walls at the end by
0.02 % and 0.01 %. With `backward_euler`: 0.46 %, 0.18 %, 0.04 %, 0.5 % and 0.4 %.

**Kinetic energy** of a vortex in a closed box without loads: it falls at every step with both
schemes. **A lid moved suddenly** over a fluid at rest reaches the stationary solution, and
that solution does not change when a transient step starts from it.

**Flow past a cylinder in a channel**, DFG cases of Schäfer and Turek (1996), against the converged
values of FeatFlow. *Steady, Re 20* (`test_flow_cylinder.py`): with P2 and cells of 3 mm at the
cylinder, the drag, the lift, the recirculation length and the pressure difference are inside the
published intervals; with P3 and 4 mm they agree with the reference to 0.002 %. *Vortex shedding,
Re 100*, `bdf2`, P3 and 6 mm:

| Step (ms) | Largest drag | Largest lift | Strouhal number |
| --- | --- | --- | --- |
| 10 | 3.2200 | 0.9603 | 0.2979 |
| 5 | 3.2267 | 0.9836 | 0.3008 |
| 2.5 | 3.2273 | 0.9861 | 0.3016 |
| 1.25 | 3.2274 | 0.9866 | 0.3018 |
| FeatFlow | 3.2273 | 0.9866 | 0.3018 |
| Interval of 1996 | 3.22 to 3.24 | 0.99 to 1.01 | 0.295 to 0.305 |

The interval of the largest lift leaves out the converged value, so the lift ends just below it. BDF2
damps the oscillation when the steps are long: 10 ms, 33 for each period, take 2.7 % off the lift.
The sources, the study of the mesh and the model are in
`benchmarks/validation/cylinder_vortex_shedding`; the periodic case is too long for a test.

The net volume flow of the cavity's sides is zero to round-off, and the flow through the
channels and the pipe is conserved to $10^{-8}$ or better.

**Heat and species carried by the flow** (`test_flow_transport.py`):

- the same temperature and concentration as with the exact velocity given as an expression, on
  Poiseuille flow in a channel, to $10^{-9}$, in one stationary step and in a transient step
  after the flow's, P1 and P2;
- developed flow in a pipe with a uniform wall flux, P2 temperature: Nusselt number 48/11 to
  6·10⁻⁵ with 10 cells on the radius (6·10⁻⁴ with 5), and the wall temperature to 3·10⁻⁵;
- a manufactured field on Kovasznay flow, cells of 0.1 and 0.05 m: $L^2$ rates 1.93 (P1) and
  2.99 (P2) for the temperature, 1.93 and 3.26 for the concentration;
- the same on a potential flow, the gradient of a harmonic function, which solves the
  Navier-Stokes equations with Bernoulli's pressure: in 3D (cells of 1/4 and 1/6 m) 1.89 and
  2.94, axisymmetric (1/12 and 1/24 m) 1.98 and 3.10 for the temperature, 3.11 for the
  concentration in P2. The pressure, the only one that the inertia changes there: 2.15 and 1.95;
- the balances of the table above, and a uniform concentration that stays uniform with SUPG on;
- a slab heated on one side and cooled by the flow on the other (flow on one region,
  temperature on both): equal to the one with the given velocity to $10^{-9}$.

**Periodic sides in a coupled group** (`test_flow_periodic_coupled.py`, serial and two processes):

- convection between two walls in a stable stratification, periodic along them, against its closed
  form (J. W. Elder, *J. Fluid Mech.* 23, 77-98, 1965,
  [doi](https://doi.org/10.1017/S0022112065001246)): P3 velocity and P2 temperature, 16 cells
  across: $L^2$ errors 3·10⁻⁵ and 3·10⁻⁴, heat of the walls 1.5·10⁻⁵. From 16 to 32 cells the rates
  are 3.9 and 2.9, and with open ends the errors of the temperature are the same;
- transient rolls between a warm floor and a cold ceiling: the heat stored is that of the two
  plates, and the mass of a species that nothing holds stays, both to round-off;
- the steady rolls (Prandtl number 0.71, critical wavelength): Nusselt numbers 1.4717, 2.1102 and
  2.6525 at Ra 2500, 5000 and 10⁴, equal to a spectral solution to 10⁻⁵ and 0.2 to 0.3 % below
  those of Clever and Busse (1974). By hand, about 20 min:
  `benchmarks/verification/periodic_convection`.

**A flow that reads what it carries** (`test_flow_coupled.py`, stationary):

- a manufactured solution with buoyancy, a viscosity $\propto e^{-0.8 (T - 2)}$, inertia and
  advection, all acting both ways. With P2 for the temperature the $L^2$ rates are 2.98
  (velocity), 2.05 (pressure) and 3.01 (temperature); with P1, 2.04, 2.00 and 1.99: the error of
  the temperature, through the buoyancy, is an error of the velocity;
- the side-heated square cavity of air against de Vahl Davis (1983, table V), Prandtl number
  0.71, 40 cells per side, P1 for the temperature (18 964 unknowns). Velocities by $\alpha / L$,
  in brackets the position by $L$:

| Ra | | Largest $u$, $x = L/2$ | Largest $v$, $y = L/2$ | Mean Nusselt number | Sweeps | Monolithic |
| --- | --- | --- | --- | --- | --- | --- |
| 10³ | benchmark | 3.649 (0.813) | 3.697 (0.178) | 1.118 | | |
| | Omphys | 3.650 (0.813) | 3.698 (0.178) | 1.118 | 9, Aitken | 5 |
| 10⁴ | benchmark | 16.178 (0.823) | 19.617 (0.119) | 2.243 | | |
| | Omphys | 16.205 (0.823) | 19.643 (0.120) | 2.246 | 16, Aitken | 7 |
| 10⁵ | benchmark | 34.73 (0.855) | 68.59 (0.066) | 4.519 | | |
| | Omphys | 34.95 (0.855) | 68.90 (0.065) | 4.527 | 95, relaxation 0.2 | 8 |
| 10⁶ | benchmark | 64.63 (0.850) | 219.36 (0.0379) | 8.800 | | |
| | Omphys | 64.83 (0.850) | 220.64 (0.0375) | 8.825 | | 11 |

  The paper estimates its own error at 0.1, 0.2, 0.3 and 1 %. The last line has 60 cells per side
  and P2 for the temperature (55 665 unknowns); the others give the same values with both
  strategies. With 80 cells per side
  the largest differences fall from 0.17 to 0.09 % (10⁴) and from 0.63 to 0.18 % (10⁵);
- Couette flow with $\mu \propto e^{-(T - T_0)}$ between walls at two temperatures, against
  $u = U (e^{b s} - 1) / (e^{b} - 1)$, $b = 2$: the $L^2$ error falls 14 times when the cells are
  halved (P3), and the force on the wall is right to 2·10⁻⁶;
- convection between two tall walls, half of the buoyancy from the temperature and half from a
  concentration (a group of three physics), with and without inertia: the cubic profile to
  $10^{-8}$ or better with P3;
- a pipe driven by the buoyancy of a warm fluid (axisymmetric), to $10^{-7}$;
- a cavity behind a solid wall that conducts well (flow on one region, temperature on both)
  equals the cavity without it, to $10^{-3}$;
- a flow that does not feel the temperature, solved in a group, equals the one solved on its
  own to $10^{-7}$; the monolithic group equals the segregated one to $10^{-7}$ on the manufactured
  solution, with the same rates, and the changes of its Newton's method fall quadratically
  (3·10⁻², 9·10⁻⁵, 7·10⁻⁹), as only the exact Jacobian gives; plain sweeps, relaxation, Aitken and Anderson agree to $10^{-6}$; a fluid at
  rest under a stable stratification converges.

**The buoyancy of a dissolved species** (`test_flow_solutal.py`, stationary but for one check):

- a manufactured solution of the flow, a temperature and a concentration, with two buoyancies of
  opposite signs, inertia and a diffusivity half of the thermal one: $L^2$ rates 2.99 (velocity),
  2.05 (pressure), 3.01 (temperature, P2) and 2.97 (concentration, P2), with both strategies;
- the cavity above with a difference of concentration too. With a Lewis number of 1 the flow is that of
  heat alone at $\mathrm{Ra} (1 + N)$, $N$ the ratio of the buoyancies: the values of the table,
  within 0.17 % of the benchmark at $8 \cdot 10^3 \times 1.25$ and 0.63 % at
  $2 \cdot 10^5 \times 0.5$ (the two against each other), and so with the species alone;
- the species drives the flow, and the heat is only carried: a mean Nusselt number of 11.6 at a
  Lewis number of 2 and a solutal Rayleigh number of 10⁷, against 11.7 of Béghein, Haghighat and
  Allard (1992, <https://doi.org/10.1016/0017-9310(92)90251-M>, table 5). By hand, at 3, 4 and 5:
  8.68, 6.79 and 5.53 against 8.8, 7.0 and 5.7. The paper gives no estimate of its error; ours
  changes by 0.2 % from 40 to 80 cells per side at a Lewis number of 5;
- salt in water beside a warm wall (`test_flow_thin_layer.py`): a Prandtl number of 7 and a Lewis
  number of 100, the two buoyancies equal, against the boundary layer of a vertical plate (Ostrach,
  NACA Report 1111, 1953, <https://ntrs.nasa.gov/citations/19930092147>, with the species added).
  With cells of 7 mm at the wall, where the layer of the species is 17 mm thick, the drag and the
  flow of heat are within 0.1 % and that of the species is 0.6 % too large; 7.0 % with 20 mm;
- opposite and equal buoyancies ($N = -1$): the fluid is at rest and both profiles are straight, for
  Lewis numbers of 1 and 5. Above some Rayleigh number that rest is unstable when the Lewis number
  is not 1; the threshold was not checked;
- marched from rest with `bdf2` at a Lewis number of 2, it ends at the stationary solution to
  $10^{-4}$ or better;
- a species that sites hold (`immobile_exchange`) carried by a solved flow: the same uptake as with
  the velocity written, in a developed flow; what enters is what the medium gains, to $10^{-9}$, in an
  entrance flow; and in the end every site is at its equilibrium.

**With implicitly coupled state variables** (`test_flow_species_group.py`), in both strategies:

- between two walls, a species that sites hold, a heat physics with a variable whose rate reads the
  temperature and the velocity, and a flow driven by the species, the sites and that variable. The
  sines across the gap are stepped by a matrix of five rows: velocity, concentration, sites,
  temperature and variable within $2.4 \cdot 10^{-4}$ of it on eight cells, with periodic ends too;
- a closed box where the flow turns, with sites that fill and a rate quadratic in its variable: the
  species and the heat that it holds stay within $10^{-12}$, also over 54 adaptive steps
  with 15 more rejected;
- in a stationary step, the fields without the sites, which hold their equilibrium.

**In a transient step** (`test_flow_coupled_transient.py`):

- a manufactured solution in the discrete spaces, whose error is that of time alone, with
  buoyancy, a viscosity linear in the temperature, inertia and advection both ways. $L^2$ rates
  between 16 and 32 steps:

| Scheme | Velocity | Pressure | Temperature |
| --- | --- | --- | --- |
| `backward_euler` | 0.99 | 1.00 | 1.02 |
| `bdf2` | 1.98 | 1.85 | 1.95 |

- one linear in time, which both schemes integrate exactly, with the viscosity
  $\propto e^{-0.8 (T - 2)}$: $L^2$ rates in space 2.92 (velocity), 2.00 (pressure) and 2.91
  (temperature, P2);
- convection between two tall walls, started by a temperature and a concentration that decay:
  $w = \sum_i B_i (e^{-\kappa_i \pi^2 t} - e^{-\nu \pi^2 t}) \sin(\pi x) / (\pi^2 (\nu - \kappa_i))$;
  20 `bdf2` steps give the velocity to 0.1 %, adaptive `backward_euler` steps with a tolerance of
  10⁻³ to 0.6 %;
- a box heated on one side reaches the stationary solution of the group to $10^{-6}$ (`bdf2`),
  and nothing moves, the pressure included, when a transient step starts from it;
- a flow that does not feel the temperature: equal to the flow on its own and, for the
  temperature, to the one with the velocity given as an expression, to $10^{-8}$, also with a
  thermal contact beside the flow;
- the monolithic group: the rates in time of the table, 2.8 iterations an instant; the fields of
  the segregated one to $10^{-6}$, from a fluid at rest, with `bdf2` and with adaptive steps;
- a conductor at rest heated by its current (an electric potential in the group): the
  recurrence of the scheme to $10^{-8}$; the same fluid with a heat capacity that rises with the
  temperature stores the heat given to it, with `bdf2`, to $10^{-8}$.

In three dimensions `test_flow_3d_open_reference.py` compares the monolithic group in a heated cube, and a flow past a
cylinder in a square duct, with NGSolve on coarse meshes; the finer ones are run by hand
([README](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/flow_3d_open_reference/README.md)).

**With periodic sides** (`test_flow_periodic.py`):

- Poiseuille flow driven by a `body_force`, in a plane channel (with and without inertia), between
  slip planes in 3D and in an axisymmetric pipe: velocity, flow and force on the walls to 10⁻⁸ or
  better, also as the initial state of `backward_euler` and `bdf2` steps, where it stays;
- Couette flow whose moving wall ends on the sides, and a moving strip of a frictionless floor that
  ends on one: the forces of the two walls cancel to 10⁻⁹ without inertia;
- a manufactured solution, periodic along x. $L^2$ rates between the two finest meshes:

| Element | Velocity | Its gradient | Pressure |
| --- | --- | --- | --- |
| P2-P1 | 3.00 | 2.02 | 3.28 |
| P3-P2 | 4.13 | 3.07 | 3.70 |

  The pressure is above its theoretical 2 and 3: these meshes do not reach its limit yet;
- a Taylor-Green vortex carried by a stream across both pairs of sides, in no contact with any
  wall: orders in time 0.90 (`backward_euler`) and 2.02 (`bdf2`), and adaptive steps;
- a square array of cylinders with a solid fraction of 0.1, against the two series of table 1 of
  [Yazdchi, Srivastava and Luding (2011)](https://www2.msm.ctw.utwente.nl/sluding/PAPERS/Yazdchi_IJMF_v23.pdf):
  the permeability over the area of the cell is 0.04026, with 0.04030 from Sangani and Acrivos and
  0.04029 from Drummond and Tahir. The error falls from 0.36 to 0.11 % when the cells are
  halved. With the cylinder in the corners of the cell, the same array, the result differs by
  10⁻⁴, and at a Reynolds number of 81 by 4·10⁻⁴;
- a sector of 60° between two cylinders, one of which turns: forces to 2·10⁻⁴, flow to 4·10⁻⁶;
- a plate across the cell, whose two sides the constraint joins in one part, and one along
  it, which leaves two parts, each with its own level: the pressure to 10⁻⁸;
- a later heat step that reads the velocity: as with the parabola given as an expression, to 10⁻⁹.

**A liquid that conducts a current** (`test_flow_electric.py`): a manufactured solution of the
currents, the flow and the heat, which read each other (a conductivity that depends on the
temperature and on the velocity, the Joule heat, the buoyancy, and the heat carried by the flow),
with both strategies: $L^2$ rates 2.99 (velocity), 2.05 (pressure), 3.01 (temperature, P2) and
3.04 (potential, P2). And an electromagnetic pump and brake, in which the force of the current moves
the liquid and the motion $\mathbf{u} \times \mathbf{B}$ opposes the current, with the potential and
the current density as two `pde` physics: the closed solution to $10^{-8}$, also where the motion
takes 90 % of the current. There use `monolithic`, or `segregated` with the `aitken`
acceleration: plain sweeps do not converge. No physics or coupling has that motion term ready yet.

## Not yet

The iterative solver in the segregated loop or with periodic sides, eigenvalue
studies and state variables: each is refused with a message.

## References

- G. de Vahl Davis, "Natural convection of air in a square cavity: a bench mark numerical
  solution", *Int. J. Numer. Meth. Fluids* 3, 249-264, 1983.
  <https://doi.org/10.1002/fld.1650030305>
- L. S. G. Kovasznay, "Laminar flow behind a two-dimensional grid", *Math. Proc. Camb.
  Phil. Soc.* 44, 58-62, 1948. <https://doi.org/10.1017/S0305004100023999>
- U. Ghia, K. N. Ghia, C. T. Shin, "High-Re solutions for incompressible flow using the
  Navier-Stokes equations and a multigrid method", *J. Comput. Phys.* 48, 387-411, 1982.
  <https://doi.org/10.1016/0021-9991(82)90058-4>
- J. G. Heywood, R. Rannacher, S. Turek, "Artificial boundaries and flux and pressure
  conditions for the incompressible Navier-Stokes equations", *Int. J. Numer. Meth.
  Fluids* 22, 325-352, 1996.
- R. K. Shah, A. L. London, *Laminar Flow Forced Convection in Ducts*, Academic Press, 1978
  (Nusselt number 48/11 of the pipe with a uniform wall flux).
