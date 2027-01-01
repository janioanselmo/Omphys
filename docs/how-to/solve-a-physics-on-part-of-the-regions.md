# Solve a physics on part of the regions

Some physics live only in part of a model: the current flows in the
conductors and not in the plastic around them, the species diffuses in a gel
and not in its container. List the regions under `physics.<label>.regions`
and `omphys run` solves that physics on a sub-mesh of them (ADR 0025). Before,
the workaround was to give the other regions a tiny conductivity; the result
leaked through the cut and the matrix got badly scaled.

## Restrict the physics

Three layers in 1D, the current in the middle one only:

```yaml
geometry:
  space: 1d
  regions: [left_insulator, conductor, right_insulator]
  boundaries: [start, end]
  interfaces:
    anode: {between: [left_insulator, conductor]}
    cathode: {between: [conductor, right_insulator]}
  source:
    primitive: interval
    layers: {left_insulator: 10 mm, conductor: 20 mm, right_insulator: 30 mm}
    sides: {start: xmin, end: xmax}
materials:
  metal: {regions: conductor, properties: {electrical_conductivity: 2000 S/m}}
  plastic:   # no electrical conductivity needed here
    regions: [left_insulator, right_insulator]
    properties: {thermal_conductivity: 0.2 W/(m*K)}
physics:
  electric:
    type: electric_currents
    regions: [conductor]
    boundary_conditions:
      - {type: electric_potential, boundaries: anode, electric_potential: 5 V}
      - {type: ground, boundaries: cathode}
```

Materials need the physics' properties only in its regions, and sources must
lie in them.

## Put conditions on the edge of the regions

The physics sees three kinds of faces on its edge:

- **Outer boundaries** of the model under its regions take any condition meant
  for outer boundaries. The whole boundary must lie under the regions: one
  that is partly under another region stops the run with the fraction found
  (`boundary top touches its regions (left) on only 75 % of its area`).
  Restrict it with a selector in `geometry.source`, or split it.
- **Interfaces with one side in the regions** (`anode` and `cathode` above) are
  outer faces for this physics: they take the same conditions as outer
  boundaries, with the normal pointing out of the regions.
- **Cut faces**, between the regions and the others but not declared as an
  interface, are insulated (no flux of the physics). Declare the interface to
  put a condition there.

## Read the results

`omphys run` prints a line per restricted physics:

```text
    physics electric on regions conductor only (10 cells); cut faces 0 faces, insulated
```

The cut area is in m² in 3D and on axisymmetric models, in m per metre of
depth in 2D, and is a count of faces in 1D (unit `faces`). The output files
hold only the sub-mesh. A probe point outside it is left empty in the CSV file, with a note:

```text
    probe across: 8 of 13 point(s) outside the regions of physics electric
    (conductor); electric_potential is left empty there
```

Boundary quantities (heat flow, current, reaction forces) are reported on the
outer boundaries and one-sided interfaces of the physics. `manifest.json`
records the regions, cells, unknowns, cut area and one-sided interfaces under
`engine.subdomains`.

## Coupling physics on different regions

- Two physics on the **same** regions share one sub-mesh and couple as on the
  whole mesh (Joule heating with both in the conductor).
- A physics on part of the regions may be coupled with, or read the field of, a
  physics on **every** region (ADR 0025, PR 3): for example electric currents
  only in a wire and heat in the wire and its insulating sleeve. The Joule
  source of the potential (on the wire's sub-mesh) heats the temperature (on
  the whole mesh), and a conductivity tabulated in the temperature reads the
  whole-mesh temperature in the wire. Both `coupling_strategy: segregated` and
  `monolithic` work. A coupling's regions default to where both physics apply.
- Two physics on two **different** parts of the regions, neither on every
  region, cannot read each other's field yet: put one of them on every region.
- Contact resistance (a condition that breaks the field on an interface) works
  inside a physics on part of the regions: the continuity groups are made of
  its regions only. Its limits are those of the whole mesh
  ([contact resistance](../reference/model-physics.md#contact-resistance)).
- Surface-to-surface radiation works on a sub-domain.

See [Physics on part of the regions](../reference/model-physics.md#physics-on-part-of-the-regions)
for the rules `omphys validate` checks.
