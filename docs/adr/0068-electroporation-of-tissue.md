# ADR 0068: Electroporation of tissue is a named law of the conductivity, with the highest field each point has seen as a state variable

- **Status:** Accepted (Jânio, 2026-12-26)
- **Date:** 2026-12-26
- **Ticket:** `BIO_MODULE` (RF-20, the last piece it asks for)
- **Relates to:** ADR 0032 (biomedical module; item 5.4 left electroporation and threshold damage for
  their own decision), ADR 0042 (state variables written in the model file), ADR 0045 (material
  properties as expressions), ADR 0040 (`duty_factor` of Joule heating), ADR 0008 (modules)

## Context

A strong electric field opens pores in the membranes of cells. Seen from the tissue, three things
matter to a user (food processing, gene and drug delivery, ablation):

1. the conductivity rises with the field, often several times, and so changes the field itself;
2. the pores outlast the pulse, so the conductivity follows the highest field the point has seen, and
   not the present one;
3. the result asked for is a volume: how much tissue went above a threshold, or which fraction of the
   cells survives.

### What already works

| Need | Today |
| --- | --- |
| σ(\|E\|) in one stationary step | a material `expression` that reads `norm(grad(electric_potential))` (ADR 0045), solved by Newton's method |
| the membrane of one cell, with pore density | `state_variables` with the rate of the pores (ADR 0042) |
| volume above a threshold | `output.region_integrals` with an `if(...)` |
| heating by the pulses | `joule_heating` with `duty_factor` (ADR 0040) |

### What is missing

- **The memory.** A state variable is given by a `rate`; "the highest value so far" is not an ordinary
  differential equation. Without it, the conductivity falls back when the pulse ends or when a second
  pair of electrodes is used.
- **The law by name.** The user has to write the sigmoid by hand, and a tissue of the library cannot
  carry it in a readable way, with its source.
- **A verified case and a guide.**

### One constraint decides the design

`joule_heating`, the current density, the electrode currents and the specific absorption rate all read
the material property `electrical_conductivity`. A law placed elsewhere, for example in an option of a new
physics, would solve the potential with one conductivity and heat the tissue with another, with no
message.

## Decision

### 1. `maximum`: a state variable that keeps the highest value (core)

```yaml
state_variables:
  peak_field:
    physics: potential
    unit: V/m
    maximum: "norm(grad(electric_potential))"   # in place of rate
```

- `maximum` takes the place of `rate`; one of the two is required. `initial` is 0 by default. `scheme`
  and `coupling` do not apply and are refused beside it.
- After each accepted step, `y = max(y, expression)`. In the forms of its carrier it is read as
  `max(yⁿ, expression of the unknown field)`: Newton's method sees the field of the same step, with no lag.
- Generic, as the rest of ADR 0042: it also gives the highest temperature or stress of a run.
- It sees only the computed instants. A peak between two steps is missed, and the documentation says so.
- As for the others, it accumulates in transient steps; a quasi-static `electric_currents` is enough.

### 2. `model`: a law by name in a material property (core and modules)

```yaml
electrical_conductivity:
  model: electroporation_sigmoid
  initial: 0.1 S/m               # intact tissue
  permeabilized: 0.4 S/m         # all of it electroporated
  center: 600 V/cm               # field at half of the rise
  width: 30 V/cm                 # of the transition
  field: peak_field              # default: norm(grad(electric_potential))
```

(The numbers only show the form; they are of no tissue.)

- A module publishes laws in a new group of entry points, `omphys.property_models`: a name, the
  parameters with their units and bounds, and a pure function that returns an expression of ADR 0045.
- The core replaces the law by that expression **before** any check. From there on it is an ordinary
  expression: every reader of the property sees the same conductivity, and no formulation changes.
- `omphys-bio` publishes two laws, with `s` between 0 and 1 in
  `σ = initial + (permeabilized − initial)·s`:

  | Law | `s(E)` | Parameters |
  | --- | --- | --- |
  | `electroporation_sigmoid` | `1/(1 + exp(−(E − center)/width))` | `center`, `width` |
  | `electroporation_linear` | 0 below `reversible`, 1 above `irreversible`, linear between | `reversible`, `irreversible` |

- The sigmoid of the literature, `1/(1 + γ₁·exp(−(E − a)/b))`, is the same curve with
  `center = a + b·ln γ₁` and `width = b`. The guide gives the conversion.
- Both take an optional `temperature_coefficient` and `reference_temperature`, a factor
  `1 + α(T − T_ref)` on the whole conductivity.
- The manifest records the law, its parameters and the expression it became.

### 3. Results

- **Volumes:** by `region_integrals` on `peak_field`, as today. The guide has the lines for the volume above
  a reversible and an irreversible threshold; that is also the threshold damage of ADR 0032.
- **Survival:** the statistical model of Peleg and Fermi, `S = 1/(1 + exp((E − E_c(n))/A(n)))`, is an
  expression of `peak_field` with the user's `E_c` and `A` for their number of pulses. The guide shows
  it. We ship no values: the authors who brought it to tissue (Golberg and Rubinsky 2010) give theirs "for
  illustration purposes only", from cells in vitro.

### 4. Values of tissues

A tissue of the library gets a law only when the source of its values was read (RNF-04), with the pulses
they hold for (length, number, frequency) in the file. If none can be read, the library stays as it is and
the example gives its values as assumptions.

### 5. Verification (rule 6)

- **Coaxial electrodes:** with σ(\|E\|), the current is the same through every radius:
  `σ(E)·E = I/(2πrL)`. One scalar equation per radius gives the field, and its integral the voltage. This is an
  independent solution with a field that varies in space.
- **Method of manufactured solutions** with the sigmoid, degrees 1 and 2.
- **Memory:** a slab with the voltage up and then down: the conductivity stays at the value of the peak,
  exactly. The same with two pairs of electrodes, one after the other.
- **Energy:** the Joule heat is `U·I`, which shows that both physics see the same conductivity.
- Serial and with two processes.

### 6. Pull requests

1. `maximum` in the state variables (core).
2. `omphys.property_models` and the two laws (core and `omphys-bio`).
3. Example with two needles, guide and theory page. Closes RF-20.

## Alternatives considered

- **A physics `electroporation`** built on `electric_currents`, as `bioheat` is on heat: a single block to write,
  but the conductivity would be in the physics and the heating reads the material (see the constraint above).
  It would also bring a second electric physics to the add-on and the interface.
- **Only a guide, with the expressions written by hand:** no new code except `maximum`. It works, but
  the formula is repeated in each model, a sign error is not noticed, and the library cannot hold tissues.
- **Memory by an ODE with a very fast rate:** possible today, but it adds a time constant that means nothing
  and a stiff equation, and only approaches the maximum.
- **Iterating the field pulse by pulse outside the program:** the sequential method of the literature; the
  state variable does the same inside one run.
- **Pores from the membrane up to the tissue** (homogenised cells): research, and with parameters that few
  users have. The membrane of one cell stays possible by ADR 0042.

## Consequences

- RF-20 is complete with two small generic pieces in the core and no new physics.
- `model:` is a new way to write a property, so the format of the model file grows (optional; files keep
  their meaning). Other modules can publish laws in the same way.
- A material that names a law needs the module that publishes it; the message must say which one.
- A steep law (`width` much smaller than `center`) makes Newton's method work harder; the voltage may have to
  rise in steps.

## Not confirmed

- Which of the two constants of the literature's sigmoid is 8 and which is 10: two of the articles read
  disagree, and we could not open the one they cite (Sel et al., 2005).

Confirmed since (2026-12-26):

- `maximum` is solved without lag and with the order of the time scheme (pull request 456).
- The laws, with Newton's method: orders 2.06 and 3.11 for degrees 1 and 2 with the sigmoid; between coaxial
  electrodes, the current of the exact solution within 1e-5 with both laws; with the highest field in a slab,
  within 1e-10 (`modules/bio/tests/integration/test_electroporation_laws.py`).

## Sources read

- Golberg, A.; Rubinsky, B. (2010). A statistical model for multidimensional irreversible electroporation
  cell death in tissue. [PMC2839970](https://pmc.ncbi.nlm.nih.gov/articles/PMC2839970/). The text only: its equations are images.
- Mondal, N.; Dalal, D. C. (2022). A model for reversible electroporation to deliver drugs into diseased
  tissues. [arXiv:2208.01434](https://arxiv.org/html/2208.01434v1), equation 3 (the sigmoid).

## Questions to the author

1. **The law in the material, and not a new physics?** Suggestion: yes; the heating then always sees the same
   conductivity.
2. **`maximum` as a generic state variable of the core?** Suggestion: yes; it serves temperature and stress too.
3. **Survival of cells only as a guide**, with no parameters of ours? Suggestion: yes.
4. **Two laws to begin with**, sigmoid and linear? Suggestion: yes; any other curve can be written as an
   expression.

## Answers of the author (2026-12-26)

Jânio, 2026-12-26: "aceito as quatro escolhas da ADR da eletroporação". Yes to the four questions, as
suggested.
