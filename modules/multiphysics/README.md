# omphys-multiphysics (planned, phase 2)

Coupling module (`ModuleKind.COUPLING`): terms that link physics modules, so that
physics modules never depend on each other.

| Coupling | From → to | Depends on |
| --- | --- | --- |
| Joule heating | electric → heat | heat, electric |
| Thermal expansion | heat → solid | heat, solid |
| Temperature-dependent properties | heat → any | heat |
| Thermal damage (Arrhenius) | heat → material state | heat |

Monolithic and segregated (fixed-point) strategies (RF-23).
