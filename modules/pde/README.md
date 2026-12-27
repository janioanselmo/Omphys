# omphys-pde

Physics module: a scalar PDE written in the model file (ADR 0026), for problems
that have no dedicated module yet. Physics type `pde`, coefficient form
(the usual symbols in brackets):

    d_a ∂u/∂t + ∇·(−c∇u − αu + γ) + β·∇u + a u = f

or general form, with the flux Γ, the source F and a stored quantity S(u)
written as expressions of x, t, u and ∇u:

    d_a ∂u/∂t + ∂S(u)/∂t + ∇·Γ = F

The model gives the field's name and unit (`unit`) and the unit of the
equation (`source_unit`); the unit of every coefficient follows and is checked.
Conditions: `dirichlet` and `flux` (`−n·Γ = g − q u`). Stationary, first-order
transient, quasi-static and eigenvalue steps (`mass`, e_a ∂²u/∂t², in eigenfrequency steps, with `damping` for damped modes); coefficients may be constants, expressions or
tables, per region (`by_region`), and may depend on the field and its
derivatives `diff(u, x)` (Newton), and on the fields of other physics and their
derivatives: a system is several `pde` physics reading each other's fields,
solved segregated or monolithic (ADR 0018). The weak form (`form: weak`) writes
the integrand itself, in the usual weak-form sign convention (the contributions sum to zero), with `test(u)`, `grad`, `dot` and
`inner`, checked for units and for linearity in the test function; boundary
terms are `weak_contribution` conditions. `omphys verify` checks a model's own
equation with a manufactured solution; `omphys run` notes a cell Péclet number
above 1.

- Reference: <https://janioanselmo.github.io/Omphys/reference/pde.html>
- Theory and verification: <https://janioanselmo.github.io/Omphys/theory/pde.html>
- How-to: <https://janioanselmo.github.io/Omphys/how-to/write-your-own-equation.html>
  and <https://janioanselmo.github.io/Omphys/how-to/verify-your-own-equation.html>

Later: second-order time (`mass`, e_a) has its own ADR.
