# Write your own equation

When no module solves your equation, write it as a `pde` physics (module
`omphys-pde`, ADR 0026): give the unknown a name and a unit, give the unit of
the equation, and fill in the coefficients of

$$
d_a \frac{\partial u}{\partial t} + \nabla\cdot(-c\nabla u - \alpha u + \gamma)
+ \beta\cdot\nabla u + a u = f .
$$

## 1. Choose the two units

`unit` is the unit of the field; `source_unit` the unit of every term of the
equation as you write it. Every coefficient's unit follows (see
[the reference](../reference/pde.md)). For the heat equation, `unit: K` and
`source_unit: W/m^3` make `diffusion` a conductivity (W/(m·K)) and `damping`
a volumetric heat capacity (J/(m³·K)). Use `1` for a dimensionless field or
equation.

## 2. Write the coefficients

```yaml
physics:
  heat_as_pde:
    type: pde
    equation:
      form: coefficient
      field: temperature
      unit: K
      source_unit: W/m^3
      coefficients:
        damping: 3.9e6 J/(m^3*K)          # rho c_p
        diffusion: 45 W/(m*K)             # k; [kxx, kyy] or [[kxx, kxy], [kyx, kyy]]
        source: 1 kW/m^3                  # Q
    boundary_conditions:
      - {type: dirichlet, boundaries: base, temperature: 80 degC}
      - {type: flux, boundaries: walls, flux: 2931.5 W/m^2, absorption: 10 W/(m^2*K)}
    initial: {temperature: 20 degC}
```

The `flux` condition is `−n·Γ = flux − absorption·u`: convection
`h (T_ext − T)` is `flux: h T_ext` and `absorption: h`. A boundary without a
condition is insulated (zero flux).

Coefficients may be expressions in `x, y, z, t`, in the field itself (then the
problem is nonlinear and solved by Newton's method) or in the fields of other
physics:

```yaml
        diffusion: {expression: "45[W/(m*K)]*(1 + 1e-3[1/K]*(temperature - 293.15[K]))"}
```

## 3. Different values in some regions

```yaml
      by_region:
        - regions: [insulation]
          coefficients: {diffusion: 0.04 W/(m*K), damping: 4e4 J/(m^3*K)}
```

The other coefficients keep the values of the equation.

## 4. Check, then run

```bash
uv run omphys validate model.yaml      # units, shapes and rules, with the line of each problem
uv run omphys run model.yaml
```

To check the equation itself (the units, the signs of the terms, the
discretization), see [Verify your own equation](verify-your-own-equation.md).

`manifest.json` holds the `flow` through each boundary (outward, in
`source_unit` × m³). Written this way, the heat equation above gives the same
temperatures as the `heat_transfer` physics to round-off (the module's tests
check it).

## 5. Small oscillations about a solution

An equation with `mass` (second order in time) that reads its own field may
oscillate about a stationary solution. Find the solution first, then the modes
about it with `prestress: previous`. With `damping` too, they are damped modes:

```yaml
physics:
  u:
    type: pde
    equation:
      form: coefficient
      field: u
      unit: 1
      source_unit: 1/m^2
      coefficients:
        mass: 1 s^2/m^2
        damping: 0.8 s/m^2
        diffusion: 1
        source: {expression: "2[1/m^2] - 1[1/m^2]*u - 1[1/m^2]*u^3"}
    initial: {u: 0.5}                     # where Newton's method starts
studies:
  main:
    steps:
      - {type: stationary}
      - {type: eigenfrequency, modes: 3, prestress: previous}
```

Here `u = 1` everywhere, and on a bar of 1 m the modes have
`λ = −0.4 ± i √((nπ)² + 3.84)`, in 1/s. `manifest.json` gives, for each,
`damped_frequency` and `damping_ratio`. A mode flagged `unstable` grows: the
equation does not stay at that solution. See the
[`pde` reference](../reference/pde.md) for what each value means.
