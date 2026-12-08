# ADR 0011: Project name "Omphys"

- **Status:** Accepted (author's decision, 2026-12-08)
- **Date:** 2026-12-08

## Context

The project started under the provisional name `omphys`. "OpenSim" is an
established biomechanics package and "MPhys" an OpenMDAO multiphysics library,
so both were ruled out. On 2026-12-08 the GitHub repository was renamed to
`Omphys`, and `omphys` and `omphys-heat` were free on PyPI and conda-forge.

## Decision

The project is named **Omphys** (open, modular multiphysics). The display name
is "Omphys"; Python packages, imports, the CLI and the entry-point group stay
lowercase (`omphys`, `omphys-<module>`, `omphys_<module>`), as PEP 8 asks.

## Alternatives considered

- Keep the name provisional: every month of public history makes a rename more costly.
- Lowercase everywhere: valid, but the author chose the capitalised display name.

## Consequences

- No code rename is needed; the "provisional name" notices are removed.
- The GitHub Pages URL is case-sensitive: https://janioanselmo.github.io/Omphys/.
- Reserve `omphys` on PyPI and conda-forge at the first release.
