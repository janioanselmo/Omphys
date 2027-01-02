# Model file: materials, values and parameters

Properties of the materials, values that vary in space, in time or with a field (in a material,
a condition or a source), named constants and sweeps.
The other keys are in the [overview of the model file](model-file.md).

## Material library files

One file per material, at `<library folder>/<id>.yaml` (e.g.
`data/materials/metals/copper.yaml`). Every property must cite a reference and
give `valid_for` (RNF-04). See `data/materials/_template.yaml`; `omphys fluid` writes the
file of a real fluid ([how-to](../how-to/use-real-fluid-properties.md)). Folders searched:
those given with `--materials`, then `materials/` and `data/materials/` next to
the model file and in the current folder, and last the library that comes with Omphys
([its materials](materials.md)). The first file found wins: to change a shipped material, put
a file with the same id in `materials/`, beside the model. The run's `manifest.json` says under
`library_materials` which file each one came from, with its SHA-256.

## Tables in the temperature without a thermal physics

Many library materials have their properties tabulated in the temperature. With a physics that solves the
temperature, such as `heat_transfer`, the tables follow it. Without one, each property that a physics reads has its
value at **20 °C** (ADR 0094). To use another temperature, give the physics a `material_temperature`:

```yaml
materials:
  beam: {regions: beam, library: metals/carbon_steel_aisi_1020}
physics:
  solid:
    type: solid_mechanics
    material_temperature: 300 degC   # Young's modulus 192 GPa, and not the 212 GPa of 20 degC
```

- `omphys validate` and `omphys run` say each value in a note, and `manifest.json` lists them under `held_properties`.
- It is one value with its unit, not an expression. In a model that calculates the temperature it is refused.
- Physics that read tables in the same region need the same temperature.
- Up to 10 K out of a table, the value at its end is used, and the note says so. Farther, the model is refused, and the
  message gives the range of the table. The thermal conductivity of the steel above, for example, starts at 100 °C.
- A value read more than 10 K out of its `valid_for` gives a warning.
- It does not hold for tables in other fields, nor for an `expression` that reads `temperature`: those need a physics
  that solves the field.

## Material properties as expressions

A material property may be given as an `expression` (ADR 0045) instead of a
`value` or a `table`, region by region as any property (through the material of
each region):

```yaml
parameters: {sigma0: 1e-7 S/m, c: 2e-18 S*m, d: 5 nm, Vep: 0.258 V}
# N: the pore density (1/m^2), a state variable (ADR 0042) declared under state_variables
materials:
  membrane:
    regions: membrane
    properties:
      electrical_conductivity:
        expression: "sigma0 + N*c*exp(-(norm(grad(electric_potential))*d/Vep)^2)"
```

- The expression may read the coordinates, `t`, the parameters (by name), the
  global variables (ADR 0043), the state variables (ADR 0042), the fields of
  every physics and the gradients of the solved fields (`grad`, `dot`, `inner`,
  `norm`), the physics' own field included. Its result must have the dimension
  the physics expects of the property (`omphys validate` checks it, like the
  dimension of every other expression); its values are not checked against the
  property's bounds.
- **Where it goes.** A property that reads the physics' own field or its
  gradient makes the problem nonlinear: the formulation puts the term in
  Newton's residual and UFL derives the exact Jacobian (as for a table in the
  field, ADR 0024), with the line search and the pseudo-transient fallback. One
  that reads `t`, a state variable (its explicit predictor over the step) or a
  global variable goes to the residual too, because the backend assembles the
  bilinear form once; a term linear in the field converges in one Newton
  iteration. One that reads only the coordinates, parameters or another
  physics' field stays in the bilinear form.
- **Where it is evaluated.** In the regions of its material only: `1 / temperature` is allowed
  where the temperature is solved, even if other regions of the physics do not have it.
- `norm(v)` has the subgradient 0 where `v = 0`, so Newton can start from a
  uniform field; near `v = 0` its derivative is large, and a model that needs a
  smooth one writes `sqrt(dot(v, v) + e^2)`.
- **Which properties.** `electrical_conductivity` (`electric_currents`),
  `relative_permittivity` (`electrostatics`, ADR 0049),
  `thermal_conductivity` (`heat_transfer`) and `diffusivity` (species) take any
  expression. Every other property of every physics takes an expression of the
  coordinates and parameters only (it may then vary in space in any form);
  one that reads a field, a variable or `t` is refused with a message, until
  its formulation places it in the residual. Not with the enthalpy form of a
  tabulated `density`/`heat_capacity` (ADR 0024), nor as the reference
  conductivity of streamline stabilisation when it reads the temperature, `t`
  or a variable.

### A law by name: `model`

A module may publish laws for a property (ADR 0068). The property names the law and gives its
values, and it becomes an expression as above before anything is checked:

```yaml
electrical_conductivity:
  model: electroporation_sigmoid     # from omphys-bio
  initial: 0.1 S/m                   # intact tissue
  permeabilized: 0.4 S/m             # all of it electroporated
  center: 600 V/cm                   # field at half of the rise
  width: 30 V/cm                     # of the transition
  field: peak_field                  # default: norm(grad(electric_potential))
```

(The numbers only show the form; they are of no tissue.) Both laws of `omphys-bio` give
`electrical_conductivity` as `initial + (permeabilized - initial)*s`:

| `model` | `s` | Its own values |
| --- | --- | --- |
| `electroporation_sigmoid` | `1/(1 + exp(-(field - center)/width))` | `center`, `width` |
| `electroporation_linear` | 0 below `reversible`, 1 above `irreversible`, linear between | `reversible`, `irreversible` |

- `field` is an expression; for tissue that stays permeabilized, give the name of a state
  variable with `maximum` ([state variables](model-couplings.md#state-variables-odes-per-point)).
- `temperature_coefficient` and `reference_temperature`, given together, multiply the
  conductivity by `1 + temperature_coefficient*(temperature - reference_temperature)`;
  `temperature` (default: the field of that name) may be another expression.
- The literature often writes the sigmoid as `1/(1 + D*exp(-(E - A)/B))`: the same curve with
  `center = A + B*ln(D)` and `width = B`.
- A guide with a whole model: [Model the electroporation of a tissue](../how-to/model-electroporation.md).
- `manifest.json` records the law, the values given and the expression under
  `property_models`. A material library file takes no `model` yet.

## Anisotropic material properties

Where the physics allows it, a property may be a symmetric tensor (ADR 0048,
RF-08): `thermal_conductivity` (`heat_transfer`, `bioheat`),
`electrical_conductivity` (`electric_currents`, `joule_heating`),
`relative_permittivity` (`electric_currents` electroquasistatic, `electrostatics`)
and `diffusivity` (species). Any other property refuses a tensor, naming the
material, the property and the physics. Two forms, beside `value`, `table` and
`expression`:

```yaml
materials:
  crystal:                       # full tensor, in the model's axes (constants)
    regions: sample
    properties:
      thermal_conductivity:
        tensor:
          - ["12 W/(m*K)", "3 W/(m*K)", "0 W/(m*K)"]
          - ["3 W/(m*K)", "8 W/(m*K)", "0 W/(m*K)"]
          - ["0 W/(m*K)", "0 W/(m*K)", "5 W/(m*K)"]

  ply_45:                        # principal values along local axes, then placed
    regions: ply_2
    orientation: {angle: 45 deg} # 2D: axis 1 from x (or r) towards y (or z)
    properties:
      thermal_conductivity: {principal: ["5 W/(m*K)", "0.5 W/(m*K)"]}

  muscle:                        # 3D, axes that vary in space
    regions: muscle
    orientation:
      axes: {e1: ["cos(atan2(y, x))", "sin(atan2(y, x))", 0], e2: [0, 0, 1]}
    properties:
      electrical_conductivity:
        principal:
          - {table: {temperature: ["300 K", "320 K"], value: ["0.50 S/m", "0.55 S/m"]}}
          - "0.08 S/m"
          - "0.08 S/m"
```

- **`tensor`**: a square matrix of quantities, 2 x 2 in plane 2D, 3 x 3 in 3D;
  symmetric within `1e-12 max|K|` (else refused naming the entry); its
  eigenvalues meet the scalar bounds (positive definite where the scalar must be
  `> 0`, semi-definite where it may be 0). Constants only.
- **`principal`**: 2 (2D) or 3 (3D) values along the local axes 1, 2(, 3), each a
  quantity or `{value | table | expression}`, checked as a scalar would be; a
  value that reads the own field goes to Newton's residual, as for a scalar.
- **`orientation`**, on the material entry (all its `principal` properties) or
  on one property (which then overrides the entry's): `{angle: ...}` in 2D and
  axisymmetric models; `{axes: {e1: [...], e2: [...]}}` (recommended; normalised,
  `e3 = e1 x e2`; constant axes must be orthogonal within 1e-8 rad) or
  `{angles: [alpha, beta, gamma]}` (intrinsic rotations about z, then the new y,
  then the new x: Z-Y'-X'') in 3D. Angles in any pint unit, always given (`45 deg`; a number
  alone is refused). Components and angles may be expressions, in rad, of the coordinates and
  parameters only (no field, variable or `t`); varying axes are normalised by the
  solver and keeping them orthogonal is the model's responsibility (a run note
  says so). Without `orientation` the local axes are the model's axes.
- **1D** models refuse a tensor. **Axisymmetric** models take a 2 x 2 tensor in
  (r, z), or 3 x 3 in (r, z, theta) with `K_r_theta = K_z_theta = 0` (helical
  anisotropy is refused; `K_theta_theta` does not enter the solution), or 2 or 3
  principal values with an `angle` from r towards z.
- A **library** file may give `principal` values (in the material's own axes),
  never `tensor` nor `orientation`: the model places the material, so two plies
  of one library material are two `materials:` entries with different
  `orientation`.
- **Physics.** The weak forms use `K grad(u)`; a prescribed normal flux is
  `-n . K grad(u)` and an insulated face is `n . K grad(u) = 0`, which with
  off-diagonal terms is not `du/dn = 0`. Derived fields use the tensor
  (`current_density = -sigma grad V`, `electric_displacement`, the energy
  density `E . D / 2`); Joule heating is `E . sigma E`; SUPG uses the value along
  the velocity, `u . K u / |u|^2`. Consistent boundary flows are unchanged; a
  fixed face along which the field varies carries the cross flow, so where two
  fixed faces meet, the split of the corner's reaction between them shows (see
  "Shared edges and corners" in [Run a model](../how-to/run-a-model.md)).
- The run manifest lists, under `anisotropic_materials`, each tensor property by
  material entry with its regions, as given (matrix, or principal values and
  orientation) and, for constant principal values, the global matrix in SI
  (`matrix_si`).

A worked example: [Model an anisotropic material](../how-to/model-an-anisotropic-material.md);
theory: [Anisotropic material properties](../theory/anisotropy.md).

## Values that vary: expressions and tables

A parameter of a boundary condition or source, and an initial value, is written
in one of three forms (ADR 0015):

```yaml
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      # 1. A constant, as everywhere else.
      - {type: convection, boundaries: back, heat_transfer_coefficient: 10 W/(m^2*K),
         external_temperature: 20 degC}

      # 2. An expression in time: a ramp from 20 °C at 5 K/min, held at 80 °C.
      - type: temperature
        boundaries: hot_face
        temperature: {expression: "min(20[degC] + 5[K/min]*t, 80[degC])"}

      # 2. An expression in space: a Gaussian spot of 2 MW/m^2 on the top face.
      - type: heat_flux
        boundaries: top
        heat_flux: {expression: "2[MW/m^2] * exp(-((x - 5[cm])^2 + (y - 5[cm])^2) / (1[cm])^2)"}

      # 2. An expression in the solved field: h(T) for natural convection.
      - type: convection
        boundaries: side
        heat_transfer_coefficient:
          expression: "1.32[W/(m^1.75*K^1.25)] * (abs(temperature - 20[degC]) / 0.1[m])^0.25"
        external_temperature: 20 degC

    sources:
      # 3. A table: measured power, linearly interpolated in time.
      - type: heat_source
        regions: coil
        power_density:
          table: {time: [0 s, 30 s, 60 s, 10 min], value: [0 W/m^3, 1 MW/m^3, 1 MW/m^3, 0 W/m^3]}
          interpolation: linear        # linear | previous (piecewise constant)
          extrapolation: constant      # constant | error

    initial:
      temperature: {expression: "20[degC] + 10[K/m]*z"}   # stratified start
```

A plain string is always a constant: `"20 degC + 5 K"` is an error, not an
expression. Write `{expression: "..."}` to mean an expression.

`omphys validate` checks every expression and table, and `omphys run` solves
them wherever the physics accepts them: in natural conditions and sources, in
fixed (Dirichlet) values and in initial values.

**How they are solved.** A value in space or time keeps the problem linear: in
a transient step the matrix is factorised once and the right-hand side is
evaluated at each step, at the times the scheme needs (both ends of the step
for Crank-Nicolson). A value that depends on the solved field (h(T), q(T),
ε(T)) makes the problem nonlinear, and Newton's method solves it; so does, for
heat, a convection coefficient that depends on time, because h multiplies the
temperature. A fixed value (heat: `temperature`) that varies is interpolated
into the finite element space of the field: once if it varies only in space, and
again at every new time level if it varies in time (so a θ step uses the value
at its end, and each Crank-Nicolson start-up half-step at its own end). One that reads the
field of another physics (species: `concentration`) is interpolated before each solve. An
initial value in space is interpolated once, at the start of the step. In a
stationary step `t` is the end of the previous step of the study, or 0 s, for
fixed values too. Long tables, in time too, take longer to compile, the first time only: about
12 s for 500 points and 1 min for 2000.
`extrapolation: error` works only for tables in time, whose range `omphys
validate` checks; a table in a coordinate or a field must hold its end values
(`constant`), or `omphys validate` refuses it.

**When the field leaves a material table.** Outside its first and last points
a material table in the solved field holds its end values. After each step,
`omphys run` compares the range of the field over the regions of each
material (its nodal values; in a transient step the initial value and every
accepted time step) with the tables the physics used, and with their
`valid_for` range in that field, constant properties included. A field that
goes outside gives a warning, printed by `omphys run` and listed in
`manifest.json` under `warnings`; the run still succeeds:

```json
{"study": "main", "step": 1, "physics": "heat", "material": "model/m",
 "property": "heat_capacity", "regions": ["wall"], "field": "temperature",
 "unit": "K", "kind": "extrapolated", "range_of_table": [250.0, 400.0],
 "range_of_field": [300.0, 500.0]}
```

`kind` is `extrapolated` (with `range_of_table`, the first and last points) or
`outside_valid_for` (with `valid_for`, its bounds: the same number twice for a value given at one
temperature, as many in the material library are); values are in SI units. A value given at one temperature
warns only when the field goes more than 10 K from it. The 10 K are a choice of use, so that a part a few
degrees away does not warn in every run; they do not say how much the property changes in 10 K, which depends on the
material. A range with two different bounds, a table and a value given at one pressure have no such slack. A
table that a coupling reads, such as the rate constants of `reactions` or the
coefficient of `thermal_expansion`, gives the same entry with `coupling`, its label, in place of `material`; so does a constant or an expression
of `thermal_expansion` used outside its `valid_for`. A material property used by a physics that does not
solve the field (a conductivity or a Young's modulus, a table or a constant with `valid_for`, where another
physics solves the temperature) gives it with `physics`, the one that uses the property, and `field`, the
other's field, once per property: `extrapolated` if both ranges are left. A constant in a model that
solves no temperature gives no warning, because the temperature is not known, unless the physics gives its
[`material_temperature`](#tables-in-the-temperature-without-a-thermal-physics).

**When a property falls below its least value.** A constant or a table that is negative where the
equations need a positive value, such as a conductivity, is an error of `omphys validate`. What an
expression gives is known only with the solution. So `omphys run` evaluates it in the solved fields, at
the nodes of each cell and after each time step, and warns if it is below the least value of the
property (ADR 0090). With a conductivity `1[W/(m*K)]*(temperature - 200[K])/100[K]`, for example, there
may be two solutions, one of them below 200 K, and the initial temperature chooses between them.
The run still succeeds, and the entry in `warnings` has the `kind` `below_minimum`:

```json
{"study": "main", "step": 1, "physics": "heat", "material": "model/m",
 "property": "thermal_conductivity", "regions": ["wall"], "unit": "W/(m*K)",
 "kind": "below_minimum", "least_allowed": 0.0, "lowest": -1.18322,
 "at_m": {"x": 0.0}}
```

`lowest` is the lowest value and `at_m` is where it is. A transient step also gives `time_s`, when that was, and
`since_s`, the first instant below. A diffusion coefficient given by a source has `source` in place
of `material`. A principal value is named by its number, `thermal_conductivity[2]`. Ahead of a steep front
a field may be slightly below zero at some nodes, and the property with it: that gives no warning. To be rid of
a warning, give an expression that holds over every value of the field, such as
`max(..., 0.01[W/(m*K)])`, or start from values near the solution you want.

### The expression language

**Numbers and units.** A number is dimensionless (`2`, `1.5e-3`, `.5`). A number
followed by a unit in square brackets is one value: `5[K/min]`, `20[degC]`,
`1[cm]`, `2[MW/m^2]`. The text in brackets is any unit a constant accepts. So
`t/30[s]` is `t / (30 s)`. A unit cannot follow anything else: write `1[m]*x`,
not `x[m]`.

**Variables.**

| Name | Meaning | Unit |
| --- | --- | --- |
| `x`, `y`, `z` | coordinates of the model's `space` (`1d`: `x`; `2d`: `x`, `y`; `3d`: `x`, `y`, `z`) | m |
| `r`, `z` | coordinates of a `2d_axisymmetric` model (mesh x and y) | m |
| `t` | time; in a stationary step, the end of the previous step of the study, or 0 s | s |
| field names | the fields the physics solves, by their full name (`temperature`) | SI unit of the field |
| `pi` | the constant π | dimensionless |

A coordinate the space does not have (`z` in a `2d` model) and a field of another
physics are errors.

**Operators**, from the loosest to the tightest binding:

| Operators | Notes |
| --- | --- |
| `or` | conditions only |
| `and` | conditions only |
| `not` | conditions only |
| `<`, `<=`, `>`, `>=` | compare two values of the same dimension; cannot be chained (`a < b < c`): join with `and` |
| `+`, `-` | same dimension on both sides |
| `*`, `/` | dimensions multiply and divide |
| unary `-` | `-2^2` is `-(2^2)` |
| `^` | power, right-associative: `2^3^2` is `2^(3^2)`; `2*x^2` is `2*(x^2)` |

There is no `**` (use `^`), no equality test, no implicit product (`2x` is an
error) and no attribute access.

**Functions.** Only these exist; there are no user-defined functions.

| Function | Arguments and result |
| --- | --- |
| `if(condition, a, b)` | `a` where the condition holds, `b` elsewhere; `a` and `b` of the same dimension |
| `min(a, b, ...)`, `max(a, b, ...)` | two or more values of the same dimension |
| `abs(a)` | same dimension as `a` |
| `sqrt(a)` | halves the exponents of the dimension: `sqrt(1[m^2])` is in m |
| `exp`, `log`, `sin`, `cos`, `tan`, `tanh` | dimensionless argument and result (`log` is the natural logarithm) |
| `atan2(y, x)` | two values of the same dimension; dimensionless result (radians) |
| `diff(u, x)` | partial derivative of the solved field `u` along a coordinate of the space, in [u]/m; only in the coefficients of a [`pde` physics](pde.md), of its own field or of another physics' field (ADR 0026), and in `output.region_integrals` and `output.boundary_integrals` |
| `grad(a)`, `dot(a, b)`, `inner(a, b)` | the gradient (a vector, dimension of `a` per metre) and the products of two vectors (`inner` also of two scalars); where `diff` is allowed and in the [weak form of a `pde` physics](pde.md#the-weak-form) (ADR 0026, ADR 0041); the whole expression must be a scalar |
| `norm(a)` | the Euclidean norm of a vector, `norm(grad(V))` = \|∇V\|, or the absolute value of a scalar; dimension of `a` (ADR 0041). Its derivative is infinite where the vector vanishes: a coefficient solved by Newton's method should use `sqrt(inner(grad(u), grad(u)) + e^2)` |
| `test(u)` | the test function of `u` (dimension of `u`); only in the weak form of a `pde` physics, which must be linear in it (ADR 0026) |

**Unit rules.** Every expression is checked before anything is solved:

- `+`, `-`, comparisons, `min`, `max`, `atan2` and the two values of `if` need
  the same dimension;
- `exp`, `log` and the trigonometric functions take dimensionless arguments,
  so a time constant is written inside: `exp(-t/30[s])`;
- in `a^b`, `b` is dimensionless; if `a` has a dimension, `b` must be a constant
  number, which multiplies its exponents (`(1[m^2])^0.5` is in m, `x^(t/1[s])` is
  an error);
- the result must have the dimension of the parameter (a temperature in K, a
  heat flux in W/m², and so on).

**Temperatures.** As for constants, a lone `[degC]` or `[degF]` is an absolute
temperature: `20[degC]` is 293.15 K. Inside a compound unit (`5[degC/min]`) the
degree is a difference, and `[delta_degC]` writes a difference explicitly. So
`20[degC] + 5[K/min]*t` and `temperature - 20[degC]` read as intended, but
`temperature + 5[degC]` adds 278.15 K. `omphys validate` warns when a lone
`[degC]` or `[degF]` is added to another absolute temperature or subtracted from
a temperature difference, and suggests `5[K]` or `5[delta_degC]`; the model is
still valid.

**Limits.** At most 500 000 characters, 50 nested parentheses, calls or prefix
operators, and a tree 200 operations deep. Line breaks and tabs count as spaces,
so long expressions may use YAML block scalars. A chain of more than 32 operands
of one level (`a + b - c + ...`, `a*b/c*...`, `p or q or ...`), such as a train
of pulses written as a sum of one term per pulse, is read as a balanced tree with
the same value, so its depth grows only as the logarithm of its length (ADR 0041).

### Tables

A table gives the value at points of one variable, like a material table:

```yaml
heat_flux:
  table: {time: [0 s, 1 min, 5 min], value: [0 W/m^2, 500 W/m^2, 500 W/m^2]}
  interpolation: previous    # linear (default) | previous: the value of the last point reached
  extrapolation: error       # constant (default): hold the end values | error
```

- The variable is `time`, a coordinate (`x`, `y`, `z` or `r`) or a solved field
  (`temperature`), and its points must have its dimension, in strictly increasing
  order; at least two points, as many values as points.
- The values must have the parameter's dimension and are checked against its
  bounds (an emissivity table above 1 is an error). Expressions are not
  bound-checked.
- A table in `time` with `extrapolation: error` must cover every time at which
  its physics is solved: the span of each transient step, and the time of each
  stationary step (the end of the previous step, or 0 s).

The model file has the points themselves, not the name of a file. The window takes them from two columns of a
spreadsheet or of a CSV file ([how](../how-to/use-the-gui.md#a-table-of-values)).

### What each parameter accepts

A physics states, per parameter, what its value may depend on; anything else is
reported. A parameter that accepts nothing takes constants only. For heat transfer:

| Parameter | space | time | field |
| --- | --- | --- | --- |
| `temperature` (Dirichlet) | yes | yes | no |
| `heat_flux`, `power_density` | yes | yes | yes |
| `power` (`total_power`) | no | yes | no |
| `heat_transfer_coefficient`, `external_temperature` | yes | yes | yes |
| `emissivity`, `ambient_temperature` (`radiation`) | yes | yes | yes |
| `emissivity`, `ambient_temperature` (`surface_to_surface`) | no | no | no |
| `initial.temperature` | yes | no | no |

`enclosure` (`surface_to_surface`) is a name, not a value.

A value that depends on time in a physics that no transient step solves is
reported too.

For solid mechanics (`solid_mechanics`, `solid_mechanics_plane_stress`), the
components of `prescribed_displacement`, `traction` and the sources, and
`pressure`, may vary in space; nothing in time or in the field. So may the initial
`displacement` and `velocity` (whole or by component) of a dynamic step. Vector values are given by component, named after the
model's coordinates (`traction_x`, `displacement_r`, ...); see the
[theory page](../theory/solid-mechanics.md). A `traction` or a `pressure` may
share a boundary with a `prescribed_displacement` (a loaded roller): the load acts
on the free components, and its part along the fixed ones goes to the reaction.

For laminar flow (`laminar_flow`), the velocities, the pressures and the sources may
vary in space and time, and the sources (`body_force`, `gravity`) also in the fields of other
physics, such as the `temperature` (buoyancy); the coordinates and the pressure of
`pressure_point` are constants. The material `dynamic_viscosity` may be a table or an expression
in space and in the fields of other physics; the `density` may vary in space only. Neither may
read the flow's own fields. Other physics read its velocity by component (`velocity_x`, or
`velocity_r` and `velocity_z` in axisymmetric models). See the
[theory page](../theory/laminar-flow.md) and
[how to couple a flow with the temperature](../how-to/couple-a-flow-with-the-temperature.md).

For species transport (`species_transport`), the boundary values, the
coefficients of a `partition` (not in the species' own concentration), the
rate constants and the production may vary in space and time; the velocity and a fixed
`concentration` also in the fields of other physics, not in the species' own concentration; a
`molar_flux` in both (recombination at a surface, `-K*concentration^2`); the diffusivity of the
`diffusion` source may vary in space and in solved fields (the `concentration`, which
makes the problem nonlinear, or a field of another physics such as `temperature`), not
in time. The material `diffusivity` is a constant, a table in one of those fields or an expression (ADR 0045).
The `temperature` of Arrhenius' law (sources `power_law_reaction` and
`michaelis_menten`) may vary in space, time and solved fields, such as the
`temperature` of a heat transfer physics; the reaction `order`,
`reference_concentration`, `michaelis_constant`, `activation_energy` and
`reference_temperature` are constants. The `capacity`, `capture_constant` and
`release_constant` of an `immobile_exchange` may vary in space, time and solved fields; its
`initial_concentration` in space
([Hold a species in traps or sorption sites](../how-to/hold-a-species-in-traps-or-sorption-sites.md)).
See the
[theory page](../theory/species-transport.md).

### Errors

Problems inside an expression give the file, line and field, then the column,
with the expression and a caret under the problem:

```text
model.yaml:24: physics.heat.boundary_conditions[1].temperature: column 10: cannot add K and K/s
    20[degC] + 5[K/min]
             ^
```

## Parameters and sweeps

Named constants of the model and the values a sweep gives them (RF-22, ADR 0031);
how-to: [Run a parameter sweep](../how-to/run-a-parameter-sweep.md).

```yaml
parameters:
  k: 14.9 W/(m*K)              # a value with its unit, or a bare number
  L: 10 cm
  h: $(L/10)                   # from earlier parameters
  n: 21                        # dimensionless; whole numbers stay whole (counts)

sweep:
  parameters:                  # each declared above, values of the same dimension
    k: [14.9 W/(m*K), 50 W/(m*K), $(4*k)]        # a list ($ refers to the declared values)
    L: {start: 5 cm, stop: 20 cm, num: 4}        # num values, both ends
    T0: {start: 100 degC, stop: 200 degC, step: 50 K}   # by a step (a difference)
    h_air: {start: 1 W/(m^2*K), stop: 1000 W/(m^2*K), num: 4, scale: log}
  combine: product             # product (default) | zip (the i-th values together)
  results: ["probe.*"]         # patterns of the results tabulated; all when omitted
```

**References.** A value written `$name` is the parameter's value, `$(expression)`
a constant expression of parameters (the [expression language](#the-expression-language)
without `x`, `y`, `z`, `r`, `t` or fields), each as the **whole** value. They work
anywhere in the file except inside `parameters` (only earlier parameters) and `sweep`
(the declared values): `geometry.source` included. They are replaced by
`"<SI value> <SI unit>"`, or a number when dimensionless. Inside an expression
(`{expression: ...}`, `verification.solution`) parameters are bare names:
`"T0 + 5[K/min]*t"`; an error in such an expression shows it with the values
substituted.

A frequency is in Hz: an angular one (rad/s, rpm) is refused there, also as a `$(...)`;
write `$(w/(2*pi))`.

An angle keeps its unit in a calculation: with `a: 30 deg`, `$(2*a)` is an angle, `$(sin(a))` is 0.5 and
`$(a/(1[deg]))` is the number 30. Never convert it (`a*pi/180` is refused), and give a unit to what is
added to it: `$(a + 30[deg])`.

**Names.** `[A-Za-z_][A-Za-z0-9_]*`, at most 64 characters; not `x`, `y`, `z`, `r`,
`t`, `time`, `pi`, a function (`exp`, `if`, `diff`, ...), `and`, `or`, `not`, nor
the name of a field the model solves.

**Overrides.** `omphys validate|run --set 'L=12 cm'` (repeatable; `parameters=` in
the API) gives a parameter another value of the same dimension; parameters built
from it are computed again. `manifest.json` records every parameter used under
`parameters` (`value` in SI, `unit`) and `model.source_sha256`, the SHA-256 of the
model without its `sweep` block.

**Sweeps.** At most 10 000 points. `omphys sweep` validates every point, then solves
each in `<output>/point_<i>/` and writes `sweep.csv` and `sweep.json`; points already
solved for the same model, values and content of the files the model names (geometry,
library materials, data of the couplings) are skipped (`--restart` solves them again);
`--jobs N` runs N points at once, each a serial process. Result names:
`probe.<probe>.<physics>.<field>` (`.x`... for vectors; `.min`, `.max` for lines),
`boundary.<physics>.<quantity>.<boundary>`, `region.<physics>.<quantity>.<region>`,
`total.<physics>.<quantity>` (a region quantity without a region), `field.<physics>.<field>.min|max`,
`mode.<physics>.<n>.frequency|decay_rate|oscillation_frequency|load_factor|effective_mass_<d>|<name>` (`<name>` is what the physics reports of a mode, `<d>` is `x`, `y`
or `z`), `mesh.cells|vertices`. `@<study>.<step>` ends the names of the modes when more than one step gives modes, of the region quantities likewise, of the probes and
boundary quantities when more than one step gives any of them, and of a field when
more than one step solves it.
