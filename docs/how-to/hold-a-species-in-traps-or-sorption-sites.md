# Hold a species in traps or sorption sites

Part of a species may stay at fixed places of the medium for a while: traps in a metal,
adsorption sites of a porous solid, binding sites of a gel. It is then slower to arrive and to
leave, and there is more of it than the moving concentration says. Give the species the source
`immobile_exchange` (ADR 0061); no second physics is needed.

## The model

```yaml
physics:
  uptake:
    type: species_transport
    field: c                                 # mobile concentration
    boundary_conditions:
      - {type: concentration, boundaries: surface, concentration: 1 mol/m^3}
    sources:
      - type: immobile_exchange
        field: sorbed                        # optional; default: c_immobile
        capacity: 1000 mol/m^3               # n: places per volume
        capture_constant: 4e-3 m^3/(mol*s)   # k
        release_constant: 1 1/s              # p; 0: never released
        initial_concentration: 0 mol/m^3     # optional; the default
        # regions: [slab]                    # optional; default: where the physics is
    initial: {c: 0 mol/m^3}
```

At every point

```text
d(sorbed)/dt = k c (n − sorbed) − p sorbed
```

leaves `c` and stays in `sorbed`. The whole model is `examples/species/sorption_in_a_slab`.

## Which constants

Both concentrations and the capacity are per m³ of the *medium* the physics is solved in, not of
fluid or of solid.

| You have | Write |
| --- | --- |
| Traps: density `N_t` (1/m³), constants `k` (m³/s) and `p` (1/s) for single atoms | `capacity` = `N_t`/N_A, `capture_constant` = `k`·N_A, `release_constant` = `p`, N_A = 6.02214076e23 1/mol |
| Langmuir isotherm, `q = q_max K c / (1 + K c)` | `capacity` = `q_max`, and any `k` and `p` with `k/p` = `K`, both fast for the times of the problem |
| Linear isotherm, `q = K_d c` (retardation `1 + K_d`) | a `capacity` far above any `q`, and `k/p` = `K_d`/`capacity` |
| `q` in mol per kg of dry solid | multiply by the bulk density (kg of solid per m³ of medium) |

A law of the temperature is an expression, with energies in J/mol:

```yaml
        release_constant: {expression: "1e13[1/s]*exp(-96.5e3[J/mol]/(8.314462618[J/(mol*K)]*temperature))"}
```

Several kinds of site are several sources, each with its own `field`.

## How long is the step

The exchange is solved with the species at every point, so it may be as fast as you like: nothing
is lost when `k` and `p` are much larger than the inverse of the step. With fast constants use
`scheme: backward_euler` (or the adaptive step); `crank_nicolson` conserves too, but oscillates.
There is one limit, of double precision: with `k n Δt` or `p Δt` above about 1e9 the two terms of
the rate cancel to round-off and Newton's method may stop with an error. Divide `k` and `p` by the same number:
as long as they stay fast for the problem the answer is the same.
The step must then follow the *diffusion*, slowed to about `D / (1 + k n / p)` when few places are
taken.

## In a flow that the species drives

The species may be solved together with a flow that it lifts or makes heavier (see
[Couple a flow with the temperature](couple-a-flow-with-the-temperature.md#add-the-buoyancy-of-a-dissolved-species)),
with either `coupling_strategy`, a fixed or an adaptive step and `scheme: backward_euler`; `bdf2` does
not take state variables. The body force may read `sorbed` as well as `c`, in a transient step.

## Stationary steps

At a steady state the exchange is zero and `sorbed = k c n / (k c + p)`. A `stationary` step uses
that and says so in the notes of the run (`engine.notes` in `manifest.json`); a later transient
step starts from it. In a stationary step no equation may read the immobile concentration (a
diffusivity that depends on `sorbed`): the run stops and asks for the steady value written in
terms of `c`.

## What the run writes

| Where | What |
| --- | --- |
| `soak_step1_uptake_sorbed.xdmf` (and `.bp`, `_probes.csv`) | `sorbed`, like the solved field |
| `region_quantities` of `manifest.json` | `c_amount`, `sorbed_amount` and `c_total_amount` per region at the end of each step (mol; mol/m² in 1D, mol/m in plane 2D) |
| `output.region_integrals`, e.g. `held: {expression: "c + sorbed"}` | the total at every output instant |

Any expression of the model may read `sorbed` by its name.

## If something is wrong

- *capacity must have the dimension of 'mol/m\*\*3'*: the capacity was given in particles per
  volume; divide by N_A.
- *WARNING … the exchange was not conserved*: this can only come on tetrahedra with
  `discretization: {degree: 2}`. Use degree 1 there, which conserves the exchange, and refine.
- To let the exchange follow another law, write it yourself with
  [a state variable](add-an-ode-at-every-point.md) and `coupling: implicit`. It is less accurate
  where the sites fill: what is exchanged is then conserved only to the interpolation's error of
  each step, so check the result on a finer mesh with the same step.
