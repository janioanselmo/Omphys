# ADR 0094: Material tables at one temperature, when the model does not calculate it

- **Status:** Accepted (by the author, 2027-01-02)
- **Date:** 2027-01-02
- **Ticket:** `LIBRARY_STEEL_WITHOUT_TEMPERATURE`
- **Relates to:** ADR 0018 (fields read from other physics), ADR 0024 (fields out of a table), ADR 0036 (forms from
  the schema)

## Context

A beam of `metals/carbon_steel_aisi_1020` was refused: its Young's modulus is a table in the temperature, and a model
with a solid alone has nothing that calculates one. It is what a beginner picks for a beam, and the answer was to copy
a number out of the library by hand.

## Decision

Jânio, 2027-01-02: *"sim, pode seguir com o campo opcional, 20 °C de padrão"*.

**In a model that does not calculate the temperature, a property tabulated in it has its value at 20 °C. The optional
`material_temperature` of a physics gives another temperature.** It holds for every physics and every property
tabulated in `temperature`; the core names none of them.

- **Nothing changes where the temperature is calculated.** Then the tables follow it, and `material_temperature` is
  refused, not ignored. A solved field in kelvin under another name, a global variable called `temperature` and a
  temperature from another program count too: a table that does not find its field there is refused, as before.
- **One region has one temperature.** Two physics that read tables in the same region at different temperatures are
  refused. So are a physics and a coupling that reads the same material for another one.
- **Out of the table:** up to 10 K from its end, the value at the end is used, and the note says so; the 10 K are
  those already used for a value given at one temperature. Farther, the model is refused, with the range of the
  table. Without the 10 K, Inconel 718, whose tables start at 21.1 °C, would be refused at 20 °C.
- **Out of `valid_for`,** with the same 10 K, is a warning. A constant is compared with it only when
  `material_temperature` is given, because otherwise nobody said the temperature.
- **It is never silent.** `omphys validate` and the run say each value and its temperature in a note, and
  `manifest.json` lists them under `held_properties`.
- **Only tables in the temperature.** A table in another field and an expression that reads `temperature` still need a
  physics that solves it.

The model resolves the values when it is built (`SimulationModel.held_properties`, given by `material_of`), so the
physics and the solver see constants. This only adds to the model file, so its version does not change: every model
affected was refused before.

## Alternatives considered

- **`reference_temperature`:** it already means other things, the temperature without stress of `thermal_expansion` and
  that of a law of `bio`.
- **A value for the whole model, or for each material:** two parts at two temperatures would need the first to be
  repeated, and a library material would need an entry of its own. In the physics, the form shows it where the error was.
- **A parameter declared by each physics:** every module would declare the same one.
- **Hold the end of the table at any distance, with a warning,** as a run does when a solved field leaves it: here the
  temperature is known before the run, so there is a better answer than a value known to be wrong.

## Consequences

- A tissue of the library is read at 20 °C too, and not at 37 °C, in a model with no heat: give
  `material_temperature: 37 degC`.
- A run that solves the temperature and one that does not may differ: the second one has the properties of one
  temperature.
