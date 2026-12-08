# ADR 0010: pint may be imported by the domain's shared kernel

- **Status:** Accepted (author's decision, 2026-12-08)
- **Date:** 2026-12-08

## Context

ADR 0005 makes every physical quantity carry an explicit unit, parsed with pint
and converted to SI at the domain boundary, and leaves open whether the domain
may import pint. The domain must stay pure (ADR 0006): no I/O, no FEM engine,
no mesher, no CAD.

## Decision

pint is allowed in the domain, but only inside the shared kernel
(`omphys.domain.shared`). There, the `Quantity` value object parses a unit once
and stores a plain SI float plus its SI base unit as text; no pint object
leaves the shared kernel. An import-linter contract forbids pint in every other
domain context, in the application layer and in the modules' domains.

## Alternatives considered

- **Convert units in the application layer and keep the domain unit-free:** the
  domain could then be built with wrong units (a value in mm stored as m) and
  could not check dimensions itself, which defeats ADR 0005.
- **Let pint quantities flow through the whole domain:** convenient, but every
  context would depend on pint's API and its arithmetic cost, and offset units
  (°C) would leak everywhere.
- **Write our own unit parser:** pint is pure Python, mature and well tested;
  rewriting it adds risk without benefit.

## Consequences

- `pint` is a runtime dependency of the core.
- pint is pure Python with no I/O at import time, so the domain stays testable
  without the FEM stack.
- A lone `degC` or `degF` is an absolute temperature unless the caller passes
  `difference=True`; inside a compound unit (`J/(kg*degC)`) the degree is a
  difference, as pint already does.
- Other contexts check dimensions through `Quantity.has_dimension_of` and
  `Quantity.require_dimension`, never through pint directly.
