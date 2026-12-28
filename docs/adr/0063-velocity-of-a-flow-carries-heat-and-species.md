# ADR 0063: Heat and species read the velocity of a flow by component, one way

- **Status:** Accepted (Jânio, 2026-12-24), with the suggestion of every open question
- **Date:** 2026-12-24
- **Tickets:** `FLOW_MODULE`, `SPECIES_COUPLINGS`
- **Relates to:** ADR 0033 (flow module; this ADR changes how its decision 8 is met), ADR 0040
  (heat advection), ADR 0018 (fields of other physics), ADR 0015 (expressions), ADR 0025
  (physics on part of the regions)

## Context

`laminar_flow` solves a velocity; the `advection` source of `heat_transfer` and
`species_transport` takes one, component by component, as constants or expressions. What was
there on 2026-12-24:

- An expression reads a **scalar** field of another physics, solved earlier in the step or in an
  earlier step of the study (ADR 0018). The orders of solution, the checks of names, units
  and regions, and fields on a sub-mesh (ADR 0025) all work.
- It could not read a **component** of a vector field: `velocity_x` was an unknown name, and
  `velocity` passed the validation and failed in the engine.
- The heat formulation refused a velocity that reads any field, although its description
  allowed it; the species interface did not allow it.
- Physics that depend on each other one way in the same step went through the coupled path,
  which does not solve a physics with several fields.

A second matter is numerical. A Taylor–Hood velocity of degree k satisfies
∫ q ∇·u_h dx = 0 only for q in the pressure space, of degree k − 1.

## Options

### 1. How the velocity gets to the advection

- **(a) Components of vector fields as names in expressions (recommended).** A vector field
  `f` is read as `f_<coordinate>`, the names initial values already use. Nothing in it is about
  flow: a displacement can be read too. The `advection` source, SUPG, `enthalpy_flow` and the
  notes work as they are, in every module that takes a velocity, and part of it can be
  written by hand (`velocity_x: {expression: "2*velocity_x"}`). The model says it twice, once
  per component, and may leave one out.
- **(b) A coupling `flow_advection` in `omphys-multiphysics`**, with roles `flow` and
  `transported`: decision 8 of ADR 0033, accepted on 2026-12-11. One line in the model. But
  the coupling would have to write the advective term, its SUPG terms (which test the
  whole residual of the other physics, its sources and its mass included), the outflow
  condition and the boundary quantities again, for heat and for species, or reach into their
  formulations; and `omphys-multiphysics` would depend on two more modules.
- **(c) A vector-valued parameter** `velocity: {field: velocity}` in the source. One line and
  no component to forget, but a new kind of parameter in the schema, the domain and the GUI.

### 2. Where the flow is solved

- **(a) Split a stationary step into its groups when one of them is a physics with several
  fields (recommended).** Groups that depend one way give the same result one after the other.
- **(b) Only in an earlier step.** No change in the core, and one more thing for the user to
  know; a stationary model of one step would be refused.
- **(c) Teach the coupled path several fields.** Needed for buoyancy and for a transient flow
  with a transient temperature; much larger.

### 3. The discrete divergence

With v = 1, or with a uniform field:

| Form | Global balance | Uniform state |
| --- | --- | --- |
| ρc_p (u·∇T) v (heat, ADR 0040) | exact if T_h is of degree ≤ k − 1 | exact |
| −c u·∇v (species) | exact | exact if v is of degree ≤ k − 1 |
| skew-symmetric, half of each | needs degree ≤ k − 1 | needs degree ≤ k − 1 |

- **(a) Keep each form, and say when it is exact (recommended).** The defaults (P1 on P2–P1)
  have both properties. SUPG of the species tests the strong residual, which contains
  (∇·u) c: with a discrete velocity that term is a spurious source, at any degree.
- **(b) Subtract c (∇·u_h) v from the species equation**, which gives it the properties of the
  heat equation: a uniform state at any degree, the molar balance only up to degree k − 1.
- **(c) Grad-div stabilisation of the flow, or a divergence-free element pair**: reduces or
  removes the cause; a change of the flow module, for later.

## Decision

1. **Components in expressions** (1a). `<field>_<coordinate>` of each vector field of the *other*
   physics may be read wherever a value of a condition, a source or a parameter may read a
   field. A field, a global variable or a state variable that has that name itself keeps it. A
   whole vector where a number is needed is
   refused, naming the components. Material properties, state variables, events and region
   integrals do not read components yet.
2. **One stationary step** solves the flow, then its readers (2a). A transient step with the
   flow and its readers is refused, and the message points to an earlier step.
3. **`divergence_free`** on `FieldVariable`: a physics states that its equations make a vector
   field solenoidal; `laminar_flow` states it of its velocity. The core gives it no other
   meaning.
4. **Species leave (∇·u) c out of the SUPG residual** when their velocity is, component by
   component, a field declared divergence-free. A velocity given in any other way keeps it: it
   may have a divergence.
5. **A note** in the run when the field carried has a higher degree than k − 1, saying what is
   then approximate and which degrees make it exact (3a).
6. **A warning** in the validation when the advection reads some components of a vector field
   and leaves others out.

Buoyancy, a viscosity that depends on the temperature, and a transient flow with a transient
field wait for option 2c.

## Consequences

- The coupling `flow_advection` of ADR 0033 is not needed for heat and species. It may come
  back as a shorter way to write the same thing.
- A model whose expressions read a name such as `displacement_x` that was unknown is now valid.
- Only the simplest reading is recognised as solenoidal: `{expression: "1*velocity_x"}` is
  solved like any other velocity.
- Verified (rule 6), serial and `mpirun -n 2`: `modules/flow/tests/integration/test_flow_transport.py`;
  the numbers are in `docs/theory/laminar-flow.md`.

## Questions for the author

*Answered on 2026-12-24: the three recommendations were accepted.*

1. **Components in expressions instead of the coupling `flow_advection`** accepted in ADR
   0033? *Recommendation:* yes; the coupling can be added on top if the two lines prove a burden.
2. **P2 species on P2–P1 flow:** keep the exact molar balance and note the error of a uniform
   state (as implemented; up to 11 % on a coarse entrance flow, in `docs/theory/laminar-flow.md`), or
   option 3b? *Recommendation:* keep; the note gives the degrees that have both.
3. **`divergence_free` as an attribute of a field in the core?** *Recommendation:* yes; the
   alternative is a switch the user would have to know about.

## Note (2026-12-27)

Decision 2 refused a transient step with a flow and its readers. Such a step is now solved as a
coupled group, at every instant (#531; ADR 0033, addendum of 2026-12-27).

## Note (2026-12-28)

The way back, of a species on the flow, needs no new key: the buoyancy of a concentration is a
`body_force` whose expression reads it, as that of the temperature is (ADR 0033, addendum of
2026-12-27), alone or one source for each. A source `boussinesq` stays for when a case asks for it.
Verified in `modules/flow/tests/integration/test_flow_solutal.py`, which also has the first test of
an `immobile_exchange` (ADR 0061) carried by a solved flow.

## Note (2026-12-28): components in properties, rates, events and integrals

Decision 1 left out material properties, state variables, events and region integrals; only a table
of a property read a component (`{velocity_x: [...], value: [...]}`), and rightly. Now their
expressions read them too, with no new key:

- **The names.** The rule of decision 1 holds in each scope: a field, a state variable or a global
  variable called `velocity_x` keeps the name.
- **The own field.** A rate, an event and an integral are evaluated with a solution that is there,
  so they also read the components of the physics they belong to. A property does not: whether it
  goes to Newton's residual is asked by the name of the field, and `displacement_x` would be
  missed. It is refused, and the message says what a property may read.
- **Derivatives.** `diff(velocity_x, y)` is taken in the four, as `diff` of a scalar field is. It is
  that of the elements, which jumps between cells. In conditions and sources `diff` is not
  available, of any field.
- **Functions of one group.** The rate of an implicit variable (ADR 0042) is differentiated through
  the component, like the rest of the group.

Events of a physics solved in a group are still refused (ADR 0043), and so are the state variables
and the events of a transient flow (ADR 0033): those are other matters. Verified in
`modules/flow/tests/integration/test_flow_components_read.py`, `test_flow_species_group.py` and
`modules/solid/tests/integration/test_solid_components_read.py`.
