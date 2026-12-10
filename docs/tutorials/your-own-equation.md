# Your own equation: a boundary layer (user-written PDE)

When no module solves your equation, you can write it in the model file with
the `pde` physics of the module `omphys-pde`, and still get boundary flows,
probes, coupling and a convergence check. In this tutorial you write a
convection–diffusion–reaction equation, solve it, compare it with its closed
form, and then let `omphys verify` check that the equation solved is the one
you wrote.

The models are `examples/pde/boundary_layer/model.yaml` (with a `README.md`
holding the closed form) and `examples/pde/manufactured/model.yaml`. The
theory is in [A PDE written in the model file](../theory/pde.md); every key of the
physics is in the [PDE reference](../reference/pde.md).

## What you need

- Omphys with the `omphys-pde` module and the FEM engine
  ([Getting started](getting-started.md)); `omphys modules` lists `pde`.
- Optionally [ParaView](https://www.paraview.org/) to look at the field.

Run every command from the repository root.

## What you will build

A quantity $u$ (a concentration, in mol/m³) carried along a strip 1 m long and
10 cm high by a velocity of 1 m/s, diffusing and decaying:

$$
-\nabla\cdot(c \nabla u) + \boldsymbol{\beta}\cdot\nabla u + a u = 0,
\qquad c = 0.01\ \text{m}^2/\text{s},\quad
\boldsymbol{\beta} = (1, 0)\ \text{m/s},\quad a = 1\ \text{1/s},
$$

with $u = 1$ mol/m³ at the inlet ($x = 0$) and $u = 0$ at the outlet
($x = 1$ m). The walls have no condition, which means zero flux, so $u$ varies
only along x. Convection dominates (Péclet number $\beta L / c = 100$): $u$
decays slowly with the reaction, then drops to zero in a layer about
$c / \beta$ = 1 cm thick at the outlet.

## 1. Read the model

```yaml
physics:
  u:
    type: pde
    equation:
      form: coefficient
      field: u
      unit: mol/m^3
      source_unit: mol/(m^3*s)
      coefficients:
        diffusion: 0.01 m^2/s       # c
        convection: [1 m/s, 0 m/s]  # beta
        absorption: 1 1/s           # a
    boundary_conditions:
      - {type: dirichlet, boundaries: inlet, u: 1 mol/m^3}
      - {type: dirichlet, boundaries: outlet, u: 0 mol/m^3}
```

- `form: coefficient` is the general second-order equation
  $d_a \partial_t u + \nabla\cdot(-c\nabla u - \alpha u + \gamma) +
  \beta\cdot\nabla u + a u = f$; you fill in the coefficients you need and the
  others are zero.
- `field` names the unknown (it is also the key of its `dirichlet` values and
  the name of the field in the results); `unit` is its unit.
- `source_unit` is the unit of every term of the equation as written. From the
  two units Omphys derives the unit of each coefficient and `omphys validate`
  checks them: `diffusion` must be in m²/s here, `absorption` in 1/s.
- `convection` is a vector, one component per coordinate.

The rest of the model (a `rectangle` with `inlet` and `outlet` sides, a
2.5 mm mesh, a stationary study, a point and a line of probes) is as in the
other tutorials. The mesh puts four elements across the 1 cm layer: the cell
Péclet number $\beta h / (2c)$ is 0.125, below 1, so plain Galerkin needs no
stabilisation.

## 2. Check and run it

```bash
omphys validate examples/pde/boundary_layer/model.yaml
```

```text
ok  examples/pde/boundary_layer/model.yaml: model boundary_layer with 1 region(s), 1 physics, 1 study(ies)
```

Try a wrong unit, `diffusion: 0.01 m/s`: the validation names the line and the
unit expected. Undo it, then run:

```bash
omphys run examples/pde/boundary_layer/model.yaml
```

The run prints the range of `u`, the `flow` through each named boundary (the
outward flow of the flux $\boldsymbol{\Gamma} = -c\nabla u$, here in
mol/(m·s), per metre of depth on a plane model) and the probe values; all go
to `manifest.json`, which also records the equation as solved, under
`physics.u.equation` (every coefficient with its symbol, SI unit and the form
its term went to).

## 3. Compare with the closed form

In 1D the equation $-c u'' + \beta u' + a u = 0$ has the roots
$\lambda_{1,2} = (\beta \pm \sqrt{\beta^2 + 4 a c}) / (2c)$: 100.990 1/m (the
layer) and −0.990195 1/m (the decay). The example's `README.md` gives the
solution and records this run (P1, 36 844 triangles, 09/12/2026):

| Quantity | Computed | Exact | Where |
| --- | --- | --- | --- |
| `u` at x = 0.5 m | 0.60951 | 0.60951 | probe `middle` |
| `u` at x = 0.97 m | 0.36484 | 0.36475 | probe `centre` |
| `u` at x = 0.99 m | 0.23946 | 0.23988 | probe `centre` |
| `u` at x = 0.995 m | 0.14800 | 0.14913 | probe `centre` |
| `flow`, inlet | −9.9023e-4 mol/(m·s) | −9.9020e-4 mol/(m·s) | manifest |
| `flow`, outlet | 3.78862e-2 mol/(m·s) | 3.78861e-2 mol/(m·s) | manifest |

Outside the layer the field agrees to five digits. Inside it the pointwise
error is below 1 %: four linear elements across an exponential. The boundary
flows, computed from the residual like reaction forces, agree to about
10⁻⁵.

To see the layer, open `results/boundary_layer/steady_u.xdmf` in ParaView
(*Xdmf3 Reader S*), colour by `u`, and use *Plot Over Line* along y = 5 cm;
zoom on the last centimetre.

**Try it:** set `mesh.max_size` to 25 mm. The cell Péclet number becomes 1.25
and the run adds a note that it is above 1: Galerkin then wiggles near the
layer. Refine the mesh where the layer is, or use the `species_transport`
physics, which has SUPG stabilisation, when the equation is a transport one.

## 4. Verify the equation

A plot that looks right does not prove the equation is the one you meant. The
model `examples/pde/manufactured/model.yaml` uses every coefficient of the
coefficient form, one of them depending on the gradient of the field through
`diff(u, x)`, and ends with

```yaml
verification:
  solution: "1[mol/m^3] + 0.5[mol/m^3]*sin(pi*y/1[m])*(x/1[m] + sin(2*x/1[m]))"
```

`omphys verify` builds the source and boundary data that make this function
the exact solution of *your* equation, solves it on three meshes, halving
`mesh.max_size` each time, and measures how fast the error falls:

```bash
omphys verify examples/pde/manufactured/model.yaml
```

```text
ok  examples/pde/manufactured/model.yaml: eq.u, P2, 3 meshes
    max_size [m]   unknowns     L2 error     H1 error
           0.125        357   1.4408e-04   8.6363e-03
          0.0625       1285   1.9002e-05   2.2545e-03
         0.03125       4917   2.0162e-06   5.3143e-04
    L2 rate 3.26 (expected 3)
    H1 rate 2.13 (expected 2)
```

(measured on 09/12/2026). With quadratic elements the error must fall as
$h^3$ in L2 and $h^2$ in H1; rates near those prove the discretization of the
whole equation. With `--per-term`, each coefficient is also checked on its
own, so a term with a wrong sign or unit is named. `omphys run` ignores the
`verification` block, so it can stay in the model. The details, and what to do
when a rate fails, are in [Verify your own equation](../how-to/verify-your-own-equation.md).

## Try next

- Write the heat equation as a `pde` (`unit: K`, `source_unit: W/m^3`) and
  compare it with `heat_transfer`: [Write your own equation](../how-to/write-your-own-equation.md).
- Make a coefficient depend on the field (`absorption: {expression: "1[1/s]*(1 + u/1[mol/m^3])"}`):
  the problem becomes nonlinear and is solved by Newton's method.
- Couple it: a coefficient may read the field of another physics, such as
  `temperature`, and Omphys then solves the two in the right order or as a
  coupled group.
