# ADR 0064: Reaction mechanisms are read once with Cantera and enter the equations in closed form

- **Status:** Accepted (Jânio, 2026-12-24), with the suggestion of every open question
- **Date:** 2026-12-24
- **Ticket:** `CHEMISTRY_CANTERA`
- **Relates to:** ADR 0050 (third-party tools), ADR 0059 (a tool evaluated once, its result a file),
  ADR 0015 (expressions), ADR 0018 (couplings), ADR 0042 (state variables), ADR 0061 (a source that
  writes both sides of an exchange), ADR 0005 (units)

## Context

A reaction among several species is written today by hand: one `species_transport` per species,
each with a `species_source` whose `production_rate` reads the other concentrations and the
temperature, and a `heat_source` with the heat of reaction. This works, and Newton's method gets
the exact derivative, but each rate is typed once per species with its sign and coefficient, the
constants are converted by hand from the units of the paper, and a reversible reaction needs an
equilibrium constant from thermodynamic data. A slip creates matter or heat with no error, the
defect ADR 0061 removed for traps. Published mechanisms already exist as Cantera files.

### Confirmed at the source (2026-12-24)

| Item | Found |
| --- | --- |
| Licence | BSD-3-Clause ([License.txt](https://github.com/Cantera/cantera/blob/v3.2.0/License.txt), [PyPI](https://pypi.org/project/Cantera/)): class 1, permissive |
| Version | 3.2.0, 2025-11-18 ([releases](https://github.com/Cantera/cantera/releases)). No later release; the README gives 3.3.0a1 as the development version. The repository is active (last commit 2026-12-23) |
| Python | `>=3.10,<3.15`; needs NumPy `<3`, ruamel.yaml, typing_extensions |
| PyPI wheels | CPython 3.10 to 3.14: Linux x86-64 and aarch64 (`manylinux_2_28`), Windows x86-64, macOS x86-64 and arm64 |
| conda-forge | 3.2.0 for `linux-64`, `win-64` and others ([package](https://anaconda.org/conda-forge/cantera)); newest build 2026-12-24. The `linux-64` build asks for fmt 12.1 and HDF5 1.14.6, the versions in `conda-lock.yml` |

ADR 0050, rule 7, asks for a release in the last 12 months. **Version 3.2.0 is 13 months old, so the
rule is not met today**; the author accepted the exception (open question 1).

What its API gives (source of 3.2.0,
[kinetics.pyx](https://github.com/Cantera/cantera/blob/v3.2.0/interfaces/cython/cantera/kinetics.pyx)):

- `net_production_rates`, `forward_rate_constants`, `equilibrium_constants` (concentration units),
  and `heat_release_rate`, which is `−Σ h_i ω_i` with the partial molar enthalpies. The unit of
  amount is the kmol.
- `net_production_rates_ddT` (constant pressure) and `net_production_rates_ddCi` (the matrix by
  concentration). The second carries the warning "experimental part of the Cantera API and may be
  changed or removed without notice". `derivative_settings` skips third-body effects on falloff
  rates by default (`skip-falloff`), so that matrix is then approximate.
- Rate laws ([reference](https://cantera.org/stable/reference/kinetics/rate-constants.html)):
  modified Arrhenius `A T^b exp(−E/RT)` depends on `T` only; falloff and chemically activated also
  on the third bodies; P-log and Chebyshev on `T` and `p`; linear Burke on `T`, `p` and composition.

### What exists in Omphys

- `species_source.production_rate` and `heat_source.power_density` accept space, time and any
  solved field (`modules/species/.../species_transport.py`, `modules/heat/.../heat_transfer.py`).
  An expression may have 500 000 characters and 200 levels (`domain/expressions/parser.py`).
- UFL differentiates these terms, and a coupled group can be solved `monolithic` (ADR 0018), which
  puts every `∂ω_i/∂c_j` and `∂ω_i/∂T` in one matrix.
- A `CouplingInterface` has a **fixed** list of roles, each bound to one physics. `reactions` needs
  a number of species that the model decides.
- `domain/materials/tabulation.py` makes a table of one variable with a known error. No table has
  two variables.
- `NonlinearSolver` has a `pointwise(u)` hook, called before every residual evaluation, used for
  the eliminated state variables (ADR 0042). A direct call to Cantera would use it.
- `species_transport` is for a **diluted** species: one diffusivity each, no mixture density, no
  sum of fractions, no pressure.

## Decision

**A new module, `omphys-chemistry`, of kind `COUPLING`. Cantera is used once, outside the run, to
read and check a mechanism; the rates enter the equations as closed expressions that UFL
differentiates. Running a model never needs Cantera.**

1. **A module, not a data source of `species`.** Reactions write into several species and into the
   heat equation. A `PHYSICS` module may not depend on another (rule 3), so `species` cannot give
   the heat of reaction. The name does not carry the tool's (ADR 0050, rule 6).
2. **Rates in closed form.** For reaction `j` with rate constant `k_j(T) = A T^b exp(−E/RT)`:

   ```text
   r_j = k_j(T) [ Π c_i⁺^(ν'_ij) − Π c_i⁺^(ν''_ij) / K_j(T) ]      (second term if reversible)
   ω_i = Σ_j (ν''_ij − ν'_ij) r_j            c⁺ = c for c ≥ 0, 0 below
   q   = −Σ_i h_i(T) ω_i
   ```

   `K_j(T)` and `h_i(T)` come from the NASA polynomials of the mechanism, also closed expressions
   (one `if` per temperature interval). `c⁺` follows the kinetics of the module; its derivative at
   zero is that of `c > 0`, as in ADR 0061. Values are converted to SI (mol, m³, J) when read.
3. **Newton's method** needs nothing new: the Jacobian is UFL's, exact, and Cantera's experimental
   derivatives are used only in tests. Stiff mechanisms ask for `monolithic` and backward Euler.
4. **Heat.** `q` goes to the `heat` role as a volumetric source, so its sign and value come from the
   same `ω_i` as the species. `ρ c_p` stays the material's: right for a diluted system in a carrier
   or a solid, not for a gas whose composition changes much. The run's notes say so.
5. **Rate constants that also depend on pressure or third bodies** are refused in the first
   version, with the reaction's name. A later version may tabulate them in `T` **at a fixed
   pressure and bath composition**, given by the user and written in the file: a table of
   `ln k`, with the spacing of ADR 0059. Reactions with a plain third body `M` need the bath
   concentration and follow the same rule.
6. **The user names the species to keep.** A reaction with a species outside the list is refused or,
   if asked, dropped, and the file says which ones were dropped.

### Smallest useful slice

A command of the module, `python -m omphys_chemistry`, takes a mechanism, a phase and the list of
species, and writes a reviewed model fragment: the `species_source` of each species and, if asked,
the `heat_source`, as ordinary expressions with units, the reactions as comments, the mechanism's
name, its SHA-256 and Cantera's version. Irreversible and reversible Arrhenius reactions only.

It needs **no change in the core, the schema or the solver**. The rate is still repeated per species,
but by a program that has a test of conservation. What it builds, the mechanism as a domain object
and its rates as expression trees, is what the coupling of the second slice uses.

The second slice is the coupling `reactions`: the model names a reaction file and binds species to
physics labels, each reaction is said once, and the run reports the rate of each reaction per
region. It needs a role with a variable number of physics in `CouplingInterface`.

### Verification

1. **Pointwise, against Cantera:** `ω_i`, `q` and, for elementary reactions, the derivatives by `c`
   and `T`, at sampled states. The mechanisms are Cantera's own: the gas phase of
   [`simple_surface.yaml`](https://github.com/Cantera/cantera/blob/v3.2.0/test/data/simple_surface.yaml)
   (A, B, C, D; two reversible reactions, zero enthalpies) and the elementary reactions of
   [`h2o2.yaml`](https://github.com/Cantera/cantera/blob/v3.2.0/data/h2o2.yaml). This follows its
   `TestReactorJacobians` in
   [test_reactor.py](https://github.com/Cantera/cantera/blob/v3.2.0/test/python/test_reactor.py),
   which checks the reactor's Jacobian by finite differences on these two files.
2. **Closed box, against a Cantera reactor:** an insulated region with uniform concentrations solves
   `dc/dt = ω(c)`, exactly the equation of `IdealGasReactor` at constant volume with the energy
   equation off. Same mechanism, same start: the difference must fall at the order of the time
   scheme. This is the reference case proposed. Cantera's ignition example
   ([`reactor1.py`](https://github.com/Cantera/cantera/blob/v3.2.0/samples/python/reactors/reactor1.py),
   hydrogen and oxygen at 1001 K, constant pressure, adiabatic) is **not** a valid one: it is not
   diluted and its volume and heat capacity change.
3. **MMS** (rule 6): two species and the temperature with a reversible reaction, in space (P1, P2)
   and in time, segregated and monolithic, serial and 2 processes.
4. **Analytic:** A ⇌ B with diffusion in a slab; and the balances: each element's total constant in
   a closed box, and heat released equal to minus the enthalpy of reaction times the extent.
5. **Stiffness:** the Robertson problem of the
   [IVP test set](https://archimede.uniba.it/~testset/problems/rober.php), against its published
   reference solution.

### Effort

| PR | Content |
| --- | --- |
| 1 | Module, mechanism and rate expressions in the domain, Cantera reader, command, tests 1 |
| 2 | Tests 2 to 5, example, how-to, theory page. **End of the first slice** |
| 3 | Core: a coupling role with a variable number of physics |
| 4 | Coupling `reactions` with heat, manifest, rates per region |
| 5 | Tables of `ln k` at a fixed pressure (falloff, P-log, Chebyshev, third bodies) |

### Out of scope

- **Combustion.** Flames need mixture density, multicomponent diffusion, a sum of fractions, thermal
  expansion and flow at low Mach number: another physics, not a source of this one.
- **Surface reactions and electrochemistry.** Cantera has both. Coverages would be state variables on
  a boundary, which ADR 0042 does not have.
- Cantera's transport properties, its reactors and flames as solvers, and mechanism reduction.
- Heat carried by the diffusing species (`Σ N_i · ∇h_i`).

## Alternatives considered

- **Cantera called at every quadrature point.** Any rate law, exact. But Cantera must be in every
  engine environment, the forms need `ω` and an `(n+1) × (n+1)` block of derivatives as
  coefficients refreshed by `pointwise`, the species block of that matrix is experimental and
  approximate for falloff, and the speed from Python is unknown. The package
  [dolfinx-external-operator](https://github.com/a-latyshev/dolfinx-external-operator) (0.11.0,
  LGPL-3.0, for dolfinx 0.11) does the assembly side. Revisit for rate laws with no closed form.
- **Tabulating `ω` itself.** One dimension per species plus the temperature, and Omphys has tables of
  one variable. Only functions of `T` alone are worth a table (decision 5), and Arrhenius's law is
  cheaper and exact as a formula.
- **Splitting: transport by Omphys, chemistry by Cantera's integrator at each node.** Usual in
  combustion codes and good for stiff chemistry, but it has a splitting error, a second time
  integrator and no single Newton residual. It would be a further strategy, not the first.
- **A live reader when the model is read.** The objections of ADR 0059 hold: values nobody sees, a
  tool needed on every machine, results that change with its version.
- **Generating code with [pyrometheus](https://pypi.org/project/pyrometheus/)** (1.1.1, MIT), which
  also turns a Cantera mechanism into closed formulas. Its output is Python or C++ code, and a
  model file is data (ADR 0015); it needs Cantera and JAX. Useful as a second check.
- **Reading the mechanism file ourselves.** Small for Arrhenius, but we would redo its unit rules,
  checks of element balance and thermodynamics, and lose the independent values of the tests.

## Consequences

- Published mechanisms become usable with units, sources and a check of conservation.
- One field per species: cost grows with the number of species. **Assumed, not measured:** a few
  tens of species is the practical limit of a monolithic direct solve in 2D. PR 2 measures it.
- Large mechanisms give long expressions and slow first compilations (ADR 0059 measured the
  effect for tables). To be measured in PR 2.
- Cantera becomes an extra of the module, `pip install omphys-chemistry[cantera]`, and a development
  dependency for the tests. It enters the licence inventory only if it is bundled.
- A model says nothing about validity: a mechanism for gases at 1500 K used in water at 300 K runs.
  The fragment carries the temperature range of the thermodynamic data.

## Open questions (for the author)

**Decision (Jânio, 2026-12-24):** all the suggestions below are accepted.

1. **The age of Cantera's release** (13 months, rule 7 of ADR 0050 asks for 12). Suggestion: accept
   it for this tool, because the repository is active, it runs only outside the simulation, and
   the wheels cover our Python versions; look again at the next release.
2. **First slice as a fragment to paste, or wait for the coupling?** Suggestion: the fragment. It
   gives a verified result with no change in the core, and nothing in it is thrown away.
3. **Where the command lives:** `python -m omphys_chemistry`, or `omphys <something>`, which needs a
   way for modules to add commands to the core. Suggestion: the first, until a second module asks.
4. **Which application comes first?** The choice sets PR 5's priority: gas traces need third bodies
   and falloff; liquids and solids need only Arrhenius. Suggestion: liquids and solids.
5. **Heat of reaction when `ρ c_p` is the material's.** Suggestion: as in decision 4, with the note.

## Not confirmed

- That Cantera installs next to the locked FEM stack: only the declared dependencies were compared,
  no environment was solved. The run does not need it.
- The compile time and memory of forms with tens of species, and the convergence of Newton's method
  on stiff radical mechanisms.
- The digits of the Robertson reference solution: to be read from the test set in PR 2.

## Note: what PR 2 measured (2026-12-25)

PR 2 has tests 2 to 5 of "Verification", the example `examples/multiphysics/exothermic_slab`, the
[how-to guide](../how-to/use-a-reaction-mechanism.md) and the
[theory page](../theory/reaction-kinetics.md), which holds the results in full. The first slice is
complete. No change was needed in the core. What was open above:

- **Cantera next to the FEM stack: confirmed.** In an environment created from `conda-lock.yml`,
  `micromamba install cantera=3.2 --freeze-installed` (conda-forge, `linux-64`) adds 13 packages and
  changes none; Cantera 3.2.0 and dolfinx 0.11.0 load in the same process.
- **First compilation.** About 1 s for each compiled object, most of it the start of the C compiler.
  The number of objects is what grows: up to one per pair of species with `monolithic`, two per
  species with `segregated`. For the Arrhenius reactions of GRI-Mech 3.0 among 10 species (18
  reactions) the first run took 85 s and the second 8.7 s; among 20 species (89 reactions), 460 s and
  75 s (2D, P1, 1934 vertices, three steps, `monolithic`, 4-core notebook).
- **Practical number of species.** In that problem, about 10 species that react with each other are
  comfortable and 20 are workable with `monolithic`: 0.8 GB with the direct solver, 0.5 GB and a
  second run of 51 s with `fieldsplit`. A sparse mechanism costs far less (a chain of 20 species:
  33 s and 8.9 s). With 30 species (148 reactions) the `monolithic` first run was stopped after
  50 minutes, still compiling; `segregated` took 149 s and then 91 s. So the "few tens of species"
  assumed above holds for `segregated`, and for `monolithic` compiling is what limits first.
- **Newton's method on a stiff radical mechanism** converged at every step in the case tried: the 23
  elementary reactions of `h2o2.yaml` at 1500 K, 10 species, both time schemes.
- **Robertson's reference solution** was read at the source, in the report and in the Fortran file of
  the test set, with the same digits: y₁ = 0.2083340149701255e-7, y₂ = 0.8333360770334713e-13,
  y₃ = 0.9999999791665050 at 10¹¹ s.

One thing changed in the expressions of PR 1. A temperature that is a field now enters as
`if(T >= 100[K], T, 100[K])`. The solver measures the residual of each equation against its value for
fields that are zero everywhere; there the exponentials gave none, the scale became the residual at
the start of each step, and a transient run failed as its reactions came to rest (monolithic,
default settings). Rates at 100 K or more are the same.

The closed-box test with hydrogen needs Cantera beside the engine, which the integration job of the
CI does not have, and is skipped there. The liquid mechanism runs in the CI against stored values of
Cantera's reactor, which the unit job, with Cantera, computes again.

**Answers on PR 2 (Jânio, 2026-12-25: *"aceito as escolhas da química"*).** The rates stay at their
value of 100 K below it; the example has invented constants, which its README says, in a file named
`.yml`, since the tests take every `.yaml` of `examples/` for a model; the guide recommends
`monolithic` up to about 10 species that react with each other and `segregated` with 30; Cantera
enters the integration job only after its part `rest`, close to its time limit, is divided.

## Note: the coupling `reactions` (PRs 3 and 4, 2026-12-26)

Both PRs are in one pull request. The second slice is complete. How it was done:

- **In the core, nothing knows a species or a reaction.** A `CouplingRole` may take several physics
  (`several`) or be left out (`optional`); a `CouplingInterface` may read a data file and have rules of
  its own for `omphys validate`. Existing couplings use none of this and are unchanged.
- **A role of several physics has one field, matched by its dimension**, since several physics of one
  model name their fields differently (ADR 0035). The physics is then checked by its type:
  `reactions` takes only `species_transport`.
- **The reaction file** is written by the command with `--reactions`: species, thermodynamic data,
  reactions with units, and the origin with its hash. The checks of the mechanism run again when it
  is read, and what is wrong is said with its line. An equation whose arrow does not agree with
  `reversible` is refused, because the manifest names a reaction by its equation.
- **The file is not part of the model's fingerprint.** The manifest has its SHA-256 (`coupling_data`),
  and `omphys sweep` solves a finished point again if the file has changed.
- **The temperature comes from one place:** the role `heat`, which receives the heat of reaction; the
  role `temperature`, which receives nothing; or a parameter. Two of them, or none when a rate needs
  it, are refused.
- **A physics held at its result of an earlier step** receives no term, but the rates read it.
- **Rates per region** are one form for all the reactions and regions, tested with a function per
  reaction and cell. One form for each reaction and region would be slow to compile.
- The fragment of the first slice stays: it runs without this module, and its results are the same.

**Cost against the sources**, for the network of 10 species and 18 reactions of the note of PR 2. The
notebook was shared with other work and several times slower than usual, so its times do not
compare with that note, and equal runs differed by up to two times. What is the same in every run is
the code generated for the compiler; the times are processor seconds, each run in turn:

| Strategy | Written as | Compiled objects | Generated code | First run | Second run |
| --- | --- | --- | --- | --- | --- |
| `monolithic` | sources | 99 | 4282 kB | 155, 152, 238 s | 36, 76, 64 s |
| `monolithic` | coupling | 100 | 4609 kB | 173, 196, 301 s | 27, 27, 63 s |
| `segregated` | sources | 27 | 1241 kB | 152, 184 s | 113, 114 s |
| `segregated` | coupling | 28 | 1436 kB | 214 s | 120 s |

The coupling generates 8 % more code with `monolithic` and 16 % with `segregated`, and its first run
took more processor time in every round, by 11 to 29 % with `monolithic`. The cause is the constant
temperature of this problem. The sources have it as a number, so their rate constants are computed
when the form is built, and the code of a source has no exponential. The coupling reads it at run
time (up to 31 exponentials in one form), so another temperature needs no compilation. One more
object is compiled, the rates per region. With a temperature that is a field both ways have the
exponentials; that cost was not measured. The second run is not slower beyond the scatter.

## Note: rate constants of pressure and collision partners (PR 5, 2026-12-26)

Decision 5 as written: one pressure and one bath composition, given by the user (`--pressure`,
`--bath`) and written in the reaction file, whose format 2 is used only then; format 1 is still read.
Details that it left open:

- **A plain third body is not a table.** At fixed conditions it is Arrhenius's law again, with
  $b - 1$ and $p/R \sum \varepsilon_i x_i$ in the factor: exact, and cheaper to compile.
- **The tables are straight in $1/T$**, not in $T$ as those of ADR 0059, whose choice of points by the
  error they follow. Arrhenius's law without a power of $T$ is then exact.
- **A named partner outside the list of species is taken from the bath**, if it is there. A reaction
  whose partners are all absent from the bath has no rate: it is left out and listed.
- **Refused still:** explicit orders, Blowers-Masel, linear Burke, plasma rates, and a Chebyshev rate
  outside its own limits. A P-log rate beyond its pressures keeps the end one, as Cantera does,
  and the file says so.
- **Leaving a table is reported by the coupling**, as the volume `outside_rate_tables`, at the output
  instants. Since 2026-12-27 the core warns too, at every accepted time step, as it does for the tables
  of materials (ADR 0024). The FEniCSx terms of a coupling may define `tables(group, setup)`, which
  returns `CouplingTable`s: a name, the role whose physics solves the field, and the first and last
  points in SI. The core knows nothing else of them. The entry in the manifest has `coupling` in
  place of `material`. `reactions` declares one, `rate_constants`, over the temperatures that all its
  tables cover. A temperature given by an expression is no field of a physics: for it there is only
  the volume.

**The limit of 100 K** (note of PR 2) stays for another reason. Since #492 the solver has a scale of
its own for a system that comes to rest, and a transient closed box runs without the limit. Stationary
problems do not: without it four cases of the manufactured solutions in space (coupling, P1 and P2,
both strategies) do not converge. Probable cause, not confirmed: without an initial value they start
from 0 K, where the rates have no value.

**Cost of the tables**, measured on a shared 4-core notebook, so the times are indicative: three species
and the temperature as a field, the 8 reactions of the test mechanism, of which 6 are tables, in 1D.

| Rate constants | Points of the 6 tables | Generated code | First run (processor) | Second run |
| --- | --- | --- | --- | --- |
| all Arrhenius | none | 685 kB | 12 to 21 s | 5 to 8 s |
| 800 K to 1500 K, error 1e-2 | 5 to 9 | 734 kB | 17 to 20 s | 6 to 8 s |
| 800 K to 1500 K, error 1e-3 | 5 to 24 | 805 kB | 25 s | 8 s |
| 300 K to 2500 K, error 1e-3 | 23 to 57 | 1051 kB | 33 s | 11 s |

A whole mechanism with tens of tables was not run.
