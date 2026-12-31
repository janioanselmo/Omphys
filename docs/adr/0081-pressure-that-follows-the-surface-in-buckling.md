# ADR 0081: Linear buckling with a pressure that follows the surface

- **Status:** Accepted (2026-12-30, by the author): *"sim, faz a flambagem com a pressão que acompanha a parede"*, and in a buckling step it is the [default](#the-default). [Amended](#note-31122026-the-same-default-in-prestressed-modes) on 2026-12-31: in prestressed modes too
- **Date:** 2026-12-30
- **Ticket:** `BUCKLING_FOLLOWER_PRESSURE`
- **Relates to:** ADR 0051 (buckling and prestressed modes), 0034 (hyperelastic materials), 0037 (mixed form), 0054 (comparison with NGSolve)

## Context

A linear `buckling` step, and an `eigenfrequency` step with `prestress: previous`, took a `pressure` as a load of
fixed direction. A fluid pushes at right angles to the wall, also when the wall turns. A long thin pipe pressed from
outside buckles under a fluid at 3 E′I/R³ (Lévy 1884) and under loads of fixed direction at 4 E′I/R³. The step gave the
second, a third too much, on the unsafe side; since #744 the validation and the run warn of it. A hyperelastic
solid (ADR 0034) always has a pressure that follows the surface.

## Decision

### What the user writes

One choice for the physics, next to `material_model` and `formulation`:

```yaml
physics:
  solid:
    type: solid_mechanics
    options: {pressure_direction: follows_surface}   # or fixed; automatic if left out
```

- `follows_surface`: the pressure turns with the surface, as that of a fluid. The words are those of the hyperelastic
  solid, whose pressure "follows the surface".
- `fixed`: the pressure keeps the direction it has on the undeformed body (a dead load). The warning appears only here, and
  says how to choose the other.
- `automatic`: the [default](#the-default) of each kind of step.

It changes `buckling` steps and prestressed modes of `linear_elastic`, in `solid_mechanics` and
`solid_mechanics_plane_stress`. In every other step of `linear_elastic` the two are the same, because small
strains do not turn the surface. A hyperelastic solid follows the surface whatever the option says, so `fixed` written
there is refused; `traction` is the load of fixed direction. The manifest of a hyperelastic model
leaves the default out, which would be false there (`PhysicsOption.only_with`).

### The equation

The work of the pressure on the moved surface is $p \, J \mathbf{F}^{-T} \mathbf{n} \cdot \mathbf{v}$. Its derivative at the
undeformed body is added to the geometric stiffness $\mathbf{K}_\sigma$ and grows with the load as it does:

$$
k_p(\mathbf{u}, \mathbf{v}) = \int_\Gamma p \left[ (\nabla \cdot \mathbf{u}) \, \mathbf{n} -
(\nabla \mathbf{u})^T \mathbf{n} \right] \cdot \mathbf{v} \, ds .
$$

- Plane strain, axisymmetric (with $u_r / r$) and 3D: the same formula. In the mixed form it acts on the displacement only.
- Plane stress: the change of the plate's thickness is left out. It is of the size of the strain, like the
  initial-displacement terms that linear buckling leaves out (ADR 0051).
- On each cell side the integrand is a polynomial, also on curved cells, and is integrated exactly.

### When it has an answer

A uniform pressure on a closed surface does the work $p$ times the volume it sweeps. It has a potential and $k_p$ is
symmetric. The same is true if the edges of the surface are held or on planes of symmetry. It is not true
in two cases:

- **A free edge**, as at the end of a column pushed by a pressure that turns with it. Such a body may start to swing with
  growing amplitude below any load at which it would rest bent (Beck 1952), and a buckling step does not see that.
- **A pressure that varies** along the surface. It is attached to the points of the body, so it does not see a
  new depth when they move.

Both are **refused**, with the reason and the two ways out: include the whole surface, or choose `fixed`. The test is on the
assembled matrix of $k_p$ alone, with the supports and the periodic constraints in it, at $10^{-10}$ of its size.
Next to $\mathbf{K}$, millions of times larger, the skew part could pass unseen. No list of
geometries is needed, and nothing is solved in silence with a method that is not right for it.

### The default

A model that does not give the option (`automatic`) gets:

| Step | Direction | What the validation and the run say |
| --- | --- | --- |
| `buckling` | `follows_surface` | a note: what it is, that versions up to 1.6.1 kept the direction, and how to go back |
| `eigenfrequency` with `prestress: previous` | `fixed`, as before | the warning of `fixed`, which says that it is the default there |

**Buckling (decision of the author, 2026-12-30).** What decides it is how each one is wrong:

| | `fixed` | `follows_surface` |
| --- | --- | --- |
| A wall under a fluid, the usual reason for a `pressure` | up to a third too much load, with a warning | right |
| A hyperelastic solid | the opposite of what it does | the same |
| Saved models | same factors | factors change, with a note |
| A column pushed with `pressure` at its free end | solved | refused, says to choose `fixed` or a `traction` |

The first gives a number that looks right and is unsafe; the second stops and says what to do. The third is the long pipe
(4 becomes 3 E′I/R³). A short one whose ends stay round differs by 0.5 %, because it buckles in more waves. The refusal
is kept with the default too: to take `fixed` by itself where the pressure has no potential would make the meaning of a model
depend on its geometry.

**Prestressed modes** (until the note of 31/12/2026, at the end) keep their direction: the decision is about buckling, and a frequency would change in saved models. The
cost is that, without the option, the first frequency is not zero at the load factor of the buckling step. A study that uses
both should give the option, and the warning says how. To change this too is one line, `follows_surface` in
`omphys_solid.domain.solid_mechanics`.

A model that states the option is not affected. The default is a choice of its own, and not `follows_surface` with an
exception, so that the manifest does not call `follows_surface` what a frequency was not solved with.

## Alternatives considered

- **A key on each `pressure` condition.** It would allow both kinds in one body. Conditions take quantities only, and the
  choice would be repeated on each; no case asks for it, since a `traction` already has a fixed direction.
- **A key on the step.** The kind of load is a fact of the problem, and it would be repeated in the buckling and in the
  prestressed step.
- **Two conditions, `pressure` and `fluid_pressure`.** The stress steps would then have two names for the same load.
- **Solve the non-symmetric problem.** Its real factors are not the limit where the body starts to swing first. The right
  method follows the frequencies as the load grows. Left for a case that needs it.
- **No default, refuse until one is chosen.** Safe, but it stops saved models that are right.

## Consequences

- The formulation offers an optional `load_stiffness`, next to `geometric_stiffness`; the core adds it, checks its
  symmetry and refuses with the module's words. Another physics can use it.
- A pressure from the depth of a liquid is refused with `follows_surface`. It has a potential if it is read at the moved point:
  one more term, $(\nabla p \cdot \mathbf{u}) \, \mathbf{n} \cdot \mathbf{v}$, not made here.

## Verification

`test_solid_following_pressure.py` and [`solid_open_reference`](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/solid_open_reference/README.md); serial and with 2 processes:

| Check | Result |
| --- | --- |
| $k_p$ against a central difference of the load of the hyperelastic form: plane strain, axisymmetric, 3D | 1·10⁻¹³ |
| Long pipe, 3 E′I/R³, wall of 1/25, 1/50 and 1/100 of the radius | −0.19, −0.048, −0.012 % |
| The same: plane stress, mixed form, mixed at Poisson's ratio 0.5 (1/50) | −0.05, −0.05, −0.06 % |
| The pipe of 1/25 against NGSolve (3.6851) | 8.0·10⁻⁴, 4.0·10⁻⁵, 1.9·10⁻⁶ with cells of 4, 2, 1 mm |
| Short pipe in 3D, ends kept round, against NGSolve (34.675) | 9.0, 0.65, 0.25 % with cells of 20, 10, 7 mm |
| Neo-Hookean pipe (its pressure always follows) at the critical load of the linear one: factor | 1.0029 |
| Slice of a pipe in 3D against plane strain | −0.10 % |
| Thin sphere, Zoelly's formula, wall of 1/50 and 1/100 | −0.65, −0.42 % |
| First frequency squared at the load factor, of that without load | −3·10⁻¹⁰ |

## Note (31/12/2026): the same default in prestressed modes

Decision of the author (31/12/2026, ticket `EIGEN_FOLLOWER_PRESSURE`): an `eigenfrequency` step with `prestress: previous`
takes `follows_surface` by default too. It replaces the second row of the table in [The default](#the-default), and
`automatic` is now the same in every step. The buckling factor and the frequency of one model agree without an option: the
first frequency is zero at the critical load.

- The validation and the run say it in a note, with what versions up to 1.6.1 did and how to go back (`fixed`). The warning
  of `fixed` is left for the models that choose it.
- The refusals are those of buckling, by the same test on the matrix of $k_p$. A model with a pressure that varies, or on a
  surface with a free edge, whose frequencies were solved up to 1.6.1, now stops and says to choose `fixed`.
- Nothing changes without a `pressure`, without `prestress: previous`, for a hyperelastic solid or where the option is given.

Verified on a thin ring that bends without stretching (`test_solid_following_pressure.py`). With the pressure $p$ from
outside, mode $n$ has

$$
\omega_n^2 = \frac{E' I}{\rho h R^4} \frac{n^2 (n^2 - 1)^2}{n^2 + 1} \left( 1 - \frac{p}{p_n} \right), \qquad
p_n = (n^2 - 1) \frac{E' I}{R^3} .
$$

This is the relation of [Kodio, Goriely and Vella](https://arxiv.org/abs/1905.11661) for a pressure normal to the ring. With
loads of fixed direction the same energy balance, without the work of the turning pressure, gives
$p_n = n^2 E' I / R^3$.

| $\omega^2$ of a wall of 1/100 of the radius, error at $p R^3 / E' I$ = −1, 0.5 and 2 | $n = 2$ | $n = 4$ |
| --- | --- | --- |
| Default: $p_n$ = 3 and 15 $E' I / R^3$ | −0.007, −0.012, −0.033 % | −0.05, −0.05, −0.06 % |
| `fixed`: $p_n$ = 4 and 16, on the outer radius and through the wall (1 + h/R) | −0.007, −0.012, −0.026 % | −0.05, −0.05, −0.06 % |

At the load found by the `buckling` step the first $\omega^2$ is −3·10⁻¹⁰ of the one without load. At 1 MPa on the pipe of
1/25, a neo-Hookean solid, whose pressure always follows, gives an $\omega^2$ 0.08 % from the default; `fixed` gives 8 % more. Four
models were run before and after the change: frequencies without `prestress`, with a traction and no pressure, with `fixed` and
hyperelastic. Their results are the same to the last digit.
