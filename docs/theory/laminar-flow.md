# Laminar incompressible flow

Module `omphys-flow`, physics type `laminar_flow` (ADR 0033): the stationary flow of an
incompressible Newtonian fluid, by the Navier-Stokes equations or, without inertia, the
Stokes equations. This page follows the code:

- declarative interface (fields, conditions, sources, properties, units):
  `modules/flow/src/omphys_flow/domain/laminar_flow.py`;
- weak form (FEniCSx): `modules/flow/src/omphys_flow/infrastructure/fenicsx/formulation.py`;
- solution of several fields together: `core/src/omphys/infrastructure/fenicsx/fields.py`.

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

The option `inertia: "false"` leaves out the left-hand side (Stokes flow), for a Reynolds
number $\mathrm{Re} = \rho U L / \mu$ well below 1. Write the choice between quotes.

The models are `2d` (plane; quantities per metre of depth), `3d` and `2d_axisymmetric`
without swirl, whose components are $u_r$ and $u_z$. There, $u_r = 0$ is imposed on the
axis without asking: every regular flow satisfies it.

**Limits.** The flow is laminar: no turbulence model exists, and a stationary solution of the equations may be
unstable in reality (a cylinder sheds vortices above $\mathrm{Re} \approx 47$). The
Galerkin method has no stabilisation of the convection, so a mesh too coarse for its
Reynolds number oscillates or does not converge.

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
  is imposed weakly by Nitsche's method, with the penalty $10 k^2 \mu / h$.
- **Shared corners.** Where two boundaries give different velocities the order is
  symmetry and slip, inlets, moving walls, walls at rest, and the last holds.
- **No condition** leaves the boundary free of stress, so the fluid may cross it. The run
  notes it; a solid wall always needs `wall`.

### Pressure level

When every boundary prescribes the normal velocity the pressure is known up to a
constant. The code detects this and returns the pressure with zero mean, with a note in
the run, or with the value of `pressure_point`. The prescribed velocities must balance:
a net flow above $10^{-3}$ of the flow through the boundaries is an error. Below that (what
interpolating a profile leaves), the net flow $Q$ is spread as the uniform source
$Q / |\Omega|$ in the continuity equation.

## Weak form and solution

The velocity is of degree $k = 2$ (or 3) and the pressure of degree $k - 1$, both
continuous (Taylor-Hood, inf-sup stable). Ask for it: `discretization: {degree: 2}`. Find
$(\mathbf{u}, p)$ such that, for every $(\mathbf{v}, q)$ with $\mathbf{v} = 0$ where the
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

## Outputs

Velocity and pressure have separate files (`<study>_step<n>_<label>` and the same name
with `_pressure`), probes and summaries. On each boundary the manifest gives

- `volumetric_flow`, $\int \mathbf{u} \cdot \mathbf{n} \, ds$, positive leaving (m³/s; m²/s in
  `2d`);
- `force_x`, `force_y`, ..., the force the fluid exerts on the boundary,
  $-\int \boldsymbol{\sigma} \mathbf{n} \, ds$ (N; N/m in `2d`), from the residual of the
  discrete equations: drag and lift.

```{admonition} Force on a wall that touches an inlet
:class: warning

The equations at a corner belong to both boundaries, and the residual there is split
equally between them. The force of a wall next to an `inlet_velocity` is therefore off by
about $h \, p / 4$ per shared corner, with $h$ the facet size, and that includes the
*level* of the pressure. The sum over the boundaries is exact. A body surrounded by fluid
shares nothing, and neither does a wall between two `outlet` boundaries.
```

## Verification

@@VERIF@@

## Not yet

Transient flow, coupling with heat or species transport, iterative solvers, periodic
conditions, eigenvalue studies and state variables: each is refused with a message.

## References

- L. S. G. Kovasznay, "Laminar flow behind a two-dimensional grid", *Math. Proc. Camb.
  Phil. Soc.* 44, 58-62, 1948. <https://doi.org/10.1017/S0305004100023999>
- U. Ghia, K. N. Ghia, C. T. Shin, "High-Re solutions for incompressible flow using the
  Navier-Stokes equations and a multigrid method", *J. Comput. Phys.* 48, 387-411, 1982.
  <https://doi.org/10.1016/0021-9991(82)90058-4>
- J. G. Heywood, R. Rannacher, S. Turek, "Artificial boundaries and flux and pressure
  conditions for the incompressible Navier-Stokes equations", *Int. J. Numer. Meth.
  Fluids* 22, 325-352, 1996.
