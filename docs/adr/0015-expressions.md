# ADR 0015: Values that vary in space and time are unit-checked expressions and tables, parsed in the domain and translated to UFL

- **Status:** Accepted (Jânio, 2026-12-08), with the answers to the open questions below
- **Date:** 2026-12-08

## Context

Every parameter of a boundary condition, source or initial value is today one
constant `Quantity` (ADR 0005). Real models need more: a wall temperature that
ramps up and holds (T(t)), a heat flux that varies along a face (q(x, y)), a
convection coefficient that depends on the surface temperature (h(T)), a
measured time series given as a table, a heater switched on and off
(piecewise). The backend is ready on its side: `FenicsxContext.time` is a
dolfinx constant that formulations may use (ADR 0013, note on transient
studies), the θ scheme evaluates `L` at tₙ and tₙ₊₁ by replacing that constant
with `ufl.replace`, and material tables in a solved field already become UFL
(`interpolate_table`, `material_expression`). What is missing is how a model
file *writes* such data. The forces are:

- **Safety.** A model file is data and may come from someone else. Nothing in
  it may run arbitrary Python: no `eval`, `exec` or anything built on them.
- **Units (ADR 0005, RNF-03).** Every value has a checkable unit. An
  expression must have a dimension that can be inferred and compared with the
  parameter's `ParameterSpec`, as a constant is today. `°C` must behave as it
  does elsewhere (ADR 0010: a lone `degC` is absolute, inside a compound unit
  it is a difference).
- **Early, located errors (RNF-11).** `omphys validate`, which runs without
  the FEM engine, must find wrong dimensions, unknown variables and functions,
  and dependences a parameter cannot take, and report them with file, line and
  field, as the existing `ProblemPath` and `Location` do, plus the column
  inside the expression.
- **Layers (rule 1, ADR 0006).** The domain stays pure Python, without UFL;
  the translation to UFL lives in the infrastructure; Pydantic stays in the
  application layer.
- **Time schemes.** Time-dependent data must go through
  `FenicsxContext.time`, so that the θ scheme (and the Rannacher half-steps of
  Crank-Nicolson) evaluates them at the right instants without knowing what
  they are. Dirichlet data are constant in time today
  (`infrastructure/fenicsx/transient.py`) and need a way to be updated each step.
- **MPI (RF-24).** The same file must give the same result on any number of
  processes; no evaluation may depend on the rank, and errors must reach every
  process (ADR 0014, point 7).
- **Nonlinearity.** A value that depends on the solved field (h(T), ε(T))
  makes the problem nonlinear; it must reach the formulation's `nonlinear`
  terms, as k(T) does (ADR 0013, note on tabulated properties).
- **Compatibility (RNF-10).** Existing model files and module formulations
  must keep working unchanged.

### How comparable tools do it

Only what is well known about each tool, for orientation:

- **Commercial multiphysics suites** let users type expressions almost everywhere, with units in
  square brackets (`20[degC]`, `5[K/min]*t`), the variables `x`, `y`, `z`,
  `t` and the dependent variables (so `h(T)` is just an expression in `T`).
  Named functions (interpolation, analytic, piecewise, step, ramp) are defined
  in the model tree and called from expressions. It reports inconsistent units
  rather than refusing the model.
- **Legacy FEniCS** had `Expression("...", degree=..., t=...)`, a C++ string
  compiled at run time. dolfinx dropped it: users write UFL directly
  (`ufl.SpatialCoordinate`, a `fem.Constant` for time) or interpolate a
  Python callable into a `Function`. Both are code, not data.
- **Elmer** solver input files accept, for a keyword, a table in a variable
  (`Variable Time` followed by pairs, interpolated piecewise linearly), a MATC
  expression (Elmer's own small interpreted language), or a user procedure
  compiled from Fortran and loaded from a shared library.
- **OpenFOAM's `Function1`** describes a scalar of one variable (usually time)
  by type: `constant`, `table` (with interpolation and out-of-bounds
  behaviour), tables read from a file, `polynomial`, `sine`, `square` and
  more, and `coded`, which compiles user C++ at run time. Variation in space
  goes through other mechanisms (mapped or coded boundary conditions).

None of them checks dimensions strictly before solving. The common pattern
is: tables for measured data, a small expression language for formulas, and
an escape hatch to compiled user code.

## Options

### A. A small expression language, parsed into an AST in the domain, with unit inference

Strings such as `"20[degC] + 5[K/min]*t"` are parsed by a hand-written parser
(no `eval`, no Python `ast`) into immutable AST nodes in the domain. Each unit
literal is read once by `Quantity` (pint's own tokenizer, no Python `eval`) and
becomes an SI number with a dimension; the checker infers the dimension of
every node and the set of variables it depends on. The infrastructure walks
the AST and builds UFL. Tables (time series, measured data) are a second,
structured form of the same value, not strings.

- **Pros:** safe by construction (only nodes the grammar knows exist); full
  dimensional analysis in `omphys validate`, with column-precise errors;
  the domain stays pure Python; the AST maps one-to-one onto UFL
  (`conditional`, `exp`, `SpatialCoordinate`, `context.time`), so the θ scheme,
  Newton's Jacobian and MPI need nothing new; the syntax familiar from commercial multiphysics suites.
- **Cons:** a grammar to design, document and keep stable (a parser of a few
  hundred lines and its tests); users learn a small new syntax; each function
  added later must be supported in both the checker and the UFL translator.
  ADR 0004 rejected "a custom DSL" for the model format as a whole; this is a
  far smaller thing, the size of a unit string, inside YAML values.

### B. Tables and a fixed catalogue of named functions only (`Function1` style)

Values are structured YAML: `{table: ...}`, `{ramp: {from:, to:, start:,
duration:}}`, `{step: ...}`, `{linear: {gradient:, origin:}}`, and so on.

- **Pros:** no parser at all; every field is a plain `Quantity` checked as
  today; trivially safe; good JSON Schema autocompletion.
- **Cons:** every new shape needs a new schema entry, domain class and UFL
  translation; spatial variation beyond linear or tabulated (a Gaussian laser
  spot, q(x, y) from a formula, an MMS source) is out of reach; combinations
  (a ramp times a spatial profile) need composition rules that end up being an
  expression language written in YAML, which is harder to read.

### C. SymPy expressions

Parse with SymPy, check units with `sympy.physics.units`, convert to UFL by
walking the SymPy tree.

- **Pros:** a full computer-algebra system (simplification, symbolic
  derivatives) and an existing parser.
- **Cons:** SymPy's `sympify`/`parse_expr` are built on `eval` and its
  documentation warns against using them on untrusted input, which breaks the
  first force unless we write our own parser anyway; SymPy's units are a
  second unit system beside pint (ADR 0010), with different names and no
  `degC` handling; a heavy dependency in the domain for features we do not
  need (UFL already differentiates for the Jacobian).

### D. Python callables published by entry point or named in the model

The model names a function (`flux: {python: "mypkg.profiles:laser"}`), loaded
from an installed package (an `omphys.functions` entry-point group, like ADR
0012) or a file next to the model; it receives UFL coordinates, time and
fields and returns a UFL expression.

- **Pros:** unlimited power; no grammar; fits users who already write Python.
- **Cons:** a file pointing at a `.py` file next to it runs code from the
  model's author, which is exactly what the safety force forbids; units and
  dependences cannot be checked by `omphys validate` (the function must be
  imported and called, and its result is UFL, which needs the FEM stack);
  results depend on code outside the model file, which hurts reproducibility
  (RNF-02). Worth keeping as an *explicit, installed-package* escape hatch,
  not as the main route.

## Decision

**Option A, with tables as a first-class second form, and option D left for
later as an opt-in escape hatch limited to installed packages.**

### 1. What a parameter value may be

Every place that takes a parameter value (boundary conditions, sources,
`initial`) accepts one of three forms:

```yaml
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      # 1. A constant, as today.
      - {type: convection, boundaries: back, heat_transfer_coefficient: 10 W/(m^2*K),
         external_temperature: 20 degC}

      # 2. An expression: a ramp from 20 °C at 5 K/min, held at 80 °C (piecewise).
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

Tables reuse the shape of material tables (`table: {<variable>: [...],
value: [...]}`, `extrapolation`), so one rule serves both; the variable may
be `time`, a coordinate or a solved field. Reading a table from a CSV file
(`table: {file: power.csv, columns: {time: s, value: W/m^3}}`) comes in a
later phase.

### 2. The expression language

- **Literals:** numbers (`2`, `1.5e-3`) are dimensionless; a number followed
  by a unit in brackets (`5[K/min]`, `20[degC]`, `1[cm]`) is one atom, so
  `t/30[s]` is `t / (30 s)`. The text in brackets is any unit `Quantity`
  accepts.
- **Variables:** `x`, `y`, `z` in m (those of the model's `space`; on
  `2d_axisymmetric` models `r` and `z` instead, mesh x and y); `t` in s; the
  fields the physics solves, by their `FieldVariable` name (`temperature`), in
  their SI unit. `pi` is a constant.
- **Operators:** `+ - * /`, unary `-`, and `^` for powers, with the usual
  precedence (`^` binds tighter than unary minus and is right-associative).
  Comparisons (`< <= > >=`) and `and`, `or`, `not` only inside conditions.
- **Functions:** `if(condition, a, b)`, `min`, `max`, `abs`, `sqrt`, `exp`,
  `log`, `sin`, `cos`, `tan`, `tanh`, `atan2`. No user-defined functions, no
  attribute access, no names outside this list. Limits on length (e.g. 2000
  characters) and nesting depth keep parsing cheap.
- **Unit rules,** checked in the domain:
  - `+`, `-`, `min`, `max`, comparisons and the two branches of `if` need
    operands of the same dimension; `*` and `/` combine dimensions;
  - `exp`, `log`, trigonometric functions and their arguments are
    dimensionless (so `exp(-t/tau)` must be written `exp(-t/30[s])`);
  - `a^b`: if `a` has a dimension, `b` must be a constant number (the
    dimension's exponents are multiplied by it, so `(1[m^2])^0.5` is m);
  - `sqrt(a)` halves the exponents;
  - the result must have the dimension of the parameter's `ParameterSpec`.
- **Temperatures,** as in ADR 0010: a lone `[degC]` or `[degF]` literal is an
  absolute temperature (`20[degC]` is 293.15 K); inside a compound unit
  (`5[degC/min]`) the degree is a difference; `[delta_degC]` writes a
  difference explicitly. So `20[degC] + 5[K/min]*t` and `temperature -
  20[degC]` read as intended, while `temperature + 5[degC]` adds 278.15 K;
  the reference page will warn about it, and the checker may flag an absolute
  `degC` literal added to a temperature (see the answers at the end).

### 3. What a parameter accepts

`ParameterSpec` gains `varies_in`, the dependences a parameter may take:
a subset of `{space, time, field}`, **empty by default**, so every existing
parameter of every module stays constant-only until its module opts in. For
heat the proposal is:

| Parameter | space | time | field |
| --- | --- | --- | --- |
| `temperature` (Dirichlet) | yes | yes | no |
| `heat_flux`, `power_density` | yes | yes | yes |
| `heat_transfer_coefficient`, `external_temperature` | yes | yes | yes |
| `emissivity`, `ambient_temperature` | yes | yes | yes |
| `initial.temperature` | yes | no | no |

Bounds (`minimum`, `maximum`) are checked exactly for constants and for table
values; for expressions they cannot be proved statically, so the run checks
them on the degrees of freedom at each output instant (open question below).

### 4. Where each part lives

- **Domain** (pure Python, no UFL):
  - `omphys.domain.shared` gains a `Dimension` value object (exponents of the
    seven SI base dimensions) and `Quantity.dimension`, so no pint object
    leaves the shared kernel (ADR 0010 holds).
  - A new context, `omphys.domain.expressions`, holds the frozen AST nodes
    (`Literal` with SI value and `Dimension`, `Variable`, `Unary`, `Binary`,
    `Call`, `Conditional`, `Table`), the parser, the dimension checker and the
    dependence analysis (`Expression.depends_on` → space, time, fields). Parse
    and check errors carry the column inside the text.
  - `Parameters` holds `Quantity | Expression` (a table is an `Expression`
    node). `Parameters.get(name)` keeps returning a `Quantity` and raises a
    clear error if the value varies, so formulations that do not opt in are
    safe; a new `Parameters.value(name)` returns either.
  - `SimulationModel` validation adds: dependence allowed by `varies_in`;
    coordinates exist in the model's `space`; fields are solved by this
    physics (fields of *other* physics wait for the coupling ADR); a table in
    `time` with `extrapolation: error` covers every transient span that uses
    it; a time-dependent value in a physics solved only by stationary steps
    is reported. Each problem carries its `ProblemPath`.
- **Application:** the Pydantic schema accepts `QuantityText |
  ExpressionDoc | TableDoc` for parameter and initial values (JSON Schema
  `anyOf`, so editors still complete); conversion calls the domain parser and
  maps its column onto the existing `Location`, giving errors such as

  ```text
  model.yaml:24: physics.heat.boundary_conditions[1].temperature: column 10:
  cannot add K and K/s
      20[degC] + 5[K/min]
               ^
  ```

  The schema stays `schema_version: 1`: the change only adds accepted forms.
- **Infrastructure:**
  - `FenicsxContext.value(value, fields={})` turns a `Quantity` into a
    `fem.Constant` (as `constant` does today) and an `Expression` into UFL:
    coordinates → `ufl.SpatialCoordinate` (in m, as the mesh is), `t` →
    `context.time`, fields → the UFL objects in `fields`, `if` →
    `ufl.conditional`, `min`/`max` → `ufl.min_value`/`ufl.max_value`, tables
    → the existing `interpolate_table` (generalised to `previous`
    interpolation). Because time enters only through `context.time`, the θ
    scheme's `ufl.replace` evaluates loads, Robin data and nonlinear terms at
    tₙ and tₙ₊₁ with no change, including the Rannacher half-steps.
  - `FenicsxContext.dirichlet(space, boundaries, value)` returns a
    `DirichletBC` on a `Function` filled by interpolating a
    `dolfinx.fem.Expression` of the value; the context keeps a list of such
    functions and an `update()` method, which the backend calls after setting
    `context.time` (at the start of a stationary solve, before each time step
    at tₙ₊₁, and before Newton). Constant Dirichlet data keep today's cheaper
    path. Initial values are interpolated the same way, once.
  - A formulation asks `depends_on` whether a value depends on the field and
    puts such terms in `nonlinear`, as heat does for k(T). Heat then supports
    h(T) and ε(T) with Newton, and gives Newton's starting value from the
    constants as today.
  - MPI: the AST is data parsed identically on every rank; UFL forms are
    compiled the same everywhere; interpolation is local to each rank's
    degrees of freedom, followed by `scatter_forward`. Table files, when they
    come, are read under `on_root` and broadcast, with errors raised on every
    rank (ADR 0014, point 7).

### 5. Out of scope

- Running user code from a model file in any form; option D, if ever
  adopted, needs its own ADR and only loads installed packages.
- Dependence on fields of *another* physics (`temperature` in an electrical
  conductivity): coupling, phase 2, with the pending ADR on composing forms.
- Derivatives, integrals and other operators of fields in expressions
  (`grad(temperature)`, averages, probes, controllers that read the solution),
  events and ODEs attached to boundaries.
- Vector and tensor expressions (until solid mechanics needs them), complex
  numbers, random values.
- Expressions in geometry, mesh sizes, study spans or solver settings.
- Material properties written as expressions (RF-08 analytic k(T)): the same
  language fits, but it is a separate step with its own reference rules
  (RNF-04).
- Model-level named parameters (`parameters: {T0: 20 degC}` usable in
  expressions), which prepare parametric sweeps (RF-22): a natural follow-up,
  listed as an open question.

## Alternatives considered

- **B (tables and named functions only):** safe and simple, but cannot write
  spatial formulas or combine shapes; tables are kept inside the decision.
- **C (SymPy):** its parser rests on `eval`, and its units would compete with
  pint.
- **D (Python callables):** unsafe when a model can point at code, and not
  checkable by `omphys validate`; kept as a possible later escape hatch for
  installed packages only.
- **Parse with Python's `ast` module and an allow-list of nodes:** avoids
  writing a parser and is safe if the allow-list is strict, but `^` is
  exclusive-or with the wrong precedence (`2*x^2` reads as `(2*x)^2`), unit
  brackets are read as subscripts and error positions follow Python's syntax,
  which may change between versions. A hand-written grammar of this size is
  easier to keep stable and to explain.
- **A marker inside plain strings (`"= 20[degC] + ..."`) instead of
  `{expression: ...}`:** shorter, but ambiguous with values whose unit text
  contains such characters and invisible to JSON Schema; could be added later
  as a short form.

## Consequences

- Model files can write ramps, profiles, h(T) and measured series with the
  same unit discipline as constants, checked by `omphys validate` before any
  FEM run.
- The core gains a grammar to keep stable: it becomes part of the model-file
  contract, documented in `docs/reference/model-file.md`; removing or changing
  a function is a breaking change (RNF-10).
- Module authors opt in per parameter (`varies_in`) and call
  `context.value(...)`/`context.dirichlet(...)` instead of
  `context.constant(...)`/`fem.dirichletbc`; `FenicsxContext` grows, as ADR
  0013 allows, without breaking existing formulations.
- Time-dependent Dirichlet data need the backend to call `context.update()`
  at each time it solves for; the transient and nonlinear steppers gain that
  hook.
- Long tables in a variable become long chains of `ufl.conditional`, which
  FFCx compiles slowly; tables of time only may later be evaluated in Python
  into a pair of constants (tₙ, tₙ₊₁) instead (phase 3).
- Verification (rule 6): MMS tests can take their manufactured data from
  model files; new tests cover time-dependent Dirichlet data (rates of
  backward Euler and Crank-Nicolson preserved), field-dependent h(T) against
  an analytical 1D solution, and the parser and checker in pure unit tests.

## Implementation plan

1. **Language and validation.** `Dimension` in the shared kernel; the
   `expressions` context (AST, parser, checker, dependences) with unit tests;
   `varies_in` on `ParameterSpec`; schema forms and located errors in
   `omphys validate`; heat declares its `varies_in`; reference docs.
2. **Natural conditions and sources.** `FenicsxContext.value` and the UFL
   translator; heat uses it for flux, convection, radiation and sources;
   field-dependent values go to `nonlinear`. MMS in space and time written
   from model data; h(T) against an analytical solution; serial and
   `mpirun -n 2`.
3. **Dirichlet and initial values.** `FenicsxContext.dirichlet`, `update()`
   called by the stationary, θ and Newton steppers; interpolated initial
   values. MMS with time-dependent boundary data (Euler 1, Crank-Nicolson 2).
4. **Follow-ups.** CSV tables, run-time bound checks, Python evaluation of
   time-only tables and subexpressions, model-level parameters (if decided).

## Answers to the questions left open

Jânio accepted the recommendations on 2026-12-08; the questions the proposal
left open were settled with these defaults, which later ADRs may revisit:

1. **Unit syntax:** square brackets after a number, as proposed (`5[K/min]`).
2. **Form:** explicit `{expression: "..."}` only. A plain string stays a
   constant quantity (`"300 K"`), so a typo never turns into an expression.
3. **Field variables:** full names only (`temperature`). Short symbols can
   be added later without breaking files.
4. **`[degC]`:** ADR 0010's rule holds (a lone `[degC]` is absolute). The
   checker **warns** when an absolute temperature literal is added to or
   subtracted from another temperature, suggesting `[K]` or `[delta_degC]`.
5. **Bounds:** `omphys validate` checks constants and table values against
   the parameter's limits; expressions are not bound-checked for now
   (run-time checks on the degrees of freedom are a follow-up, phase 4).
6. **`t` in a stationary step:** the end time of the previous step of the
   same study, 0 s when there is none (today's behaviour for the first step).
7. **Model-level `parameters:`:** not part of this decision; they belong to
   the parametric-sweep work (RF-22).
8. **Option D:** kept as a possible future opt-in, not implemented now.

## Notes

- 2026-12-08 (phase 2, natural conditions and sources): implemented as decided,
  with these details. The translator is
  `omphys.infrastructure.fenicsx.expressions` (`to_ufl`, `UflScope`, and
  `interpolate_table`, which gained the `previous` interpolation and still
  serves material tables); `FenicsxContext.value(value, fields)` returns a
  dolfinx constant for a `Quantity`, as `constant` does, so constant models
  build the same forms as before. The backend sets `context.time` to the end of
  the previous step of the study before building the forms of a stationary step
  (answer 6), and to the start of the span for a transient one.
  - **h(t) is nonlinear for the backend.** The θ stepper assembles the bilinear
    form `a` once per step size and uses it at both time levels, so `a` must not
    depend on time. Heat therefore puts a convection term whose coefficient
    depends on time into `nonlinear` (with h(T), q(T), Q(T), ε and T_amb), where
    the θ scheme evaluates it at both ends of the step; being linear in T, it
    converges in one Newton iteration. The backend refuses an `a` that uses
    `context.time`, naming this rule. Heat fluxes, external temperatures and
    sources in space and time stay in `L` (linear path, one factorisation), and
    an h that varies only in space stays in `a`.
  - **`extrapolation: error`** is honoured only for tables in time, which the
    validation checks against the solved times; the translator refuses it for
    tables in a coordinate or a field, which cannot be checked before solving.
  - **Newton's start** (heat): a temperature given as an expression in space or
    time counts with its mean over its boundaries at the current time; one that
    depends on the temperature is ignored; 293.15 K when nothing is known.
  - Fixed temperatures and initial values that vary are still refused by the
    backend, with a message naming the parameter (phase 3).
- 2026-12-08 (phase 3, Dirichlet and initial values): implemented as decided.
  `FenicsxContext.dirichlet(space, boundaries, value)` gives a plain dolfinx
  condition for a constant (as before, no extra work) and, for an expression or
  a table, a condition on a function filled by interpolating a compiled
  `dolfinx.fem.Expression`; only values that depend on time are kept for
  `update()`, so a value in space only is interpolated once. A value that
  depends on a solved field is refused (heat's `varies_in` already forbids it).
  `FenicsxContext.interpolate(function, value)` fills initial values.
  - **Where `update()` is called.** The θ steppers (linear and Newton) take an
    `update` hook, which `integrate` passes when some condition depends on time;
    it runs right after the stepper sets `context.time` to the new level and
    before the right-hand side is assembled, so a θ step imposes the value at
    t_{n+1}, and each backward Euler half-step of the Crank-Nicolson start-up
    the value at its own end. Stationary steps need no call: the backend sets
    `context.time` (end of the previous step, answer 6) before the formulation
    builds its conditions, which interpolates them at that time.
  - **Newton** starts from the new Dirichlet values: the steppers and the
    stationary Newton solve set them on the unknown (`DirichletBC.set`)
    before solving.
  - The backend no longer refuses any varying value; a module that declares
    `varies_in` must handle it (`Parameters.get` still raises on a varying
    value for code that has not opted in). It still refuses a bilinear form
    that uses `context.time`.
  - Initial values are interpolated at the start of the step (they may vary
    in space only, so the time does not matter). The boundary heat flow is
    unchanged.
- 2026-12-09 (ADR 0026, item 2): `diff(<field>, <coordinate>)`, the partial
  derivative of a solved field, joins the grammar as a `Derivative` node, with
  dimension [field]/m and a `FIELD` dependence. It is allowed only where the
  scope lists the field in `Scope.derivatives` (today the coefficients of a
  `pde` physics, of its own field); everywhere else it is refused with the
  column. Translated to `ufl.grad(u)[i]`.
- 2026-12-11 (ADR 0026, item 7): the coefficients of a `pde` physics (not its
  `storage`) list every field of the model in `Scope.derivatives`, so they may
  read `diff` of other physics' fields too; other parameters still refuse it.
- 2026-12-11 (ADR 0026, item 8): the weak form. `test(<field>)` (a
  `TestFunction` node, which does not read the field), `grad`, `dot` and
  `inner` join the grammar, allowed only in a scope that lists test functions
  (`Scope.tests`: a domain contribution of a `pde` weak form, or a parameter
  whose `ParameterSpec.tests` lends them, the `weak_contribution` condition);
  everywhere else they are refused with the column. In such a scope the
  checker also tracks each node's shape (scalar or vector) and its degree in
  the test function, and proves that the whole expression is a scalar linear
  in it (every additive term holds the test function once; none in a
  denominator, power, function or `if`). `grad` of a value reading a field
  needs that field in `Scope.derivatives`; `grad` of a derivative is refused.
  Translated to `ufl.TestFunction` (given by the formulation), `ufl.grad`,
  `ufl.dot` and `ufl.inner`.
- 2026-12-31: long tables in time are not compiled. An expression of the time alone has one value
  in the whole mesh, but it went into the C code of the forms, a condition for each interval: a flux
  of 2000 points took 45 s to run, 47 s of the 55 s of a profiled run in the compiler of the forms,
  and an exterior temperature of 300 points with Crank-Nicolson 52 s.
  Right before a form is compiled (`fenicsx/clocks.py`, `settled`), each piece of it with 32
  conditions or more that reads one clock and numbers only becomes a dolfinx constant, and the clock
  (`clock`, a constant for the time of a level) sets it again each time it is set. The formulations
  and the analyses of the forms (which terms change in time, the old level of a scheme) see the same
  expressions as before; a piece that also reads a place, a field, another clock or another
  constant stays compiled, as does a form that does not pass by `settled`: slower, with the same
  numbers. The same runs now take 16 s and 9.5 s (6 s with a table of 2 points), and nine models
  (linear, Newton, prescribed values, adaptive, coupled in one system and in turn) give the numbers
  of before within 1e-12 of them. The model file still takes its time to be read, about 6 s for
  2000 points.

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.
