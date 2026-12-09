# Coupled physics and Joule heating

Module `omphys-multiphysics` (kind `COUPLING`, depends on `omphys-electric` and
`omphys-heat`); coupling framework in the core. Decision record:
[ADR 0018](../adr/0018-coupling.md). This page covers the segregated strategy
(implementation plan, item 2); the monolithic strategy is item 3.

## Two ways physics depend on each other

1. **A value reads the field of another physics.** A material table or an
   expression of one physics is written in a field that another physics
   solves: `electrical_conductivity` tabulated in `temperature`, a heat source
   that depends on `electric_potential`. No coupling entry is needed: the
   data say what they depend on (ADR 0018, answer 2). The physics then reads
   that field as a coefficient (`FenicsxContext.fields`), linear in its own
   unknown, so σ(T) stays in the bilinear form of the electric physics.
2. **A coupling adds terms.** A coupling interface, published by a `COUPLING`
   module, has *roles* bound to physics by the fields they solve (not by their
   type), *reads* fields of some roles and *writes* terms into the residual of
   others. `joule_heating` reads the potential of the role `electric` and
   writes the source σ|∇V|² into the role `heat`.

```yaml
couplings:
  joule:
    type: joule_heating
    physics: {electric: electric, heat: heat}   # role: physics label
    regions: [wire]                             # optional; default: shared regions
```

## Groups and solve order

From these needs the core builds a dependence graph over the physics of each
step: an edge from a physics to every physics whose field it reads (through a
table, an expression or a coupling). Its strongly connected components are the
**coupled groups**, solved in topological order: a one-way chain (constant σ,
Joule heating) is "electric, then heat"; σ(T) closes a loop and makes one
group, "electric + heat". `omphys validate` prints the plan of each step:

```text
study steady, step 1: solves electric + heat; coupled: electric + heat, segregated (tolerance 1e-08, at most 30 iterations, relaxation 1)
  electric reads temperature from heat (material model/copper: electrical_conductivity)
  heat reads electric_potential from electric (coupling joule)
```

A field of a physics that the step does not solve is held at the result of the
earlier step that solved it; if no step up to it does, validation fails and
names the physics to add. A field solved by two physics is ambiguous and
refused.

## Segregated strategy (fixed point)

Each coupled group is iterated by block Gauss-Seidel: every member is solved
in turn with Newton's method, the others held at their latest values, until

```{math}
\frac{\lVert u_i^{k+1} - u_i^k \rVert_{L^2}}{\lVert u_i^{k+1} \rVert_{L^2}} \le \varepsilon
\quad\text{and}\quad
\frac{\lVert R_i(u^{k+1}) \rVert}{\lVert R_i(u^{0}) \rVert} \le \varepsilon
```

for every member *i* (or the residual is below the solver's absolute
tolerance), with ε the step's `coupling.tolerance`. Norms are global (MPI).
`coupling.relaxation` ω ∈ (0, 1] under-relaxes each update,
u ← u_old + ω (u_new − u_old). If `coupling.max_iterations` is reached, the
run stops and names the member with the largest change and residual.

```yaml
studies:
  steady:
    coupling_strategy: segregated        # default; monolithic is refused for now
    steps:
      - type: stationary
        coupling: {tolerance: 1e-8, max_iterations: 30, relaxation: 1.0}
```

A Newton solve of a member already contains the terms that depend on its own
unknown: in Joule heating with σ(T), the heat residual differentiates σ(T)|∇V|²
with respect to T, so a temperature-only change converges in the heat solve
itself; the fixed point only has to carry the redistribution of the current.

**Transient steps.** All groups linked by needs march together: at every
time step each group iterates to its fixed point at the new instant with the
θ scheme (backward Euler, Crank-Nicolson with the Rannacher start-up), the old
level of every field kept. A quasi-static physics (electric currents, no
stored quantity) is solved at each instant inside the heat step, including at
the initial instant before the first step. Adaptive time steps are refused for
coupled physics.

The manifest gets a `coupling` entry per step and cluster: groups, strategy,
tolerance, iteration limit, relaxation, number of solves (instants), total
fixed-point iterations, the largest per solve, the last residuals and changes
of each member, and the couplings' region quantities. `omphys run` prints it.

## Joule heating

With *V* the potential of the role `electric`, σ its conductivity (constant or
tabulated, also in *T*) and *v* the test function of the role `heat`, the
coupling adds to the heat residual

```{math}
-\int_{\Omega_c} \sigma \, \nabla V \cdot \nabla V \; v \, \mathrm{d}x ,
```

a power density in W/m³ over the coupling regions Ω_c (where both physics
apply, by default); on `2d_axisymmetric` models the measure carries 2πr. It
reports `joule_power`, ∫σ|∇V|² dx per region and in total (W, or W/m on plane
2D models), which equals the electric power Σ V I of the terminals when the
other sides are insulated.

## Verification

All checks run serial and with `mpirun -n 2` (same numbers and iterations),
in `modules/multiphysics/tests/integration/`.

| Case | Result |
| --- | --- |
| Wire, 2D axisymmetric, P2: T(r) = T_s + σ(U/L)²(R² − r²)/(4k) | exact to 1e-9 K at r = 0 and R/2; Joule power = U I to 1e-9 |
| Kohlrausch, σ(T) linear table, 1D bar and 3D block: ∫k/σ dT = (V − V₁)(V₂ − V)/2 | T − T₀ within 2e-10 (1D) and 1e-8 (3D) relative; 10 fixed-point iterations to 1e-10 |
| Coupled MMS in space (2D, σ(T) and Joule, sources as expressions) | P1 rate 1.99, P2 rate 3.11 (pointwise); 5 iterations per solve |
| Coupled MMS in time (1D, P2, quasi-static electric in each heat step) | backward Euler 0.98, Crank-Nicolson 2.08; 4 to 5 iterations per step |
| σ(T) without coupling, one step and two steps (field held) | series conductance closed form to 1e-6 |

Example: [`examples/multiphysics/joule_wire`](https://github.com/janioanselmo/Omphys/tree/main/examples/multiphysics/joule_wire)
(copper wire cooled by air; 307.1 K and 17.75 A, two fixed-point iterations).

## Writing a coupling module

A coupling interface (`omphys.domain.coupling.CouplingInterface`) is published
in the entry-point group `omphys.couplings` and its FEniCSx terms
(`omphys.infrastructure.fenicsx.coupling.FenicsxCoupling`: a `terms(group,
setup)` method returning `CouplingTerm`s, optionally `region_quantities`) in
`omphys.fenicsx.couplings`, both under the coupling's name. A written role
must declare the unit of its residual (W/m³ for heat), and a term is added to
the residual, so a source enters with a minus sign. A coupling module imports
no physics module: roles bind by fields.
