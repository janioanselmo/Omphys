# Compute a capacitance matrix

The Maxwell capacitance matrix of a set of conductors comes out of an
`electrostatics` model (ADR 0049) when its conditions name **terminals**. Theory,
outputs and verification: [Electrostatics](../theory/electrostatics.md#capacitance-matrix).

## 1. Leave the conductors out and name their surfaces

Mesh the dielectric only (or leave the metal regions out of the physics'
`regions`, ADR 0025); each conductor's surface is a boundary. Two wires in a
grounded box, per metre of depth (`two_wires.yaml`):

```yaml
schema_version: 1
name: two_wires
geometry:
  space: 2d
  regions: [air]
  boundaries: [box, wire_1, wire_2]
  source:
    shapes:
      board: {primitive: rectangle, size: [10 mm, 6 mm]}
      left: {primitive: disk, radius: 0.5 mm, center: [3.5 mm, 3 mm]}
      right: {primitive: disk, radius: 0.5 mm, center: [6.5 mm, 3 mm]}
    regions:
      air: {difference: [board, {union: [left, right]}]}
    boundaries:
      box: [board.xmin, board.xmax, board.ymin, board.ymax]
      wire_1: [left.outer]
      wire_2: [right.outer]
mesh: {max_size: 0.15 mm}
materials:
  air: {regions: air, properties: {relative_permittivity: 1}}
physics:
  es:
    type: electrostatics
    discretization: {degree: 2}
    boundary_conditions:
      - {type: electric_potential, boundaries: wire_1, electric_potential: 1 V, terminal: w1}
      - {type: ground, boundaries: wire_2, terminal: w2}
      - {type: ground, boundaries: box}            # grounded shield: not a terminal
studies:
  main: {steps: [{type: stationary}]}
```

## 2. Give each conductor a condition and a terminal name

In the model above, each wire's condition carries a `terminal` name (`w1`, `w2`);
the box's does not.

`terminal` is accepted by `electric_potential`, `ground` and
`floating_potential`. Conditions with the same name form one terminal (a
conductor whose surface is split into several boundaries, or several conditions).
The values of the conditions do not matter for the matrix (each terminal is set to
1 V in turn); they still give the ordinary solution of the model.

What happens to the conductors that are **not** terminals:

| Condition | In the capacitance solves |
| --- | --- |
| `electric_potential`, `ground` | held at 0 V (a grounded shield); the row sums are the capacitances to it |
| `floating_potential` | floating and uncharged; its potential is eliminated |

Name the enclosing conductor too (`terminal: box`) to get the full matrix, whose
rows then add up to zero.

## 3. Run and read the results

```console
$ omphys run two_wires.yaml
```

- `results/two_wires/main_es_capacitance_matrix.csv`:

  ```text
  row,w1 [F/m],w2 [F/m]
  w1,2.9387...e-11,-5.9305...e-12
  w2,-5.9305...e-12,2.9387...e-11
  ```

- `manifest.json`, `engine.matrices`: the same values with `symmetry_error`,
  `mutual_capacitance` (−C_ij), `ground_capacitance` (row sums), the terminals and
  their boundaries and, for two terminals, `two_terminal_capacitance`, the
  capacitance seen between them with everything else as it is.

The units follow the model: F in 3D and `2d_axisymmetric` (the full
revolution), F/m on plane 2D models, F/m² in 1D.

## Check the result

- `symmetry_error` should be at round-off (1e-15 to 1e-13); the matrix is
  symmetric by construction.
- Refine the mesh (or raise the degree) and compare: round conductors are
  polygons in the mesh, so the error falls as h² with P2 (a plane coaxial line
  0.4 mm → 0.2 mm: 9.2e-3 → 2.4e-3).
- A conductor needs a path through the dielectric to a terminal or a fixed
  potential, and the permittivity may not read the potential or the time.
