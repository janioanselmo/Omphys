# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Monorepo skeleton: `core/` (package `omphys`) and `modules/heat/` (package `omphys-heat`).
- DDD/hexagonal layers with architecture rules enforced by import-linter.
- Module system: `ModuleManifest`, `ModuleRegistry`, discovery through the
  `omphys.modules` entry-point group, `omphys modules` command.
- Tooling: uv workspace, Ruff (PEP 8), mypy strict, pytest, pre-commit, GitHub Actions.
- Documentation skeleton (Sphinx + MyST, Diátaxis), architecture document and ADRs 0001–0009.
- `Quantity` value object: explicit units parsed with pint and stored in SI, with
  absolute/difference temperatures and dimension checks (ADR 0005, ADR 0010).
- `Identifier` value object for naming model entities.
- `UnitError` domain error.
- ADR 0011: the project is named Omphys (packages stay `omphys`).

### Changed

- ADRs 0005, 0007 (BSD-3-Clause) and 0010 accepted.
- Repository renamed to `janioanselmo/Omphys`.
