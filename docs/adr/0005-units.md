# ADR 0005: Explicit units with pint, SI inside the domain

- **Status:** Accepted (author's decision, 2026-12-08)
- **Date:** 2026-12-06

## Context

Unit mistakes (mm vs m, mS/cm vs S/m, °C vs K) are among the most common and
least visible errors in simulation.

## Decision

Every physical quantity enters with an explicit unit, parsed with pint, and is
converted to SI at the domain boundary through a `Quantity` value object.
Temperatures given in °C are converted as absolute values, not differences,
unless the field is declared as a difference.

## Alternatives considered

- Implicit SI everywhere: simpler, and the source of exactly the errors we want to prevent.

## Consequences

`pint` becomes a core dependency. Phase 1 must decide whether the domain may
import pint (it is a pure library) and update the import-linter contracts
accordingly. Docstrings state the SI unit of every parameter.
