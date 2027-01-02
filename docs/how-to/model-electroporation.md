# Model the electroporation of a tissue

A strong electric field opens pores in the membranes of cells. The conductivity of the tissue rises,
often several times, which changes the field itself, and it stays high after the pulse. This guide
writes that in a model of `electric_currents`, and gets the volume of tissue above a threshold and the
fraction of cells that survive. The equations and their limits are in
[Electroporation of tissue](../theory/electroporation.md), and a whole 3D model, compared with measured
currents, in `examples/bio/electroporation_needles`. For several tissues, one of them anisotropic, see
`examples/bio/electroporation_tumor`: a tumor under the skin between two plates.

You need `omphys-electric`, for the field, and `omphys-bio`, which publishes the two laws of the
conductivity.

## A minimal model

The cross-section of a tissue with two needles, at 500 V and then at 200 V:

```yaml
schema_version: 2
name: two_needles
description: Cross-section of a tissue between two needles, at 500 V and then at 200 V.

parameters: {E_c: 800 V/cm, A_c: 100 V/cm}       # of the survival curve

geometry:
  space: 2d
  regions: [tissue]
  boundaries: [anode, cathode]
  source:
    shapes:
      disc: {primitive: disk, radius: 15 mm}
      left: {primitive: disk, radius: 0.5 mm, center: [-3 mm, 0 mm]}
      right: {primitive: disk, radius: 0.5 mm, center: [3 mm, 0 mm]}
    regions: {tissue: {difference: [disc, {union: [left, right]}]}}
    boundaries: {anode: left.outer, cathode: right.outer}

mesh:
  max_size: 1 mm
  refinements:
    needles: {boundaries: [anode, cathode], size: 0.1 mm, transition: 5 mm}

materials:
  tissue:
    regions: tissue
    properties:
      electrical_conductivity:                   # numbers that only show the form, of no tissue
        model: electroporation_sigmoid
        initial: 0.1 S/m                         # intact
        permeabilized: 0.4 S/m                   # all of it electroporated
        center: 600 V/cm                         # field at half of the rise
        width: 50 V/cm                           # of the transition
        field: peak_field                        # the memory, below

physics:
  electric:
    type: electric_currents
    discretization: {degree: 2, quadrature_degree: 4}
    boundary_conditions:
      - {type: ground, boundaries: cathode}
      - type: electric_potential
        boundaries: anode
        electric_potential: {table: {time: [0 s, 1 s, 2 s], value: [0 V, 500 V, 200 V]}}

state_variables:
  peak_field:
    physics: electric
    unit: V/m
    maximum: "norm(grad(electric_potential))"

studies:
  pulses:
    steps:
      - {type: transient, span: {end: 2 s, step: 1 s}}

output:
  boundary_series: true                          # the current at every instant
  region_integrals:
    reversible: {expression: "if(peak_field > 400[V/cm], 1, 0)", physics: electric}
    irreversible: {expression: "if(peak_field > 800[V/cm], 1, 0)", physics: electric}
    survival:
      expression: "1/(1 + exp((peak_field - E_c)/A_c))"
      operation: mean
      physics: electric
```

```bash
omphys validate two_needles.yaml
omphys run two_needles.yaml
```

`pulses_electric_boundaries.csv` has the current of each instant, per metre of depth: 161 A/m at 500 V
and 64.6 A/m at 200 V. The second is 200/500 of the first: the tissue keeps the conductivity of the 500 V
pulse. `pulses_electric_regions.csv` has the areas, 52.4 mm² above 400 V/cm and 7.3 mm² above 800 V/cm, the
same at both instants, and the mean survival, 98.2 %.

## Write the law

| `model` | The conductivity rises | Its own values |
| --- | --- | --- |
| `electroporation_sigmoid` | as a sigmoid | `center`, the field at half of the rise; `width`, of the transition |
| `electroporation_linear` | in a straight line between two fields | `reversible`, where it starts; `irreversible`, where it ends |

Both take `initial` and `permeabilized`, and an optional `temperature_coefficient` with its
`reference_temperature`. Every physics that reads the conductivity gets the same one: with
`joule_heating` the heat is that of the current that was solved. The manifest records the law and the
expression it became, under `property_models`.

Give values from a source, with the pulses they hold for: length, number, frequency and the instant
of the measurement. The library has none.

### From the sigmoid of an article

Articles often write the curve with one more constant,

$$
\sigma(E) = \sigma_0 + \frac{\sigma_m - \sigma_0}{1 + \gamma_1 \, e^{-(E - a)/b}} .
$$

It is the same curve as the law's, with

$$
\texttt{center} = a + b \ln \gamma_1 , \qquad \texttt{width} = b .
$$

For example, $a$ = 580 V/cm, $b$ = 30 V/cm and $\gamma_1$ = 10 give `center: 649.1 V/cm` and
`width: 30 V/cm`. With $\gamma_1 = 1$ nothing changes: `center` is $a$.

:::{warning}
Where an article gives two thresholds and not $a$ and $b$, it takes
$a = (E_\text{rev} + E_\text{irrev})/2$ and $b = (E_\text{irrev} - E_\text{rev})/\gamma_2$, with 8 and 10
for the two constants. **Articles disagree on which is which**, and we have not read the one they
cite. Use those of the article your values come from, and check the curve at both thresholds.
:::

## Keep the memory

Without `field`, the law reads the field of the instant, and the conductivity falls back when the
voltage does. That is enough for one stationary step at the highest voltage.

For anything after it, such as a lower pulse or a field in another direction, declare
the state variable `peak_field` as above and give its name in `field`. `maximum` keeps the highest value
each point has had. It accumulates in transient steps only. When only the voltage changes, the time does
no more than count the pulses: one step for each.

## Several pairs of needles, one after the other

A needle that is off is still metal: it floats, with one potential and no net current. **Do not hold it at
0 V.** In a disc with four needles, that raised the current of the active one by 53 %
([ADR 0069](../adr/0069-electrodes-switched-during-a-run.md)).

The type of a condition does not change during a run, so put the switch in the lead:

1. Mesh the needles as regions of metal, instead of cutting them out of the tissue.
2. Between the metal that touches the tissue and the boundary with the potential, make a thin region, the
   lead of that needle.
3. Give the lead a conductivity that depends on time: metal when the pair is on, close to zero when it is off.

```yaml
materials:
  metal:
    regions: [a1_needle, a2_needle, b1_needle, b2_needle]
    properties: {electrical_conductivity: 1e6 S/m}
  leads_a:                                 # the pair on at 1 s
    regions: [a1_lead, a2_lead]
    properties:
      electrical_conductivity: {expression: "if(abs(t - 1[s]) < 0.5[s], 1e6[S/m], 1e-9[S/m])"}
  leads_b:                                 # the pair on at 2 s
    regions: [b1_lead, b2_lead]
    properties:
      electrical_conductivity: {expression: "if(abs(t - 2[s]) < 0.5[s], 1e6[S/m], 1e-9[S/m])"}
```

Each electrode keeps its potential during the whole run, on the boundary at the outer end of its lead. Solve one
instant for each pair (`span: {start: 1 s, end: 2 s, step: 1 s}`). With `peak_field`, the second pair finds the
tissue as the first one left it.

Check in the results (`output.boundary_series: true`) that the current of the needles that are off is close to
zero. We tested this in plane 2D with the direct solver, the default.

## Volumes above the thresholds

`region_integrals` integrates 1 where the highest field passed a threshold: a volume in m³ in 3D and
in axisymmetric models, an area in m² in plane 2D. Write the lines `reversible` and `irreversible`
with the thresholds of your tissue and pulses. With a plane of symmetry, multiply by the number of parts.

The edge of the volume crosses cells, so the result converges more slowly than the current. Compare
two meshes.

## Survival of the cells

The statistical model of Peleg and Fermi gives the fraction of cells alive after $n$ pulses at the field
$E$:

$$
S = \frac{1}{1 + e^{(E - E_c(n))/A(n)}} .
$$

The line `survival` is its mean over the region. $E_c$ is the field that kills half of the cells, and $A$
the width of the curve; both depend on the number of pulses, so give those for yours. **Omphys has no
values for them**, and the numbers above are of no tissue: the authors who took the model to tissue
say that their data, of cells in vitro, are only for illustration (Golberg and Rubinsky 2010).

The same expression in a transient step reads one number of pulses. It does not add up trains of
different fields.

## Limits, and what to do

- **Peaks between two steps are not seen.** `maximum` reads the computed instants. Put one on the top
  of every pulse; with a table in time, make the step fall on its points.
- **A steep law may stop Newton's method.** When `width` is much smaller than `center`, raise the voltage
  in steps, as `[0 V, 200 V, 350 V, 500 V]` in the table: each starts from the solution of the one before.
  With the memory this changes nothing in the end where the field only rises.
- **Fix `quadrature_degree`.** The estimate for the exponential of a gradient is very high, mostly in 3D
  ([reference](../reference/model-physics.md#discretization-element-degree)). Twice the degree is
  a good start; compare once with a higher value.
- **The field at a sharp edge of an electrode grows with the mesh.** Read currents and volumes, not
  the highest field.
- The law is that of the end of the pulse. It has no recovery between pulses and no time to open the
  pores. For the membrane of one cell, write the density of its pores as a
  [state variable](add-an-ode-at-every-point.md).
