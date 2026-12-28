# omphys-rf (in development)

Physics module of [Omphys](https://github.com/janioanselmo/Omphys): **time-harmonic
electromagnetic waves**. Type `PHYSICS`; depends on no module. Decision: ADR 0072.

**Not released yet.** It is in the repository only, and its options may still change.

Status: `electromagnetic_waves`, fields `electric_field_real` and `electric_field_imag` (V/m, peak
values, time factor e^(+jwt)) at one `frequency`, 3D, stationary steps, and transient ones with a
temperature that the material reads; derived field
`electric_field_norm`, and with losses `dissipated_power_density` (W/m3) and `dissipated_power` (W) per
region. Nedelec elements of the first kind: `discretization: {degree: 2}` (the
default) or 1.

- Material: `relative_permittivity`, `dielectric_loss`, `electrical_conductivity` (S/m),
  `relative_permeability`; constant or varying in space, and the first three also tables or expressions
  of the temperature.
- Conditions: `perfect_electric_conductor`, `perfect_magnetic_conductor`, `port` (TE10 of a
  rectangular guide, with S-parameters), `absorbing` (first order) and `surface_impedance` (a metal
  with losses). Every outer boundary needs one.
- Source: `current_density` (A/m2, real and imaginary parts by component).
- Open space: `matched_layer` (also under `sources`) says which regions around the others absorb the
  wave at any angle.

The coupling `electromagnetic_heating` of `omphys-multiphysics` puts the losses, those of the walls too, into a temperature; its
tests are here (`test_rf_heating*.py`).

Status: `cavity_modes`, field `electric_field` (V/m): natural frequencies and fields of a closed cavity, 3D,
`eigenfrequency` steps, with the quality factor of small losses. Materials: those of the waves. Conditions:
`perfect_electric_conductor`, `perfect_magnetic_conductor`, `surface_impedance`.

How to write a model: `docs/how-to/model-a-waveguide.md`.

## Layout (ADR 0008)

| Item | Where |
| --- | --- |
| Manifest | `src/omphys_rf/manifest.py` |
| Declarative physics description (domain) | `src/omphys_rf/domain/electromagnetic_waves.py`, `cavity_modes.py` |
| Weak form (FEniCSx) | `src/omphys_rf/infrastructure/fenicsx/formulation.py` |
| Ports and S-parameters | `src/omphys_rf/infrastructure/fenicsx/ports.py` |
| Absorbing boundaries and walls | `src/omphys_rf/infrastructure/fenicsx/boundaries.py` |
| Cavity modes | `src/omphys_rf/infrastructure/fenicsx/cavity.py` |
| Matched layers | `src/omphys_rf/infrastructure/fenicsx/layers.py` |
| Real and imaginary parts as two blocks (core) | `core/src/omphys/infrastructure/fenicsx/complex_forms.py` |
| Theory page | `docs/theory/electromagnetic-waves.md` (main docs) |
| Tests | `tests/` (unit), `tests/integration/` (FEM) |
