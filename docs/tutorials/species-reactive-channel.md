# A reactive channel (species transport)

In this tutorial you compute how a dissolved species decays while a flow
carries it along a channel. You will read the model block by block, check it,
run it, read the concentration along the channel and the molar flows through
the inlet and outlet, look at the field in ParaView, and compare with the
closed-form solution.

The model is `examples/species/reactive_channel/model.yaml` in the repository.
The physics comes from the module `omphys-species`; its theory is in
[Transport of a diluted species](../theory/species-transport.md).

## What you need

- Omphys with the `omphys-species` module and the FEM engine
  ([Getting started](getting-started.md)).
- [ParaView](https://www.paraview.org/) to look at the result.

Run every command from the repository root.

## What you will build

A channel 1 m long and 10 cm high (a plane 2D model, per metre of depth). The
species enters at 1 mol/m³ and is carried by a uniform flow $u$ = 1 mm/s; it
disperses with $D$ = 10⁻⁶ m²/s and decays at the first-order rate $k$ =
10⁻³ 1/s. The walls are impermeable. The concentration then varies only along
the channel and solves

$$
D c'' - u c' - k c = 0, \qquad c(0) = 1, \qquad c'(L) = 0 .
$$

Its solution is $c(x) = B e^{\lambda_2 x} + A e^{\lambda_1 x}$ with
$\lambda_{1,2} = (u \pm \sqrt{u^2 + 4kD}) / (2D)$; $\lambda_2 = -0.99900$ 1/m is
the plug-flow value $-k/u = -1$ nudged by dispersion, and the $A$ term matters
only in a 1 mm layer at the outlet. At the outlet $c(L) = 0.36861$ mol/m³.

## 1. Read the model

```yaml
schema_version: 1
name: reactive_channel
description: Channel 1 m x 10 cm, plug flow at 1 mm/s, dispersion 1e-6 m^2/s, decay 1e-3 1/s.
```

The header: schema version, model name and free text.

```yaml
geometry:
  space: 2d
  regions: [channel]
  boundaries: [inlet, outlet]
  # The flow goes along x; the walls (ymin, ymax) have no condition: impermeable.
  source:
    primitive: rectangle
    size: [1 m, 10 cm]
    sides: {inlet: xmin, outlet: xmax}
```

A rectangle with the flow along x. Only the two ends are named; the walls,
with no condition, are impermeable.

```yaml
mesh:
  max_size: 1 cm
```

```yaml
materials:
  water:
    regions: channel
    properties:
      # An effective (dispersion) coefficient; molecular diffusion in water is ~1e-9 m^2/s.
      diffusivity: 1e-6 m^2/s
```

The only material property of species transport is the diffusivity $D$, in
m²/s.

```yaml
physics:
  species:
    type: species_transport
    boundary_conditions:
      - {type: concentration, boundaries: inlet, concentration: 1 mol/m^3}
      - {type: outflow, boundaries: outlet}
    sources:
      - {type: advection, velocity_x: 1 mm/s}
      - {type: reaction, rate_constant: 1e-3 1/s}
```

- `concentration` fixes $c$ at the inlet.
- `outflow` lets the species leave with the flow: no diffusive flux through
  the outlet. A boundary with no condition blocks the total flux, so an outlet
  of the flow needs `outflow`, or the species would pile up there.
- The velocity is given, not computed: `advection` is a source with the
  components of the velocity (`velocity_x`, `velocity_y`, `velocity_z`; constants
  or expressions in space and time).
- `reaction` is a first-order decay, $-k c$, with the rate constant in 1/s.
  The module also offers `species_source` (production in mol/(m³·s)) and the
  conditions `molar_flux` and `mass_transfer`.

Advection dominates here: the cell Péclet number $u h / (2D)$ is 2.5 on the
1 cm mesh, and the plain Galerkin method would oscillate. The `advection`
source therefore adds SUPG stabilisation (streamline upwind Petrov-Galerkin)
by default; `streamline_stabilization: 0` in the source would switch it off.
The added term fades where diffusion dominates, so it does not spoil the
accuracy ([theory](../theory/species-transport.md#stabilisation-supg)).

```yaml
studies:
  steady:
    steps:
      - type: stationary
```

A stationary step. A `transient` step (with `initial: {concentration: ...}` in
the physics) would follow the species front as it enters the channel.

```yaml
probes:
  centre: {line: {from: [0 m, 5 cm], to: [1 m, 5 cm], points: 11}}
```

11 points along the centre line, every 10 cm.

## 2. Check the model

```bash
omphys validate examples/species/reactive_channel/model.yaml
```

```text
ok  examples/species/reactive_channel/model.yaml: model reactive_channel with 1 region(s), 1 physics, 1 study(ies)
```

## 3. Run it

```bash
omphys run examples/species/reactive_channel/model.yaml
```

```text
ok  examples/species/reactive_channel/model.yaml: 2406 cells, 1314 vertices
    species.concentration: 0.368605 to 1 mol/m**3
    species.molar_flow through inlet: -0.0001001 mol/(m*s)
    species.molar_flow through outlet: 3.68612e-05 mol/(m*s)
    species.concentration at probe centre: 0.368619 to 1 mol/m**3 (11 points)
    results in examples/species/reactive_channel/results/reactive_channel
```

`molar_flow` is positive where the species leaves: 1.001 × 10⁻⁴ mol/s per
metre of depth enters through the inlet and 3.686 × 10⁻⁵ leaves through the
outlet. The units are per metre of depth because the model is plane 2D.

## 4. Read the results

```text
examples/species/reactive_channel/results/reactive_channel/
├── steady_species.xdmf           # mesh and concentration
├── steady_species.h5
├── steady_species_probes.csv     # the concentration on the centre line
└── manifest.json
```

The probe file:

```text
time [s],probe,index,x [m],y [m],concentration [mol/m**3]
0.0,centre,0,0.0,0.05,0.9999999999999998
0.0,centre,1,0.1,0.05,0.9049290364669209
...
0.0,centre,5,0.5,0.05,0.6068332775417036
...
0.0,centre,10,1.0,0.05,0.36861924128463514
```

and the molar flows in `manifest.json`:

```json
{"name": "molar_flow", "boundary": "inlet", "unit": "mol/(m*s)", "value": -0.00010010002500487197},
{"name": "molar_flow", "boundary": "outlet", "unit": "mol/(m*s)", "value": 3.686117444570064e-05}
```

The difference, 6.324 × 10⁻⁵ mol/s per metre, is what the reaction consumes
inside the channel. The flows are *consistent* flows, computed from the
residual of the discrete equations, so the balance of inlet, outlet, walls and
reaction closes exactly ([Boundary molar flow](../theory/species-transport.md#boundary-molar-flow)).

## 5. Open it in ParaView

1. *File → Open*, choose `steady_species.xdmf` with the *Xdmf3 Reader S* (not
   the plain *XDMF Reader*, which crashes on these files). *Apply*.
2. Colour by `concentration`: vertical bands, from 1 at the inlet to 0.37 at
   the outlet, the same at every height.
3. *Filters → Plot Over Line* along the centre line shows the exponential
   decay, with no wiggles. Set `streamline_stabilization: 0` on the
   `advection` source, run again, and compare the two profiles: at a cell
   Péclet number above 1 the plain Galerkin method may oscillate, and the
   oscillations grow with the flow speed and the element size.

## 6. How it is verified

| Quantity | Exact | Computed |
| --- | --- | --- |
| $c(0.5\ \text{m})$ | 0.60683 mol/m³ | 0.606833 mol/m³ |
| $c(L)$ | 0.36861 mol/m³ | 0.368619 mol/m³ |
| `molar_flow`, outlet | +3.6861 × 10⁻⁵ mol/(m·s) | +3.68612 × 10⁻⁵ |
| `molar_flow`, inlet, $-(u - D \lambda_2) H$ (it enters) | −1.00100 × 10⁻⁴ mol/(m·s) | −1.00100 × 10⁻⁴ |

The test `modules/species/tests/integration/test_species_example.py` runs this
example and checks these numbers. The other integration tests of the module
(`modules/species/tests/integration/`, serial and with `mpirun -n 2`):

- `test_species_mms.py`: manufactured solutions with and without SUPG, with L2
  rates about 2 (P1) and 3 (P2) in plane 2D, 3D and axisymmetric models, and
  in time 0.98 (backward Euler) and 2.05 (Crank-Nicolson).
- `test_species_analytic.py`: diffusion into a semi-infinite medium (erfc), a
  diffusion-reaction slab (cosh), 1D advection-diffusion at Péclet numbers 20
  and 200 (SUPG exact at the nodes, where Galerkin overshoots by 67 % at
  Pe 200), the Danckwerts outflow with reaction, and mass transfer.

The full table is in
[Transport of a diluted species: verification](../theory/species-transport.md#verification).

## Try next

- Make the decay faster (`rate_constant: 5e-3 1/s`): the outlet concentration
  falls to about $e^{-4.975} \approx 0.0069$ mol/m³ (now $\lambda_2 = -4.975$ 1/m).
- Turn the study transient with `span: {end: 20 min, step: 10 s}` and an
  initial concentration of 0: the front has moved 1.2 m in 20 minutes, so the
  last frame is close to the steady solution.
