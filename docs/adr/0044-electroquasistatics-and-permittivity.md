# ADR 0044: Electroquasistatics: displacement current and relative permittivity

- **Status:** Accepted (pre-approved, 2026-12-09: "até chegar a primeira versão, fica TUDO
  pré-aprovado!")
- **Date:** 2026-12-11
- **Ticket:** `THESIS_PEF_BENCHMARK` (the thesis case is only the validation benchmark;
  everything here is generic); prepares `ELECTROSTATICS_PHYSICS` (RF-14)

## Context

`electric_currents` (ADR 0018) is quasi-static: in a transient step it solves
$-\nabla\cdot(\sigma\nabla V) = Q_j$ at each instant with that instant's data. That
neglects the displacement current $\partial\mathbf{D}/\partial t$, which is right
for metals (charge relaxation $\varepsilon/\sigma \sim 10^{-19}$ s) but wrong for
thin dielectric layers that charge on the time scale of interest. A cell membrane
(5 nm, $\varepsilon_r \approx 5$, $\sigma \approx 10^{-7}$ S/m) charges with
$\tau = R C_m (\sigma_i + 2\sigma_e)/(2\sigma_i\sigma_e)$, tens of nanoseconds to a
microsecond, during a pulse whose edges are of the same order. On the reference model
of the PEF benchmark, during the rise of the pulse the displacement current through
the membrane is about 1000 times the conduction current, and the transmembrane
voltage at 1 µs differs by about 2× with and without it. The quasi-static solve
cannot represent the charging at all (it jumps to the steady value at once).

The electroquasistatic (EQS) equation keeps the displacement current and still
neglects induction:

$$
-\nabla\cdot(\sigma\nabla V) - \nabla\cdot\left(\varepsilon\,\nabla\frac{\partial V}{\partial t}\right) = Q_j,
\qquad \varepsilon = \varepsilon_0\varepsilon_r .
$$

Its weak form is a first-order system $m(\partial_t V, v) + a(V, v) = L(v)$ with
the "mass" $m(V, v) = \int \varepsilon\,\nabla V\cdot\nabla v\,dx$, exactly the
shape the backend's θ schemes integrate (ADR 0023, 0024). Electrostatics
($-\nabla\cdot(\varepsilon\nabla V) = \rho$, RF-14, ticket
`ELECTROSTATICS_PHYSICS`) needs the same material property.

## Decision

1. **Material property `relative_permittivity`**, dimensionless (unit `""`, like
   `poissons_ratio`), $\varepsilon_r > 0$ (exclusive minimum 0), optional and
   `needed_by_transient`: a material needs it only when a transient step
   integrates an EQS potential. Constant per region or a table in a field, as any
   property. The name follows `data/materials` (full words, snake case:
   `electrical_conductivity`, `thermal_conductivity`); the absolute permittivity is
   never stored, the formulation multiplies by $\varepsilon_0$ =
   8.8541878188e-12 F/m (CODATA 2022, checked against pint's `vacuum_permittivity`).

2. **The switch is a physics option** (ADR 0034) of `electric_currents`:
   `options: {formulation: quasi_static | electroquasistatic}`, default
   `quasi_static` (existing models do not change). An option, not a boolean
   `displacement_current: true`, because options are the existing mechanism for
   one-per-setup choices, are listed in the complete schema and the GUI, and the
   name matches the solid's `formulation` option; a third choice (e.g. a
   frequency-domain form) can be added later without a new key.

3. **A generic core hook: `PhysicsOption.time_dependent`.** The choices of an option
   that give a quasi-static physics a first-order time derivative. Under such a
   choice `PhysicsSetup.quasi_static` is `False`, so everything that already keys on
   it follows without new code: transient steps integrate the physics with the
   step's scheme (backward Euler, Crank-Nicolson with its Rannacher start-up,
   adaptive steps by step doubling, ADR 0023), the model asks for an initial value
   and for the `needed_by_transient` properties, eigenvalue steps accept it. The
   interface invariant "a quasi-static physics has no property `needed_by_transient`"
   is relaxed when an option has time-dependent choices. The core still knows
   nothing of electricity.

4. **Forms.** `stationary` is unchanged (conduction, $a$ and $L$). `mass` returns
   $\int\varepsilon_0\varepsilon_r\nabla V\cdot\nabla v\,dx$ for the EQS choice
   (`None` otherwise). $\varepsilon_r$ constant per region, or tabulated in another
   physics' field (e.g. the temperature), stays in the mass, as $\sigma(T)$ stays
   in $a$ (ADR 0018). $\varepsilon_r$ tabulated in the potential makes the stored
   quantity nonlinear: `storage` returns $S(V; v) = \int\varepsilon(V)\nabla V\cdot\nabla v\,dx$
   (the displacement $\mathbf{D}$ through the test function) and the backend takes
   $(S(V^{n+1}) - S(V^n))/\Delta t$ with Newton (ADR 0024). On `2d_axisymmetric`
   models the context's measure carries $2\pi r$, so the mass is weighted like
   every other term.

5. **Initial condition.** Like any first-order field: `initial: {electric_potential: …}`
   (typically `0 V`, an uncharged system) or the result of a previous step. A
   *stationary start* is a stationary step before the transient: it solves the
   conduction problem, which is the EQS steady state. A Dirichlet value at $t_0$
   that differs from the initial potential is a voltage switched on at $t_0$: the
   first step gives the capacitive division (the jump of the potential is carried
   by $m$), then the system relaxes. For this to hold in coupled groups too, the
   coupled path now keeps the start of a member integrated with the θ scheme as
   given (it put the Dirichlet values of the first instant into it, which made the
   old level of the first step a different, charged state); the single-physics path
   always did so.

6. **Boundary conditions** are those of `electric_currents`, all allowed to depend
   on time (expressions in `t`, tables in time). `normal_current_density` is then the
   inward *total* current density, $(\sigma\nabla V + \varepsilon\nabla\partial_t V)\cdot\mathbf{n}$
   (the natural condition of the weak form); insulation is zero total current.
   `electrical_contact` and `thin_resistive_layer` are refused with the EQS choice
   for now (a rule at validation): a thin *dielectric* layer would need a contact
   capacitance $C = \varepsilon_l/d$ in the block system; meanwhile the layer is
   meshed as a region (structured layers through it, as in the benchmark's mesh).

7. **Currents.** The consistent `current` through a boundary is the residual of the
   last step, which holds $m(V^{n+1} - V^n, v)/\Delta t$: it is the total
   (conduction plus displacement) terminal current, at $t_n + \theta\Delta t$ like
   every flow of a transient step, conserved to round-off. Derived fields: after a
   transient step the backend keeps the rate of the last step,
   $(V^{n+1} - V^n)/\Delta t$, as `FenicsxContext.rate` (key `<label>.rate` in the
   states, `integrate(rate=…)`); the formulation then adds
   `displacement_current_density` $-\varepsilon\nabla\partial_t V$ and
   `total_current_density` to `current_density` (conduction), in the same DG space.
   The rate is that of the last (half-)step: first order at the final instant,
   second order at the middle of the step. Not kept yet in coupled groups (the two
   fields are then not written).

8. **Joule heating** stays $\sigma|\nabla V|^2$: the conduction current dissipates,
   the displacement current stores energy in the field (and gives it back). With an
   EQS potential the coupling is unchanged; the potential is integrated in time
   inside the coupled group (segregated or monolithic).

9. **Electrostatics (RF-14, later PR).** A separate physics (`electrostatics`, same
   module) with $-\nabla\cdot(\varepsilon_0\varepsilon_r\nabla V) = \rho$, reading the
   same `relative_permittivity` (then required), with surface charge and floating
   potential conditions, and stationary only. It reuses the permittivity helper of
   this formulation. It is not a choice of `electric_currents` because its
   conditions (charge, not current) and its outputs (energy, capacitance) differ.

## Verification (rule 6)

Serial and `mpirun -n 2`, all in `modules/electric/tests/integration/` and
`modules/multiphysics/tests/integration/`:

- MMS in space ($V = (1 + t) f(\mathbf{x})$, linear in time, exact for backward
  Euler): L2 rates P1 2.00, P2 3.01 (plane 2D), P1 2.00, P2 2.98 (axisymmetric).
- MMS in time ($V = 50\sin(\pi x)\cos t$, 1D, P2): backward Euler 0.98,
  Crank-Nicolson 2.08.
- Two-layer lossy capacitor under a step voltage, exact
  $\tau = (\varepsilon_1 d_2 + \varepsilon_2 d_1)/(\sigma_1 d_2 + \sigma_2 d_1)$
  (derived in the test's docstring): interface potential rates 0.99 (BE) and 2.00
  (CN); total terminal current against $\sigma_1 E_1 + \varepsilon_1\dot E_1$ to
  $3.5\times10^{-4}$ (BE, $\Delta t = \tau/500$), equal at both ends to $10^{-9}$,
  derived total current uniform; adaptive CN within $3\times10^{-4}$ V of 10 V.
- Schwan's single-shell sphere in a step field, axisymmetric, P2, adaptive CN
  (membrane 50 nm on a 9 µm cell, $\tau$ = 19.9 ns): the transmembrane voltage at
  the pole matches the exact EQS solution (concentric spheres in the Laplace domain,
  fixed Talbot inversion) to $3.4\times10^{-4}$ V of 1.35 V at 5–80 ns, and
  Schwan's formula within 2 % from $t \ge \tau$; the quasi-static solve is at
  the steady value from the first instant (4× the EQS value at $\tau/4$).
- Joule heating with the EQS capacitor: the coupling's power equals
  $\sigma_1E_1^2d_1 + \sigma_2E_2^2d_2$ of the exact relaxing fields, segregated and
  monolithic.

## Alternatives considered

- **`dynamics: dynamic`** (ADR 0028) for the switch: it is reserved for
  second-order fields (inertia), and its meaning (generalized-α, rest at the start)
  does not fit a first-order field.
- **A separate physics `electroquasistatics`**: would duplicate every condition,
  the contact machinery and the couplings bound to `electric_currents`
  (`joule_heating`, bio); the equation differs only by one term.
- **Absolute permittivity as the property**: values in F/m are unreadable
  (`7.08e-10 F/m` for water) and tables of materials give $\varepsilon_r$.
- **A boolean `displacement_current`**: see decision 2.
- **Derived displacement current from a rate computed by the formulation**: the
  formulation does not see the old level; the backend owns the time stepping, so it
  hands the rate over (generic, also usable by other first-order physics).

## Consequences

- Thin dielectric layers charge with their own time constants; pulses with edges
  comparable to $\tau$ are resolved; the PEF benchmark can use the EQS potential.
- The core gains one generic attribute (`PhysicsOption.time_dependent`), one context
  attribute (`FenicsxContext.rate`) and one `integrate` argument; quasi-static
  models run exactly as before.
- Coupled groups: a member integrated with the θ scheme starts from its initial
  value without the first instant's Dirichlet values (as single-physics steps
  always did). Heat-transfer results in coupled runs whose initial temperature
  differs from a Dirichlet value change slightly at the first step and now agree
  with the single-physics path.

## Open questions

1. Contact conditions with EQS: add a contact capacitance (`thin_dielectric_layer`,
   $C = \varepsilon_l/d$, in parallel with $g_c = \sigma_l/d$) so a membrane need not
   be meshed? Refused for now.
2. Keep the rate (displacement and total current fields) in coupled groups too.
3. The derived rate is first order at the final instant; a Crank-Nicolson user who
   needs the displacement current at the instant to second order would need
   $m^{-1}(L - aV)$ (one more solve). Worth it?
4. Eigenvalue steps now accept an EQS potential (relaxation rates
   $\lambda$: $a\,\phi = \lambda\, m\,\phi$); not verified yet.
