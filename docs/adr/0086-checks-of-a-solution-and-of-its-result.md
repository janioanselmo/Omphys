# ADR 0086: Checks of a solution and of its result

- **Status:** Accepted (by the author, 2026-12-31)
- **Date:** 2026-12-31
- **Tickets:** `RESULT_SANITY_CHECKS`, `SOLID_DEGREE_IN_FILES`, `ANGLE_BARE_NUMBER`
- **Relates to:** ADR 0020 (contacts), ADR 0052 (periodic sides), ADR 0027 (what a module declares),
  ADR 0048 (orientation)

## Context

A solver that converges answers the equations as they were written. An analysis of 2026-12-30 ran models
with the mistakes a person makes, and most ended with "ok", exit code 0 and no note:

| Model | Result |
| --- | --- |
| Heat, a flux and nothing else, stationary | 10¹⁴ K |
| Two plates 1 µm apart, one of them with a flux only | 5·10¹⁵ K |
| Electric currents or species, a flux and nothing else | −94 kV; −4·10²¹ mol/m³ |
| A temperature of −300 °C | −26.85 K |
| A beam with its modulus in MPa instead of GPa | bends by 80 % of its length |
| Water in a pipe at a Reynolds number of 100 000, laminar | a parabolic profile |
| A thermal shock on a coarse mesh | 19 K below its data |
| `orientation: {angle: 45}` | read as 45 rad |

The first three have no single solution: the matrix is singular, and the number is the round-off of
its last pivot. The solid already refuses that (a rigid motion that nothing stops). The others have a
solution, of a problem that no longer describes anything.

## Decision (by the author, 2026-12-30)

**No single solution: the run refuses it.** A stationary step of heat, bioheat, electric currents,
species or `pde` stops, before it solves, if fluxes and sources alone act on a connected part of the
domain. The message names the region, or the piece of it, and what to give. A transient step does the
same with a physics that stores nothing (decided on 2026-12-31): electric currents are solved again at
each instant, so an instant is as undetermined as a stationary step. A physics with storage has the value
it starts from, and is left alone.

**A result out of its physics: the run ends, with a note.** On the terminal and in the manifest.

**An angle without a unit** keeps its meaning (radians), and `omphys validate` warns of it.

A note that is wrong teaches a person to ignore the next one: a rule says nothing where it cannot be
sure.

## Design

### The level of a field

A physics says that it wants the check, and the words of the advice, in one attribute of its interface:
`level_advice="a temperature, convection or radiation"`. The core does the rest, with no list of the conditions that
count, because a list would be wrong for a source that reads the field, a coupling or a weak form that a
person wrote.

A *part* is what the mesh joins by a vertex, plus what contacts and periodic sides join. It is held if a
degree of freedom of it is prescribed. Where that is not so, the residual $R(u; v)$ is asked, in symbols:

- $\partial_u R(u; v)[w]$ with $w$ constant in the part: does anything act on the *value* of the field?
- $\partial_u R(u; w)$: does the balance of the part depend on the field?

If either is zero, the Jacobian is singular for every $u$. The second is needed: with a conductivity
$k(T)$ the first is not zero, and a species in a closed flow $\nabla \cdot (c \mathbf{u})$ also keeps any
amount. UFL answers both, with the gradient of $w$ taken as zero: nothing is compiled or assembled. In a monolithic group only the second counts, and only if it reads no unknown of
the other members.

It cannot refuse a part that is held: what it finds zero is zero in symbols. It can miss a loose
one, when the terms cancel only in number: two surfaces that radiate only to each other, or a periodic
condition with the opposite sign (which holds the level by itself). Those runs are as before.

In a transient step a coefficient that is zero at the start may not be so later: an absorption that an
expression of time or an event turns on, a value from a co-simulation. There only the constants of the
model file count as zero (`FenicsxContext.constant`), and anything else holds the part. The type of a
condition does not change during a step, so an electrode with a potential holds its part throughout,
switched or not (ADR 0069).

### The rules about a result

`PhysicsInterface.result_rules`: functions of the model, the setup, the step and a `SolvedField`, that return
texts. The core gives them the range of the field over every instant that was written, and, only if a rule
asks, sizes and averages (`FieldMeasures`) that numpy works out from the corners of the cells, with no
form to compile. The module writes the rule and its limit; two that several physics share are in the
core and know only units and equations.

| Rule | Physics | Says something when | Why this limit |
| --- | --- | --- | --- |
| Absolute zero, given (`validate`) | heat, bioheat, reference temperature of the thermal expansion | a constant or a table goes below 0 K | no margin needed |
| Absolute zero, computed | heat, bioheat | below 0 K by 0.1 % of the range | the margin is round-off; silent for a difference of temperature (a periodic condition with the opposite sign) |
| Out of its data | heat, species | 5 % of the range of its data, with no source, flux or coupling | P2 elements that resolve a shock pass it by 1 to 2 % |
| Reynolds number | laminar flow with inertia | above 2300, where at least half of the outer surface is a wall | the usual limit of a pipe, on the mean speed and the hydraulic diameter $4V/S$; lowest density and highest viscosity |
| Large displacement | `linear_elastic` | the displacement varies by 10 % of the longest side | the tip of a cantilever is then off by less than 1 % |
| Large strain | `linear_elastic` | a mean of 5 % in a region | above the elastic limit of any metal |
| Degree 1 | solid | always | −37 % to −76 % in the deflection of a beam |

The rule of the maximum principle is silent with anything that is not known to keep the field within
its data: a flux, a source, a coupling, an expression, a co-simulation, and the transport of a species,
since what a flow brings to a closed wall stays there. A flow around a body gets no Reynolds number: its
length is not $4V/S$, and its limit is another.

### The angle

A number alone is reported if it is more than a turn (2π) or a whole number other than zero: nobody writes 5 rad, and
0.7854 is what a person who means radians writes. 1.5 deg written as `1.5` is not seen.

## Alternatives considered

- **To refuse in `omphys validate`**, from the list of conditions: it does not know the parts, so it would miss
  the gap, and it would refuse a source that reads the field.
- **To look at the size of the result** (10¹⁴ K): the round-off gives any number, −94 kV or 300 K.
- **To ask the solver for a null pivot**: the tolerance depends on the scales, and the matrix is already
  factorised.
- **Forms for the averages**: 1 to 5 s to compile, for a few numbers that need two digits.
- **To warn of every angle without a unit**: a file that says 0.7854 is right.

## Consequences

- A model that ended with a meaningless field now stops with a message. That includes a transient step whose
  currents balance, where the gradient of the potential was right and only its level was not: fix the
  potential of one boundary or interface. **Decided by the author on 2026-12-31;** the first decision left
  transient steps out.
- The electroquasistatic formulation (ADR 0044) is not refused in a transient step, although what it stores
  depends on the gradient of the potential only, so the level is the one that round-off gives.
- A new physics with a scalar field should give `level_advice`, and each physics the limits of its model in
  `result_rules`.
- The result of `electrostatics` is not checked: with `floating` conductors its own rules decide.
