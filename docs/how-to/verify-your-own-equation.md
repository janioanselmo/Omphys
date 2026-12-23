# Verify your own equation

An equation written as a [`pde` physics](../reference/pde.md) has no test
suite of its own. `omphys verify` gives it the evidence the built-in modules
carry (CLAUDE.md rule 6, ADR 0026): it solves *your* equation, with *your*
coefficients and conditions, for a solution you choose, on meshes refined by
halves, and checks that the error falls at the rate the elements promise.

It catches what a plot rarely shows: a coefficient in the wrong unit, a term
with the wrong sign, a condition that does not say what you meant, a mesh too
coarse for the solution, or a coefficient too rough for the elements.

Needs the FEM engine (see [Run a model](run-a-model.md)).

## 1. Choose a manufactured solution

Pick a smooth function of the coordinates, in the field's unit, that is *not* a
polynomial of the element degree (the error would be zero) and that exercises
every term: it should vary in every direction and not vanish on the boundaries
where a flux is given. Sines, exponentials and their sums are good choices:

```yaml
verification:
  solution: "1[mol/m^3] + 0.5[mol/m^3]*sin(pi*y/1[m])*(x/1[m] + sin(2*x/1[m]))"
```

Omphys builds the source and boundary data that make it exact, from the
equation in its strong form:

- the interior residual `∇·Γ + β·∇u + a u − f` (with your coefficients evaluated
  at the solution, so nonlinear coefficients and `diff` are covered);
- on every boundary without a fixed value, the outward flux `−Γ·n`, plus
  `q u − g` where a `flux` condition is given;
- Dirichlet boundaries take the solution itself.

The mesh must have a `max_size`: it is halved at each level, and so are `min_size` and
the `size` of each [local refinement](../reference/model-file.md#local-refinement). The
place and width of the refined zones (`box`, `distance`, `transition`) do not change, so
the cells are halved everywhere and the rates are those of the element.

```yaml
mesh: {max_size: 0.125 m}

verification:
  solution: "1[mol/m^3] + 0.5[mol/m^3]*sin(pi*y/1[m])*(x/1[m] + sin(2*x/1[m]))"
  levels: 3            # 3 to 6 meshes; each has about 2^d times the cells of the last
  # physics: drug      # needed when the model has several physics
```

`omphys validate` checks the block (the solution's unit, that it varies only in
space, the physics and field it names) and `omphys run` ignores it, so the
block can stay in the model.

## 2. Run it

```bash
omphys verify examples/pde/manufactured/model.yaml
```

That example uses every coefficient of the coefficient form, one of them a
function of the gradient (`diff`); with P2 elements it prints (measured on
2026-12-09):

```text
ok  examples/pde/manufactured/model.yaml: eq.u, P2, 3 meshes
    max_size [m]   unknowns     L2 error     H1 error
           0.125        357   1.4408e-04   8.6363e-03
          0.0625       1285   1.9002e-05   2.2545e-03
         0.03125       4917   2.0162e-06   5.3143e-04
    L2 rate 3.26 (expected 3)
    H1 rate 2.13 (expected 2)
```

The rates are least-squares slopes against the mean cell size
`(unknowns)^(-1/d)`. The command passes (exit code 0) when the L2 rate reaches
`p + 1 − 0.25` and the H1 rate `p − 0.25`; a rate a little *above* the expected
one is normal on coarse meshes.

## 3. Term by term

```bash
omphys verify examples/pde/manufactured/model.yaml --per-term
```

repeats the study for `diffusion` alone and then for `diffusion` with each
other coefficient of the equation (`mass` and `damping` stay out: the
verification is stationary), after the study of the whole equation, then for
each `flux` condition alone, and prints one line per run below the table above
(measured on 2026-12-09):

```text
ok  term diffusion: L2 rate 3.26, H1 rate 2.13
ok  term conservative_convection: L2 rate 3.26, H1 rate 2.13
ok  term convection: L2 rate 3.26, H1 rate 2.13
ok  term absorption: L2 rate 3.26, H1 rate 2.13
ok  term conservative_source: L2 rate 3.26, H1 rate 2.13
ok  term source: L2 rate 3.26, H1 rate 2.13
ok  condition flux on fed (boundary_conditions[1]): L2 rate 3.26, H1 rate 2.13
```

In the term runs the boundaries of the `flux` conditions are held at the
manufactured solution instead (Dirichlet conditions stay), so a wrong boundary
term cannot fail them; each `condition` run then solves `diffusion` alone with
that one `flux` condition (the other flux boundaries held), so a wrong `g` or
`q` is named there.

A failing term or condition is named on its own line: with a convection term
of the wrong sign in the weak form, only `ERR term convection: L2 rate -0.00,
H1 rate 0.00` fails; with a flux `g` counted twice in the weak form, the whole
equation and only `ERR condition flux on fed (boundary_conditions[1])` fail
(P1: L2 rate −0.06; every term 2.13 to 2.14). A wrong sign or unit is found
without reading the weak form. It needs a `diffusion` (it keeps each run well
posed), and it is refused with `by_region`.

## 4. When it fails

- **Rates near 0** (the error does not fall): the equation solved is not the
  one written; `--per-term` says which term or condition. Check the units of each coefficient (`omphys validate` already
  did), the sign convention of `flux` (an *inward* flux, `−n·Γ = g − q u`) and
  that `conservative_convection` (α, in the flux) and `convection` (β, outside
  it) are not swapped.
- **Rates between 0 and the expected ones**: the meshes are too coarse for the
  solution (add a level or start finer), a coefficient is not smooth (an `if`,
  `abs` or a table makes it kink), or convection dominates (a cell Péclet note
  in `omphys run`).
- **A refusal**: `by_region` makes the coefficients jump between regions, where
  the strong form does not hold, so it is refused; verify each region's values
  in a model of its own. Coefficients that read the fields of other physics
  need those physics solved, so verify such an equation with the other fields
  written as expressions first.

## Limits

- The stationary equation is verified: `damping` and `mass` do not enter. The
  time scheme is verified once for all equations by the module's tests.
- One scalar field per physics, as the `pde` physics solves.
- Only physics whose formulation offers the manufactured residual can be
  verified this way; today that is `pde`. The built-in modules ship their own
  MMS tests.
