# Theory manual

Each physics gets a page with the strong form, the weak form, the assumptions,
the validity limits, the verification and the references. This is what a paper
reviewer or a thesis committee reads. The headline numbers of every module, and where not to use it, are in
[Accuracy and limits](../reference/accuracy.md).

```{toctree}
:maxdepth: 1

heat-transfer
electric-currents
electrostatics
electromagnetic-waves
solid-mechanics
species-transport
reaction-kinetics
laminar-flow
pde
multiphysics
bioheat
electroporation
battery-cells
anisotropy
```

[Heat transfer](heat-transfer.md) (module `omphys-heat`) is the reference page:
the level of detail expected from every module.

[Anisotropic material properties](anisotropy.md) is shared by the modules whose
conductivity, permittivity or diffusivity may be a tensor (ADR 0048).
