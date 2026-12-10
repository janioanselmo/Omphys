# Several species: consecutive reactions in a catalyst

In this tutorial you solve two species that react: A diffuses into a porous
catalyst and turns into B; B reacts on and diffuses back out. Each species is
one `species_transport` physics with its own field name, and the reaction
links them. You will read the model block by block, see the solve order that
`omphys validate` finds, run it, and compare both concentration profiles and
the molar flows with the closed form.

The model is `examples/species/consecutive_reactions/model.yaml` in the
repository. It needs only `omphys-species`; the theory is in
[Transport of a diluted species: several species](../theory/species-transport.md#several-species)
and the field names in ADR 0035. Read the
[reactive channel tutorial](species-reactive-channel.md) first if you have not.

## What you need

- Omphys with `omphys-species` and the FEM engine
  ([Getting started](getting-started.md)).
- [ParaView](https://www.paraview.org/) to look at the result.

Run every command from the repository root.

## What you will build

A catalyst slab, 1 mm from the surface exposed to the fluid ($x = 0$) to its
plane of symmetry ($x = L$), as a 1D model (per square metre of surface). Two
reactions run in it:

$$
A \xrightarrow{k_1 c_A} B \xrightarrow{k_2 c_B} \text{products},
$$

with $k_1$ = 4 × 10⁻³ 1/s and $k_2$ = 10⁻³ 1/s. The fluid holds A at
$c_0$ = 2 mol/m³ at the surface and sweeps B away ($c_B = 0$ there); nothing
crosses the plane of symmetry. A diffuses with $D_A$ = 10⁻⁹ m²/s, B with
$D_B$ = 5 × 10⁻¹⁰ m²/s. At steady state

$$
D_A c_A'' = k_1 c_A, \qquad D_B c_B'' = k_2 c_B - k_1 c_A .
$$

The first equation has A alone; B reads A through its production $k_1 c_A$.
With $m_i = \sqrt{k_i/D_i}$ ($m_1 L$ = 2, $m_2 L = \sqrt 2$) and
$\alpha = k_1 c_0 / \left(\cosh(m_1 L)\,(k_2 - D_B m_1^2)\right)$ = −2.12642 mol/m³,

$$
c_A(x) = c_0 \frac{\cosh m_1 (L - x)}{\cosh m_1 L}, \qquad
c_B(x) = \alpha \left[\cosh m_1 (L - x)
  - \cosh m_1 L \, \frac{\cosh m_2 (L - x)}{\cosh m_2 L}\right] .
$$

## 1. Read the model

```yaml
schema_version: 1
name: consecutive_reactions
description: Catalyst slab 1 mm deep, A -> B -> products, A fed and B removed at the surface.

geometry:
  space: 1d
  regions: [slab]
  # surface: the face exposed to the fluid; centre: the plane of symmetry (no condition:
  # impermeable for both species).
  boundaries: [surface, centre]
  source:
    primitive: interval
    size: [1 mm]
    sides: {surface: xmin, centre: xmax}

mesh:
  max_size: 0.01 mm
```

A 1D interval of 100 elements. Both species live on the same mesh.

```yaml
materials:
  catalyst:
    regions: slab
    properties:
      # Effective diffusivity of A in the porous catalyst; B gives its own below.
      diffusivity: 1e-9 m^2/s
```

The material holds one `diffusivity`; every species that gives none uses it.

```yaml
physics:
  a:
    type: species_transport
    field: c_a                      # the concentration of A, read by B
    discretization: {degree: 2}
    boundary_conditions:
      - {type: concentration, boundaries: surface, concentration: 2 mol/m^3}
    sources:
      - {type: reaction, rate_constant: 4e-3 1/s}          # A -> B consumes A at k1 c_A
```

The first species. `field: c_a` names its concentration. Without it, both
physics would solve a field called `concentration`, and B's expressions could
not say which one they mean. The `reaction` source is A's consumption,
$-k_1 c_A$.

```yaml
  b:
    type: species_transport
    field: c_b
    discretization: {degree: 2}
    boundary_conditions:
      - {type: concentration, boundaries: surface, concentration: 0 mol/m^3}   # swept away
    sources:
      - {type: diffusion, diffusivity: 5e-10 m^2/s}        # B diffuses slower than A
      - {type: reaction, rate_constant: 1e-3 1/s}          # B -> products, k2 c_B
      - {type: species_source, production_rate: {expression: "4e-3[1/s]*c_a"}}  # from A
```

The second species, with its own field `c_b`:

- `diffusion` gives B its own diffusivity, in place of the material's.
- `reaction` is B's own consumption, $-k_2 c_B$.
- `species_source` is B's production by the first reaction. Its expression
  reads `c_a`, A's field, by name; `[1/s]` gives the number its unit. The
  reaction $A \to B$ is therefore written twice, once on each side of the
  balance: as a consumption on A and as a production on B, with the same
  rate. Omphys does not tie the two together; a different constant on one
  side would break the mass balance without an error.

```yaml
studies:
  steady:
    steps:
      - type: stationary            # A is solved first, then B (B reads A; A reads nothing)

# Both concentrations across the slab (steady_a_probes.csv, steady_b_probes.csv).
probes:
  across: {line: {from: [0 mm], to: [1 mm], points: 5}}
```

A probe line samples both fields, every 0.25 mm.

## 2. Check the model

```bash
omphys validate examples/species/consecutive_reactions/model.yaml
```

```text
ok  examples/species/consecutive_reactions/model.yaml: model consecutive_reactions with 1 region(s), 2 physics, 1 study(ies)
    study steady, step 1: solves a, then b
      b reads c_a from a (source species_source: production_rate)
```

`omphys validate` finds who reads whom from the expressions: B reads `c_a`,
A reads nothing from B. So A is solved first, once, and then B with A's
result; no iteration is needed (one-way, ADR 0018). A reversible reaction
($B \to A$ too, a production on A that reads `c_b`) would make the two read
each other, and the step would solve them as a coupled group, iterated until
they agree.

## 3. Run it

```bash
omphys run examples/species/consecutive_reactions/model.yaml
```

```text
ok  examples/species/consecutive_reactions/model.yaml: 100 cells, 101 vertices
    a: Lagrange P2 elements
    b: Lagrange P2 elements
    a.c_a: 0.531604 to 2 mol/m**3
    b.c_b: 0 to 1.54637 mol/m**3
    a.molar_flow through surface: -3.85611e-06 mol/(m^2*s)
    a.molar_flow through centre: 0 mol/(m^2*s)
    b.molar_flow through surface: 2.68675e-06 mol/(m^2*s)
    b.molar_flow through centre: 0 mol/(m^2*s)
    a.c_a at probe across: 0.531604 to 2 mol/m**3 (5 points)
    b.c_b at probe across: 2.93887e-18 to 1.54637 mol/m**3 (5 points)
    coupling (steady, step 1): a, then b; segregated (tolerance 1e-06, at most 30 iterations, relaxation 1)
    results in examples/species/consecutive_reactions/results/consecutive_reactions
```

Every result carries its physics label (`a.`, `b.`) and its field name. A
`molar_flow` is positive where the species leaves: A enters through the
surface, B leaves through it, and nothing crosses the centre.

## 4. Read the results

```text
examples/species/consecutive_reactions/results/consecutive_reactions/
├── steady_a.xdmf, steady_a.h5        # c_a
├── steady_b.xdmf, steady_b.h5        # c_b
├── steady_a.bp, steady_b.bp          # the P2 fields at full order (ADIOS2)
├── steady_a_probes.csv, steady_b_probes.csv
└── manifest.json
```

One file per species, named after the physics label. The probe files:

```text
time [s],probe,index,x [m],c_a [mol/m**3]
0.0,across,0,0.0,2.0
0.0,across,1,0.00025,1.2505514378034637
0.0,across,2,0.0005,0.8203085441148125
0.0,across,3,0.00075,0.5994509897983638
0.0,across,4,0.001,0.5316044577813333
```

```text
time [s],probe,index,x [m],c_b [mol/m**3]
0.0,across,0,0.0,2.9388687501524713e-18
0.0,across,1,0.00025,0.9376137368990003
0.0,across,2,0.0005,1.3486486733135428
0.0,across,3,0.00075,1.5069312765910334
0.0,across,4,0.001,1.5463672176852443
```

A falls from 2 mol/m³ at the surface to 0.53 at the centre. B is zero at the
surface, where the fluid takes it, and peaks at the centre, where it cannot
escape: the catalyst holds more B (1.55 mol/m³) at its centre than A.

## 5. Open it in ParaView

1. *File → Open*, choose `steady_a.xdmf` and `steady_b.xdmf` with the *Xdmf3
   Reader S* (not the plain *XDMF Reader*, which crashes on these files).
   *Apply*.
2. A 1D field shows best as a line: select both and *Filters → Plot Data*.
   `c_a` falls and `c_b` rises from the surface to the centre; they cross
   near $x$ = 0.32 mm.

## 6. How it is verified

| Quantity | Closed form | Computed |
| --- | --- | --- |
| $c_A$ at 0.25, 0.5, 0.75 mm | 1.250551, 0.820309, 0.599451 mol/m³ | 1.250551, 0.820309, 0.599451 |
| $c_A$ at the centre | 0.531604 mol/m³ | 0.531604 |
| $c_B$ at 0.25, 0.5, 0.75 mm | 0.937614, 1.348649, 1.506931 mol/m³ | 0.937614, 1.348649, 1.506931 |
| $c_B$ at the centre | 1.546367 mol/m³ | 1.546367 |
| `molar_flow` of A, surface: $-D_A c_0 m_1 \tanh m_1 L$ | −3.856110 × 10⁻⁶ mol/(m²·s) | −3.856110 × 10⁻⁶ |
| `molar_flow` of B, surface: $D_B\,\alpha\,(-m_1 \sinh m_1 L + m_2 \cosh m_1 L \tanh m_2 L)$ | +2.686753 × 10⁻⁶ mol/(m²·s) | +2.686753 × 10⁻⁶ |

P2 elements on 100 cells agree with the closed form to the six digits shown
(the flows to 3 parts in 10¹⁰). The two flows also balance: of the
3.856 × 10⁻⁶ mol/(m²·s) of A that enters, all turns into B, and
2.687 × 10⁻⁶ of that B leaves; the difference, 1.169 × 10⁻⁶ mol/(m²·s), is
the B the second reaction consumes inside the slab.

The test `modules/species/tests/integration/test_species_example.py` runs this
example and checks these numbers. Several species are also verified with
manufactured solutions, steady and transient, one-way and as a coupled group
([verification](../theory/species-transport.md#verification)).

## Try next

- Add the reverse reaction $B \to A$ at 10⁻³ 1/s: a `species_source` on A
  with `production_rate: {expression: "1e-3[1/s]*c_b"}`, and one more
  `reaction` of 10⁻³ 1/s on B. Now each species reads the other, and
  `omphys validate` says so:

  ```text
      study steady, step 1: solves a + b; coupled: a + b, segregated (tolerance 1e-06, at most 30 iterations, relaxation 1)
        a reads c_b from b (source species_source: production_rate)
        b reads c_a from a (source species_source: production_rate)
  ```

  The run iterates the pair to agreement (`10 iteration(s) in 1 solve(s)`);
  less A is consumed (0.754 mol/m³ left at the centre) and less B builds up
  (1.307 mol/m³).
- Make the study transient: `- type: transient` with
  `span: {end: 30 min, step: 30 s}`, and an initial value in each physics,
  keyed by its field name: `initial: {c_a: 0 mol/m^3}` on A,
  `initial: {c_b: 0 mol/m^3}` on B (`initial: {concentration: ...}` is
  refused once the field is renamed). After 30 minutes A has reached its
  steady profile (0.53158 mol/m³ at the centre) while B, slower, is still
  building up (1.492 of its 1.546 mol/m³).
- A third species C, produced by the second reaction, is one more physics
  with `field: c_c` and a `species_source` reading `c_b`; the solve order
  becomes A, B, C.
