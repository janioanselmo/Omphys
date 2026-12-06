# omphys-bio (planned, phase 3)

Application module (`ModuleKind.APPLICATION`): biomedical engineering.

- Pennes bioheat (blood perfusion and metabolic heat on top of `heat_transfer`).
- Arrhenius thermal damage, with perfusion stopping in coagulated tissue.
- Electroporation: field-dependent electrical conductivity.
- Tissue library with properties, units, validity ranges and references.
- Examples: radiofrequency ablation, irreversible electroporation.

Depends on: `heat`, `electric`, `multiphysics`.

Planned verification: Pennes 1D steady analytical solution; cross-comparison
with a COMSOL reference case from the author's thesis; published ablation lesion volumes.
