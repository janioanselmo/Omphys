# Vibrations of steel parts (solid dynamics)

In this tutorial you go beyond statics with the solid mechanics module. First
you compute the natural frequencies and mode shapes of a steel cantilever with
an `eigenfrequency` step and compare them with beam theory. Then you pull a
steel bar suddenly at one end, follow the wave that bounces along it with a
dynamic transient step, and check the motion and the energy balance against
the one-dimensional wave solution.

Read [A steel cantilever](solid-cantilever.md) first: it explains the solid
mechanics blocks of the model file. The theory is in
[Solid mechanics: natural frequencies](../theory/solid-mechanics.md#natural-frequencies-and-mode-shapes)
and [elastodynamics](../theory/solid-mechanics.md#elastodynamics); the step
keys are in the [model file reference](../reference/model-studies.md#eigenvalue-steps).

## What you need

- Omphys with the `omphys-solid` module and the FEM engine
  ([Getting started](getting-started.md)). Eigenvalue steps use SLEPc, which is
  part of the FEM environment (`environment.yml`).
- [ParaView](https://www.paraview.org/) to look at the mode shapes.

Run every command from the repository root.

## Part 1: natural frequencies

### What you will build

A steel beam 1 m long with a 50 mm × 50 mm section, clamped at one end and
free elsewhere, in 3D. Euler-Bernoulli beam theory gives its bending
frequencies (see `examples/solid/cantilever_modes/README.md`):

$$
f_n = \frac{(\beta_n L)^2}{2 \pi L^2} \sqrt{\frac{E I}{\rho A}},
\qquad \beta_1 L = 1.8751, \quad \beta_2 L = 4.6941,
$$

with $I = b h^3 / 12 = 5.208 \times 10^{-7}$ m⁴ and $A = 2.5 \times 10^{-3}$ m²:
$f_1 = 40.77$ Hz and $f_2 = 255.5$ Hz. The section is square, so each
frequency appears twice: bending in y and bending in z.

### 1. Read the model

The model is `examples/solid/cantilever_modes/model.yaml`. Geometry, mesh and
the clamp are as in the static cantilever; the differences are two:

```yaml
materials:
  steel:
    regions: beam
    properties:
      youngs_modulus: 200 GPa       # structural steel, typical values
      poissons_ratio: 0.3
      density: 7850 kg/m^3          # needed by eigenfrequency steps (the inertia)
```

The inertia of the beam enters through its `density`, which a static model
needs only for gravity.

```yaml
studies:
  modes:
    steps:
      - type: eigenfrequency
        modes: 6                    # the six lowest natural frequencies
        normalization: max          # largest displacement of each mode = 1 (default: mass)
```

An `eigenfrequency` step solves $\mathbf{K} \boldsymbol{\phi} = \omega^2
\mathbf{M} \boldsymbol{\phi}$ instead of marching in time: `modes` asks for the
six frequencies closest to `around` (0 Hz by default, so the lowest).
A mode's amplitude is arbitrary; `normalization: max` scales each one so that
its largest displacement is 1, which is easy to look at. Loads would be
ignored here: a natural frequency belongs to the structure and its supports.

### 2. Check and run it

```bash
omphys validate examples/solid/cantilever_modes/model.yaml
```

```text
ok  examples/solid/cantilever_modes/model.yaml: model cantilever_modes with 1 region(s), 1 physics, 1 study(ies)
```

```bash
omphys run examples/solid/cantilever_modes/model.yaml
```

Besides the usual lines, the run prints one line with the frequencies of the
step, of the form

```text
solid: natural frequencies (study modes, step 1): <f1>, <f2>, ..., <f6> Hz
```

and writes them to `manifest.json` under `modes`, each with its eigenvalue
$\omega^2$ (1/s²), relative residual, and participation factors and effective
masses ([reference](../reference/model-studies.md#participation-factors-and-effective-modal-mass)).

### 3. Compare with beam theory

The solid module's tests solve this same beam (P2 tetrahedra of 25 mm,
`modules/solid/tests/integration/test_solid_modes.py`) and record
([verification](../theory/solid-mechanics.md#verification)):

| Mode pair | Euler-Bernoulli | Omphys | Difference |
| --- | --- | --- | --- |
| first bending (y, z) | 40.769 Hz | 40.814 and 40.815 Hz | +0.11 % |
| second bending (y, z) | 255.50 Hz | 252.94 and 252.95 Hz | −1.0 % |

Your first four frequencies should match these to the digits shown. The
second pair comes out lower than Euler-Bernoulli on purpose: at a length of
20 times the height, shear and rotary inertia (Timoshenko's corrections, which
beam theory leaves out and the 3D model includes) soften the beam by about
1 %. The tests check only these four; look at the fifth and sixth in ParaView
(step 4) to see which motion each one is.

### 4. Look at the mode shapes

1. *File → Open*, choose `examples/solid/cantilever_modes/results/cantilever_modes/modes_solid.xdmf`
   with the *Xdmf3 Reader S* (not the plain *XDMF Reader*). *Apply*.
2. The file has one "time step" per mode, and the time value is the **mode
   number** (1 to 6), not the frequency. Step through them with the time
   controls.
3. *Filters → Warp By Vector* on `displacement`, scale factor about 0.1 (the
   largest displacement of each mode is 1 m with `normalization: max`):
   modes 1 and 2 bend the beam once, modes 3 and 4 bend it with a node (a point
   that does not move) at about three quarters of the length.

The two modes of a pair have equal frequencies, so any two orthogonal bending
directions are valid: they may come out at 45° and change between runs or
numbers of processes.

To make a figure for a report, use *Warp By Vector*, colour by the magnitude
of `displacement`, and *File → Save Screenshot* for each mode.

## Part 2: a bar pulled suddenly

### What you will build

A steel bar 1 m long, fixed at its left end, at rest, is pulled at its right
end by a traction $S$ = 100 MPa applied suddenly at $t = 0$. In one dimension
the load sends a wave along the bar at $c = \sqrt{E / \rho} = 5047.5$ m/s,
which bounces between the ends: the tip moves as a triangle wave between 0
and $2 S L / E$ = 1 mm, with period $4 L / c$ = 0.79246 ms, so its mean over a
period is the static displacement $S L / E$ = 0.5 mm.

The model is not in `examples/`; it is the bar of the module's test
`test_solid_dynamics.py`. Save it as `bar_dynamics/model.yaml`:

```yaml
schema_version: 1
name: bar_dynamics
description: Steel bar, 1 m long, pulled suddenly at its free end.

geometry:
  space: 2d
  regions: [bar]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [1 m, 1 cm]
    sides: {left: xmin, right: xmax, bottom: ymin, top: ymax}

mesh:
  max_size: 25 mm

materials:
  steel:
    regions: bar
    properties:
      youngs_modulus: 200 GPa
      poissons_ratio: 0
      density: 7850 kg/m^3

physics:
  solid:
    type: solid_mechanics_plane_stress
    discretization: {degree: 2}
    dynamics: dynamic
    boundary_conditions:
      - {type: prescribed_displacement, boundaries: left, displacement_x: 0 m}
      - {type: prescribed_displacement, boundaries: [bottom, top], displacement_y: 0 m}
      - {type: traction, boundaries: right, traction_x: 100 MPa}

studies:
  pull:
    steps:
      - type: transient
        span: {end: 0.79246 ms, step: 7.9246 us}

probes:
  tip: {point: [1 m, 5 mm]}
```

What is new:

- `poissons_ratio: 0` and rollers on the long sides (`displacement_y: 0 m` on
  `bottom` and `top`) make the plane model behave as a 1D bar.
- `dynamics: dynamic` on the physics: a transient step now keeps the inertia
  $\rho \ddot{\mathbf{u}}$ (without it, the default `quasi_static`, each
  instant would be a static solve).
- The transient step spans one period, with 100 steps per period. Fields with
  a second time derivative are integrated by generalized-α; `spectral_radius`
  (ρ∞, default 0.8) sets how much it damps the highest frequencies, which the
  mesh cannot resolve anyway; 1 keeps every frequency, below 1 damps the
  highest ones.
- The bar starts at rest; `initial: {displacement_x: ..., velocity_x: ...}`
  would start it otherwise (constants or expressions in space).

### 1. Check and run it

```bash
omphys validate bar_dynamics/model.yaml
```

```text
ok  bar_dynamics/model.yaml: model bar_dynamics with 1 region(s), 1 physics, 1 study(ies)
```

```bash
omphys run bar_dynamics/model.yaml
```

The results folder `bar_dynamics/results/bar_dynamics/` holds the displacement
(`pull_solid.xdmf`) and the velocity (`pull_solid_velocity.xdmf`) as time
series, the tip history in `pull_solid_probes.csv`, and in `manifest.json`,
under `engine.dynamics`, the scheme, ρ∞ and, at each output instant, the
kinetic and strain energies, the work of the loads and the energy taken out by
damping (`kinetic_J`, `strain_J`, `work_J`, `dissipated_J`, in J per metre of
depth on a plane model).

### 2. Compare with the wave solution

Plot the column `displacement[0] [m]` of `pull_solid_probes.csv` against
`time [s]` (a spreadsheet or a few lines of Python do it): a triangle wave from
0 up to about 1 mm and back. The module's test of this bar, with the default
ρ∞ = 0.8, records
([verification](../theory/solid-mechanics.md#verification)):

| Quantity | Wave solution | Omphys |
| --- | --- | --- |
| mean tip displacement over the period | $S L / E$ = 0.5 mm | +0.12 % |
| peak tip displacement | $2 S L / E$ = 1 mm | −2.1 % |
| tip at the end of the period | back at 0 | about 6 % of $S L / E$ (the wave front, at T/100) |

The peak is a little low and the corners of the triangle rounded: the mesh
and the time step cannot carry the sharp wave front exactly, and ρ∞ = 0.8
damps its shortest wavelengths.

### 3. Check the energy

Add `spectral_radius: 1` to the transient step and run again. With ρ∞ = 1 and
no damping the scheme conserves energy, so at every instant

$$
\text{kinetic} + \text{strain} + \text{dissipated} = \text{work of the load},
$$

and the test records this balance closed to $7 \times 10^{-13}$ of the work,
damped or not. Compare `kinetic_J + strain_J + dissipated_J` with `work_J` in
the manifest.

## Try next

- **Damping.** Add Rayleigh damping to the physics,
  `damping: {rayleigh: {ratios: [{frequency: 1 kHz, ratio: 0.02}, {frequency: 10 kHz, ratio: 0.02}]}}`:
  the oscillation decays and `dissipated_J` grows.
- **Ring a mode.** Start the bar from its first mode with
  `initial: {displacement_x: {expression: "1e-5[m] * sin(pi * x / 1[m])"}}`
  and fix both ends: it vibrates at $c / (2 L)$. The test
  `test_solid_free_vibration.py` does this, and also starts a cantilever from
  its mode shape after an `eigenfrequency` step in the same study.
- **Thermal shock.** A suddenly heated bar rings about its thermal expansion
  $\alpha \Delta T L$; see [Compute thermal stress](../how-to/compute-thermal-stress.md)
  with `dynamics: dynamic`.
- **Adaptive steps** work for dynamic fields too (`adaptive:` on the step; see
  [Run a model](../how-to/run-a-model.md#let-omphys-choose-the-time-step)).
