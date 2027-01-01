# Model an anisotropic material

A printed circuit board conducts heat far better along its copper layers than
through them; a fibre ply conducts along its fibres. Give such a property by its
principal values along the material's own axes and place those axes with an
`orientation` (ADR 0048). The full reference is in
[Model file: anisotropic material properties](../reference/model-materials.md#anisotropic-material-properties);
the theory (rotation, weak form, boundary conditions, verification) is in
[Anisotropic material properties](../theory/anisotropy.md).

## A ply at 30 degrees

A 2D section of a ply, 40 mm x 10 mm, whose fibres run at 30 degrees from x. The
left edge is held at 80 °C, the right edge at 20 °C, the top and bottom are
insulated:

```yaml
schema_version: 1
name: ply_30
description: A fibre ply whose fibres run at 30 degrees, heated on one edge.

geometry:
  space: 2d
  regions: [ply]
  boundaries: [hot, cold, faces]
  source:
    primitive: rectangle
    size: [40 mm, 10 mm]
    sides: {hot: xmin, cold: xmax, faces: [ymin, ymax]}

mesh:
  max_size: 1 mm

materials:
  cfrp:
    regions: ply
    orientation: {angle: 30 deg}      # local axis 1 (the fibres) from x towards y
    properties:                       # illustrative values
      thermal_conductivity:
        principal: ["5 W/(m*K)", "0.6 W/(m*K)"]   # along, across the fibres

physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: 80 degC}
      - {type: temperature, boundaries: cold, temperature: 20 degC}
      # faces: insulated, n . K grad(T) = 0 (not dT/dn = 0: heat runs along the fibres)

studies:
  main:
    steps: [{type: stationary}]

probes:
  middle: {point: [20 mm, 5 mm]}
```

Run it with `omphys run ply_30.yaml`. The isotherms lean along the fibres, and the
`heat_flow` through `hot` and `cold` is that of the conductivity
`K = R diag(5, 0.6) R^T` (the manifest lists `K` in SI under
`anisotropic_materials`).

## Variations

- **Through the thickness of a board** (3D): `principal` takes three values and
  `orientation` takes axes, e.g. `{axes: {e1: [1, 0, 0], e2: [0, 1, 0]}}` for a
  board in the xy plane; leave `orientation` out when the axes are the model's.
- **Two plies of one material** (a ±45° laminate): two `materials:` entries with
  the same `principal` values (or the same `library` material) and different
  `orientation`.
- **A full matrix** measured in the model's axes: `tensor:` with the 2 x 2 or
  3 x 3 symmetric matrix instead of `principal`.
- **A fibre field**: axes or an angle given as expressions of the coordinates,
  e.g. `{angle: {expression: "atan2(y, x)"}}` for fibres wound around the origin.
- **A value that depends on the temperature**: any principal value may be a
  `table` or an `expression`, e.g.
  `{table: {temperature: ["300 K", "400 K"], value: ["5 W/(m*K)", "6 W/(m*K)"]}}`;
  the problem is then solved by Newton's method.

The same forms work for `electrical_conductivity` (electric currents, Joule
heating `E . sigma E`), `relative_permittivity` (electrostatics) and `diffusivity`
(species).
